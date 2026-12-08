"""The memory doctor (MEMORY-016, ADR 0023): a deterministic diagnosis of the durable memory, and a reorganisation that
only runs when the person asks for it, with a backup, a dry run with its diff, and a rollback.

`diagnose` reads and writes nothing, and calls no model. It reports:

- the size (memories, forgotten ones, versions, characters, by scope);
- the duplicates and the contradictions (`memory_hygiene`);
- the broken references: a source that names a conversation or a proposal that no longer exists, a project memory whose
  project is gone;
- the notes never used: written more than `UNUSED_DAYS` ago, not important, and not recalled since (`last_used` is set
  by the recall, from the day this feature exists: a note recalled earlier looks unused until it is recalled again);
- the stale notes: a validity (`valid_until`) that has ended. Age alone never makes a note stale, and an important
  note is never offered for removal;
- the memories without provenance (`memory_metadata`);
- what is read at every request: characters, tokens, how many notes fit (`memory_core.summary`).

`plan` turns the diagnosis into operations the person may choose: forget the copies of a duplicate (the note kept is the
most important, then the oldest; the two must have the same kind), forget a note whose validity ended (never an important
one). A contradiction is never an operation: it is left to the person (`review`).

`apply(operations, dry_run)` runs only the operations named. A dry run returns the diff and writes nothing. A real run
writes a backup first (`sauvegardes/memoire-<time>.json`: every memory and every version, with a hash), then forgets
through `memory_store` (a version each, so the history stays); if the backup cannot be written nothing changes.
`rollback(backup)` brings every memory whose state differs from the backup back to it, by new versions
(`memory_store.restore`): no history is rewritten, and a memory written after the backup is not touched.
"""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path

from . import memory_core, memory_hygiene, memory_metadata, memory_store, store
from .i18n import t as _t

UNUSED_DAYS = 90
LIST_LIMIT = 200  # items of one list in the report: the count is always given in full
BACKUP_NAME = re.compile(r"memoire-\d{8}-\d{6}-\d{6}\.json")
FORMAT = 1


class BackupFailed(Exception):
    """The backup cannot be written, read or trusted: nothing was changed."""


def _today(now: datetime | None) -> str:
    return (now or datetime.now()).strftime("%Y-%m-%d")


def _item(memory: dict, reason: str = "") -> dict:
    return {
        "memory": memory["id"],
        "scope": memory["scope"],
        "project": memory["project"],
        "text": memory["text"],
        "reason": reason,
    }


def _origins(connection: sqlite3.Connection) -> dict:
    return {
        memory: (author, source)
        for memory, author, source in connection.execute(
            "SELECT memory, author, source FROM memory_versions WHERE version = 1"
        )
    }


def _broken(connection: sqlite3.Connection, memories: list[dict], origins: dict) -> list[dict]:
    from . import proposals

    conversations = {row[0] for row in connection.execute("SELECT id FROM conversations")}
    projects = {row[0] for row in connection.execute("SELECT id FROM projects")}
    proposal_ids = {row[0] for row in connection.execute("SELECT id FROM proposals")} if proposals.ready() else None
    found = []
    for memory in memories:
        source = origins.get(memory["id"], ("", ""))[1]
        if re.fullmatch(r"[0-9a-f]{8}", source) and source not in conversations:
            found.append(_item(memory, "conversation") | {"source": source})
        elif source.startswith("proposal:") and proposal_ids is not None and source[9:] not in proposal_ids:
            found.append(_item(memory, "proposal") | {"source": source})
        if memory["scope"] == "project" and memory["project"] not in projects:
            found.append(_item(memory, "project") | {"source": memory["project"]})
    return found


def _stale(memories: list[dict], today: str) -> list[dict]:
    return [_item(m, "validity ended") for m in memories if m["valid_until"] and m["valid_until"][:10] < today]


def _unused(memories: list[dict], now: datetime) -> list[dict]:
    limit = (now - timedelta(days=UNUSED_DAYS)).strftime("%Y-%m-%d")
    return [
        _item(m, "not recalled")
        for m in memories
        if m["importance"] == 0 and m["created"][:10] < limit and (m["last_used"] or "")[:10] < limit
    ]


def _cap(items: list) -> list:
    return items[:LIST_LIMIT]


def diagnose(num_ctx: int = 0, now: datetime | None = None) -> dict:
    """The state of the memory, read only. `num_ctx`: the window the always-loaded core is sized for (0: the largest)."""
    now = now or datetime.now()
    with store.LOCK:
        connection = store.connection()
        rows = connection.execute("SELECT * FROM memories ORDER BY created, rowid")
        names = [column[0] for column in rows.description]
        everything = [dict(zip(names, row, strict=True)) for row in rows.fetchall()]
        versions = connection.execute("SELECT count(*) FROM memory_versions").fetchone()[0]
        origins = _origins(connection)
        active = [m for m in everything if m["status"] == "active"]
        broken = _broken(connection, active, origins)
    findings = memory_hygiene.findings(active)
    for finding in findings:
        for detail in finding["details"]:
            detail["author"], detail["source"] = origins.get(detail["id"], ("", ""))
        finding["summary"] = memory_hygiene.describe(finding)
    by_scope: dict[str, int] = {}
    for memory in active:
        by_scope[memory["scope"]] = by_scope.get(memory["scope"], 0) + 1
    duplicates = [f for f in findings if f["type"] == "duplicate"]
    contradictions = [f for f in findings if f["type"] == "contradiction"]
    stale, unused = _stale(active, _today(now)), _unused(active, now)
    absent = memory_metadata.without_provenance()
    return {
        "size": {
            "active": len(active),
            "forgotten": len(everything) - len(active),
            "versions": versions,
            "characters": sum(len(m["text"]) for m in active),
            "by_scope": by_scope,
        },
        "duplicates": duplicates,
        "contradictions": contradictions,
        "broken_references": _cap(broken),
        "unused": _cap(unused),
        "stale": _cap(stale),
        "without_provenance": [m["id"] for m in absent][:LIST_LIMIT],
        "always_loaded": memory_core.summary(num_ctx),
        "counts": {
            "duplicates": len(duplicates),
            "contradictions": len(contradictions),
            "broken_references": len(broken),
            "unused": len(unused),
            "stale": len(stale),
            "without_provenance": len(absent),
        },
    }


# ------------------------------------------------------------------------------------------------------- the plan
def _operation(memory: dict, why: str, keep: str = "") -> dict:
    digest = hashlib.sha1("{}:{}".format(why, memory["id"]).encode("utf-8")).hexdigest()[:12]
    return {"id": digest, "action": "forget", "memory": memory["id"], "why": why, "keep": keep}


def plan(report: dict | None = None, now: datetime | None = None) -> dict:
    """What the doctor offers: {operations: [{id, action, memory, why, keep}], review: [what is left to the person]}.
    Nothing here changes anything."""
    now = now or datetime.now()
    report = report or diagnose(now=now)
    with store.LOCK:
        by_id = {m["id"]: m for m in memory_store.every_active()}
    operations: list[dict] = []
    review: list[dict] = []
    seen: set[str] = set()
    for finding in report["duplicates"]:
        members = [by_id[i] for i in finding["memories"] if i in by_id]
        if len({m["kind"] for m in members}) > 1:
            review.append(dict(finding, why="the copies are not of the same kind"))
            continue
        for member in members:
            if member["id"] != finding["keep"] and member["id"] not in seen:
                seen.add(member["id"])
                operations.append(_operation(member, "duplicate", finding["keep"]))
    for item in report["stale"]:
        memory = by_id.get(item["memory"])
        if memory is None or memory["id"] in seen:
            continue
        if memory["importance"] > 0:
            review.append(dict(item, why="important: the validity ended, the person decides"))
            continue
        seen.add(memory["id"])
        operations.append(_operation(memory, "expired"))
    review.extend(report["contradictions"])
    return {"operations": operations, "review": review}


# ----------------------------------------------------------------------------------------------------- backups
def _folder() -> Path:
    return store._data_folder() / "sauvegardes"


def backup_path(name: str) -> Path:
    """The file of a backup by its name; a name that is not one of the doctor's is refused (no path leaves the folder)."""
    if not isinstance(name, str) or not BACKUP_NAME.fullmatch(name):
        raise ValueError(_t("Sauvegarde inconnue."))
    return _folder() / name


def _hash(payload: dict) -> str:
    body = {key: value for key, value in payload.items() if key != "sha256"}
    return hashlib.sha256(json.dumps(body, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()


def _write_backup(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(json.dumps(payload, ensure_ascii=False).encode("utf-8"))


def _snapshot() -> dict:
    with store.LOCK:
        connection = store.connection()
        out = {}
        for table in ("memories", "memory_versions"):
            cursor = connection.execute("SELECT * FROM " + table)
            names = [column[0] for column in cursor.description]
            out[table] = [dict(zip(names, row, strict=True)) for row in cursor.fetchall()]
    return {
        "format": FORMAT,
        "created": datetime.now().isoformat(timespec="seconds"),
        "memories": out["memories"],
        "versions": out["memory_versions"],
    }


def make_backup() -> str:
    """Writes the backup of the whole memory, reads it back and returns its name. BackupFailed when it cannot."""
    payload = _snapshot()
    payload["sha256"] = _hash(payload)
    name = "memoire-{}.json".format(datetime.now().strftime("%Y%m%d-%H%M%S-%f"))
    path = backup_path(name)
    try:
        _write_backup(path, payload)
        if _read_backup(name)["sha256"] != payload["sha256"]:
            raise OSError("read back differently")
    except (OSError, ValueError, BackupFailed) as error:
        path.unlink(missing_ok=True)
        raise BackupFailed(
            _t("La sauvegarde de la mémoire n'a pas pu être écrite ({}) : rien n'a changé.").format(error)
        ) from error
    return name


def _read_backup(name: str) -> dict:
    path = backup_path(name)
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise BackupFailed(_t("Cette sauvegarde ne se lit pas : {}").format(error)) from error
    if not isinstance(payload, dict) or payload.get("format") != FORMAT or payload.get("sha256") != _hash(payload):
        raise BackupFailed(
            _t("Cette sauvegarde est abîmée (son empreinte ne correspond pas) : elle n'est pas utilisée.")
        )
    return payload


def backups() -> list[dict]:
    """The backups of the memory, the newest first: name, time, how many memories."""
    out = []
    for path in sorted(_folder().glob("memoire-*.json"), reverse=True) if _folder().is_dir() else []:
        if not BACKUP_NAME.fullmatch(path.name):
            continue
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
            out.append({"name": path.name, "created": payload["created"], "memories": len(payload["memories"])})
        except (OSError, ValueError, KeyError, TypeError):
            out.append({"name": path.name, "created": "", "memories": 0, "damaged": True})
    return out


# ------------------------------------------------------------------------------------------------- apply, rollback
def _diff(operation: dict, memory: dict, keep: dict | None) -> dict:
    item = {
        "operation": operation["id"],
        "memory": memory["id"],
        "why": operation["why"],
        "before": {"text": memory["text"], "status": memory["status"], "version": memory["version"]},
        "after": {"text": memory["text"], "status": "deleted", "version": memory["version"] + 1},
    }
    if keep is not None:
        item["keep"] = {"memory": keep["id"], "text": keep["text"]}
    return item


def apply(operations: list[str], dry_run: bool = True) -> dict:
    """The operations of the current plan named by `operations` (their ids). `dry_run`: the diff only. A real run writes
    the backup first. ValueError for an id that is not in the plan; BackupFailed when the backup cannot be written
    (nothing changed)."""
    current = {op["id"]: op for op in plan()["operations"]}
    unknown = [ident for ident in operations if ident not in current]
    if unknown:
        raise ValueError(
            _t("Cette opération n'est pas dans le plan du docteur de la mémoire : {}").format(", ".join(unknown))
        )
    chosen = [current[ident] for ident in dict.fromkeys(operations)]
    with store.LOCK:
        by_id = {m["id"]: m for m in memory_store.every_active()}
    diff = [_diff(op, by_id[op["memory"]], by_id.get(op["keep"])) for op in chosen]
    if dry_run or not chosen:
        return {"dry_run": dry_run, "backup": None, "diff": diff, "applied": []}
    name = make_backup()
    applied = []
    for op in chosen:
        reason = _t("docteur de la mémoire : {}").format(
            _t("doublon") if op["why"] == "duplicate" else _t("validité terminée")
        )
        memory_store.forget(op["memory"], author="user", source="doctor:" + name, reason=reason)
        applied.append(op["memory"])
    return {"dry_run": False, "backup": name, "diff": diff, "applied": applied}


def rollback(name: str) -> dict:
    """Every memory whose state differs from the backup `name` is brought back to it, by a new version. A memory written
    after the backup is not touched; a memory deleted for real cannot come back (it is reported)."""
    payload = _read_backup(name)
    restored, missing = [], []
    for row in payload["memories"]:
        current = memory_store.get(row["id"])
        if current is None:
            missing.append(row["id"])
            continue
        if all(current[key] == row[key] for key in memory_store.SNAPSHOT):
            continue
        try:
            memory_store.restore(
                row["id"], row["version"], author="user", source="doctor:" + name, reason=_t("retour à la sauvegarde")
            )
        except LookupError:
            missing.append(row["id"])
            continue
        restored.append(row["id"])
    return {"backup": name, "restored": restored, "missing": missing}
