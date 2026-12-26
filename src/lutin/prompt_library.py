"""The prompt library: texts saved under a name and called with a slash in the Chat (`/recap the budget`).

A prompt is a small JSON file of the data folder, `prompts/<name>.json` (`{"text": ...}`), saved with the backup. `$ARGUMENTS` (everything typed after the name) and `$1`,
`$2`... (word by word) are replaced when it is called, like the commands of a Claude project, and the Chat lists both
together, so a prompt needs nothing more than a name. What a call makes is a message the person sees go out: a prompt
never runs anything by itself.

Safety rules:
- the name is lower-case letters, digits, `-` and `_` (40 at most), never a path: the file is always inside the folder;
- a prompt is at most `MAX_TEXT` characters and there are at most `MAX_PROMPTS`, so the folder cannot grow without a bound;
- writing and deleting are for the person at this machine (the route declares it); reading is for any session;
- a command of a Claude project with the same name keeps it (it is the project's, the library does not hide it)."""

from __future__ import annotations

import json
import re
from pathlib import Path

from . import secret_detector, storage
from .core_proxy import lazy_core as _m  # core imports this module back: see core_proxy
from .i18n import t as _t

NAME = re.compile(r"^[a-z0-9][a-z0-9_-]{0,39}$")
MAX_TEXT = 20_000
MAX_PROMPTS = 200
DESCRIPTION = 100


def _folder() -> Path:
    return Path(_m.DATA) / "prompts"


def _file(name: str) -> Path:
    if not isinstance(name, str) or not NAME.match(name):
        raise ValueError(_t("Nom invalide : lettres minuscules, chiffres, - et _ (40 au plus)."))
    return _folder() / (name + ".json")


def _text_of(f: Path) -> str | None:
    """The text a prompt file holds, or None for a file that is not a prompt (unreadable, not JSON, no text)."""
    try:
        text = json.loads(f.read_text(encoding="utf-8")).get("text")
    except (OSError, ValueError, AttributeError):
        return None
    return text if isinstance(text, str) and text.strip() else None


def _describe(text: str) -> str:
    first = next((line.strip() for line in text.splitlines() if line.strip()), "")
    return first[:DESCRIPTION]


def listing() -> list[dict]:
    """Every prompt, by name: `{name, description, text}` (the description is its first line)."""
    found = []
    for f in sorted(_folder().glob("*.json")) if _folder().is_dir() else []:
        text = _text_of(f) if NAME.match(f.stem) else None
        if text is None:
            continue
        found.append({"name": f.stem, "description": _describe(text), "text": text.strip()})
    return found


def read(name: str) -> str:
    """The text of a prompt. ValueError when the name is invalid or no prompt has it."""
    text = _text_of(_file(name))
    if text is None:
        raise ValueError(_t("Prompt inconnu : {}").format(name))
    return text


def write(name: str, text: str) -> bool:
    """Saves (or replaces) a prompt; True when it is new. ValueError with why when the name or the text is refused."""
    f = _file(name)
    if not isinstance(text, str) or not text.strip():
        raise ValueError(_t("Le texte du prompt est vide."))
    if len(text) > MAX_TEXT:
        raise ValueError(_t("Le texte du prompt est trop long ({} caractères au plus).").format(MAX_TEXT))
    secret_detector.refuse(text)  # the library is read by the models and carried by the backup
    created = not f.is_file()
    if created and len(listing()) >= MAX_PROMPTS:
        raise ValueError(_t("Trop de prompts ({} au plus) : supprime-en un d'abord.").format(MAX_PROMPTS))
    storage.write_atomic(f, json.dumps({"text": text.strip()}, ensure_ascii=False))
    return created


def delete(name: str) -> None:
    """Removes a prompt. ValueError when there is none."""
    f = _file(name)
    try:
        storage.delete_file(f)
    except FileNotFoundError:
        raise ValueError(_t("Prompt inconnu : {}").format(name)) from None


def render(name: str, arguments: str = "") -> str:
    """The message a call makes: the text with `$ARGUMENTS` and `$1`, `$2`... replaced."""
    words = arguments.split()
    text = read(name).strip()
    text = re.sub(r"\$(\d)", lambda m: words[int(m.group(1)) - 1] if 1 <= int(m.group(1)) <= len(words) else "", text)
    return text.replace("$ARGUMENTS", arguments.strip())
