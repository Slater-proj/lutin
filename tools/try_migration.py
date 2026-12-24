"""Try the move from 2.2 to 3.0 on a copy of the data, and the way back (docs/v3/MIGRATION_V3.md, section 5).

    python tools/try_migration.py                     the data of this account
    python tools/try_migration.py --home FOLDER       a folder made with LUTIN_HOME
    python tools/try_migration.py --keep              keep the copy, to look at it

Close Lutin first. The data is copied into a temporary folder and only the copy changes; the original is read before and
after to say that it did not move. No server is started on the copy: a scheduled task or an add-on would run for real.
What is printed is counts and names of files, never a text or a secret.
"""

import argparse
import hashlib
import json
import os
import secrets
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path

SRC = Path(__file__).resolve().parent.parent / "src"
TOO_BIG = 300 * 1024**2  # a folder of `donnees` over this size (snapshots, tools) is not part of the trial


def digest_of(folder):
    """{relative path: (size, sha256)} of the files a migration could touch; the side files of SQLite come and go."""
    found = {}
    for file in sorted(folder.iterdir()) if folder.is_dir() else []:
        if file.is_file() and not file.name.endswith(("-wal", "-shm")):
            found[file.name] = (file.stat().st_size, hashlib.sha256(file.read_bytes()).hexdigest())
    return found


def size_of(folder):
    return sum(f.stat().st_size for f in folder.rglob("*") if f.is_file())


def copy_data(folders, home):
    """The four folders of Lutin into `home`, laid out as LUTIN_HOME wants them. Returns the names left aside."""
    aside = []
    (home / "cache").mkdir(parents=True)
    for name in ("config", "memoire"):
        if Path(folders[name]).is_dir():
            shutil.copytree(folders[name], home / name, ignore=lambda at, names: heavy(at, names, folders, aside))
        else:
            (home / name).mkdir()
    shutil.copytree(folders["donnees"], home / "donnees", ignore=lambda at, names: heavy(at, names, folders, aside))
    return aside


def heavy(at, names, folders, aside):
    """What is not copied: the folders too big to be data, and one folder of Lutin inside another (Windows: config)."""
    out = set()
    others = {Path(f).resolve() for f in folders.values()}
    for name in names:
        child = Path(at) / name
        if child.is_dir() and (child.resolve() in others or size_of(child) > TOO_BIG):
            out.add(name)
            if child.resolve() not in others:
                aside.append(name)
    return out


def rows_of(database):
    """{table: {columns, rows as digests}} of every table a person's data can be in (not the search indexes)."""
    if not database.is_file():
        return {}
    connection = sqlite3.connect(database)
    try:
        names = [n for (n,) in connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'")]
        virtual = [
            n for (n,) in connection.execute("SELECT name FROM sqlite_master WHERE sql LIKE 'CREATE VIRTUAL TABLE%'")
        ]
        kept = [n for n in names if not n.startswith("sqlite_") and not any(n.startswith(v) for v in virtual)]
        found = {}
        for name in kept:
            columns = [c[1] for c in connection.execute('PRAGMA table_info("%s")' % name)]
            found[name] = (columns, digests(connection, name, columns))
        return found
    finally:
        connection.close()


def digests(connection, table, columns):
    chosen = ", ".join('"%s"' % c for c in columns)
    rows = connection.execute('SELECT %s FROM "%s"' % (chosen, table))
    return sorted(hashlib.sha256(repr(row).encode("utf-8", "replace")).hexdigest() for row in rows)


def lost_rows(before, database):
    """{table: rows of before that are not there any more, or that changed}."""
    connection = sqlite3.connect(database)
    try:
        lost = {}
        for table, (columns, rows) in before.items():
            left = list(digests(connection, table, columns))
            for row in left:
                if row in rows:
                    rows.remove(row)
            if rows:
                lost[table] = len(rows)
        return lost
    finally:
        connection.close()


def on_the_copy(home):
    """The trial itself, in a process whose data folder is the copy."""
    sys.path.insert(0, str(SRC))
    from lutin import core, schema_migrations, secret_files, secret_migration, store

    folder = Path(core.DATA).resolve()
    if folder != (home / "donnees").resolve():
        raise SystemExit("refused: the trial would not write in the copy")
    failed = []

    def check(good, text):
        print(("  ok    " if good else "  FAIL  ") + text)
        if not good:
            failed.append(text)

    database = folder / "lutin.db"
    before = rows_of(database)
    count = {
        name: len(before[name][1]) for name in ("conversations", "messages", "memories", "projects") if name in before
    }
    print("Database before: " + (", ".join("%d %s" % (n, name) for name, n in count.items()) or "none"))
    connection = store.connection()
    waiting = [m.name for m in schema_migrations.pending(connection)]
    print("Migrations that wait: " + (", ".join(waiting) or "none"))
    if waiting:
        schema_migrations.run("cli")
        check(not schema_migrations.pending(store.connection()), "every migration is done")
    check(store.connection().execute("PRAGMA integrity_check").fetchone()[0] == "ok", "the database is whole")
    ids = [i for (i,) in store.connection().execute("SELECT id FROM conversations")]
    unread = [i for i in ids if not store.read(i)]
    check(not unread, "%d conversation(s) read by 3.0" % len(ids))
    store.close()
    lost = lost_rows(before, database) if before else {}
    # M-3 to M-5 fill tables of their own: nothing that was there may change
    check(not lost, "no row lost or changed" + (": " + json.dumps(lost) if lost else ""))

    files = {f.file: (folder / f.file).read_bytes() for f in secret_files.FILES if (folder / f.file).is_file()}
    vault = secret_files.vault_in_clear(folder)
    values, closed = secret_migration._vault(folder)
    plan = secret_migration.preview(folder)
    print("Secrets in clear: %d in %d file(s)" % (plan["secrets"], len(plan["files"])))
    if closed:
        print("  %d secret(s) do not open for this account: to type again" % len(closed))
    if not plan["needed"]:
        print("Nothing to move into the store of secrets.")
        return failed
    report = secret_migration.run(folder)
    check(report["moved"] == plan["secrets"], "%d secret(s) moved, the backup reads back" % report["moved"])
    check(not secret_migration.preview(folder)["needed"], "nothing is left in clear in the files")
    before_values = {
        which.file: secret_files.in_clear(which, json.loads(files[which.file]))
        for which in secret_files.FILES
        if which.file in files
    }
    same = all(
        secret_files.store(folder).value(name) == value
        for found in before_values.values()
        for name, value in found.items()
    )
    check(same, "each value reads back from the store")
    clear = [value for found in before_values.values() for value in found.values() if len(str(value)) >= 8]
    texts = [(folder / name).read_text(encoding="utf-8", errors="replace") for name in files]
    check(not any(str(value) in text for value in clear for text in texts), "no value is in a file any more")
    secret_migration.undo(folder)
    back = all(json.loads((folder / name).read_bytes()) == json.loads(content) for name, content in files.items())
    check(back, "the way back: the files say what 2.2 wrote")
    check(
        secret_migration._vault(folder)[0] == values and set(secret_files.vault_in_clear(folder)) == set(vault),
        "the way back: the secrets of the projects too",
    )
    return failed


def main():
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("--home", help="a folder made with LUTIN_HOME (default: the data of this account)")
    parser.add_argument("--keep", action="store_true", help="keep the copy")
    parser.add_argument("--copy", help=argparse.SUPPRESS)
    given = parser.parse_args()
    if given.copy:
        return 1 if on_the_copy(Path(given.copy)) else 0
    sys.path.insert(0, str(SRC))
    from lutin import client, config

    environment = {**os.environ, **({"LUTIN_HOME": given.home} if given.home else {})}
    folders = config.folders(environment)
    data = Path(folders["donnees"])
    if not data.is_dir():
        print("No data here: " + str(data))
        return 2
    if client.LocalClient(data).is_available():
        print("Lutin is running: close it first, or the copy could be cut in the middle of a write.")
        return 2
    before = digest_of(data)
    work = Path(tempfile.mkdtemp(prefix="lutin-try-"))
    try:
        home = work / "home"
        print("Copying " + str(data))
        aside = copy_data(folders, home)
        if aside:
            print("Too big to be part of the trial: " + ", ".join(sorted(set(aside))))
        child = {k: v for k, v in os.environ.items() if not k.startswith("LUTIN_")}
        child.update(
            LUTIN_HOME=str(home),
            LUTIN_DONNEES=str(home / "donnees"),
            LUTIN_MEMOIRE=str(home / "memoire"),
            LUTIN_CONFIG=str(home / "config" / "config.json"),
            # a password of its own: the trial leaves no key in the keyring of the system
            LUTIN_SECRETS_PASSWORD=secrets.token_urlsafe(24),
            PYTHONIOENCODING="utf-8",
        )
        trial = subprocess.run(
            [sys.executable, "-B", str(Path(__file__).resolve()), "--copy", str(home)],
            env=child,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            encoding="utf-8",
            errors="replace",
        )
        print(trial.stdout, end="")
        code = trial.returncode
        untouched = digest_of(data) == before
        print(("  ok    " if untouched else "  FAIL  ") + "the original did not move")
        print("The trial passed." if code == 0 and untouched else "The trial failed: keep this output.")
        return 0 if code == 0 and untouched else 1
    finally:
        if given.keep:
            print("The copy is kept, with its secrets: delete it when you are done: " + str(work))
        else:
            shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
