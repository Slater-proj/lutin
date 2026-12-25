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

import hashlib
import json
import re
import secrets
import sqlite3
from datetime import datetime

from . import memory_metadata, secret_detector
from .i18n import t as _t

SCOPES = memory_metadata.SCOPES
KINDS = memory_metadata.KINDS
AUTHORS = memory_metadata.AUTHORS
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
    the caller (`secret_detector`); the provenance (author, source) and the metadata are checked here
    (`memory_metadata`, MEMORY-005): a memory without provenance is refused."""
    memory_metadata.require_provenance(author, source)
    ident = secrets.token_hex(8)
    fields = dict(fields, id=ident, version=1)
    fields["confidence"], fields["importance"] = memory_metadata.generated_values(
        author, fields.get("confidence"), fields.get("importance")
    )
    for name, default in (("valid_until", ""), ("last_used", ""), ("owner", "")):
        fields.setdefault(name, default)
    memory_metadata.validate({key: fields[key] for key in memory_metadata.SCHEMA if key in fields})
    connection.execute(
        "INSERT INTO memories (id, scope, project, kind, text, status, confidence, importance, valid_until, last_used,"
        " owner, created, updated, version) VALUES (:id, :scope, :project, :kind, :text, :status, :confidence,"
        " :importance, :valid_until, :last_used, :owner, :created, :updated, :version)",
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


# ---------------------------------------------------------------------------------------------- the one writer (P-2)
# Everything below writes the memory: nothing else in the code may (tests/test_memory_store.py reads the sources). A
# change is one transaction (the value, its version, its index entry), then MEMOIRE.md is written again as the export of
# the user scope, so that 1.x, the prompt and the person still read current notes in the file.

EXPORTED = 40  # the notes listed in MEMOIRE.md: the most recent (1.x kept the last 40 lines; the store keeps them all)
TEXT_MAX = 600  # a note added in the page or by the model
WRITTEN_MAX = 100_000  # one the person wrote in the file: theirs, kept whole


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _clean(text, limit: int = TEXT_MAX) -> str:
    text = " ".join(str(text or "").split())
    if not text:
        raise ValueError(_t("Note vide."))
    if len(text) > limit:  # never cut without a word
        raise ValueError(
            _t("Note trop longue ({} caractères, {} au maximum) : résume-la, ou fais-en plusieurs.").format(
                len(text), limit
            )
        )
    if secret_detector.contains(text):
        raise ValueError(
            _t(
                "Cette note contient ce qui ressemble à une clé ou à un mot de passe : elle n'est pas gardée. Garde le secret là où il sert (la clé d'un connecteur, d'un add-on ou de la recherche web) et note seulement son nom."
            )
        )
    return text


def _check(author: str, scope: str, kind: str) -> None:
    if author not in AUTHORS or scope not in SCOPES or kind not in KINDS:
        raise ValueError(_t("Auteur, portée ou genre de mémoire inconnu."))


def _as_dict(cursor: sqlite3.Cursor, row) -> dict | None:
    return dict(zip([column[0] for column in cursor.description], row, strict=True)) if row else None


def _row(connection: sqlite3.Connection, ident: str) -> dict | None:
    cursor = connection.execute("SELECT * FROM memories WHERE id = ?", (ident,))
    return _as_dict(cursor, cursor.fetchone())


def _transaction(work):
    from . import store

    with store.LOCK:
        connection = store.connection()
        connection.execute("BEGIN IMMEDIATE")
        try:
            result = work(connection)
            connection.execute("COMMIT")
        except BaseException:
            connection.execute("ROLLBACK")
            raise
    return result


def _same(text: str) -> str:
    return " ".join(text.split()).lower()


def _add(text, author, scope, project, kind, source, reason, created, extra=None, limit: int = TEXT_MAX) -> str:
    _check(author, scope, kind)
    memory_metadata.require_provenance(author, source)
    text = _clean(text, limit)

    def work(connection):
        for ident, existing in connection.execute(
            "SELECT id, text FROM memories WHERE scope = ? AND project = ? AND status = 'active'", (scope, project)
        ):
            if _same(existing) == _same(text):
                return ident
        now = _now()
        fields = {
            "scope": scope,
            "project": project,
            "kind": kind,
            "text": text,
            "status": "active",
            "importance": 0,
            "created": created or now,
            "updated": now,
            **(extra or {}),
        }
        return insert(connection, fields, author, source, reason, now)

    return _transaction(work)


def add(
    text,
    *,
    author: str,
    scope: str = "user",
    project: str = "",
    kind: str = "fact",
    source: str = "",
    reason: str = "",
    created: str = "",
    confidence: float | None = None,
    importance: int | None = None,
    valid_until: str = "",
    owner: str = "",
) -> dict:
    """A new memory (or the active one that already says the same, in the same scope), with its first version. Raises
    ValueError for an empty text, a secret, an unknown author, scope or kind, a source that is missing (a memory has a
    provenance, MEMORY-005) or metadata the schema refuses. The confidence and the importance a model or an agent gives
    are never kept as exact (`memory_metadata.generated_values`)."""
    from . import store

    extra = {"valid_until": valid_until, "owner": owner}
    extra.update({k: v for k, v in (("confidence", confidence), ("importance", importance)) if v is not None})
    with store.LOCK:  # MEMOIRE.md is read, then written again: nobody reads it as the person's edit in between
        absorb()
        ident = _add(text, author, scope, project, kind, source, reason, created, extra)
        export_user()
        return get(ident)


def _update(connection: sqlite3.Connection, ident: str, changes: dict, author: str, source: str, reason: str) -> None:
    row = _row(connection, ident)
    if row is None:
        raise LookupError(_t("Mémoire introuvable."))
    after = dict(row, **{key: value for key, value in changes.items() if value is not None})
    if _snapshot(after) == _snapshot(row):
        return
    now = _now()
    version = row["version"] + 1
    connection.execute(
        "UPDATE memories SET scope = ?, project = ?, kind = ?, text = ?, status = ?, importance = ?, updated = ?,"
        " version = ? WHERE id = ?",
        (
            after["scope"],
            after["project"],
            after["kind"],
            after["text"],
            after["status"],
            after["importance"],
            now,
            version,
            ident,
        ),
    )
    connection.execute(
        "INSERT INTO memory_versions (memory, version, before, after, author, source, reason, time)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (ident, version, _snapshot(row), _snapshot(after), author, source, reason, now),
    )
    if has_index(connection) and after["text"] != row["text"]:
        (rowid,) = connection.execute("SELECT rowid FROM memories WHERE id = ?", (ident,)).fetchone()
        connection.execute(
            "INSERT INTO memories_fts (memories_fts, rowid, text) VALUES ('delete', ?, ?)", (rowid, row["text"])
        )
        connection.execute("INSERT INTO memories_fts (rowid, text) VALUES (?, ?)", (rowid, after["text"]))


def _change(ident: str, author: str, changes: dict, source: str, reason: str) -> None:
    current = get(ident)
    if current is None:
        raise LookupError(_t("Mémoire introuvable."))
    _check(author, changes.get("scope") or current["scope"], changes.get("kind") or current["kind"])
    if changes.get("status") not in (None, "active", "deleted"):
        raise ValueError(_t("Auteur, portée ou genre de mémoire inconnu."))
    if changes.get("text") is not None:
        changes = dict(changes, text=_clean(changes["text"], WRITTEN_MAX if author == "user" else TEXT_MAX))
    _transaction(lambda connection: _update(connection, ident, changes, author, source, reason))


def change(
    ident: str,
    *,
    author: str,
    text=None,
    kind: str | None = None,
    scope: str | None = None,
    project: str | None = None,
    status: str | None = None,
    source: str = "",
    reason: str = "",
) -> dict:
    """A new version of one memory. Only what is given changes; nothing changed writes no version."""
    from . import store

    changes = {"text": text, "kind": kind, "scope": scope, "project": project, "status": status}
    with store.LOCK:  # as in `add`
        absorb()
        _change(ident, author, changes, source, reason)
        export_user()
        return get(ident)


def forget(ident: str, *, author: str, source: str = "", reason: str = "") -> dict:
    """The memory leaves the context and the export; its history stays, and `restore` brings it back."""
    return change(ident, author=author, status="deleted", source=source, reason=reason)


def restore(ident: str, version: int, *, author: str, source: str = "", reason: str = "") -> dict:
    """A new version equal to the state right after `version` (the history is never rewritten)."""
    found = get_version(ident, version)
    if found is None:
        raise LookupError(_t("Version introuvable."))
    state = found["after"]
    return change(
        ident,
        author=author,
        text=state["text"],
        kind=state["kind"],
        scope=state["scope"],
        project=state["project"],
        status=state["status"],
        source=source,
        reason=reason or _t("retour à la version {}").format(version),
    )


COLUMNS = (
    "id",
    "scope",
    "project",
    "kind",
    "text",
    "status",
    "confidence",
    "importance",
    "valid_until",
    "last_used",
    "owner",
    "created",
    "updated",
    "version",
)
VERSION_COLUMNS = ("memory", "version", "before", "after", "author", "source", "reason", "time")


def scopes_in_use() -> list[tuple[str, str]]:
    """Every (scope, project) that holds a memory, forgotten ones included."""
    from . import store

    absorb()
    with store.LOCK:
        rows = store.connection().execute("SELECT DISTINCT scope, project FROM memories ORDER BY scope, project")
        return [tuple(row) for row in rows.fetchall()]


def import_records(memories: list[dict], versions: list[dict]) -> int:
    """Memories of a bundle (`memory_portability`) with their versions, as they were written, in one transaction. Only
    ids this store does not have: an id that exists makes the whole call fail and nothing is written (never an
    overwrite). The caller checked them (secrets, provenance, history). Returns how many memories came in."""
    from . import store

    def work(connection):
        for row in memories:
            connection.execute(
                "INSERT INTO memories ({}) VALUES ({})".format(", ".join(COLUMNS), ", ".join(":" + c for c in COLUMNS)),
                {column: row[column] for column in COLUMNS},
            )
            if has_index(connection):
                connection.execute(
                    "INSERT INTO memories_fts (rowid, text) SELECT rowid, text FROM memories WHERE id = ?", (row["id"],)
                )
        for version in versions:
            connection.execute(
                "INSERT INTO memory_versions ({}) VALUES ({})".format(
                    ", ".join(VERSION_COLUMNS), ", ".join(":" + c for c in VERSION_COLUMNS)
                ),
                {column: version[column] for column in VERSION_COLUMNS},
            )
        return len(memories)

    with store.LOCK:  # as in `add`
        absorb()
        done = _transaction(work)
        export_user()
    return done


def touch(idents: list[str]) -> None:
    """Records today as the last use of these memories (a note the model recalled). It is a usage statistic, not a change
    of the memory: no version, and nothing written when the day is the same."""
    today = datetime.now().strftime("%Y-%m-%d")

    def work(connection):
        for ident in idents:
            connection.execute(
                "UPDATE memories SET last_used = ? WHERE id = ? AND last_used != ?", (today, ident, today)
            )

    if idents:
        _transaction(work)


def purge(ident: str) -> None:
    """Delete for real (a secret written by mistake, a request of the person): the memory, its versions and its index
    entry, then VACUUM so that the text is not left in the free pages of the file. Cannot be undone."""
    from . import store

    def work(connection):
        row = _row(connection, ident)
        if row is None:
            raise LookupError(_t("Mémoire introuvable."))
        if has_index(connection):
            (rowid,) = connection.execute("SELECT rowid FROM memories WHERE id = ?", (ident,)).fetchone()
            connection.execute(
                "INSERT INTO memories_fts (memories_fts, rowid, text) VALUES ('delete', ?, ?)", (rowid, row["text"])
            )
        connection.execute("DELETE FROM memory_versions WHERE memory = ?", (ident,))
        connection.execute("DELETE FROM memories WHERE id = ?", (ident,))

    with store.LOCK:
        absorb()
        connection = store.connection()
        connection.execute("PRAGMA secure_delete = ON")
        try:
            _transaction(work)
            if has_index(connection):
                connection.execute("INSERT INTO memories_fts (memories_fts) VALUES ('optimize')")
            connection.execute("VACUUM")
            connection.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        finally:
            connection.execute("PRAGMA secure_delete = OFF")
        export_user()


def get(ident: str) -> dict | None:
    from . import store

    with store.LOCK:  # one connection for every thread: a query at a time
        return _row(store.connection(), ident)


def listing(scope: str = "user", project: str = "", status: str = "active") -> list[dict]:
    """The memories of a scope, oldest first."""
    from . import store

    with store.LOCK:
        cursor = store.connection().execute(
            "SELECT * FROM memories WHERE scope = ? AND project = ? AND status = ? ORDER BY created, rowid",
            (scope, project, status),
        )
        return [_as_dict(cursor, row) for row in cursor.fetchall()]


def listing_all(status: str = "active") -> list[dict]:
    """The memories of every scope and every project, oldest first (the memory centre shows them together)."""
    from . import store

    with store.LOCK:
        cursor = store.connection().execute(
            "SELECT * FROM memories WHERE status = ? ORDER BY created, rowid",
            (status,),
        )
        return [_as_dict(cursor, row) for row in cursor.fetchall()]


def every_active() -> list[dict]:
    """The active memories of every scope, oldest first (the meaning search turns them into vectors)."""
    from . import store

    cursor = store.connection().execute("SELECT * FROM memories WHERE status = 'active' ORDER BY created, rowid")
    return [_as_dict(cursor, row) for row in cursor.fetchall()]


def history(ident: str) -> list[dict]:
    """Every version of one memory, the first first; `before` and `after` are the fields (`before` null at creation)."""
    from . import store

    with store.LOCK:
        cursor = store.connection().execute(
            "SELECT version, before, after, author, source, reason, time FROM memory_versions WHERE memory = ?"
            " ORDER BY version",
            (ident,),
        )
        rows = [_as_dict(cursor, row) for row in cursor.fetchall()]
    out = []
    for item in rows:
        item["before"] = json.loads(item["before"]) if item["before"] else None
        item["after"] = json.loads(item["after"]) if item["after"] else None
        out.append(item)
    return out


def get_version(ident: str, version: int) -> dict | None:
    return next((item for item in history(ident) if item["version"] == version), None)


def search(words: str, scope: str | None = None, limit: int = 20, status: str = "active") -> list[dict]:
    """The memories in `status` (active, or deleted: the forgotten ones) that hold any of `words` (accents ignored), the
    best first. Without the index (a Python built without FTS5): a scan of the table."""
    from . import store

    with store.LOCK:  # one connection for every thread: a query at a time
        connection = store.connection()
        terms = re.findall(r"\w+", str(words or ""))
        if not terms:
            return []
        where, args = "m.status = ?", [status]
        if scope:
            where, args = where + " AND m.scope = ?", [*args, scope]
        if has_index(connection):
            query = " OR ".join('"{}"'.format(term.replace('"', "")) for term in terms)
            cursor = connection.execute(
                "SELECT m.* FROM memories_fts f JOIN memories m ON m.rowid = f.rowid WHERE memories_fts MATCH ? AND "
                + where
                + " ORDER BY bm25(memories_fts) LIMIT ?",
                [query, *args, limit],
            )
        else:
            likes = " OR ".join("m.text LIKE ?" for _ in terms)
            cursor = connection.execute(
                "SELECT m.* FROM memories m WHERE (" + likes + ") AND " + where + " ORDER BY m.updated DESC LIMIT ?",
                ["%" + term + "%" for term in terms] + args + [limit],
            )
        return [_as_dict(cursor, row) for row in cursor.fetchall()]


def rebuild_index() -> None:
    """The word index made again from the table (it is never the only copy)."""
    from . import store

    with store.LOCK:
        connection = store.connection()
        if has_index(connection):
            connection.execute("INSERT INTO memories_fts (memories_fts) VALUES ('rebuild')")


# ------------------------------------------------------------------------------------------------ MEMOIRE.md, the export
def note_line(memory: dict) -> str:
    """How a memory is written in the notes section of MEMOIRE.md (the line 1.x reads)."""
    return "- {} : {}".format(memory["created"][:10], memory["text"])


# What the last export wrote: a row of the table `migrations` (the only key and value place every version of the database
# has), {"sha256": of the text, "shown": the ids it lists}. The file still holding that text was not touched outside Lutin,
# however far the store is ahead of it (a stop between the commit and the export): nothing is read from it then.
EXPORT_ROW = "export-MEMOIRE.md"


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", "surrogatepass")).hexdigest()


def _last_export() -> dict | None:
    from . import store

    row = store.connection().execute("SELECT report FROM migrations WHERE name = ?", (EXPORT_ROW,)).fetchone()
    return json.loads(row[0]) if row else None


def _remember_export(text: str, shown: list[dict]) -> None:
    from . import store

    report = {"sha256": _digest(text), "shown": [memory["id"] for memory in shown]}
    if report != _last_export():
        store.connection().execute(
            "INSERT OR REPLACE INTO migrations (name, done_at, report) VALUES (?, ?, ?)",
            (EXPORT_ROW, _now(), json.dumps(report)),
        )


def export_user() -> None:
    """MEMOIRE.md again: what the person wrote before and after the notes section as they left it, and in it the most
    recent memories of the user scope. Not created while there is nothing to write. A file that cannot be read or
    written now is left as it is: the memories are in the store, and the next change exports them."""
    from . import storage
    from .core_proxy import lazy_core as _m

    try:
        _export(storage.read_memory_file("MEMOIRE.md"))
    except OSError as error:
        _m.log_event(f"MEMOIRE.md n'a pas pu être mis à jour, les notes sont dans la base : {error!r}")


def _export(text: str) -> None:
    """The export, with what the person wrote taken from `text`."""
    from . import storage, store
    from .core_proxy import lazy_core as _m

    with store.LOCK:
        shown = listing("user")[-EXPORTED:]
        head, marker, _, after = storage.split_notes(text)
        if not shown and not marker:  # nothing to list and no notes section: the file is what the person wrote, alone
            if text != storage.read_memory_file("MEMOIRE.md"):
                storage.write_atomic(_m.MEMORY / "MEMOIRE.md", text)
            return
        if not marker:
            from . import i18n

            head = (
                text.rstrip("\n")
                if text
                else _t(
                    "# Mémoire de l'assistant\n\nNotes durables (ajoutées par l'assistant ou à la main).\n\n"
                ).rstrip("\n")
            )
            marker = storage.NOTES_MARKERS[1] if i18n.language() == "en" else storage.NOTES_MARKER
            head += "\n"
        new = storage.join_notes(head, marker, [note_line(memory) for memory in shown], after)
        if new != storage.read_memory_file("MEMOIRE.md"):
            storage.write_atomic(_m.MEMORY / "MEMOIRE.md", new)
        _remember_export(new, shown)  # after the file: a stop in between makes an export that is read again, harmless


def _apply_file(text: str, author: str, source: str, strict: bool) -> bool:
    """The notes section of `text` made true in the store: a note the last export listed and gone from the text is
    forgotten, a note of the text the store does not have is added. Compared by their words (case and spacing aside),
    not by their date. `strict`: a note that holds a secret raises; otherwise it is left out. True when it differed."""
    from . import storage

    written = [note for note in storage.parse_notes(text) if note["texte"].strip()]
    in_text = {_same(note["texte"]) for note in written}
    shown = listing("user")[-EXPORTED:]
    if in_text == {_same(memory["text"]) for memory in shown}:
        return False
    last = _last_export()
    for memory in shown:
        if _same(memory["text"]) not in in_text and (last is None or memory["id"] in last["shown"]):
            _change(memory["id"], author, {"status": "deleted"}, source, "")
    known = {_same(memory["text"]) for memory in listing("user")}
    for note in written:
        if _same(note["texte"]) in known:
            continue
        try:
            _add(note["texte"], author, "user", "", "fact", source, "", note["date"], limit=WRITTEN_MAX)
        except ValueError:
            if strict:
                raise
            continue
        known.add(_same(note["texte"]))
    return True


def absorb() -> None:
    """MEMOIRE.md changed outside Lutin (a text editor, a 1.x build started again): what the person did there becomes
    versions before anything else is written, so the next export loses nothing. A note that holds a secret is not
    taken (the export then leaves it out)."""
    from . import storage, store

    with store.LOCK:
        try:
            text = storage.read_memory_file("MEMOIRE.md")
        except OSError:
            return  # held by another program: read the next time
        if not text or storage.notes_position(text) < 0:
            return
        last = _last_export()
        if last and last["sha256"] == _digest(text):
            return
        if _apply_file(text, "user", "MEMOIRE.md", strict=False):
            export_user()
        else:
            _remember_export(text, listing("user")[-EXPORTED:])


def sync_from_text(text: str, author: str = "user", source: str = "MEMOIRE.md") -> None:
    """The person edited MEMOIRE.md in the page: what they wrote outside the notes section is kept as written; a note
    removed from the section is forgotten, a new one is added. Without a notes section nothing is forgotten: the section
    comes back, managed by Lutin. A note that holds a secret refuses the whole edit, before anything is written."""
    from . import storage, store
    from .core_proxy import lazy_core as _m

    with store.LOCK:
        absorb()
        position = storage.notes_position(text)
        for note in storage.parse_notes(text) if position >= 0 else []:
            if note["texte"].strip():
                _clean(note["texte"], WRITTEN_MAX)
        storage.write_atomic(_m.MEMORY / "MEMOIRE.md", text)
        if position >= 0:
            _apply_file(text, author, source, strict=True)
        export_user()


def put_back_file(text: str, other_notes: tuple | list = ()) -> None:
    """MEMOIRE.md of a backup: what the person wrote around the notes comes back, the notes stay those of the store (the
    file of a backup knows nothing of a note added since, which must not be taken for one removed by hand).
    `other_notes` (`storage.parse_notes`): those the store never had, in any state, are added."""
    from . import store

    with store.LOCK:
        absorb()
        rows = store.connection().execute("SELECT text FROM memories WHERE scope = 'user'").fetchall()
        known = {_same(row[0]) for row in rows}
        for note in other_notes:
            if note["texte"].strip() and _same(note["texte"]) not in known:
                try:
                    _add(note["texte"], "import", "user", "", "fact", "MEMOIRE.md", "", note["date"], limit=WRITTEN_MAX)
                except ValueError:
                    continue  # it looks like a key: not taken, as from the file
                known.add(_same(note["texte"]))
        _export(text)
