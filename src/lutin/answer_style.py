"""The style of an answer: an instruction, a model, how long it thinks and how it picks its words, for one conversation, and the styles kept under a
name to be used again.

A conversation holds its own copy of a style (`storage.OPTIONS_CONV`, « style »): changing or deleting the kept one never changes how an older
conversation answers. A kept style is a small JSON file of the data folder, `styles/<name>.json`, saved with the backup.

A style never gives a right: no tool, no approval, no folder. Its instruction comes after those of Lutin, as words of the person."""

from __future__ import annotations

import json
import math
import re
from pathlib import Path

from . import secret_detector, storage
from .core_proxy import lazy_core as _m  # core imports this module back: see core_proxy
from .i18n import t as _t

FIELDS = ("name", "instruction", "model", "effort", "sampling")
EFFORTS = ("low", "medium", "high")
INSTRUCTION_MAX = 8000
REMINDED = 600  # characters: the longest instruction said again beside each request
NAME_MAX = 60
MOST_STYLES = 100
STOPS_MAX, STOP_MAX = 4, 40  # the smallest limits among the engines
# The numbers of `sampling`: what the engines call them and their bounds. « dry » and « xtc » are known by llama.cpp only.
NUMBERS = {
    "temperature": (0.0, 2.0),
    "top_p": (0.0, 1.0),
    "top_k": (0, 200),
    "min_p": (0.0, 1.0),
    "repeat_penalty": (0.8, 2.0),
    "presence_penalty": (-2.0, 2.0),
    "frequency_penalty": (-2.0, 2.0),
    "dry_multiplier": (0.0, 2.0),
    "xtc_probability": (0.0, 1.0),
    "seed": (0, 2**31 - 1),
}
WHOLE = ("top_k", "seed")


def _number(name, value):
    low, high = NUMBERS[name]
    kind = (int,) if name in WHOLE else (int, float)
    if isinstance(value, bool) or not isinstance(value, kind) or not math.isfinite(value) or not low <= value <= high:
        raise ValueError(_t("« {} » : un nombre entre {} et {}.").format(name, low, high))
    return value if name in WHOLE else round(float(value), 3)


def _sampling(raw) -> dict:
    if not isinstance(raw, dict) or set(raw) - set(NUMBERS) - {"stop"}:
        raise ValueError(_t("Champs acceptés : {}.").format(", ".join([*NUMBERS, "stop"])))
    kept = {name: _number(name, raw[name]) for name in NUMBERS if raw.get(name) is not None}
    stops = raw.get("stop") or []
    if (
        not isinstance(stops, list)
        or len(stops) > STOPS_MAX
        or not all(isinstance(stop, str) and 0 < len(stop) <= STOP_MAX for stop in stops)
    ):
        raise ValueError(_t("« stop » : {} textes au plus, de {} caractères au plus.").format(STOPS_MAX, STOP_MAX))
    if stops:
        kept["stop"] = stops
    return kept


def checked(raw) -> dict:
    """The style with only what it says, or ValueError with why. An empty one ({}) is « no style »."""
    if not isinstance(raw, dict) or set(raw) - set(FIELDS):
        raise ValueError(_t("Champs acceptés : {}.").format(", ".join(FIELDS)))
    kept = {}
    for name, limit in (("name", NAME_MAX), ("instruction", INSTRUCTION_MAX), ("model", 200)):
        text = raw.get(name) or ""
        if not isinstance(text, str) or len(text.strip()) > limit:
            raise ValueError(_t("« {} » : un texte de {} caractères au plus.").format(name, limit))
        if text.strip():
            kept[name] = text.strip()
    secret_detector.refuse(kept.get("instruction", ""))  # read by the models, carried by the backup
    if raw.get("effort"):
        if raw["effort"] not in EFFORTS:
            raise ValueError(_t("« effort » : {}.").format(", ".join(EFFORTS)))
        kept["effort"] = raw["effort"]
    sampling = _sampling(raw.get("sampling") or {})
    if sampling:
        kept["sampling"] = sampling
    return kept


def cleaned(raw) -> dict:
    """A style read back from the disk: {} when it is not one."""
    try:
        return checked(raw)
    except (ValueError, TypeError):
        return {}


def apply(r, style) -> None:
    """The style of the conversation, in the settings of an answer (`storage.apply_options`)."""
    if not style:
        return
    sampling = dict(style.get("sampling") or {})
    if "temperature" in sampling:
        r["temperature"] = sampling.pop("temperature")
    r["_sampling"] = sampling
    r["_instruction"] = style.get("instruction", "")
    r["_effort"] = style.get("effort", "")
    if style.get("model"):
        r["modele"], r["machine"] = style["model"], ""  # one of this machine
        r["_modele_choisi"] = True  # chosen for this conversation: the automatic choice leaves it alone


def instruction_block(r) -> str:
    """What the person asks of every answer of this conversation, at the end of the instructions."""
    text = str(r.get("_instruction") or "").strip()
    return _t("\n\n# CONSIGNE DE CETTE CONVERSATION (écrite par la personne)\n") + text if text else ""


def reminder(r) -> str:
    """The same words beside the request, which is what a small model follows: with the tools and the rest of the instructions
    before it, one of 1.7 billion parameters answered in the asked language 8 times in 12 with it, never without (0 in 8).
    The words around it count: « [À suivre dans ta réponse : …] » gave 3 in 12. A long instruction is said once."""
    text = " ".join(str(r.get("_instruction") or "").split())
    return _t("(Consigne à suivre : {})").format(text) if 0 < len(text) <= REMINDED else ""


# ------------------------------------------------------------------------------------------------------ kept styles
def _file(name) -> Path:
    slug = re.sub(r"[^\w-]+", "-", str(name or "").strip().lower()).strip("-")
    if not slug or len(str(name)) > NAME_MAX:
        raise ValueError(_t("Donne un nom au style ({} caractères au plus).").format(NAME_MAX))
    return Path(_m.DATA) / "styles" / (slug + ".json")


def listing() -> list[dict]:
    """The kept styles, by name."""
    folder = Path(_m.DATA) / "styles"
    found = []
    for file in folder.glob("*.json") if folder.is_dir() else []:
        try:
            style = cleaned(json.loads(file.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            continue
        if style.get("name"):
            found.append(style)
    return sorted(found, key=lambda style: style["name"].casefold())


def write(name, raw) -> dict:
    """Keeps a style under this name, in place of the one that had it. Answers the style as kept."""
    file = _file(name)
    style = checked(dict(raw, name=name) if isinstance(raw, dict) else raw)
    if not set(style) - {"name"}:
        raise ValueError(_t("Ce style ne change rien : donne-lui une consigne, un modèle ou un réglage."))
    if not file.exists() and len(listing()) >= MOST_STYLES:
        raise ValueError(_t("Déjà {} styles : supprimes-en un d'abord.").format(MOST_STYLES))
    file.parent.mkdir(parents=True, exist_ok=True)
    storage.write_atomic(file, json.dumps(style, ensure_ascii=False, indent=1))
    return style


def delete(name) -> None:
    try:
        storage.delete_file(_file(name))  # the panel may be reading the list at that instant
    except FileNotFoundError:
        raise ValueError(_t("Style inconnu : {}").format(name)) from None
