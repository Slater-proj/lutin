"""What a GGUF model is made of, read in its header: its tensors by what they ask of the machine, and the size of its
conversation cache (3.0, E.1). The placement planner and the model-fit assistant work on these facts, never on the name
of the file.

`gguf_header` reads the three figures the tuning of llama.cpp needs and stops there. This module reads the whole header,
the list of the tensors included, with the same bounds: a damaged or hostile file gives {}, never an exception.

The bytes are counted in classes, because each one has its own best place:

- `dense`: read for every token (attention, dense layers, shared experts, output). The video memory first.
- `experts`: the routed experts; a token reads a few of them. The memory serves them well.
- `lazy`: a table of which a token reads a few rows (`per_layer_token_embd`: Gemma 3n and 4, the n-gram tables of
  Qwen 4 and DeepSeek 4.1). llama.cpp can leave it on the SSD (`--lazy-mode`).
- `vision`: the image encoder, used only when a message holds an image.
- `draft`: the head of multi-token prediction, used only when the engine drafts with it.

The names of the tensors and of the keys, the sizes of the types and the rules of the cache come from llama.cpp's
sources (`gguf-py/gguf/constants.py`, `src/llama-hparams.cpp`, `src/llama-kv-cache*.cpp`, `src/models/`).
"""

import re
import struct
from pathlib import Path

from . import gguf_parts
from .gguf_header import (
    MAGIC,
    MAX_ENTRIES,
    MAX_EXPERTS,
    MAX_LAYERS,
    MAX_STRINGS,
    VERSIONS,
    _Damaged,
    _read,
    _string,
    _value,
)

# The largest real models have a few thousand tensors.
MAX_TENSORS = 1 << 16
MAX_DIMENSIONS = 4
# A tensor, an offset or a count past this is a damaged file (the largest models hold about 2**41 bytes).
MAX_SIZE = 1 << 50
MAX_ALIGNMENT = 1 << 16
CLASSES = ("dense", "experts", "lazy", "vision", "draft")

# ggml type: (its name, values in a block, bytes of a block).
TYPES = {
    0: ("F32", 1, 4),
    1: ("F16", 1, 2),
    2: ("Q4_0", 32, 18),
    3: ("Q4_1", 32, 20),
    6: ("Q5_0", 32, 22),
    7: ("Q5_1", 32, 24),
    8: ("Q8_0", 32, 34),
    9: ("Q8_1", 32, 36),
    10: ("Q2_K", 256, 84),
    11: ("Q3_K", 256, 110),
    12: ("Q4_K", 256, 144),
    13: ("Q5_K", 256, 176),
    14: ("Q6_K", 256, 210),
    15: ("Q8_K", 256, 292),
    16: ("IQ2_XXS", 256, 66),
    17: ("IQ2_XS", 256, 74),
    18: ("IQ3_XXS", 256, 98),
    19: ("IQ1_S", 256, 50),
    20: ("IQ4_NL", 32, 18),
    21: ("IQ3_S", 256, 110),
    22: ("IQ2_S", 256, 82),
    23: ("IQ4_XS", 256, 136),
    24: ("I8", 1, 1),
    25: ("I16", 1, 2),
    26: ("I32", 1, 4),
    27: ("I64", 1, 8),
    28: ("F64", 1, 8),
    29: ("IQ1_M", 256, 56),
    30: ("BF16", 1, 2),
    34: ("TQ1_0", 256, 54),
    35: ("TQ2_0", 256, 66),
    39: ("MXFP4", 32, 17),
    40: ("NVFP4", 64, 36),
    41: ("Q1_0", 128, 18),
    42: ("Q2_0", 64, 18),
    43: ("F8_E4M3", 1, 1),
    143: ("PTQ1_0", 128, 28),
}
# Bytes of one value of the cache, by the name llama-server gives the type (`--cache-type-k`, `--cache-type-v`).
CACHE_TYPES = {name.lower(): size / block for name, block, size in TYPES.values()}

# Models whose attention slides over a window by a rule of llama.cpp when the file does not write it: every n-th layer
# sees the whole conversation. Any other file without a pattern counts whole layers: too much rather than too little.
SLIDING_EVERY = {"gemma2": 2, "gemma3": 6, "gemma3n": 5, "gpt-oss": 2, "cohere2": 4}
SLIDING_DEFAULT = {"gemma2": 4096}
# Models with a linear attention everywhere except every n-th layer, when the file does not say which.
FULL_EVERY = {"qwen3next": 4, "qwen35": 4, "qwen35moe": 4, "qwen4exp": 4}
# Gemma 3n: the layers after the twentieth read the cache of the ones before; the file does not say it.
CACHE_FROM_START = {"gemma3n": 20}

_BLOCK = re.compile(r"blk\.(\d{1,5})\.(.+)")
_EXPERTS = re.compile(r"_(?:ch)?exps(?:\.|$)")
_VISION = re.compile(r"(?:v|mm|a|vit|resampler)\.")
_KINDS = {"mmproj": "projector", "adapter": "adapter", "imatrix": "matrix"}
_KEPT = {
    "general.architecture",
    "general.name",
    "general.type",
    "general.file_type",
    "general.alignment",
    "adapter.type",
}


def _count(value, most=MAX_SIZE):
    """`value` when it is a plausible count, else None."""
    if isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= most:
        return value
    return None


def _metadata(handle, entries, kept=None):
    """The metadata a model is judged on: {key: value}, the words of the tokenizer skipped. Written in `kept` as they
    are read, when the caller wants those that come before the end of a file cut short."""
    kept, budget = {} if kept is None else kept, [MAX_STRINGS]
    for _ in range(entries):
        key = _string(handle)
        (kind,) = struct.unpack("<I", _read(handle, 4))
        # The architecture gives the prefix of the other keys and is not always written first: whatever is not the
        # tokenizer's is kept (an array of words never is).
        wanted = key in _KEPT or not key.startswith(("general.", "tokenizer."))
        value = _value(handle, kind, wanted, budget)
        if value is not None:
            kept[key] = value
    return kept


def _tensors(handle, count, shapes=None):
    """[(name, type, bytes or None, offset)] of the tensors the header lists. `shapes`: a dictionary that receives the
    dimensions of each."""
    found = []
    for _ in range(count):
        name = _string(handle)
        (dimensions,) = struct.unpack("<I", _read(handle, 4))
        if dimensions > MAX_DIMENSIONS:
            raise _Damaged()
        shape = struct.unpack(f"<{dimensions}Q", _read(handle, 8 * dimensions))
        kind, offset = struct.unpack("<IQ", _read(handle, 12))
        if offset > MAX_SIZE:
            raise _Damaged()
        if shapes is not None:
            shapes[name] = shape
        size = None
        if kind in TYPES:
            _label, block, bytes_ = TYPES[kind]
            values = shape[0] if shape else 1
            size = -(-values // block) * bytes_
            for length in shape[1:]:
                size *= length
            if size > MAX_SIZE:
                raise _Damaged()
        found.append((name, kind, size, offset))
    return found


def _with_sizes(tensors, room):
    """The same list with a size for the types this version does not know: the distance to the next tensor (to the end
    of the file, `room`, for the last one)."""
    if all(size is not None for _name, _kind, size, _offset in tensors):
        return tensors
    offsets = sorted({offset for _name, _kind, _size, offset in tensors})
    following = dict(zip(offsets, [*offsets[1:], max(room, offsets[-1])], strict=True))
    return [
        (name, kind, following[offset] - offset if size is None else size, offset)
        for name, kind, size, offset in tensors
    ]


def _class_of(name, trunk, projector):
    """(class, layer or None) of the tensor `name` in a model of `trunk` layers."""
    if projector or _VISION.match(name):
        return "vision", None
    if name.startswith("per_layer_token_embd"):
        return "lazy", None
    block = _BLOCK.match(name)
    if not block:
        return ("draft" if name.startswith("nextn") else "dense"), None
    layer, rest = int(block.group(1)), block.group(2)
    if rest.startswith("nextn.") or (trunk and layer >= trunk):
        return "draft", None
    if rest.startswith("vis_"):
        return "vision", None
    return ("experts" if _EXPERTS.search(rest) else "dense"), layer


def _per_layer(value, layers):
    """`value` as a list of one count per layer; None when it is not one."""
    values = value if isinstance(value, list) else [value] * layers
    if len(values) < layers:
        return None
    values = [_count(int(item) if isinstance(item, bool) else item, 1 << 20) for item in values[:layers]]
    return None if None in values else values


def _sliding(of, architecture, layers):
    """The window of each layer, 0 for a layer that sees the whole conversation."""
    window = _count(of("attention.sliding_window"), 1 << 30) or SLIDING_DEFAULT.get(architecture, 0)
    pattern = of("attention.sliding_window_pattern")
    if isinstance(pattern, list):
        slides = _per_layer(pattern, layers) or [0] * layers
    else:
        every = _count(pattern, MAX_LAYERS)
        every = SLIDING_EVERY.get(architecture) if every is None else every
        # The rule of `llama_hparams::set_swa_pattern`; 0 means that every layer slides.
        slides = [0] * layers if every is None else [every == 0 or layer % every < every - 1 for layer in range(layers)]
    return [window if slide else 0 for slide in slides]


def _recurrent(of, architecture, layers):
    """True for each layer that keeps a state of a fixed size instead of a cache that grows with the conversation."""
    listed = of("attention.recurrent_layers")
    if isinstance(listed, list):
        listed = _per_layer(listed, layers)
        if listed:
            return [bool(item) for item in listed]
    every = _count(of("full_attention_interval"), MAX_LAYERS) or FULL_EVERY.get(architecture, 0)
    return [bool(every) and (layer + 1) % every != 0 for layer in range(layers)]


def _borrowed(of, architecture, layers):
    """True for each layer that reads the cache of another one and holds none."""
    sources = of("attention.kv_source_map")
    if isinstance(sources, list):
        sources = _per_layer(sources, layers)
        if sources:
            return [source != layer for layer, source in enumerate(sources)]
    shared = _count(of("attention.shared_kv_layers"), layers)
    first = layers - shared if shared else CACHE_FROM_START.get(architecture, layers)
    return [layer >= first for layer in range(layers)]


def _cache(of, architecture, layers, embedding):
    """[[key values per token, value values per token, window], …], one per layer; None when the file does not say."""
    heads = of("attention.head_count")
    heads = None if heads is None else _per_layer(heads, layers)
    if not heads:
        return None
    key_heads = of("attention.head_count_kv")
    key_heads = heads if key_heads is None else _per_layer(key_heads, layers)
    if not key_heads:
        return None
    most = max(heads)
    default = embedding // most if embedding and most else 0
    key = _count(of("attention.key_length"), 1 << 20) or default
    value = _count(of("attention.value_length"), 1 << 20) or default
    if any(key_heads) and not (key and value):
        return None
    key_sliding = _count(of("attention.key_length_swa"), 1 << 20) or key
    value_sliding = _count(of("attention.value_length_swa"), 1 << 20) or value
    windows = _sliding(of, architecture, layers)
    recurrent = _recurrent(of, architecture, layers)
    borrowed = _borrowed(of, architecture, layers)
    cache = []
    for layer in range(layers):
        if recurrent[layer] or borrowed[layer]:
            cache.append([0, 0, 0])
        elif windows[layer]:
            count = key_heads[layer]
            cache.append([key_sliding * count, value_sliding * count, windows[layer]])
        else:
            cache.append([key * key_heads[layer], value * key_heads[layer], 0])
    return cache


def _facts(files):
    """The facts of a model from its files, in order, each (metadata, tensors, start of its data, size) or None when it
    could not be read. The first file alone describes the model: the others only carry tensors."""
    metadata = files[0][0]
    architecture = metadata.get("general.architecture")
    if not isinstance(architecture, str) or not architecture:
        return {}

    def of(key):
        return metadata.get(f"{architecture}.{key}")

    blocks = _count(of("block_count"), MAX_LAYERS) or 0
    draft_layers = _count(of("nextn_predict_layers"), MAX_LAYERS) or 0
    kind = _KINDS.get(str(metadata.get("general.type")), "projector" if architecture == "clip" else "model")
    if kind == "model" and blocks and draft_layers >= blocks:
        kind = "head"  # the prediction head published on its own, beside its model
    trunk = max(0, blocks - draft_layers)
    embedding = _count(of("embedding_length"), 1 << 24) or 0
    read_files = [file for file in files if file]
    facts = {
        "architecture": architecture,
        "name": metadata["general.name"] if isinstance(metadata.get("general.name"), str) else "",
        "kind": kind,
        "layers": trunk,
        "draft_layers": draft_layers,
        "context": _count(of("context_length"), 1 << 40) or 0,
        "embedding": embedding,
        "experts": _count(of("expert_count"), MAX_EXPERTS) or 0,
        "experts_used": _count(of("expert_used_count"), MAX_EXPERTS) or 0,
        "experts_shared": _count(of("expert_shared_count"), MAX_EXPERTS) or 0,
        "file_type": _count(metadata.get("general.file_type"), 1 << 16),
        "tensors": sum(len(tensors) for _metadata, tensors, _start, _size in read_files),
        "bytes": dict.fromkeys(CLASSES, 0),
        # The table of the words, counted in `dense`: llama.cpp leaves it in the memory, whatever the video card.
        "input_bytes": 0,
        # True when the file has no output layer: the table of the words serves twice, and is read for every token.
        "tied_output": True,
        "layer_bytes": [[0, 0] for _ in range(trunk)],  # [dense, experts] of each layer
        "types": {},
        "cache": _cache(of, architecture, trunk, embedding) if trunk else None,
        "recurrent_layers": sum(_recurrent(of, architecture, trunk)),
        # Files the model is published in and that are not here (or cannot be read).
        "missing_parts": max(_count(metadata.get("split.count"), 1 << 16) or 1, len(files)) - len(read_files),
        # What a cut download lacks: the engine refuses such a file.
        "missing_bytes": 0,
    }
    for _own, tensors, start, size in read_files:
        end = 0
        for name, type_, bytes_, offset in _with_sizes(tensors, max(0, size - start)):
            class_, layer = _class_of(name, trunk, kind == "projector")
            facts["bytes"][class_] += bytes_
            if name.startswith("token_embd."):
                facts["input_bytes"] += bytes_
            facts["tied_output"] = facts["tied_output"] and not name.startswith("output.")
            if layer is not None and layer < trunk:
                facts["layer_bytes"][layer][class_ == "experts"] += bytes_
            label = TYPES[type_][0] if type_ in TYPES else f"type {type_}"
            facts["types"][label] = facts["types"].get(label, 0) + bytes_
            end = max(end, offset + bytes_)
        if tensors:
            facts["missing_bytes"] += max(0, start + end - size)
    return facts


def _parsed(handle, size, shapes=None):
    """(metadata, tensors, start of the data, size) of the GGUF file open in `handle`, or None."""
    try:
        if _read(handle, 4) != MAGIC:
            return None
        version, tensors, entries = struct.unpack("<IQQ", _read(handle, 20))
        if version not in VERSIONS or entries > MAX_ENTRIES or tensors > MAX_TENSORS:
            return None
        metadata = _metadata(handle, entries)
        listed = _tensors(handle, tensors, shapes)
        alignment = metadata.get("general.alignment", 32)
        if not _count(alignment, MAX_ALIGNMENT):
            return None
        return metadata, listed, -(-handle.tell() // alignment) * alignment, size
    except (OSError, ValueError, _Damaged, struct.error):
        return None


def beginning(handle):
    """The facts found in the first kilobytes of a GGUF file: its shape is written before the words of its tokenizer.
    Its tensors come after them, so every count of bytes is 0. {} when it is not one, or when the cut is too short."""
    kept = {}
    try:
        if _read(handle, 4) != MAGIC:
            return {}
        version, _tensors_count, entries = struct.unpack("<IQQ", _read(handle, 20))
        if version in VERSIONS and entries <= MAX_ENTRIES:
            _metadata(handle, entries, kept)
    except (OSError, ValueError, _Damaged, struct.error):
        pass  # cut short, as expected: what was read is good
    facts = _facts([(kept, [], 0, 0)])
    return facts if facts and facts["layers"] else {}


def _opened(path, shapes=None):
    try:
        with open(path, "rb") as handle:
            size = handle.seek(0, 2)
            handle.seek(0)
            return _parsed(handle, size, shapes)
    except (OSError, ValueError):
        # ValueError: a path with a NUL character (`open` refuses it).
        return None


def projector_hears(path):
    """True when the projector at `path` holds an audio encoder: the model it goes with understands a recording."""
    found = _opened(path)
    return bool(found) and found[0].get("clip.has_audio_encoder") is True


def parse(handle, size):
    """The facts of the GGUF file open in `handle` (binary, at its start), whose whole length is `size` bytes.

    {} when it is not a readable GGUF, or when `handle` stops before the end of the header: the first megabytes of a
    remote file can be tried, then more of them."""
    return parse_all([(handle, size)])


def readable(handle, size):
    """True when the header of this GGUF file can be read to its end, a later part of a model included (it carries
    tensors and does not say which model they are of)."""
    return _parsed(handle, size) is not None


def parse_all(files):
    """The facts of a model published in several files, each (open handle, whole length) as for `parse`, in order.

    {} when the header of one of them cannot be read to its end."""
    parsed = [_parsed(handle, size) for handle, size in files]
    return _facts(parsed) if parsed and all(parsed) else {}


def files_of(path):
    """Every file of the model at `path`: itself, or the parts of a model published in several files."""
    path = Path(path)
    return [path.with_name(name) for name in gguf_parts.files_of(path.name)]


def read(path):
    """The facts of the model at `path`, all its files together, or {} when it is not a readable GGUF."""
    files = [_opened(file) for file in files_of(path)]
    return _facts(files) if files[0] else {}


def why_not_adapter(path, model):
    """Why the file at `path` is not a LoRA adapter for the model at `model`: "" when it is one, "unreadable", "other_kind"
    (not an adapter), "not_lora", "architecture" or "shape" (the same family, another size). llama.cpp makes the same
    checks when it starts (`src/llama-adapter.cpp`), and refuses to start."""
    shapes, base_shapes = {}, {}
    own = _opened(path, shapes)
    bases = [_opened(file, base_shapes) for file in files_of(model)]
    if own is None or not all(bases):
        return "unreadable"
    metadata, base = own[0], bases[0][0]
    if metadata.get("general.type") != "adapter":
        return "other_kind"
    if metadata.get("adapter.type") != "lora":
        return "not_lora"
    if metadata.get("general.architecture") != base.get("general.architecture"):
        return "architecture"
    pairs = {name[: -len(".lora_a")] for name in shapes if name.endswith(".lora_a")}
    for name in pairs:
        first, second, target = shapes[name + ".lora_a"], shapes.get(name + ".lora_b"), base_shapes.get(name)
        if not second or not target or min(len(first), len(second), len(target)) < 2:
            return "shape"
        if name.endswith("token_embd.weight"):
            suits = (target[0], target[1]) == (second[1], first[1])
        else:
            suits = (target[0], target[1]) == (first[0], second[1])
        if not suits:
            return "shape"
    return "" if pairs else "unreadable"


def cache_bytes(facts, context, key_type="f16", value_type="f16", sequences=1, batch=512):
    """The bytes of the conversation cache for `context` tokens, or None when the file does not give its shape.

    A sliding layer keeps its window and one batch, never the whole conversation (`llama-kv-cache-iswa.cpp`). The state
    of the recurrent layers (a few tens of megabytes, whatever the context) is not in it."""
    if not facts or not facts.get("cache") or key_type not in CACHE_TYPES or value_type not in CACHE_TYPES:
        return None
    total = 0
    for keys, values, window in facts["cache"]:
        cells = min(context, -(-(window * sequences + batch) // 256) * 256) if window else context
        total += cells * (keys * CACHE_TYPES[key_type] + values * CACHE_TYPES[value_type])
    return round(total)
