"""What `recall` cut and counted, kept from one start to the next (3.0, M-11 built without a migration).

Reading the conversations again and counting their words is most of the first recall after a start: 2 s for 300
conversations, 7 s for 2,000. This keeps the result, one row per document or conversation, in a file of its own.

- **Derived data only**, in `recall_cache.db` and not in `lutin.db`: no data update, nothing in the backups, and the file
  can be deleted at any time. 2.2 ignores it.
- **The index is the same with or without it**: a row serves only under the signature it was cut from, and only for the
  version of the program that cut it.
- **It never stops a recall**: a file that is locked, damaged or on a disk that is full is left aside.
- A deleted conversation leaves it at once, and its text is overwritten in the file (`secure_delete`)."""

from __future__ import annotations

import collections
import contextlib
import json
import sqlite3
import zlib
from pathlib import Path

from .core_proxy import lazy_core as _m  # core imports `recall` back: see core_proxy

FILE = "recall_cache.db"
FORMAT = 1  # of a row
CUTTERS = ("recall.py", "provenance.py", "archive.py", "text_extraction.py")  # what decides of the pieces of a text
CONVERSATION = "conversation:"


def path() -> Path:
    return _m.DATA / FILE


def rules() -> str:
    """What a row depends on besides its source: the version of the program and, run from its sources, their dates."""
    from . import __version__

    dates = []
    for name in CUTTERS:
        with contextlib.suppress(OSError):
            dates.append((Path(__file__).parent / name).stat().st_mtime_ns)
    return json.dumps([FORMAT, __version__, dates])


def _open() -> sqlite3.Connection:
    connection = sqlite3.connect(str(path()), timeout=2, isolation_level=None)
    try:
        connection.execute("PRAGMA secure_delete=ON")
        connection.execute(
            "CREATE TABLE IF NOT EXISTS pieces (folder TEXT NOT NULL, source TEXT NOT NULL, signature TEXT NOT NULL,"
            " rules TEXT NOT NULL, content BLOB NOT NULL, PRIMARY KEY (folder, source)) WITHOUT ROWID"
        )
    except BaseException:
        connection.close()  # Windows: an open file cannot be removed
        raise
    return connection


def _use(work, otherwise=None):
    """`work(connection)` on the file opened for this once, or `otherwise`: nothing that goes wrong with it leaves here."""
    try:
        with contextlib.closing(_open()) as connection:
            return work(connection)
    except sqlite3.OperationalError as error:  # locked, full, read-only: it serves another time
        _m.log_event(f"recall cache left aside: {error}")
    except (sqlite3.DatabaseError, OSError) as error:
        _m.log_event(f"recall cache removed, it does not read: {error}")
        with contextlib.suppress(OSError):
            path().unlink(missing_ok=True)
    return otherwise


def _folder(source: str, folder) -> str:
    """A conversation is the same from every work folder; a document is named after the one it is read from."""
    return "" if source.startswith(CONVERSATION) else str(folder)


def _signature(signature) -> str:
    return json.dumps(signature)


def _packed(pieces: list) -> bytes:
    return zlib.compress(json.dumps(pieces).encode("ascii"), 1)


def _unpacked(content: bytes) -> list:
    pieces = json.loads(zlib.decompress(content))
    for piece in pieces:
        piece["tf"] = collections.Counter(piece["tf"])
    return pieces


def load(wanted: dict, folder) -> dict:
    """{source: pieces} of those of `wanted` ({source: signature}) kept under that very signature."""
    if not wanted or not path().is_file():
        return {}
    current = rules()

    def read(connection):
        found = {}
        rows = connection.execute(
            "SELECT source, signature, content FROM pieces WHERE folder IN ('', ?) AND rules = ?",
            (str(folder), current),
        )
        for source, signature, content in rows:
            if source in wanted and signature == _signature(wanted[source]):
                with contextlib.suppress(ValueError, KeyError, TypeError, zlib.error):  # a damaged row is cut again
                    found[source] = _unpacked(content)
        return found

    return _use(read, {})


def save(cut: dict, folder, present) -> None:
    """Keep `cut` ({source: (signature, pieces)}), and forget the sources of this folder, and the conversations, that are
    no longer in `present`."""
    if not cut and not path().is_file():
        return
    current = rules()

    def write(connection):
        kept = connection.execute("SELECT folder, source FROM pieces WHERE folder IN ('', ?)", (str(folder),))
        gone = [row for row in kept.fetchall() if row[1] not in present]
        if not cut and not gone:
            return
        connection.execute("BEGIN IMMEDIATE")  # closed without COMMIT, nothing of it stays
        connection.executemany("DELETE FROM pieces WHERE folder = ? AND source = ?", gone)
        connection.executemany(
            "INSERT OR REPLACE INTO pieces (folder, source, signature, rules, content) VALUES (?, ?, ?, ?, ?)",
            (
                (_folder(source, folder), source, _signature(signature), current, _packed(pieces))
                for source, (signature, pieces) in cut.items()
            ),
        )
        connection.execute("COMMIT")

    _use(write)


def forget_conversation(ident: str) -> None:
    """A deleted conversation leaves nothing here."""
    if path().is_file():
        _use(
            lambda connection: connection.execute(
                "DELETE FROM pieces WHERE folder = '' AND source = ?", (CONVERSATION + str(ident),)
            )
        )
