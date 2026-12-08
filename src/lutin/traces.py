"""The traces: the events of the conversations written to the store, under the level the person chose (ADR 0027, item 5).

- `metadonnees` (metadata), the default: the type, the time, the seq, the duration, numbers, yes/no, the names of the
  tools and states; every text becomes its length and every list its count. No message, file or command is stored.
- `contenu` (content), by choice: the events as sent, every text passed through the shared secrets detector
  (`secret_detector.redact`), kept `traces_jours` days, then brought back to metadata.
- `aucune` (off): nothing is written.

The memory log (`events.Log`) gives each event its seq and hands it here (`record`). The rows wait in a small buffer,
written at the end of a step (anything but a piece of text) or every `BATCH` rows: an answer streamed word by word does
not cost a write per word. A conversation keeps its last `BOUND` events. Nothing is written before migration M-2
(`schema_migrations`): the database of a person who did not agree stays that of 1.x.

The seq of a conversation goes on after what the store holds (`first_seq`), so that it is never reused, even after a
restart (ADR 0027, item 5b). A stored event that cannot be read any more comes back as a visible stand-in (`damaged`)
that keeps its place (`read`).
"""

from __future__ import annotations

import atexit
import json
import sqlite3
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path

from . import schema_migrations, secret_detector, stages, store
from . import app_context as _context

LEVELS = ("metadonnees", "contenu", "aucune")
DEFAULT_LEVEL = "metadonnees"
STORED_LEVEL = {"metadonnees": "metadata", "contenu": "content"}
# Events kept per conversation in the store.
BOUND = 5000
# Rows written together; an event that is not a piece of text writes the buffer at once.
BATCH = 200
STREAMED = ("texte", "reflexion")
# The fields of an event kept as words at the metadata level (short names, never the person's text).
WORDS = frozenset({"nom", "outil", "etat", "code", "statut", "categorie", "modele", "moteur", "niveau", "raison"})
WORD_MAX = 80
# How often the retention is applied (seconds), at most.
SWEEP_EVERY_S = 3600
# How long the level read from the settings is kept (seconds).
LEVEL_CACHE_S = 2.0

_LOCK = threading.Lock()
_BUFFER: list[tuple] = []
_STATE = {"swept": 0.0}


def level(settings: dict | None = None) -> str:
    """The level in force: the setting `traces`, one of LEVELS (anything else: the default). Without `settings`, the
    settings file is read at most once every LEVEL_CACHE_S seconds: an answer streams many events."""
    if settings is None:
        read_at, cached = _STATE.get("level", (None, None))
        if read_at is not None and time.monotonic() - read_at < LEVEL_CACHE_S:
            return cached
        from . import core as _m

        chosen = level(_m.settings())
        _STATE["level"] = (time.monotonic(), chosen)
        return chosen
    chosen = settings.get("traces", DEFAULT_LEVEL)
    return chosen if chosen in LEVELS else DEFAULT_LEVEL


def forget_level() -> None:
    """The setting changed: read it again at the next event."""
    _STATE.pop("level", None)


def metadata(value, key=None, depth=0):
    """`value` with every text replaced by its length and every list by its count (the names of WORDS kept, at the
    first level only)."""
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, str):
        if depth == 1 and key in WORDS and len(value) <= WORD_MAX and "\n" not in value:
            return value
        return {"chars": len(value)}
    if isinstance(value, (list, tuple)):
        return {"items": len(value)}
    if isinstance(value, dict):
        return {str(k): metadata(v, k, depth + 1) for k, v in value.items()}
    return {"kind": type(value).__name__}


def content(value):
    """`value` with every text passed through the secrets detector."""
    if isinstance(value, str):
        return secret_detector.redact(value)
    if isinstance(value, (list, tuple)):
        return [content(item) for item in value]
    if isinstance(value, dict):
        return {str(k): content(v) for k, v in value.items()}
    return value


def _payload(payload: dict, chosen: str) -> str:
    shaped = content(payload) if chosen == "contenu" else metadata(payload)
    return json.dumps(shaped, ensure_ascii=False, default=str)


def _ready() -> sqlite3.Connection | None:
    """The connection when the store has the events table (M-2), else None."""
    try:
        with store.LOCK:  # the flush runs in its own thread: the version is read under the lock, as every query
            connection = store.connection()
            return connection if schema_migrations.has("M-2", connection) else None
    except sqlite3.Error:
        return None


def record(envelope, settings: dict | None = None) -> None:
    """Keep one event (an `events.Envelope`) for the store, under the level in force. Never raises: a trace that
    cannot be written must not stop a turn."""
    try:
        chosen = level(settings)
        from . import storage

        if chosen == "aucune" or storage.is_temporary(envelope.conversation):  # a temporary chat leaves no trace
            return
        row = (
            envelope.id,
            envelope.conversation,
            envelope.seq,
            envelope.type,
            envelope.version,
            envelope.time,
            envelope.task,
            envelope.workspace,
            envelope.correlation,
            envelope.category,
            envelope.duration,
            STORED_LEVEL[chosen],
            _payload(envelope.payload, chosen),
        )
        with _LOCK:
            _BUFFER.append(row)
            full = len(_BUFFER) >= BATCH or envelope.type not in STREAMED
        if full:
            flush()
        if envelope.type == "fin":
            from . import otlp_export  # the export of the turn that just ended, when the person turned it on

            otlp_export.turn_ended(envelope.conversation, settings)
    except Exception as error:  # noqa: BLE001 — a trace never stops a turn
        _log(error)


def flush() -> int:
    """Write the buffer. Returns the number of rows written (0 before M-2: the buffer is dropped)."""
    with _LOCK:
        rows = _BUFFER[:]
        _BUFFER.clear()
    if not rows:
        return 0
    try:
        connection = _ready()
        if connection is None:
            return 0
        with store.LOCK:
            connection.execute("BEGIN IMMEDIATE")
            try:
                # a duplicate id or seq is refused: the first one stays (ADR 0027, item 5b)
                connection.executemany(
                    "INSERT OR IGNORE INTO events (id, conversation, seq, type, version, time, task, workspace,"
                    " correlation, category, duration, level, payload) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    rows,
                )
                for conversation in {row[1] for row in rows}:
                    connection.execute(
                        "DELETE FROM events WHERE conversation = ? AND seq <= (SELECT MAX(seq) FROM events WHERE"
                        " conversation = ?) - ?",
                        (conversation, conversation, BOUND),
                    )
                connection.execute("COMMIT")
            except BaseException:
                connection.execute("ROLLBACK")
                raise
        if time.monotonic() - _STATE["swept"] > SWEEP_EVERY_S:
            sweep()
        return len(rows)
    except Exception as error:  # noqa: BLE001
        _log(error)
        return 0


def first_seq(conversation: str) -> int:
    """The first seq of a conversation new to the memory log: after the last one the store holds (1: none)."""
    flush()
    connection = _ready()
    if connection is None:
        return 1
    with store.LOCK:
        found = connection.execute("SELECT MAX(seq) FROM events WHERE conversation = ?", (conversation,)).fetchone()[0]
    return (found or 0) + 1


def read(conversation: str) -> list[dict]:
    """The stored events of a conversation, in order: {id, type, seq, time, task, workspace, correlation, category,
    duration, level, payload}. A row whose payload no longer reads is a stand-in of type `damaged` at its place."""
    flush()
    connection = _ready()
    if connection is None:
        return []
    with store.LOCK:
        rows = connection.execute(
            "SELECT id, type, seq, time, task, workspace, correlation, category, duration, level, payload FROM events"
            " WHERE conversation = ? ORDER BY seq",
            (conversation,),
        ).fetchall()
    return [_decoded(row) for row in rows]


def _decoded(row) -> dict:
    """One stored row as an event; a payload that no longer reads is a `damaged` stand-in at its place."""
    event = {key: row[key] for key in row.keys() if key != "payload"}  # noqa: SIM118 (a Row iterates its values)
    event["stage"] = stages.of(row["type"])  # not stored: the type gives it (stages.py), a stand-in keeps its own
    try:
        event["payload"] = json.loads(row["payload"])
        if not isinstance(event["payload"], dict):
            raise ValueError("not an object")
    except ValueError:
        event.update(type="damaged", payload={"type": row["type"]})
    return event


# Rows read at most when every conversation is asked for (the metrics): 200,000 events is about 40 full conversations.
READ_ALL_MAX = 200_000
COLUMNS = "id, conversation, type, seq, time, task, workspace, correlation, category, duration, level, payload"


def _select(connection, conversation: str | None, since: str) -> list[dict]:
    """The events of one conversation, or of every conversation that has an event at or after `since` (an ISO time),
    each event with its `conversation`."""
    where, args = "", ()
    if conversation:
        where, args = " WHERE conversation = ?", (conversation,)
    elif since:
        where, args = " WHERE conversation IN (SELECT conversation FROM events WHERE time >= ?)", (since,)
    rows = connection.execute(
        f"SELECT {COLUMNS} FROM events{where} ORDER BY conversation, seq LIMIT {READ_ALL_MAX}", args
    ).fetchall()
    return [_decoded(row) for row in rows]


def read_all(since: str = "") -> list[dict]:
    """The stored events of every conversation (see `_select`), each with its `conversation`: for the metrics."""
    flush()
    connection = _ready()
    if connection is None:
        return []
    with store.LOCK:
        return _select(connection, None, since)


def read_database(path, conversation: str | None = None, since: str = "") -> list[dict]:
    """The stored events of one conversation (or of every conversation, each event then has its `conversation`), read
    from the database file opened read-only: for the commands, which must not open the store as the server does (that
    imports 0.x files). A database without the events table (before M-2), or that cannot be read: no events."""
    try:
        connection = sqlite3.connect(f"file:{Path(path).resolve().as_posix()}?mode=ro", uri=True, timeout=5)
    except sqlite3.Error:
        return []
    try:
        connection.row_factory = sqlite3.Row
        return _select(connection, conversation, since)
    except sqlite3.Error:
        return []
    finally:
        connection.close()


def forget(conversation: str) -> None:
    """Remove the events of a deleted conversation."""
    connection = _ready()
    if connection is None:
        return
    with store.LOCK:
        connection.execute("DELETE FROM events WHERE conversation = ?", (conversation,))


def sweep(settings: dict | None = None, now: datetime | None = None) -> dict:
    """The retention: the content of events older than `traces_jours` days becomes metadata; the events of a
    conversation deleted (by 1.x, which does not know this table) more than a day ago leave."""
    _STATE["swept"] = time.monotonic()
    connection = _ready()
    if connection is None:
        return {"reduced": 0, "orphans": 0}
    if settings is None:
        from . import core as _m

        settings = _m.settings()
    now = now or datetime.now()
    days = max(1, int(settings.get("traces_jours", 30) or 30))
    cutoff = (now - timedelta(days=days)).isoformat(timespec="milliseconds")
    day_ago = (now - timedelta(days=1)).isoformat(timespec="milliseconds")
    with store.LOCK:
        old = connection.execute(
            "SELECT id, payload FROM events WHERE level = 'content' AND time < ?", (cutoff,)
        ).fetchall()
        connection.execute("BEGIN IMMEDIATE")
        try:
            for ident, payload in old:
                try:
                    reduced = json.dumps(metadata(json.loads(payload)), ensure_ascii=False)
                except ValueError:
                    reduced = "{}"
                connection.execute("UPDATE events SET level = 'metadata', payload = ? WHERE id = ?", (reduced, ident))
            orphans = connection.execute(
                "DELETE FROM events WHERE time < ? AND conversation NOT IN (SELECT id FROM conversations)", (day_ago,)
            ).rowcount
            connection.execute("COMMIT")
        except BaseException:
            connection.execute("ROLLBACK")
            raise
    return {"reduced": len(old), "orphans": orphans}


def _log(error) -> None:
    try:
        from . import core as _m

        _m.log_event(f"Trace non écrite : {error!r}")
    except Exception:  # noqa: BLE001
        pass


atexit.register(flush)

# The state this module keeps, declared for a new context and its conformance test (ADR 0014, stage 3).
_context.register(__name__, _BUFFER)
_context.register(__name__, _STATE, initial=True)
