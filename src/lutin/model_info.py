"""What Ollama knows about a model (/api/show), to better judge the models the catalogue does not know (discovered in
the library, added by hand, installed elsewhere).

Without this, a model outside the catalogue had only its file size: Lutin judged it "1 billion parameters, 32,000
tokens of context, average context memory" whatever it was. Here the real figures are read: number of parameters,
experts (hence the share that works on every word), context length, memory the context takes, and the announced
capabilities (tools, vision...). The result is kept on disk: one question to Ollama per model. Never blocking: reading
happens in the background and the list improves at the next refresh.
"""

import json
import re
import threading
import urllib.error

from .i18n import t as _t
from . import app_context as _context

# An expert model keeps attention and the shared layers: about 4% of the total always works, besides the chosen experts.
FIXED_EXPERT_SHARE = 0.04
LUTIN_CAPABILITIES = {"tools": "outils", "vision": "vision", "thinking": "reflexion"}
# Number of the format kept on disk.
VERSION = 2
_lock = threading.Lock()
_in_progress = set()
# Model -> infos (or {} if Ollama cannot say anything), for this session.
_memory = {}


def _number(value):
    if isinstance(value, bool):
        return 0
    if isinstance(value, (int, float)):
        return value
    return 0


# What a model that cannot stop thinking needs on top of the room asked for its answer, in tokens.
THINKING_ROOM = 1500


def always_thinks(show):
    """Does the model think whatever it is asked (its template opens the reflection without looking at the setting)?

    Asked not to think, such a model (qwen3:4b since its 2507 edition) writes its reflection as the answer. A template
    that is not given, or that only passes the text on, says nothing: False."""
    show = show if isinstance(show, dict) else {}
    template = str(show.get("template") or "")
    opened = re.search(r"<think>(?!\s*</think>)\s*(?:\{\{-?\s*end\s*-?\}\}\s*)*$", template)
    if not opened or "thinking" not in (show.get("capabilities") or []):
        return False
    before = template[: opened.start()]
    return "Think" not in before[before.rfind("{{") :]  # the last condition before it is not the setting


def with_room_to_think(body):
    """The same request for a model that always thinks: its reflection comes apart from the answer, and has its own room.
    A form imposed on the answer (`format`) already keeps the reflection out."""
    if body.get("format"):
        return body
    options = dict(body.get("options") or {})
    if isinstance(options.get("num_predict"), int) and options["num_predict"] > 0:
        options["num_predict"] += THINKING_ROOM
    return dict(body, think=True, options=options)


def ignores_no_thinking(template):
    """Does a model think even when asked not to, from the template llama-server uses (`/props`, Jinja)?

    It handles a reflection (`</think>`, or the analysis channel of gpt-oss) and reads no setting that turns it off:
    DeepSeek-R1, QwQ, Qwen3-Thinking... The server puts the reflection apart; the answer still needs its own room."""
    template = str(template or "")
    if "</think>" not in template and "<|channel|>analysis" not in template:
        return False
    tags = " ".join(re.findall(r"\{%.*?%\}|\{\{.*?\}\}", template, re.S))
    return not re.search(r"enable_thinking|(?<![.\w'\"])thinking\b(?!['\"])", tags)


def accepted_efforts(template):
    """The efforts of reflection a template accepts, when it refuses any other (Mistral Small 4: « none » or « high »);
    empty when it does not say."""
    listed = re.search(r"reasoning_effort\s+not\s+in\s*[\[(]([^\])]*)[\])]", str(template or ""))
    return tuple(re.findall(r"['\"]([a-z_]+)['\"]", listed.group(1))) if listed else ()


def extract(show):
    """The useful figures of a /api/show answer: {params_b, actifs_b, ctx_max, kv_mo_1k, capacites}.

    Unknown fields are absent (never invented). {} if the answer is unusable.
    """
    if not isinstance(show, dict):
        return {}
    info = show.get("model_info")
    info = info if isinstance(info, dict) else {}
    arch = str(info.get("general.architecture") or "")

    def key(name):
        return info.get(f"{arch}.{name}") if arch else None

    result = {}
    total = _number(info.get("general.parameter_count"))
    if total > 0:
        result["params_b"] = round(total / 1e9, 2)
        experts, used = _number(key("expert_count")), _number(key("expert_used_count"))
        if experts > 1 and 0 < used <= experts:
            result["actifs_b"] = round(
                result["params_b"] * (FIXED_EXPERT_SHARE + (1 - FIXED_EXPERT_SHARE) * used / experts), 2
            )
        else:
            result["actifs_b"] = result["params_b"]
    context = _number(key("context_length"))
    if context >= 512:
        result["ctx_max"] = int(context)
    layers, kv_heads, query_heads, width = (
        _number(key("block_count")),
        key("attention.head_count_kv"),
        _number(key("attention.head_count")),
        _number(key("embedding_length")),
    )
    if isinstance(kv_heads, list):  # hybrid models: only some layers have attention (hence a cache)
        attention_layers = sum(1 for x in kv_heads if _number(x) > 0)
        kv_heads = max((_number(x) for x in kv_heads), default=0)
        layers = attention_layers or layers
    kv_heads = _number(kv_heads) or query_heads
    dim = _number(key("attention.key_length")) or (width / query_heads if query_heads else 0)
    if layers > 0 and kv_heads > 0 and dim > 0:
        result["kv_mo_1k"] = max(1, round(2 * layers * kv_heads * dim * 2 * 1000 / 1e6))  # keys + values, in 16 bits
    details = show.get("details") if isinstance(show.get("details"), dict) else {}
    if isinstance(details.get("quantization_level"), str) and details["quantization_level"].strip():
        # "Q4_K_M", "Q8_0", "F16": the precision actually installed.
        result["quantification"] = details["quantization_level"].strip()
    caps = show.get("capabilities")
    if isinstance(caps, list):
        result["capacites"] = [LUTIN_CAPABILITIES[c] for c in caps if c in LUTIN_CAPABILITIES]
        if "embedding" in caps:
            result["embedding"] = True  # used for search by meaning, not for chatting
    return result


def sentence(infos):
    """An honest sentence about a discovered model, drawn from what Ollama says (nothing invented, only what is known)."""
    if not infos:
        return ""
    if infos.get("embedding"):
        return _t(
            "Modèle de recherche par le sens (Mémoire › Documents et recherche) : il retrouve des passages, il ne discute pas."
        )
    pieces = []
    if infos.get("params_b"):
        pieces.append(
            _t("{} milliards de paramètres").format(infos["params_b"])
            + (
                (_t(" dont ~{} qui travaillent à chaque mot").format(infos["actifs_b"]))
                if infos.get("actifs_b") and infos["actifs_b"] < 0.7 * infos["params_b"]
                else ""
            )
        )
    if infos.get("ctx_max"):
        pieces.append(_t("contexte jusqu'à {} jetons").format(infos["ctx_max"]))
    if "capacites" in infos:
        pieces.append(
            _t("sait appeler les outils de Lutin")
            if "outils" in infos["capacites"]
            else _t("n'appelle pas les outils (il répondra sans lire ni modifier tes fichiers)")
        )
    return _t("Modèle hors catalogue : ") + ", ".join(pieces) + "." if pieces else ""


def path_of(data):
    """The file where the infos of every model are kept, in the data folder."""
    return data / "infos-modeles.json"


def read_disk(data):
    """The infos kept on disk ({} if the file is missing or unreadable)."""
    try:
        stored = json.loads(path_of(data).read_text(encoding="utf-8"))
        return stored if isinstance(stored, dict) else {}
    except (OSError, ValueError):
        return {}


def already_known(model, data):
    """The infos kept for this model, or None if not known yet.

    The reading is then started in the background with `ask`.
    """
    with _lock:
        if model in _memory:
            return _memory[model]
    stored = read_disk(data)
    # A reading made by an older version (without the installed precision) is redone.
    if isinstance(stored.get(model), dict) and stored[model].get("v") == VERSION:
        with _lock:
            _memory[model] = stored[model]
        return stored[model]
    return None


def ask(modeles, data, show):
    """Start, in the background, the reading of the models not known yet. Never blocks the caller.

    `show(model)` returns the /api/show answer (or raises OSError).
    """
    to_read = [m for m in modeles if already_known(m, data) is None]
    with _lock:
        to_read = [m for m in to_read if m not in _in_progress]
        _in_progress.update(to_read)
    if not to_read:
        return

    def work():
        for m in to_read:
            try:
                infos = dict(extract(show(m)), v=VERSION)
            except (OSError, ValueError, urllib.error.URLError):
                infos = None  # Ollama does not answer: try again at the next refresh
            if infos is not None:  # disk first: as soon as memory knows it, the disk knows it too
                stored = read_disk(data)
                stored[m] = infos
                try:
                    data.mkdir(parents=True, exist_ok=True)
                    path_of(data).write_text(json.dumps(stored, ensure_ascii=False), encoding="utf-8")
                except OSError:
                    pass
            with _lock:
                _in_progress.discard(m)
                if infos is not None:
                    _memory[m] = infos

    threading.Thread(target=work, daemon=True, name="infos-modeles").start()


def forget(model, data):
    """A model was deleted or replaced: its infos are no longer valid."""
    with _lock:
        _memory.pop(model, None)
    stored = read_disk(data)
    if stored.pop(model, None) is not None:
        try:
            path_of(data).write_text(json.dumps(stored, ensure_ascii=False), encoding="utf-8")
        except OSError:
            pass


# The state this module keeps, declared for a new context and its conformance test (ADR 0014, stage 3).
_context.register(__name__, _in_progress, _memory)
