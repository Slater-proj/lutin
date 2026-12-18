"""The skills, guarded where they are written and versioned (V2 A-2, ADR 0024 items 7 and 9, SECURITY-013).

A skill is a sheet of the work folder (`skills/`, and `.claude/skills/` of a Claude project) that changes what the model
does in the conversations to come. So the gate sits in the tools that write files, not in one skill tool:

- the model's write and edit tools never write a skill without asking, even when the person checked the automatic
  approval of writes; a mission (nobody to ask) does not write one;
- a skill the person locked (setting `locked_skills`) is refused to the model, even with an approval;
- a skill never holds a secret (SECURITY-008): a text the shared detector (`secret_detector`) finds a key or a password
  in is refused, from the model and from the page alike; a skill names a secret, the secret stays in the settings;
- after M-6 every change is a version in `skill_versions` (who wrote it: the model, the page, an undo; from where). The
  first change records the text it replaces as version 1, so the previous version can always be put back.

A shell command can still write anywhere the person lets it: commands keep their own approval, and their « automatic »
box is the person's choice.
"""

from __future__ import annotations

import os
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

from . import app_context as _context
from .core_proxy import lazy_core as _m
from .i18n import t as _t

# where the skills are, from the work folder (compared without case: Windows folders)
FOLDERS = (("skills",), (".claude", "skills"))


def key_of(f) -> str | None:
    """The skill a path is (`skills/name.md`, `.claude/skills/name/SKILL.md`), or None for any other file."""
    root = Path(_context.root()).resolve()
    try:
        parts = Path(f).resolve().relative_to(root).parts
    except ValueError:
        return None
    lowered = tuple(part.lower() for part in parts)
    for folder in FOLDERS:
        if len(lowered) > len(folder) and lowered[: len(folder)] == folder:
            return "/".join(lowered if os.name == "nt" else parts)
    return None


def locked(key: str) -> bool:
    chosen = _m.settings().get("competences_verrouillees") or []
    return isinstance(chosen, list) and key in chosen


def secret_refusal(text) -> str:
    """The reason a skill text is refused when it holds a secret (SECURITY-008), or "" when it holds none."""
    from . import secret_detector

    if text and secret_detector.contains(str(text)):
        return _t(
            "Cette skill contiendrait ce qui ressemble à une clé ou à un mot de passe : elle n'est pas écrite. Garde le secret là où il sert (la clé d'un connecteur, d'un add-on ou de la recherche web) et nomme-le seulement dans la skill."
        )
    return ""


@contextmanager
def gate(f, ctx, text=None):
    """Around a tool's approval: yields whether it may be automatic. A skill is always asked (with the reason on the
    card); a locked skill, or a new `text` that holds a secret, is refused before anything is asked."""
    key = key_of(f)
    if key is None:
        auto = bool(ctx.get("auto_ecriture"))
        from . import project_permissions

        # ADR 0044: edits granted to the project, under its main folder, outside .git/, .lutin/ and the key files
        by_project = not auto and project_permissions.edit_allowed(ctx, f)
        if by_project:
            ctx["accord_par"] = project_permissions.BY_PROJECT
        try:
            yield auto or by_project
        finally:
            if by_project:
                ctx.pop("accord_par", None)
        return
    from . import skill_quarantine

    # SECURITY-010: an installed third-party skill is locked as a whole folder; its update is a new install
    if refusal := skill_quarantine.write_refusal(f):
        raise _m.ToolError(refusal)
    if locked(key):
        raise _m.ToolError(
            _t(
                "La skill {} est verrouillée : l'assistant ne la modifie pas. La personne la déverrouille dans Réglages › Outils et skills si elle veut la changer."
            ).format(key)
        )
    if refusal := secret_refusal(text):
        raise _m.ToolError(refusal)
    previous = ctx.get("sujet_accord")
    ctx["sujet_accord"] = {
        "raison": _t(
            "Une skill change ce que Lutin fera dans les prochaines conversations : elle ne s'écrit jamais sans ton accord, même avec l'accord automatique des écritures."
        )
    }
    try:
        yield False
    finally:
        if previous is None:
            ctx.pop("sujet_accord", None)
        else:
            ctx["sujet_accord"] = previous


def ready() -> bool:
    from . import proposals

    return proposals.ready()


def text_before(f) -> str | None:
    """The text of a skill before a write (empty for a new one), or None when `f` is not a skill (nothing to record)."""
    if key_of(f) is None:
        return None
    try:
        return Path(f).read_bytes().decode("utf-8", errors="replace").replace("\r\n", "\n")
    except OSError:
        return ""


def record(f, before: str | None, after: str, *, author: str, source: str = "") -> None:
    """A change of a skill becomes a version (after M-6; nothing before it). The first change records the text it
    replaces as version 1. A write that changes nothing adds no version."""
    from . import store

    key = key_of(f)
    if key is None or before is None or not ready():
        return
    after = after.replace("\r\n", "\n")
    now = datetime.now().isoformat(timespec="seconds")
    insert = "INSERT INTO skill_versions (skill, version, text, author, source, time) VALUES (?, ?, ?, ?, ?, ?)"
    with store.LOCK:
        connection = store.connection()
        row = connection.execute(
            "SELECT version, text FROM skill_versions WHERE skill = ? ORDER BY version DESC LIMIT 1", (key,)
        ).fetchone()
        last, text = row if row else (0, None)
        if not row and before:
            connection.execute(insert, (key, 1, before, "file", "", now))
            last, text = 1, before
        if text == after:
            return
        connection.execute(insert, (key, last + 1, after, author, source, now))


def versions(key: str) -> list[dict]:
    """The versions of a skill, the newest first."""
    from . import store

    with store.LOCK:
        rows = (
            store.connection()
            .execute(
                "SELECT version, text, author, source, time FROM skill_versions WHERE skill = ? ORDER BY version DESC",
                (key,),
            )
            .fetchall()
        )
    return [dict(zip(("version", "text", "author", "source", "time"), row, strict=True)) for row in rows]


def deleted() -> list[dict]:
    """The skills whose last version is their deletion (an empty text), the most recent first: `key`, `deleted` (when)
    and `version`, the last version with a text (the one to put back). Empty before M-6."""
    from . import store

    if not ready():
        return []
    with store.LOCK:
        rows = (
            store.connection()
            .execute(
                "SELECT v.skill, v.time, (SELECT MAX(w.version) FROM skill_versions w WHERE w.skill = v.skill"
                " AND w.text != '') FROM skill_versions v WHERE v.text = '' AND v.version = (SELECT MAX(u.version)"
                " FROM skill_versions u WHERE u.skill = v.skill) ORDER BY v.time DESC, v.skill"
            )
            .fetchall()
        )
    return [{"key": key, "deleted": time, "version": version} for key, time, version in rows if version]


def set_locked(key: str, on: bool) -> list[str]:
    """Lock or unlock a skill (setting `locked_skills`); returns the locked skills."""
    chosen = [item for item in (_m.settings().get("competences_verrouillees") or []) if item != key]
    if on:
        chosen.append(key)
    _m.save_settings({"competences_verrouillees": sorted(chosen)})
    return sorted(chosen)
