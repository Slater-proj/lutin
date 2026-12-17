"""Quarantine and lock of the third-party skills (V2 SECURITY-010, scenario S3-9, LEARNING-002).

`third_party_skills.install` copies a skill from GitHub into `<project>/.claude/skills/<name>/` after its analysis
(licence, size, the patterns of `third_party_skills.parse`), and writes its signature `.lutin-skill.json`. On top of
that analysis, this module keeps:

- a **hash**: SHA-256 of every file of the folder (its path and its bytes), the signature left out, taken when the copy
  is done and kept in the signature;
- a **report**: the severity, the findings (pattern, file, line), the licence, the scripts and the commit it came from;
- a **quarantine**: a skill just installed or updated is not offered to the model (not in the prompt's list) and the
  model cannot read it, until the person validates it (`validate`); the validation recomputes the hash and refuses a
  folder changed since its analysis;
- an **altered** state: a skill whose files no longer match their hash (a change made by hand or by a command) is
  quarantined again, and its validation is refused: an update from its repository analyses it again;
- a **lock**: the model never writes in the folder of an installed skill, whatever the approval (its update is a new
  install, analysed again). The curator only looks at `skills/`, so it never proposes to archive one.

Nothing is ever run: not at install, not at validation. A skill installed before this module (no `quarantaine` field in
its signature) reads as validated without a hash: it was installed knowingly, and its signature is not rewritten.
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime
from pathlib import Path

from . import app_context as _context
from . import storage
from .i18n import t as _t

SIGNATURE = ".lutin-skill.json"
SKILLS = (".claude", "skills")

QUARANTINE, ALTERED, VALIDATED = "quarantine", "altered", "validated"

# the fingerprint of a folder, kept while its files keep the same sizes and dates (the prompt reads it at each request)
_CACHE: dict = {}
_context.register(__name__, _CACHE)


def _files(folder: Path) -> list[Path]:
    return sorted(
        (p for p in folder.rglob("*") if p.is_file() and not p.is_symlink() and p.name != SIGNATURE),
        key=lambda p: p.relative_to(folder).as_posix(),
    )


def fingerprint(folder) -> str:
    """SHA-256 of the folder: each file's relative path and bytes, in order; the signature left out."""
    folder = Path(folder)
    files = _files(folder)
    stats = tuple((p.relative_to(folder).as_posix(), p.stat().st_size, p.stat().st_mtime_ns) for p in files)
    cached = _CACHE.get(str(folder))
    if cached and cached[0] == stats:
        return cached[1]
    digest = hashlib.sha256()
    for path in files:
        relative = path.relative_to(folder).as_posix().encode("utf-8")
        body = path.read_bytes()
        digest.update(len(relative).to_bytes(4, "big") + relative + len(body).to_bytes(8, "big"))
        digest.update(body)
    value = digest.hexdigest()
    _CACHE[str(folder)] = (stats, value)
    return value


def signature(folder) -> dict | None:
    try:
        data = json.loads((Path(folder) / SIGNATURE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def state(folder) -> str | None:
    """`quarantine`, `altered` or `validated` for a folder Lutin installed, None for any other."""
    sig = signature(folder)
    if sig is None:
        return None
    if sig.get("quarantaine", False):
        return QUARANTINE
    if sig.get("hash"):
        try:
            if fingerprint(folder) != sig["hash"]:
                return ALTERED
        except OSError:
            return ALTERED
    return VALIDATED


def usable(folder) -> bool:
    """True unless the folder is a third-party skill waiting for the person (quarantined or altered)."""
    return state(folder) not in (QUARANTINE, ALTERED)


def installed_folder(path) -> Path | None:
    """The folder of the installed third-party skill `path` is in (`<root>/.claude/skills/<name>/...`), or None."""
    root = Path(_context.root()).resolve()
    try:
        parts = Path(path).resolve().relative_to(root).parts
    except (ValueError, OSError):
        return None
    if len(parts) < 3 or tuple(p.lower() for p in parts[:2]) != SKILLS:
        return None
    folder = root.joinpath(*parts[:3])
    return folder if (folder / SIGNATURE).is_file() else None


def write_refusal(path) -> str:
    """Why the model may not write `path` (inside an installed third-party skill), or ""."""
    folder = installed_folder(path)
    if folder is None:
        return ""
    sig = signature(folder) or {}
    return _t(
        "La skill {} vient de {} : elle est verrouillée, l'assistant ne la modifie pas. Pour la changer, la personne la met à jour depuis son dépôt (elle est alors analysée à nouveau)."
    ).format(folder.name, sig.get("depot") or "GitHub")


def read_refusal(path) -> str:
    """Why the model may not read `path` (a third-party skill waiting for the person's validation), or ""."""
    folder = installed_folder(path)
    if folder is None or usable(folder):
        return ""
    return _t(
        "La skill {} est en quarantaine : elle a été installée ou modifiée depuis sa dernière validation. La personne la lit et la valide dans Réglages › Outils et skills › Skills tiers avant que l'assistant s'en serve."
    ).format(folder.name)


def check_tool(name: str, args) -> str:
    """The refusal for a read tool that would open a quarantined skill (`lire`, `lire_plusieurs`), or ""."""
    from .tools.paths import safe_path

    if not isinstance(args, dict):
        return ""
    if name == "lire":
        paths = [args.get("chemin")]
    elif name == "lire_plusieurs":
        items = args.get("fichiers")
        items = items if isinstance(items, list) else [items]
        paths = [item.get("chemin") if isinstance(item, dict) else item for item in items]
    else:
        return ""
    for path in paths:
        try:
            refusal = read_refusal(safe_path(str(path))) if path else ""
        except Exception:  # noqa: BLE001 - a path the tool refuses: its own error comes when it runs
            continue
        if refusal:
            return refusal
    return ""


def report(card: dict) -> dict:
    """What the analysis found, kept with the skill: severity, findings without their excerpts, licence, scripts."""
    return {
        "gravite": card.get("gravite", ""),
        "constats": [
            {k: item.get(k) for k in ("gravite", "motif", "fichier", "ligne")} for item in card.get("constats", [])[:30]
        ],
        "licence": card.get("licence", ""),
        "scripts": list(card.get("scripts", []))[:30],
        "analyses": card.get("analyses", 0),
    }


def seal(folder, card: dict) -> dict:
    """Called by the install, before the folder takes its place: hash, report and quarantine in the signature."""
    folder = Path(folder)
    sig = signature(folder) or {}
    sig.update(hash=fingerprint(folder), rapport=report(card), quarantaine=True, valide=None)
    storage.write_atomic(folder / SIGNATURE, json.dumps(sig, ensure_ascii=False))
    return sig


def validate(folder) -> dict:
    """The person validates a skill after reading its report: out of quarantine, if its files are still those that were
    analysed. A skill altered after its validation is validated again with its new hash only through a new install."""
    folder = Path(folder)
    sig = signature(folder)
    if sig is None:
        raise ValueError(_t("Ce skill n'a pas été installé par Lutin."))
    if sig.get("hash") and fingerprint(folder) != sig["hash"]:
        raise ValueError(
            _t(
                "Les fichiers de ce skill ont changé depuis son analyse : il reste en quarantaine. Mets-le à jour depuis son dépôt pour qu'il soit analysé à nouveau."
            )
        )
    sig.update(quarantaine=False, valide=datetime.now().isoformat(timespec="seconds"))
    storage.write_atomic(folder / SIGNATURE, json.dumps(sig, ensure_ascii=False))
    return sig
