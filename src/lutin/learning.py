"""The learning timeline and the skills archive (V2 A-4, UI-003, ADR 0024).

The timeline is what Lutin learned and what changed in its skills, the newest first, in one list: each proposal decided
(validated, refused, undone, by the person or « auto »), and each version of a skill (who wrote it, from where). It reads
the store only (M-6); nothing is written here.

The archive is `skills/archive/`, where the curator moves a skill nobody uses: listed, and put back even when its
proposal is gone (an archive done by hand, or proposals cleared). Putting back a skill whose archive proposal is still
validated undoes that proposal, so both stay in step.
"""

from __future__ import annotations

import json
from pathlib import Path

from . import app_context as _context
from .i18n import t as _t


def timeline(limit: int = 100) -> list[dict]:
    """Decided proposals and skill versions, the newest first: `{time, type: proposal|skill_version, ...}`."""
    from . import store

    with store.LOCK:
        connection = store.connection()
        decided = connection.execute(
            "SELECT id, kind, change, status, decided, decided_by FROM proposals WHERE status != 'proposed'"
            " ORDER BY decided DESC, rowid DESC LIMIT ?",
            (int(limit),),
        ).fetchall()
        versions = connection.execute(
            "SELECT skill, version, author, source, time, length(text) FROM skill_versions"
            " ORDER BY time DESC, version DESC LIMIT ?",
            (int(limit),),
        ).fetchall()
    events = [
        {
            "time": when or "",
            "type": "proposal",
            "id": ident,
            "kind": kind,
            "text": (json.loads(change or "{}") or {}).get("text", ""),
            "status": status,
            "by": by,
        }
        for ident, kind, change, status, when, by in decided
    ]
    events += [
        {
            "time": when,
            "type": "skill_version",
            "skill": skill,
            "version": version,
            "by": author,
            "source": source,
            "deleted": not size,
        }
        for skill, version, author, source, when, size in versions
    ]
    events.sort(key=lambda event: event["time"], reverse=True)
    return events[: int(limit)]


def _folder() -> Path:
    from . import curator

    return Path(_context.root()) / "skills" / curator.ARCHIVE


def archived() -> list[dict]:
    """The archived skills: `name` and `title` (its first « # » line)."""
    folder = _folder()
    found = []
    try:
        files = sorted(folder.glob("*.md"), key=lambda f: f.name.lower())
    except OSError:
        return []
    for f in files:
        title = f.stem
        try:
            for line in f.read_text(encoding="utf-8-sig", errors="ignore").splitlines():
                if line.startswith("# "):
                    title = line[2:].strip()
                    break
        except OSError:
            pass
        found.append({"name": f.name, "title": title})
    return found


def put_back(name: str, by: str = "user") -> None:
    """An archived skill comes back to `skills/`. Raises LookupError when it is not in the archive, ValueError when a
    skill of that name is there already."""
    from . import curator, proposals, skill_merge, skill_versions

    if not any(item["name"] == name for item in archived()):
        raise LookupError(_t("Cette skill n'est pas dans l'archive."))
    key = skill_versions.key_of(Path(_context.root()) / "skills" / name)
    if key is None:
        raise LookupError(_t("Cette skill n'est pas dans l'archive."))
    if proposals.ready():
        for proposal in proposals.listing("validated", kind=curator.KIND):
            if proposal["target"].get("skill") == key:
                proposals.undo(proposal["id"], by=by)
                return
        for proposal in proposals.listing("validated", kind=skill_merge.KIND):
            if proposal["target"].get("other") == key:
                try:
                    proposals.undo(proposal["id"], by=by)
                    return
                except ValueError:
                    break  # the kept skill changed since: the archived one still comes back, the merged text stays
    curator.unarchive(key)
