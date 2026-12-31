"""The few figures of a GGUF model file's header that Lutin needs without an engine: its architecture, its number of
layers and its number of experts (2.1, the automatic tuning of llama.cpp).

A GGUF file starts with « GGUF », a version, the number of tensors and of metadata entries, then the entries: a key
(length and bytes), a type and a value. Only the header is read, entry by entry, and the reading stops as soon as the
wanted figures are known; the arrays (the tokenizer's words, often 150,000 of them) are skipped without being kept. A
file that is not a GGUF of a known version, or whose header is damaged, gives {}: never an exception, never a guess.
"""

import struct
import zlib

MAGIC = b"GGUF"
VERSIONS = (2, 3)
# Bounds against a damaged or hostile file: the header of a real model has a few dozen entries. A damaged file fails at
# its end anyway; the bounds only make it fail at once.
MAX_ENTRIES = 4096
MAX_STRING = 1 << 20
MAX_ARRAY = 1 << 24
# An array of numbers is kept up to this length (one figure per layer); a longer one is the tokenizer's.
MAX_KEPT = 4096
# The walk through the arrays of strings, element by element, is the only slow part (1.7 s per 4 million): the whole
# header may hold this many, a real tokenizer has two or three arrays of 150,000 to 260,000. Past it: not readable.
MAX_STRINGS = 2_000_000
# The layers (the `--n-cpu-moe` setting accepts 0 to 512, so 1 to 512 for a model) and the experts a model may announce:
# more is a damaged or hostile file, not a model to tune.
MAX_LAYERS = 512
MAX_EXPERTS = 4096
# Value types of the format: their fixed size in bytes (8: string, 9: array).
SIZES = {0: 1, 1: 1, 2: 2, 3: 2, 4: 4, 5: 4, 6: 4, 7: 1, 10: 8, 11: 8, 12: 8}
FORMATS = {0: "<B", 1: "<b", 2: "<H", 3: "<h", 4: "<I", 5: "<i", 6: "<f", 7: "<?", 10: "<Q", 11: "<q", 12: "<d"}
STRING, ARRAY = 8, 9


class _Damaged(Exception):
    pass


def _read(handle, size):
    data = handle.read(size)
    if len(data) != size:
        raise _Damaged()
    return data


def _string(handle):
    (length,) = struct.unpack("<Q", _read(handle, 8))
    if length > MAX_STRING:
        raise _Damaged()
    return _read(handle, length).decode("utf-8", "replace")


def _value(handle, kind, keep, budget):
    """The value of type `kind`; read and dropped when `keep` is false (then None). An array of numbers gives a list, an
    array of strings is never kept. `budget` is the one-item list of the strings the header may still hold in its
    arrays."""
    if kind in SIZES:
        data = _read(handle, SIZES[kind])
        return struct.unpack(FORMATS[kind], data)[0] if keep else None
    if kind == STRING:
        text = _string(handle)
        return text if keep else None
    if kind == ARRAY:
        (inner,) = struct.unpack("<I", _read(handle, 4))
        (count,) = struct.unpack("<Q", _read(handle, 8))
        if count > MAX_ARRAY or inner == ARRAY:
            raise _Damaged()
        if inner in SIZES and keep and count <= MAX_KEPT:
            data = _read(handle, SIZES[inner] * count)
            return [item for (item,) in struct.iter_unpack(FORMATS[inner], data)]
        if inner in SIZES:
            handle.seek(SIZES[inner] * count, 1)
        elif inner == STRING:
            budget[0] -= count
            if budget[0] < 0:
                raise _Damaged()
            for _ in range(count):
                (length,) = struct.unpack("<Q", _read(handle, 8))
                if length > MAX_STRING:
                    raise _Damaged()
                handle.seek(length, 1)
        else:
            raise _Damaged()
        return None
    raise _Damaged()


def guesses_ahead(path):
    """True when the model holds layers trained to guess its next words (multi-token prediction)."""
    return bool(layers_and_experts(path, ahead=True).get("ahead"))


def layers_and_experts(path, ahead=False):
    """{"architecture", "layers", "experts"} read in the header of the GGUF file at `path` (each present only when the
    file says it), or {} when it is not a readable GGUF. `ahead`: reads the whole header for "ahead" too, the number of
    layers that guess the next words (many models say it after everything else)."""
    found = {}
    try:
        with open(path, "rb") as handle:
            if _read(handle, 4) != MAGIC:
                return {}
            (version,) = struct.unpack("<I", _read(handle, 4))
            if version not in VERSIONS:
                return {}
            _tensors, entries = struct.unpack("<QQ", _read(handle, 16))
            if entries > MAX_ENTRIES:
                return {}
            architecture = ""
            budget = [MAX_STRINGS]
            for _ in range(entries):
                key = _string(handle)
                (kind,) = struct.unpack("<I", _read(handle, 4))
                wanted = key == "general.architecture" or (
                    architecture
                    and key.startswith(architecture + ".")
                    and key.endswith((".block_count", ".expert_count", ".nextn_predict_layers"))
                )
                value = _value(handle, kind, wanted, budget)
                if key == "general.architecture" and isinstance(value, str):
                    architecture = found["architecture"] = value
                elif (
                    wanted and key != "general.architecture" and isinstance(value, int) and not isinstance(value, bool)
                ):
                    if key.endswith(".block_count"):
                        if 1 <= value <= MAX_LAYERS:
                            found["layers"] = value
                    elif key.endswith(".nextn_predict_layers"):
                        if ahead and 0 <= value <= MAX_LAYERS:
                            found["ahead"] = value
                    elif 0 <= value <= MAX_EXPERTS:
                        found["experts"] = value
                if "layers" in found and "experts" in found and (not ahead or "ahead" in found):
                    break
    except (OSError, ValueError, _Damaged, struct.error):
        # ValueError: a path with a NUL character (`open` refuses it).
        return {}
    return found


# llama.cpp lets a draft model have a few words more or less than the model it helps (`common/speculative.cpp`), and does
# not compare the first ones (special words, often named differently).
WORDS_APART, WORDS_SKIPPED = 128, 5


def vocabulary(path):
    """What decides whether two models cut a text into the same words: {"model", "pre", "bos", "eos", "words", "marks"},
    or {} when the file has no readable vocabulary. `marks`: a checksum of the words read so far, for each of the last
    ones: two lists that differ by their length alone share the mark of the shorter one."""
    found, marks = {}, []
    names = {
        "tokenizer.ggml.model": "model",
        "tokenizer.ggml.pre": "pre",
        "tokenizer.ggml.bos_token_id": "bos",
        "tokenizer.ggml.eos_token_id": "eos",
    }
    try:
        with open(path, "rb") as handle:
            if _read(handle, 4) != MAGIC:
                return {}
            version, _tensors, entries = struct.unpack("<IQQ", _read(handle, 20))
            if version not in VERSIONS or entries > MAX_ENTRIES:
                return {}
            budget = [MAX_STRINGS]
            for _ in range(entries):
                key = _string(handle)
                (kind,) = struct.unpack("<I", _read(handle, 4))
                if key != "tokenizer.ggml.tokens" or kind != ARRAY:
                    value = _value(handle, kind, key in names, budget)
                    if key in names:
                        found[names[key]] = value
                    continue
                inner, count = struct.unpack("<IQ", _read(handle, 12))
                budget[0] -= count
                if inner != STRING or budget[0] < 0:
                    return {}
                mark = 0
                for place in range(count):
                    (length,) = struct.unpack("<Q", _read(handle, 8))
                    if length > MAX_STRING:
                        return {}
                    word = _read(handle, length)
                    if place >= WORDS_SKIPPED:
                        mark = zlib.crc32(b"%d:" % length + word, mark)
                    if count - place <= WORDS_APART + 1:
                        marks.append(mark)
                found["words"] = count
    except (OSError, ValueError, _Damaged, struct.error):
        return {}
    return dict(found, marks=marks) if found.get("words") and found.get("model") else {}


def same_words(one, other):
    """Do these two vocabularies (`vocabulary`) cut a text the same way? What llama.cpp asks of a draft model."""
    if not one or not other or any(one.get(key) != other.get(key) for key in ("model", "pre", "bos", "eos")):
        return False
    short, long = sorted((one, other), key=lambda item: item["words"])
    apart = long["words"] - short["words"]
    return apart <= WORDS_APART and apart < len(long["marks"]) and long["marks"][-1 - apart] == short["marks"][-1]


def write(path, entries):
    """Write a GGUF header with these metadata entries ({key: str | int | bool}) and no tensor: for the tests."""
    out = [MAGIC, struct.pack("<IQQ", 3, 0, len(entries))]
    for key, value in entries.items():
        raw = key.encode("utf-8")
        out.append(struct.pack("<Q", len(raw)) + raw)
        if isinstance(value, str):
            data = value.encode("utf-8")
            out.append(struct.pack("<IQ", STRING, len(data)) + data)
        elif isinstance(value, list):  # a list of strings, like the tokenizer's words
            out.append(struct.pack("<IIQ", ARRAY, STRING, len(value)))
            for item in value:
                data = item.encode("utf-8")
                out.append(struct.pack("<Q", len(data)) + data)
        elif isinstance(value, bool):
            out.append(struct.pack("<I?", 7, value))
        else:
            out.append(struct.pack("<II", 4, int(value)))
    with open(path, "wb") as handle:
        handle.write(b"".join(out))
