"""The vectors of the meaning search in the store (V2 P-7, ADR 0023, `TECH_WATCH.md`).

1.x kept one JSON file per conversation (`donnees/embeddings/<id>.json`): `{"modele": name, "v": {key: base64 of float32}}`.
After the data update M-5 the vectors live in one table, `vectors`, one row per passage: `source` says whose passage it
is (`conversation:<id>`, `memory`), `key` is the passage's digest (`embeddings._key`), `model` the embedding model (two
models' vectors cannot be compared: a change of model starts again, the old rows stay until removed). The JSON files are
read by M-5, never written or removed: a return to 1.x finds them as they were.

A vector is a cache: it can always be computed again from its text. Nothing here is the only copy of anything.
"""

from __future__ import annotations

import array
import base64
import json
import sqlite3
from pathlib import Path

FOLDER = "embeddings"  # in the data folder, the 1.x files


def create_tables(connection: sqlite3.Connection) -> None:
    connection.execute(
        "CREATE TABLE IF NOT EXISTS vectors (source TEXT NOT NULL, key TEXT NOT NULL, model TEXT NOT NULL,"
        " vector BLOB NOT NULL, PRIMARY KEY (source, key, model))"
    )


def legacy_files(folder: Path) -> list[str]:
    """The 1.x vector files (relative to the data folder), for M-5's backup."""
    found = folder / FOLDER
    return sorted(p.relative_to(folder).as_posix() for p in found.glob("*.json")) if found.is_dir() else []


def import_files(connection: sqlite3.Connection, folder: Path) -> dict:
    """The vectors of the 1.x files, inside M-5's transaction. A file that does not read, or a vector that does not
    decode, is skipped and counted: the meaning search computes it again when it needs it."""
    files = vectors = skipped = 0
    for name in legacy_files(folder):
        try:
            raw = json.loads((folder / name).read_text(encoding="utf-8"))
            model, found = str(raw["modele"]), raw["v"]
            if not isinstance(found, dict):
                raise TypeError(name)
        except (OSError, ValueError, KeyError, TypeError):
            skipped += 1
            continue
        files += 1
        source = "conversation:" + Path(name).stem
        for key, encoded in found.items():
            try:
                vector = base64.b64decode(encoded, validate=True)
                if not vector or len(vector) % 4:
                    raise ValueError(key)
            except (ValueError, TypeError):
                skipped += 1
                continue
            connection.execute(
                "INSERT OR REPLACE INTO vectors (source, key, model, vector) VALUES (?, ?, ?, ?)",
                (source, str(key), model, vector),
            )
            vectors += 1
    return {"vector_files": files, "vectors": vectors, "vectors_skipped": skipped}


def ready() -> bool:
    from . import schema_migrations

    return schema_migrations.has("M-5")


def load(source: str, model: str) -> dict:
    """{key: array of float32} of a source for one model."""
    from . import store

    with store.LOCK:  # one connection for every thread: a query at a time
        rows = (
            store.connection()
            .execute("SELECT key, vector FROM vectors WHERE source = ? AND model = ?", (source, model))
            .fetchall()
        )
    cache = {}
    for key, blob in rows:
        vector = array.array("f")
        vector.frombytes(blob)
        cache[key] = vector
    return cache


def _family(prefixes) -> tuple[str, list]:
    """The condition that keeps the sources that start with one of `prefixes`, and its values."""
    return " OR ".join("substr(source, 1, ?) = ?" for _ in prefixes), [v for p in prefixes for v in (len(p), p)]


def stamp(prefixes, model: str) -> tuple[int, int]:
    """What tells that the vectors of these families of sources changed."""
    from . import store

    condition, values = _family(prefixes)
    with store.LOCK:
        return tuple(
            store.connection()
            .execute(
                f"SELECT count(*), coalesce(max(rowid), 0) FROM vectors WHERE model = ? AND ({condition})",
                (model, *values),
            )
            .fetchone()
        )


def load_families(prefixes, model: str) -> dict:
    """{key: array of float32} of every source that starts with one of `prefixes`: the same text has the same vector,
    whatever its source."""
    from . import store

    condition, values = _family(prefixes)
    with store.LOCK:
        rows = (
            store.connection()
            .execute(f"SELECT key, vector FROM vectors WHERE model = ? AND ({condition})", (model, *values))
            .fetchall()
        )
    return {key: array.array("f", blob) for key, blob in rows}


def save(source: str, model: str, cache: dict, kept: set) -> None:
    """The vectors of these passages only: the rows of passages gone from the source are removed."""
    from . import store

    with store.LOCK:
        connection = store.connection()
        connection.execute("BEGIN IMMEDIATE")
        try:
            present = {
                key
                for (key,) in connection.execute(
                    "SELECT key FROM vectors WHERE source = ? AND model = ?", (source, model)
                )
            }
            gone = present - kept
            connection.executemany(
                "DELETE FROM vectors WHERE source = ? AND model = ? AND key = ?", [(source, model, key) for key in gone]
            )
            connection.executemany(
                "INSERT OR REPLACE INTO vectors (source, key, model, vector) VALUES (?, ?, ?, ?)",
                [(source, key, model, cache[key].tobytes()) for key in kept - present if key in cache],
            )
            connection.execute("COMMIT")
        except BaseException:
            connection.execute("ROLLBACK")
            raise


def keys(source: str, model: str) -> set[str]:
    """The passages of a source that have a vector of this model."""
    from . import store

    with store.LOCK:
        rows = store.connection().execute("SELECT key FROM vectors WHERE source = ? AND model = ?", (source, model))
        return {key for (key,) in rows.fetchall()}


def add(source: str, model: str, vectors: dict) -> None:
    """Add these vectors ({key: array of float32}) and leave the others of the source as they are."""
    _each(
        "INSERT OR REPLACE INTO vectors (source, key, model, vector) VALUES (?, ?, ?, ?)",
        [(source, key, model, vector.tobytes()) for key, vector in vectors.items()],
    )


def drop(source: str, model: str, gone: set) -> None:
    """Remove the vectors of these passages."""
    _each(
        "DELETE FROM vectors WHERE source = ? AND model = ? AND key = ?", [(source, model, key) for key in sorted(gone)]
    )


def _each(statement: str, rows: list) -> None:
    """One statement for each row, all or none."""
    from . import store

    with store.LOCK:
        connection = store.connection()
        connection.execute("BEGIN IMMEDIATE")
        try:
            connection.executemany(statement, rows)
            connection.execute("COMMIT")
        except BaseException:
            connection.execute("ROLLBACK")
            raise


def remove(source: str) -> None:
    from . import store

    with store.LOCK:
        store.connection().execute("DELETE FROM vectors WHERE source = ?", (source,))


def conversation_sources() -> set[str]:
    """The conversation ids that have vectors."""
    from . import store

    with store.LOCK:
        rows = (
            store.connection()
            .execute("SELECT DISTINCT source FROM vectors WHERE source LIKE 'conversation:%'")
            .fetchall()
        )
    return {source[len("conversation:") :] for (source,) in rows}
