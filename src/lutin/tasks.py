"""One task model for missions, scheduled tasks and background jobs (V2 L-1, ADR 0025, migration M-3).

The three kinds of long work of 1.x keep their behaviour and their modules; what they share moves here:
- one set of states (`STATES`) and the transitions allowed between them (`TRANSITIONS`);
- one table, `tasks`, with a row per task, and its history in `task_events` (one row per change of state, per run of a
  scheduled task, and the import);
- the way the states of 1.x map to the shared ones (`state_of`).

Storage. Once M-3 is done, a module reads its records from the table (`records`) and writes them with `save`, which
writes the table first; the module then writes its JSON file as in 1.x (dual write, for one release: going back to 1.x
shows the same missions, tasks and jobs, docs/v2/MIGRATION_AND_ROLLBACK.md §3). Before M-3, `records` returns None and
`save` does nothing: the module keeps the behaviour of 1.x.

The module's own record is kept whole in the row (`record`), so that nothing of 1.x is lost; the shared fields (title,
goal, state, workspace, conversation, rights, budget, result) are read from it at each write.

A change of state made by a module goes through the transition table. A change the table does not allow is still applied
(the person's work is never refused because of the model) and recorded as `state_unexpected`, so that a test finds it.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime

from . import store
from .i18n import t as _t

STATES = (
    "pending",
    "planning",
    "running",
    "waiting_approval",
    "waiting_dependency",
    "paused",
    "retrying",
    "completed",
    "failed",
    "blocked",
    "cancelled",
)

# From each state, the states a task may go to. A finished task (completed, failed) runs again through `pending`: a
# regular background job, a scheduled task after its run. `cancelled` is final.
TRANSITIONS = {
    "pending": frozenset(
        {"planning", "running", "waiting_dependency", "paused", "blocked", "cancelled", "completed", "failed"}
    ),
    "planning": frozenset({"running", "waiting_approval", "paused", "blocked", "failed", "cancelled"}),
    "running": frozenset(
        {
            "pending",
            "waiting_approval",
            "waiting_dependency",
            "paused",
            "retrying",
            "completed",
            "failed",
            "blocked",
            "cancelled",
        }
    ),
    "waiting_approval": frozenset({"pending", "running", "paused", "completed", "failed", "blocked", "cancelled"}),
    "waiting_dependency": frozenset({"pending", "running", "paused", "blocked", "cancelled"}),
    "paused": frozenset({"pending", "running", "blocked", "completed", "failed", "cancelled"}),
    "retrying": frozenset({"running", "paused", "failed", "cancelled"}),
    "completed": frozenset({"pending"}),
    "failed": frozenset({"pending", "running", "cancelled"}),
    "blocked": frozenset({"pending", "running", "paused", "completed", "cancelled"}),
    "cancelled": frozenset(),
}

# The three kinds of 1.x, then the kinds V2 adds (`TREE_KINDS`): a task of the tree (RUNTIME-007, `task_tree`), a goal
# (RUNTIME-014, `goals`), a team run (RUNTIME-016, `team`, ADR 0028 gap G-6) and a heartbeat (RUNTIME-021, `heartbeats`). These hold their own state, parent and dependencies in
# their record: there is no 1.x file to keep in step, and no data to move.
TREE_KINDS = ("task", "goal", "team", "heartbeat")
KINDS = ("mission", "scheduled", "job", *TREE_KINDS)

_MISSION = {"en_cours": "running", "pause": "paused", "bloquee": "blocked", "terminee": "completed"}
# A mission that ended for another reason than success (`mission.end_reason`, ADR 0028 gap G-5).
_MISSION_ENDED = {"budget": "failed", "error": "failed", "stopped": "cancelled"}
_JOB = {
    "attente": "pending",
    "en_cours": "running",
    "a_valider": "waiting_approval",
    "termine": "completed",
    "erreur": "failed",
}

SCHEMA = (
    "CREATE TABLE IF NOT EXISTS tasks (id TEXT PRIMARY KEY, kind TEXT NOT NULL, ref TEXT NOT NULL,"
    " title TEXT NOT NULL DEFAULT '', goal TEXT NOT NULL DEFAULT '', criteria TEXT NOT NULL DEFAULT '',"
    " parent TEXT NOT NULL DEFAULT '', depends TEXT NOT NULL DEFAULT '[]', budget TEXT NOT NULL DEFAULT '{}',"
    " attempts INTEGER NOT NULL DEFAULT 0, state TEXT NOT NULL, reason TEXT NOT NULL DEFAULT '',"
    " owner TEXT NOT NULL DEFAULT 'person', workspace TEXT NOT NULL DEFAULT '', conversation TEXT NOT NULL DEFAULT '',"
    " result TEXT NOT NULL DEFAULT '', rights TEXT NOT NULL DEFAULT '{}', record TEXT NOT NULL DEFAULT '{}',"
    " position INTEGER NOT NULL DEFAULT 0, created TEXT NOT NULL, updated TEXT NOT NULL, UNIQUE (kind, ref))",
    "CREATE TABLE IF NOT EXISTS task_events (id INTEGER PRIMARY KEY AUTOINCREMENT, task TEXT NOT NULL,"
    " time TEXT NOT NULL, type TEXT NOT NULL, from_state TEXT NOT NULL DEFAULT '', to_state TEXT NOT NULL DEFAULT '',"
    " detail TEXT NOT NULL DEFAULT '{}')",
    "CREATE INDEX IF NOT EXISTS task_events_by_task ON task_events (task, id)",
)


def allowed(before: str, after: str) -> bool:
    """True when a task may go from `before` to `after` (never to itself)."""
    return after in TRANSITIONS.get(before, frozenset())


def state_of(kind: str, record: dict, job_state: str | None = None) -> str:
    """The shared state of a 1.x record. A background job keeps its progress apart (`fond/<id>/etat.json`): its
    `etat` is given as `job_state`. An unknown value is never `running`: it reads as paused."""
    if kind == "mission":
        if record.get("etat") == "terminee":
            return _MISSION_ENDED.get(record.get("end_reason"), "completed")
        return _MISSION.get(record.get("etat"), "paused")
    if kind == "job":
        state = _JOB.get(job_state or "attente", "paused")
        if record.get("pause") and state not in ("completed", "failed"):
            return "paused"
        return state
    if kind in TREE_KINDS:
        state = record.get("state")
        return state if state in STATES else "paused"  # an unknown value is never `running`
    if kind == "scheduled":
        if record.get("derniere_etat") == "en_cours":
            return "running"
        if record.get("derniere_etat") == "nouvel_essai" and record.get("actif", True):
            return "retrying"  # a failed run waits for its retry (scheduled_tasks, LEARNING-010)
        return "pending" if record.get("actif", True) else "paused"
    raise ValueError(kind)


def task_id(kind: str, ref: str) -> str:
    return f"{kind}-{ref}"


def available(connection: sqlite3.Connection | None = None) -> bool:
    """True when M-3 is done on the database in use: the table is the place of the tasks."""
    from . import schema_migrations

    try:
        return schema_migrations.has("M-3", connection)
    except sqlite3.Error:
        return False


def _now() -> str:
    return datetime.now().isoformat(timespec="milliseconds")


def _fields(kind: str, record: dict) -> dict:
    """The shared fields read from the module's record."""
    if kind == "mission":
        return {
            "title": record.get("nom", ""),
            "goal": record.get("cahier", ""),
            "workspace": record.get("travail", ""),
            "conversation": record.get("conv", ""),
            "result": record.get("bilan", ""),
            "criteria": record.get("criteres", ""),
            "attempts": int(record.get("tentatives") or 0),
            "budget": {"hours": record.get("duree_h", 0)},
            "parent": record.get("parent", ""),  # the team task a worker mission belongs to (ADR 0028)
            "rights": {
                "autonome": bool(record.get("autonome")),
                "auto_ecriture": bool(record.get("auto_ecriture")),
                "auto_commandes": bool(record.get("auto_commandes")),
            },
        }
    if kind in TREE_KINDS:
        criteria = record.get("criteria") or ""
        return {
            "title": record.get("title", ""),
            "goal": record.get("goal", ""),
            "workspace": record.get("workspace", ""),
            "conversation": record.get("conversation", ""),
            "result": record.get("result", ""),
            "criteria": "\n".join(criteria) if isinstance(criteria, list) else str(criteria),
            "attempts": int(record.get("attempts") or 0),
            "budget": record.get("budget") or {},
            "rights": record.get("rights") or {},
            "parent": record.get("parent", ""),
            "depends": list(record.get("depends") or []),
            "owner": record.get("owner") or "person",
            "reason": record.get("reason", ""),
        }
    if kind == "scheduled":
        return {
            "title": record.get("nom", ""),
            "goal": record.get("prompt", ""),
            "workspace": record.get("travail", ""),
            "conversation": record.get("derniere_conv", ""),
            "result": record.get("derniere_etat", ""),
            "budget": {},
            "rights": {"read_only": True},
        }
    return {
        "title": record.get("nom", ""),
        "goal": record.get("consigne", ""),
        "workspace": record.get("dossier", ""),
        "conversation": "",
        "result": "",
        "budget": {},
        "rights": {},
    }


def _event(connection, task, kind, before="", after="", detail=None, time=None):
    connection.execute(
        "INSERT INTO task_events (task, time, type, from_state, to_state, detail) VALUES (?, ?, ?, ?, ?, ?)",
        (task, time or _now(), kind, before, after, json.dumps(detail or {}, ensure_ascii=False)),
    )


def _upsert(connection, kind, record, state, position, reason="", time=None):
    """Writes the row of one record; returns its state before ('' when it is new)."""
    ident = task_id(kind, str(record["id"]))
    old = connection.execute("SELECT state FROM tasks WHERE id = ?", (ident,)).fetchone()
    fields = {"criteria": "", "attempts": 0, "parent": "", "depends": [], "owner": "person", **_fields(kind, record)}
    reason = fields.get("reason", reason)  # a task of V2 says why itself; the kinds of 1.x clear it with the state
    now = time or _now()
    values = (
        fields["title"],
        fields["goal"],
        json.dumps(fields["budget"], ensure_ascii=False),
        state,
        fields["workspace"],
        fields["conversation"],
        str(fields["result"]),
        json.dumps(fields["rights"], ensure_ascii=False),
        json.dumps(record, ensure_ascii=False),
        position,
        fields["criteria"],
        fields["attempts"],
        now,
        fields["parent"],
        json.dumps(fields["depends"], ensure_ascii=False),
        fields["owner"],
    )
    if old is None:
        connection.execute(
            "INSERT INTO tasks (title, goal, budget, state, workspace, conversation, result, rights, record, position,"
            " criteria, attempts, updated, parent, depends, owner, id, kind, ref, reason, created)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (*values, ident, kind, str(record["id"]), reason, now),
        )
        return ""
    clearing = (
        ", reason = ''" if "reason" not in fields and old[0] != state else ", reason = ?" if "reason" in fields else ""
    )
    connection.execute(
        "UPDATE tasks SET title = ?, goal = ?, budget = ?, state = ?, workspace = ?, conversation = ?, result = ?,"
        " rights = ?, record = ?, position = ?, criteria = ?, attempts = ?, updated = ?, parent = ?, depends = ?,"
        " owner = ?" + clearing + " WHERE id = ?",
        (*values, *((reason,) if "reason" in fields else ()), ident),
    )
    return old[0]


def _record_change(connection, ident, before, after):
    if before and before != after:
        _event(connection, ident, "state" if allowed(before, after) else "state_unexpected", before, after)


def records(kind: str, connection: sqlite3.Connection | None = None) -> list[dict] | None:
    """The records of a kind, in their order, as the module wrote them; None before M-3 (the module reads its file)."""
    connection = connection or store.connection()
    with store.LOCK:
        if not available(connection):
            return None
        rows = connection.execute(
            "SELECT record FROM tasks WHERE kind = ? ORDER BY position, created", (kind,)
        ).fetchall()
    return [json.loads(row[0]) for row in rows]


def save(kind: str, items: list[dict], state_for=None) -> bool:
    """Writes the whole list of a kind in one transaction: new rows, changed rows (with their events of state), and
    the rows no longer in the list (with their history). `state_for(record)` gives the shared state (default:
    `state_of`). Returns False before M-3 (nothing written)."""
    state_for = state_for or (lambda record: state_of(kind, record))
    connection = store.connection()
    with store.LOCK:
        if not available(connection):
            return False
        connection.execute("BEGIN IMMEDIATE")
        try:
            kept = []
            for position, record in enumerate(items):
                ident = task_id(kind, str(record["id"]))
                state = state_for(record)
                before = _upsert(connection, kind, record, state, position)
                if not before:
                    _event(connection, ident, "created", "", state)
                _record_change(connection, ident, before, state)
                kept.append(ident)
            gone = [
                row[0]
                for row in connection.execute("SELECT id FROM tasks WHERE kind = ?", (kind,)).fetchall()
                if row[0] not in kept
            ]
            for ident in gone:
                connection.execute("DELETE FROM task_events WHERE task = ?", (ident,))
                connection.execute("DELETE FROM tasks WHERE id = ?", (ident,))
            connection.execute("COMMIT")
        except BaseException:
            connection.execute("ROLLBACK")
            raise
    return True


def set_state(kind: str, ref: str, state: str) -> None:
    """A change of state kept outside the record (the progress of a background job): the row and its event."""
    connection = store.connection()
    with store.LOCK:
        if not available(connection):
            return
        ident = task_id(kind, ref)
        old = connection.execute("SELECT state FROM tasks WHERE id = ?", (ident,)).fetchone()
        if old is None or old[0] == state:
            return
        connection.execute("BEGIN IMMEDIATE")
        try:
            connection.execute(
                "UPDATE tasks SET state = ?, reason = '', updated = ? WHERE id = ?", (state, _now(), ident)
            )
            _record_change(connection, ident, old[0], state)
            connection.execute("COMMIT")
        except BaseException:
            connection.execute("ROLLBACK")
            raise


def note(kind: str, ref: str, kind_of_event: str, detail: dict | None = None) -> None:
    """An event in the history of a task that does not change its state: a budget spent (`budget`), a start after a
    hard stop (`recovered`). Nothing before M-3, or for a task the table does not have."""
    connection = store.connection()
    with store.LOCK:
        if not available(connection):
            return
        ident = task_id(kind, ref)
        if connection.execute("SELECT 1 FROM tasks WHERE id = ?", (ident,)).fetchone() is None:
            return
        _event(connection, ident, kind_of_event, "", "", detail)


def events(ident: str) -> list[dict]:
    """The history of a task, oldest first ([] for an unknown task or before M-3)."""
    connection = store.connection()
    with store.LOCK:
        if not available(connection):
            return []
        rows = connection.execute(
            "SELECT id, time, type, from_state, to_state, detail FROM task_events WHERE task = ? ORDER BY id",
            (ident,),
        ).fetchall()
    return [
        {
            "id": row[0],
            "time": row[1],
            "type": row[2],
            "from_state": row[3],
            "to_state": row[4],
            "detail": json.loads(row[5] or "{}"),
        }
        for row in rows
    ]


_PUBLIC = (
    "id",
    "kind",
    "ref",
    "title",
    "goal",
    "state",
    "reason",
    "owner",
    "workspace",
    "conversation",
    "result",
    "attempts",
    "criteria",
    "parent",
    "created",
    "updated",
)


def listing() -> list[dict]:
    """Every task, for the page and the API: the shared fields, without the stored record."""
    connection = store.connection()
    with store.LOCK:
        if not available(connection):
            return []
        rows = connection.execute(
            "SELECT %s, budget, rights, depends FROM tasks ORDER BY kind, position, created" % ", ".join(_PUBLIC)
        ).fetchall()
    out = []
    for row in rows:
        item = {name: row[name] for name in _PUBLIC}
        item["budget"] = json.loads(row["budget"] or "{}")
        item["rights"] = json.loads(row["rights"] or "{}")
        item["depends"] = json.loads(row["depends"] or "[]")
        out.append(item)
    return out


def find(ident: str) -> dict | None:
    return next((t for t in listing() if t["id"] == ident), None)


# --- M-3: the import of the three files of 1.x ------------------------------------------------------------------------
def legacy_files(folder) -> list:
    """The files M-3 reads (relative to the data folder), for its backup."""
    files = ["missions.json", "planifie.json", "fond/travaux.json"]
    jobs = folder / "fond"
    if jobs.is_dir():
        files += sorted(p.relative_to(folder).as_posix() for p in jobs.glob("*/etat.json"))
    return files


def _read_list(path) -> list[dict]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [x for x in data if isinstance(x, dict) and x.get("id")] if isinstance(data, list) else []


def _read_dict(path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


MIGRATED_REASON = "Mise à jour des données de Lutin : reprends-la pour continuer."


def import_legacy(connection: sqlite3.Connection, folder) -> dict:
    """M-3, inside the migration's transaction: the tables, then a row per mission, scheduled task and background job.
    What was running is paused, never resumed alone: the row says why and the record says `pause` (its file is
    rewritten by `rewrite_files`, after the transaction). Returns the counts for the migration's report."""
    for statement in SCHEMA:
        connection.execute(statement)
    counts = {"mission": 0, "scheduled": 0, "job": 0, "paused": 0}
    now = _now()
    for position, record in enumerate(_read_list(folder / "missions.json")):
        reason = ""
        if record.get("etat") == "en_cours":
            record = dict(record, etat="pause", message=_t(MIGRATED_REASON))
            reason = _t(MIGRATED_REASON)
            counts["paused"] += 1
        state = state_of("mission", record)
        _upsert(connection, "mission", record, state, position, reason, now)
        _event(connection, task_id("mission", record["id"]), "imported", "", state, {"from": "missions.json"}, now)
        counts["mission"] += 1
    for position, record in enumerate(_read_list(folder / "planifie.json")):
        state = state_of("scheduled", record)
        ident = task_id("scheduled", record["id"])
        _upsert(connection, "scheduled", record, state, position, "", now)
        _event(connection, ident, "imported", "", state, {"from": "planifie.json"}, now)
        for run in record.get("historique") or []:
            if isinstance(run, dict):
                detail = {"state": run.get("etat", ""), "conversation": run.get("conv", "")}
                if run.get("erreur"):
                    detail["error"] = run["erreur"]
                _event(connection, ident, "run", "", "", detail, now)
        counts["scheduled"] += 1
    for position, record in enumerate(_read_list(folder / "fond" / "travaux.json")):
        progress = _read_dict(folder / "fond" / str(record["id"]) / "etat.json").get("etat", "attente")
        reason = ""
        if progress in ("attente", "en_cours") and not record.get("pause"):
            record = dict(record, pause=True)
            reason = _t(MIGRATED_REASON)
            counts["paused"] += 1
        state = state_of("job", record, progress)
        _upsert(connection, "job", record, state, position, reason, now)
        _event(connection, task_id("job", record["id"]), "imported", "", state, {"from": "fond/travaux.json"}, now)
        counts["job"] += 1
    return counts


def rewrite_files(folder, connection: sqlite3.Connection) -> None:
    """After M-3 is committed: the files of 1.x say what the table says (the paused missions and jobs). Given the
    connection: a new database is still being opened by `store` when it runs."""
    from .storage import write_atomic

    for kind, name in (("mission", "missions.json"), ("job", "fond/travaux.json")):
        items = records(kind, connection)
        if items and (folder / name).exists():
            write_atomic(folder / name, json.dumps(items, ensure_ascii=False, indent=1))
