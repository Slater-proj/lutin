"""The schema migrations of V2: each one adds to the database, saves it first, runs once, with the person's agreement.

The rules are those of docs/v2/MIGRATION_AND_ROLLBACK.md:

1. Never without a backup: `sauvegardes/avant-v2-<names>-<date>.zip` holds a consistent copy of `lutin.db` (the SQLite
   backup API) and its conversations as 0.x JSON files (`store.export_database`), and nothing moves when it fails.
2. Additive: a migration adds tables and columns, never drops or rewrites a 1.x table. A 1.x build opens the database
   (`store._schema` returns when `user_version` is higher) and ignores what it does not know.
3. Versioned and recorded: each migration raises `PRAGMA user_version` by one and writes its row in `migrations`, in one
   transaction with its tables, so that an interrupted migration leaves the database as it was before it.
4. Explicit: an existing database is migrated only when the person agrees (the page, `POST /api/v1/data-migrations`),
   or with `lutin serve --migrate`, or with the setting `migration_auto` for a start without a screen (Docker). A new
   database has nothing to protect: it gets every migration at once.
5. Local disk only: a data folder on a network share is not migrated, and Lutin says why.

Until it is migrated, a database keeps the behaviour of 1.x: the features that need a migration do nothing (the
traces of `traces` are not written), and say so.
"""

from __future__ import annotations

import json
import shutil
import sqlite3
import tempfile
import zipfile
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from . import store
from .i18n import t as _t


class Refused(Exception):
    """A migration that cannot run here (network share, failed backup): nothing moved."""


@dataclass(frozen=True)
class Migration:
    name: str
    version: int
    adds: str  # what it adds, for the person
    reads: str  # what of 1.x it reads ('' : nothing)

    def apply(self, connection: sqlite3.Connection) -> dict:
        return _APPLY[self.name](connection)


def _m2_events(connection: sqlite3.Connection) -> dict:
    """M-2: the events of the conversations (ADR 0027). Starts empty: nothing of 1.x is read."""
    connection.execute(
        "CREATE TABLE IF NOT EXISTS events (id TEXT PRIMARY KEY, conversation TEXT NOT NULL, seq INTEGER NOT NULL,"
        " type TEXT NOT NULL, version INTEGER NOT NULL, time TEXT NOT NULL, task TEXT NOT NULL DEFAULT '',"
        " workspace TEXT NOT NULL DEFAULT '', correlation TEXT NOT NULL DEFAULT '', category TEXT NOT NULL DEFAULT '',"
        " duration REAL, level TEXT NOT NULL DEFAULT 'metadata', payload TEXT NOT NULL DEFAULT '{}',"
        " UNIQUE (conversation, seq))"
    )
    connection.execute("CREATE INDEX IF NOT EXISTS events_by_level ON events (level, time)")
    return {"events": 0}


def _m3_tasks(connection: sqlite3.Connection) -> dict:
    """M-3: one table for missions, scheduled tasks and background jobs (ADR 0025), with their history. Reads the
    three JSON files of 1.x; what was running is paused, never resumed alone."""
    from . import tasks

    return tasks.import_legacy(connection, store._data_folder())


def _m3_after(connection: sqlite3.Connection) -> None:
    """Once M-3 is committed: the files of 1.x say what the table says (dual write, one release)."""
    from . import tasks

    tasks.rewrite_files(store._data_folder(), connection)


def _m3_files(folder: Path) -> list[str]:
    from . import tasks

    return tasks.legacy_files(folder)


def _m4_memory_projects(connection: sqlite3.Connection) -> dict:
    """M-4: durable memory and projects (ADR 0023, 0029). The notes of MEMOIRE.md become memories, the work folders of
    config.json become projects with their conversations. Both files are read, never written."""
    from . import memory_store, projects, storage
    from .core_proxy import lazy_core as _m

    memory_store.create_tables(connection)
    projects.create_tables(connection)
    # parse_notes, not list_notes: the notes as the file holds them (list_notes asks the store whether M-4 is done)
    report = memory_store.import_notes(connection, storage.parse_notes(storage.read_memory("MEMOIRE.md")))
    report.update(projects.import_workspaces(connection, _m.read_config()))
    return report


def _m4_outside() -> list[tuple[Path, str]]:
    """The 1.x files M-4 reads that are not in the data folder: the memory notes and the configuration."""
    from .core_proxy import lazy_core as _m

    found = [(_m.MEMORY / name, "memoire/" + name) for name in ("MEMOIRE.md", "CONTEXTE.md")]
    config = _m.config_path()
    return found + ([(config, "config.json")] if config else [])


def _m5_vectors(connection: sqlite3.Connection) -> dict:
    """M-5: the vectors of the meaning search in the store (V2 P-7): one index for the conversations and the notes.
    Reads the 1.x files donnees/embeddings/*.json, never writes or removes them."""
    from . import vector_store

    vector_store.create_tables(connection)
    return vector_store.import_files(connection, store._data_folder())


def _m5_files(folder: Path) -> list[str]:
    from . import vector_store

    return vector_store.legacy_files(folder)


def _m6_proposals(connection: sqlite3.Connection) -> dict:
    """M-6: learning through proposals (V2 A-1, ADR 0024): the proposals and the versions of the skills. Reads
    nothing: a skill's first version is recorded the first time it changes through the gate (A-2)."""
    from . import proposals

    proposals.create_tables(connection)
    return {}


def _m7_map(connection: sqlite3.Connection) -> dict:
    """M-7: the project map (2.2, ADR 0036): derived tables only (summaries, the files of a project's folder and their
    passages), which can be deleted and computed again. Reads nothing; starts empty."""
    from . import map_store

    map_store.create_tables(connection)
    return {"map_indexes": sorted(map_store.indexes(connection))}


_APPLY = {
    "M-2": _m2_events,
    "M-3": _m3_tasks,
    "M-4": _m4_memory_projects,
    "M-5": _m5_vectors,
    "M-6": _m6_proposals,
    "M-7": _m7_map,
}
_AFTER = {"M-3": _m3_after}  # run after the commit: files are not part of the transaction
_FILES = {"M-3": _m3_files, "M-5": _m5_files}  # the files a migration reads, saved with the database
_OUTSIDE = {"M-4": _m4_outside}  # the same, outside the data folder: (path, name in the backup)
MIGRATIONS = (
    Migration(
        "M-2",
        2,
        "le journal des événements des conversations (vide au départ ; sans le texte des messages par défaut)",
        "",
    ),
    Migration(
        "M-3",
        3,
        "une liste unique pour les missions, les tâches planifiées et les travaux de fond, avec leur historique",
        "missions.json, planifie.json et fond/travaux.json (gardés et tenus à jour) ; une mission en cours est mise en pause",
    ),
    Migration(
        "M-4",
        4,
        "la mémoire durable avec l'historique de chaque note, et les projets (un par dossier de travail, avec ses conversations)",
        "les notes de memoire/MEMOIRE.md (le fichier reste, une note qui contient une clé n'est pas copiée) et les dossiers de travail de config.json (inchangé)",
    ),
    Migration(
        "M-5",
        5,
        "les vecteurs de la recherche par le sens dans la base : un seul index pour les conversations et les notes",
        "les fichiers donnees/embeddings/*.json (gardés tels quels)",
    ),
    Migration(
        "M-6",
        6,
        "les propositions : ce que Lutin apprend attend ta validation, et l'historique des versions des skills",
        "",
    ),
    Migration(
        "M-7",
        7,
        "la carte des projets : des tables calculées (index des fichiers du projet, résumés), qu'on peut effacer et refaire",
        "",
    ),
)
LATEST = MIGRATIONS[-1].version


def version(connection: sqlite3.Connection | None = None) -> int:
    """The `user_version` of the database in use (1: the schema of 1.x)."""
    if connection is not None:  # the caller holds the lock (a migration, the opening of the database)
        return connection.execute("PRAGMA user_version").fetchone()[0]
    with store.LOCK:  # one connection for every thread: a query at a time (store.LOCK)
        return store.connection().execute("PRAGMA user_version").fetchone()[0]


def has(name: str, connection: sqlite3.Connection | None = None) -> bool:
    """True when the migration `name` is done on the database in use."""
    wanted = next(m.version for m in MIGRATIONS if m.name == name)
    return version(connection) >= wanted


def pending(connection: sqlite3.Connection | None = None) -> list[Migration]:
    current = version(connection)
    return [m for m in MIGRATIONS if m.version > current]


def describe() -> dict:
    """What the page and `GET /api/v1/data-migrations` show: the version, what waits, what was done."""
    with store.LOCK:  # one connection for every thread: a query at a time
        connection = store.connection()
        rows = connection.execute(
            "SELECT name, done_at, report FROM migrations WHERE name LIKE 'M-%' ORDER BY name"
        ).fetchall()
        current = version(connection)
    done = [{"name": name, "done_at": done_at, "report": json.loads(report or "{}")} for name, done_at, report in rows]
    folder = store._data_folder()
    return {
        "version": current,
        "latest": LATEST,
        "pending": [
            {"name": m.name, "version": m.version, "adds": _t(m.adds), "reads": _t(m.reads)} for m in pending()
        ],
        "done": done,
        "network_share": store.on_network_share(folder),
    }


def backup(connection: sqlite3.Connection, names: list[str]) -> Path:
    """The zip saved before the migrations `names`: the database as it is, its conversations as JSON files, and the
    files of 1.x those migrations read (under their own names). Refused when it cannot be written completely (the
    partial zip is removed)."""
    folder = store._data_folder() / "sauvegardes"
    target = folder / "avant-v2-{}-{}.zip".format("-".join(names), datetime.now().strftime("%Y%m%d-%H%M%S-%f"))
    work = Path(tempfile.mkdtemp(prefix="lutin-migration-"))
    try:
        folder.mkdir(parents=True, exist_ok=True)
        copy = sqlite3.connect(str(work / "lutin.db"))
        try:
            connection.backup(copy)
        finally:
            copy.close()
        store.export_database(work / "export", path=work / "lutin.db")
        with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED, strict_timestamps=False) as archive:
            archive.write(work / "lutin.db", "lutin.db")
            for file in sorted((work / "export").rglob("*.json")):
                archive.write(file, file.relative_to(work / "export").as_posix())
            data = store._data_folder()
            for name in sorted({f for n in names if n in _FILES for f in _FILES[n](data)}):
                if (data / name).is_file():
                    archive.write(data / name, name)
            for path, name in sorted({f for n in names if n in _OUTSIDE for f in _OUTSIDE[n]()}):
                if Path(path).is_file():
                    archive.write(path, name)
        with zipfile.ZipFile(target) as archive:  # read back: a backup that does not open is no backup
            if archive.testzip() is not None:
                raise OSError("damaged archive")
        return target
    except (OSError, sqlite3.Error, ValueError, zipfile.BadZipFile) as error:
        target.unlink(missing_ok=True)
        raise Refused(
            _t("La sauvegarde avant la mise à jour des données n'a pas pu être écrite ({}) : rien n'a changé.").format(
                error
            )
        ) from error
    finally:
        shutil.rmtree(work, ignore_errors=True)


def run(source: str) -> dict:
    """Run the migrations that wait, after a backup. `source` says who agreed ('page', 'cli', 'setting'), recorded in
    each report. Returns {"done": [names], "backup": path or None, "version"}. Refused (nothing moved) on a network
    share or when the backup fails."""
    with store.LOCK:
        connection = store.connection()
        todo = pending(connection)
        if not todo:
            return {"done": [], "backup": None, "version": version(connection)}
        folder = store._data_folder()
        if store.on_network_share(folder):
            raise Refused(
                _t(
                    "Le dossier des données ({}) est sur un partage réseau : Lutin n'y met pas à jour la base. Déplace les données sur un disque de cette machine (variable LUTIN_DONNEES), puis recommence."
                ).format(folder)
            )
        archive = backup(connection, [m.name for m in todo])
        for migration in todo:
            _apply(connection, migration, {"source": source, "backup": archive.name})
        return {"done": [m.name for m in todo], "backup": str(archive), "version": version(connection)}


def _apply(connection: sqlite3.Connection, migration: Migration, report: dict) -> None:
    """One migration, its version and its row, in one transaction: all or nothing."""
    connection.execute("BEGIN IMMEDIATE")
    try:
        report = dict(migration.apply(connection), **report)
        connection.execute("PRAGMA user_version = %d" % migration.version)
        connection.execute(
            "INSERT OR REPLACE INTO migrations (name, done_at, report) VALUES (?, ?, ?)",
            (migration.name, datetime.now().isoformat(timespec="seconds"), json.dumps(report, ensure_ascii=False)),
        )
        connection.execute("COMMIT")
    except BaseException:
        connection.execute("ROLLBACK")
        raise
    if migration.name in _AFTER:
        _AFTER[migration.name](connection)


def new_database(connection: sqlite3.Connection) -> None:
    """A database created just now has nothing to protect: every migration, without a backup (store._schema). M-3 still
    imports the files of 1.x found in the data folder (a database deleted by hand), which stay in place."""
    for migration in MIGRATIONS:
        if migration.version > version(connection):
            _apply(connection, migration, {"source": "new database"})


def at_start(settings: dict, migrate: bool = False, writer=print) -> dict | None:
    """At the start of the server: run what waits when the person asked for it (`--migrate`, or the setting
    `migration_auto`), otherwise say what waits and how to agree. Never stops the start."""
    try:
        waiting = pending()
    except sqlite3.Error:
        return None
    if not waiting:
        return None
    if migrate or settings.get("migration_auto"):
        try:
            done = run("cli" if migrate else "setting")
        except Refused as refused:
            writer("✘ " + str(refused))
            return None
        writer(_t("Données mises à jour ({}) ; sauvegarde : {}").format(", ".join(done["done"]), done["backup"]))
        return done
    writer(
        _t(
            "Une mise à jour des données attend ton accord ({}) : dans la page, ou « lutin serve --migrate ». Lutin marche sans, comme la version 1."
        ).format(", ".join(m.name for m in waiting))
    )
    return None
