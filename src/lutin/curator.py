"""The curator: it finds the skills nobody uses and proposes to archive them, and the duplicate skills and proposes to
merge them (V2 A-3, ADR 0024 items 4 and 6, LEARNING-007; the merge is `skill_merge.py`).

Deterministic, no model: a skill of `skills/` that the model has neither read nor anyone changed for `curator_days` days
gets an archive proposal. The person accepts it (the file moves to `skills/archive/`, out of the list the model sees),
refuses it, or undoes it once accepted (the file comes back). Never proposed: a locked skill, a skill a scheduled task
names, a skill with a proposal waiting already, a skill a merge proposes to consolidate. An archive and a merge are
never automatic.

Off by default (setting `curator`). When on, it looks at most once a day, from the scheduler's loop, and never while a
turn runs. A dry run says what it would propose and changes nothing.

The model's reads of a skill are kept in `donnees/skill_usage.json` (last read, count): the events are only stored at
some trace levels, so they cannot be the usage statistics.
"""

from __future__ import annotations

import json
import shutil
import threading
from datetime import datetime, timedelta
from pathlib import Path

from . import app_context as _context
from . import skill_versions
from .core_proxy import lazy_core as _m
from .i18n import t as _t

KIND = "skill_archive"
ARCHIVE = "archive"  # skills/archive/: list_skills reads only skills/*.md
USAGE_FILE = "skill_usage.json"
_FILE_LOCK = threading.Lock()  # one writer of the usage file at a time


def _usage_path() -> Path:
    return _m.DATA / USAGE_FILE


def _read() -> dict:
    from . import storage

    data = storage.read_json(_usage_path(), {})
    return data if isinstance(data, dict) else {}


def _write(data: dict) -> None:
    from . import storage

    storage.write_atomic(_usage_path(), json.dumps(data, ensure_ascii=False, indent=1))


def note_use(f) -> None:
    """The model read a file: when it is a skill of `skills/`, its last read and its count are kept."""
    key = skill_versions.key_of(f)
    if key is None or not key.startswith("skills/"):
        return
    with _FILE_LOCK:
        data = _read()
        skills = data.setdefault("skills", {})
        entry = skills.setdefault(key, {"count": 0})
        entry["count"] = int(entry.get("count", 0)) + 1
        entry["last"] = datetime.now().isoformat(timespec="seconds")
        _write(data)


def _days() -> int:
    try:
        return max(7, int(_m.settings().get("curateur_jours") or 90))
    except (TypeError, ValueError):
        return 90


def skills_named_by_tasks() -> set:
    """The skills that the recipes of the scheduled tasks read first (`skills` of a recipe and of its sub-recipes)."""
    from . import recipes, scheduled_tasks

    found: set = set()
    for task in scheduled_tasks.read():
        wanted = (task.get("recette") or {}).get("name")
        if not wanted:
            continue
        try:
            recipe = recipes.load(wanted)
            filled = recipes.fill(recipe, (task.get("recette") or {}).get("valeurs"))
        except recipes.RecipeError:
            continue  # a recipe that does not read names nothing; the task will say why at its run
        found.update(filled["skills"])
    return found


def tasks_text() -> str:
    """What the scheduled tasks say or read, lower case: their prompts and the skills their recipes name."""
    from . import scheduled_tasks

    return " ".join(
        [*(str(task.get("prompt", "")) for task in scheduled_tasks.read()), *skills_named_by_tasks()]
    ).lower()


def _named_by_a_task(name: str, tasks_text: str) -> bool:
    stem = name.lower().removesuffix(".md")
    return name.lower() in tasks_text or (len(stem) >= 4 and stem in tasks_text)


def candidates(now: datetime | None = None) -> tuple[list[dict], list[dict]]:
    """The skills to propose (`skill`, `name`, `title`, `idle_days`, `last_used`), and those skipped with their
    `reason` (`locked`, `scheduled`, `waiting`, `recent`)."""
    from . import proposals, skill_merge, storage

    now = now or datetime.now()
    days = _days()
    usage = _read().get("skills", {})
    named = tasks_text()
    waiting = (
        {p["target"].get("skill") for p in proposals.listing("proposed", kind=KIND)} if proposals.ready() else set()
    ) | skill_merge.waiting()
    folder = Path(_context.root()) / "skills"
    found, skipped = [], []
    for name, title in storage.list_skills():
        f = folder / name
        key = skill_versions.key_of(f)
        if key is None:
            continue
        reason = (
            "locked"
            if skill_versions.locked(key)
            else "scheduled"
            if _named_by_a_task(name, named)
            else "waiting"
            if key in waiting
            else ""
        )
        if reason:
            skipped.append({"skill": key, "reason": reason})
            continue
        try:
            changed = datetime.fromtimestamp(f.stat().st_mtime)
        except OSError:
            continue
        last_used = str((usage.get(key) or {}).get("last", ""))
        try:
            last = max(changed, datetime.fromisoformat(last_used)) if last_used else changed
        except ValueError:
            last = changed
        idle = (now - last).days
        if idle < days:
            skipped.append({"skill": key, "reason": "recent"})
            continue
        found.append({"skill": key, "name": name, "title": title, "idle_days": idle, "last_used": last_used})
    return found, skipped


def run(dry_run: bool = False, now: datetime | None = None) -> dict:
    """Look once: the proposals made (none in a dry run, none before M-6), what was found and what was skipped, the
    duplicate skills (`duplicates`, to merge) and the pairs that cannot be merged (`refused`). A skill a merge is proposed
    for is not proposed for an archive too."""
    from . import proposals, skill_merge

    merging = skill_merge.plan(_read().get("skills", {}))
    in_merge = {key for pair in merging["pairs"] for key in (pair["keep"], pair["other"])}
    found, skipped = candidates(now)
    skipped += [{"skill": item["skill"], "reason": "merging"} for item in found if item["skill"] in in_merge]
    found = [item for item in found if item["skill"] not in in_merge]
    seen = {item["skill"] for item in skipped}
    skipped += [item for item in merging["skipped"] if item["skill"] not in seen]
    made = []
    if not dry_run and proposals.ready():
        made = [
            proposals.propose(
                KIND,
                {"skill": item["skill"]},
                {
                    "text": _t("Archiver « {} » ({}) : ni lue ni modifiée depuis {} jours.").format(
                        item["title"], item["name"], item["idle_days"]
                    )
                },
                evidence={"last_used": item["last_used"], "idle_days": item["idle_days"]},
                origin="observed",
                confidence=1.0,
                job="curator",
            )
            for item in found
        ]
        for pair in merging["pairs"]:
            try:
                made.append(skill_merge.propose(pair))
            except ValueError:  # a secret in the text: it does not become a proposal
                merging["refused"].append(
                    {"keep": pair["keep"], "other": pair["other"], "reason": "unsafe", "files": []}
                )
    return {
        "dry_run": dry_run,
        "found": found,
        "skipped": skipped,
        "proposals": [p["id"] for p in made],
        "duplicates": [skill_merge.public(pair) for pair in merging["pairs"]],
        "refused": merging["refused"],
    }


def daily(now: datetime | None = None) -> dict | None:
    """From the scheduler's loop: one look a day when the setting is on, never during a turn. None when it did not
    look."""
    from . import proposals

    now = now or datetime.now()
    if not _m.settings().get("curateur") or _m.ACTIVE_TURNS or not proposals.ready():
        return None
    with _FILE_LOCK:
        data = _read()
        try:
            last = datetime.fromisoformat(str(data.get("curator_last", "")))
        except ValueError:
            last = None
        if last is not None and now - last < timedelta(days=1):
            return None
        data["curator_last"] = now.isoformat(timespec="seconds")
        _write(data)
    return run(now=now)


def _paths(key: str) -> tuple[Path, Path]:
    root = Path(_context.root())
    if not key.startswith("skills/") or "/" in key[len("skills/") :]:
        raise ValueError(_t("Seule une skill de skills/ s'archive."))
    name = key[len("skills/") :]
    return root / "skills" / name, root / "skills" / ARCHIVE / name


def _move(source: Path, target: Path) -> None:
    if not source.is_file():
        raise ValueError(_t("Fichier introuvable : {}").format(source.name))
    if target.exists():
        raise ValueError(_t("{} existe déjà : rien n'est déplacé.").format(target.name))
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(source), str(target))


def archive(key: str) -> dict:
    """An accepted archive proposal: the skill leaves the list the model sees (a locked one does not move)."""
    if skill_versions.locked(key):
        raise ValueError(_t("La skill {} est verrouillée : le curateur ne l'archive pas.").format(key))
    source, target = _paths(key)
    _move(source, target)
    return {"archived": f"skills/{ARCHIVE}/{source.name}"}


def unarchive(key: str) -> None:
    """An archive undone: the skill comes back where it was."""
    source, target = _paths(key)
    _move(target, source)
