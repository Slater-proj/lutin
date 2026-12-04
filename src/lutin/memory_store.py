"""Durable memory in the store (ADR 0023): the current value of each memory, every change as a version, a word index.

Tables (added by the migration M-4, `schema_migrations`):

- `memories`: id, scope (user, project, agent, shared), project, kind (fact, preference, decision, lesson, procedure,
  reference), text, status, confidence, importance, valid_until, last_used, owner, created, updated, version.
- `memory_versions`: memory, version, before and after (JSON of the memory's fields, null for a creation), author
  (user, model, agent, import), source (a conversation, a mission, « MEMOIRE.md », a proposal), reason, time.
- `memories_fts`: an FTS5 index of the text, rebuildable from `memories` and never the only copy (absent when Python was
  built without FTS5: search then scans the table).

A text that holds a secret is refused (the detector of the traces, `secret_detector`): a memory may name a secret id,
never contain one.
"""

from __future__ import annotations

import json
import secrets
import sqlite3
from datetime import datetime

from . import secret_detector

SCOPES = ("user", "project", "agent", "shared")
KINDS = ("fact", "preference", "decision", "lesson", "procedure", "reference")
AUTHORS = ("user", "model", "agent", "import")
SNAPSHOT = ("text", "kind", "scope", "project", "status", "importance")


def create_tables(connection: sqlite3.Connection) -> None:
    """The memory tables, inside the caller's transaction (M-4)."""
    connection.execute(
        "CREATE TABLE IF NOT EXISTS memories (id TEXT PRIMARY KEY, scope TEXT NOT NULL, project TEXT NOT NULL DEFAULT '',"
        " kind TEXT NOT NULL, text TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'active',"
        " confidence REAL NOT NULL DEFAULT 1.0, importance INTEGER NOT NULL DEFAULT 0,"
        " valid_until TEXT NOT NULL DEFAULT '', last_used TEXT NOT NULL DEFAULT '', owner TEXT NOT NULL DEFAULT '',"
        " created TEXT NOT NULL, updated TEXT NOT NULL, version INTEGER NOT NULL)"
    )
    connection.execute("CREATE INDEX IF NOT EXISTS memories_by_scope ON memories (scope, project, status)")
    connection.execute(
        "CREATE TABLE IF NOT EXISTS memory_versions (memory TEXT NOT NULL, version INTEGER NOT NULL, before TEXT,"
        " after TEXT, author TEXT NOT NULL, source TEXT NOT NULL DEFAULT '', reason TEXT NOT NULL DEFAULT '',"
        " time TEXT NOT NULL, PRIMARY KEY (memory, version))"
    )
    try:
        connection.execute(
            "CREATE VIRTUAL TABLE IF NOT EXISTS memories_fts USING fts5(text, content='memories', content_rowid='rowid',"
            " tokenize='unicode61 remove_diacritics 2')"
        )
    except sqlite3.OperationalError:
        pass  # a Python built without FTS5: the search scans the table


def has_index(connection: sqlite3.Connection) -> bool:
    return connection.execute("SELECT 1 FROM sqlite_master WHERE name = 'memories_fts'").fetchone() is not None


def _snapshot(fields: dict) -> str:
    return json.dumps({key: fields[key] for key in SNAPSHOT}, ensure_ascii=False)


def insert(connection: sqlite3.Connection, fields: dict, author: str, source: str, reason: str, now: str) -> str:
    """A new memory and its first version, inside the caller's transaction. Returns its id. The text is checked by
    the caller (`secret_detector`)."""
    ident = secrets.token_hex(8)
    fields = dict(fields, id=ident, version=1)
    connection.execute(
        "INSERT INTO memories (id, scope, project, kind, text, status, importance, created, updated, version)"
        " VALUES (:id, :scope, :project, :kind, :text, :status, :importance, :created, :updated, :version)",
        fields,
    )
    connection.execute(
        "INSERT INTO memory_versions (memory, version, before, after, author, source, reason, time)"
        " VALUES (?, 1, NULL, ?, ?, ?, ?, ?)",
        (ident, _snapshot(fields), author, source, reason, now),
    )
    if has_index(connection):
        connection.execute(
            "INSERT INTO memories_fts (rowid, text) SELECT rowid, text FROM memories WHERE id = ?", (ident,)
        )
    return ident


def import_notes(connection: sqlite3.Connection, notes: list[dict]) -> dict:
    """M-4: each note line of MEMOIRE.md (`storage.list_notes`) becomes a memory of the user scope, kind fact, author
    « import », with its date. A note that holds a secret is not copied (it stays in MEMOIRE.md and in the backup of
    the migration) and is counted."""
    now = datetime.now().isoformat(timespec="seconds")
    imported = skipped = 0
    for note in notes:
        text = " ".join(str(note.get("texte", "")).split())
        if not text:
            continue
        if secret_detector.contains(text):
            skipped += 1
            continue
        day = note.get("date") or now[:10]
        insert(
            connection,
            {
                "scope": "user",
                "project": "",
                "kind": "fact",
                "text": text,
                "status": "active",
                "importance": 0,
                "created": day,
                "updated": day,
            },
            "import",
            "MEMOIRE.md",
            "",
            now,
        )
        imported += 1
    return {"memories": imported, "secrets_skipped": skipped}
