"""The tables of the project map (2.2, ADR 0036), added by the data update M-7 (`schema_migrations`).

Everything here is **derived data**: it is computed from the conversations and from the files of a project's folder,
which are never changed, and it can be deleted and computed again at any time. Nothing here is the only copy of anything.

- `map_nodes`: the tree of summaries (step 2 of `docs/v2/PLAN_2_2.md` §3.6). Created empty by M-7 so that the tree does
  not need a data update of its own: id, project, level (part, conversation, topic, project), parent, title, summary,
  `source_ids` (JSON: message ranges or file ranges), the hash of its sources, the model and prompt version that wrote
  it, and when.
- `map_sources`: one row per file of a project's folder that the indexer looked at: its path in the folder, size, mtime
  (nanoseconds), SHA-256, what was done with it (`status`) and how many chunks it gave. A file that is skipped (too
  big, binary, holds a secret) keeps its row too, so that it is not read again while it does not change.
- `map_chunks`: the passages of the indexed files, with their first and last line, for the recall (`rappeler`) and,
  later, `lire_source`.
- `map_chunks_words`: an FTS5 index of the chunks by words (accents ignored), external content: rebuildable from
  `map_chunks`.
- `map_chunks_trigram`: an FTS5 index by trigrams (SQLite 3.34 or later), which finds part of an identifier
  (`read_conf` in `read_config_file`). Absent when SQLite has no trigram tokenizer: the word index answers alone.

Without FTS5 at all (a Python built without it) neither index exists and the search scans `map_chunks`. The indexes
are written by hand, never by triggers: a Python that cannot open them must still be able to write the chunks.
"""

from __future__ import annotations

import sqlite3

WORDS = "map_chunks_words"
TRIGRAM = "map_chunks_trigram"

# What the indexer did with a file (`map_sources.status`).
INDEXED, TOO_BIG, BINARY, SECRET, UNREADABLE = "indexed", "too_big", "binary", "secret", "unreadable"
STATUSES = (INDEXED, TOO_BIG, BINARY, SECRET, UNREADABLE)


def create_tables(connection: sqlite3.Connection) -> None:
    """The map tables, inside the caller's transaction (M-7)."""
    connection.execute(
        "CREATE TABLE IF NOT EXISTS map_nodes (id TEXT PRIMARY KEY, project TEXT NOT NULL, level TEXT NOT NULL,"
        " parent TEXT NOT NULL DEFAULT '', title TEXT NOT NULL DEFAULT '', summary TEXT NOT NULL DEFAULT '',"
        " source_ids TEXT NOT NULL DEFAULT '[]', source_hash TEXT NOT NULL DEFAULT '', model TEXT NOT NULL DEFAULT '',"
        " prompt_version INTEGER NOT NULL DEFAULT 0, updated TEXT NOT NULL)"
    )
    connection.execute("CREATE INDEX IF NOT EXISTS map_nodes_by_parent ON map_nodes (project, parent)")
    connection.execute(
        "CREATE TABLE IF NOT EXISTS map_sources (project TEXT NOT NULL, path TEXT NOT NULL, size INTEGER NOT NULL,"
        " mtime_ns INTEGER NOT NULL, hash TEXT NOT NULL, status TEXT NOT NULL, chunks INTEGER NOT NULL DEFAULT 0,"
        " indexed TEXT NOT NULL, PRIMARY KEY (project, path))"
    )
    connection.execute(
        "CREATE TABLE IF NOT EXISTS map_chunks (id INTEGER PRIMARY KEY, project TEXT NOT NULL, path TEXT NOT NULL,"
        " first_line INTEGER NOT NULL, last_line INTEGER NOT NULL, title TEXT NOT NULL DEFAULT '', text TEXT NOT NULL)"
    )
    connection.execute("CREATE INDEX IF NOT EXISTS map_chunks_by_source ON map_chunks (project, path)")
    try:
        connection.execute(
            f"CREATE VIRTUAL TABLE IF NOT EXISTS {WORDS} USING fts5(title, text, content='map_chunks',"
            " content_rowid='id', tokenize='unicode61 remove_diacritics 2')"
        )
    except sqlite3.OperationalError:
        return  # a Python built without FTS5: the search scans map_chunks
    if sqlite3.sqlite_version_info >= (3, 34, 0):
        try:
            connection.execute(
                f"CREATE VIRTUAL TABLE IF NOT EXISTS {TRIGRAM} USING fts5(text, content='map_chunks',"
                " content_rowid='id', tokenize='trigram')"
            )
        except sqlite3.OperationalError:
            pass  # no trigram tokenizer in this SQLite: the word index answers alone


def indexes(connection: sqlite3.Connection) -> set:
    """The FTS5 indexes of the chunks that exist in this database and that this Python can open."""
    found = set()
    for name in (WORDS, TRIGRAM):
        if connection.execute("SELECT 1 FROM sqlite_master WHERE name = ?", (name,)).fetchone() is None:
            continue
        try:
            connection.execute(f"SELECT rowid FROM {name} LIMIT 0").fetchall()
        except sqlite3.OperationalError:  # made by a Python with FTS5, opened by one without
            continue
        found.add(name)
    return found


def ready() -> bool:
    """True once the data update M-7 is done on the database in use."""
    from . import schema_migrations

    return schema_migrations.has("M-7")
