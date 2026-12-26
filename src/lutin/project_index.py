"""The files of a project's folder in the recall (2.2, step 1 of the project map, ADR 0036).

When the setting `index_fichiers_projet` is on and the data update M-7 is done, `rappeler` also searches the text files
of the main folder of the conversation's project. The index lives in the map tables (`map_store`): derived data, which
can be deleted and computed again from the files, which are only read.

- **The same guard as the file tools.** The walk is `tools.search.walk_files` and each file passes `tools.paths.safe_path`,
  both run with the project's folder as the root of the thread (`app_context.turn_root`): the ignored folders (Lutin's
  and those of Settings > Tools), links and junctions that lead out, special files, `.git`, Lutin's own data folder, and
  Windows device names are left out exactly as `lire` and `chercher` leave them out. Only the main folder is indexed: the
  file tools read nothing else.
- **What is left out besides.** File names that usually hold keys (`.env`, `*.pem`, `id_rsa`...), binary types, a file
  over `MAX_FILE_BYTES`, a file with a NUL byte, a file in which `secret_detector` finds a secret (none of its text is
  stored), and the files the recall already reads itself (`CLAUDE.md`, `docs/`, `documents/`, `skills/`, `.claude/`), so
  that a passage does not come back twice. At most `MAX_FILES` files and `MAX_TOTAL_BYTES` per project.
- **Incremental.** A file whose size and mtime did not change is not opened; one that changed is read and hashed
  (SHA-256), and cut again only when its hash changed. A file that left the folder leaves the index, once a walk reached
  the end.
- **In the background, resumable.** `rappeler` starts one run per project in a thread and waits for it `WAIT_S` at most,
  then searches what is already indexed and says that the rest is coming. Each file is written in its own transaction:
  a run that stops (its time is up, Lutin stops) loses nothing, and the next one goes on from what is stored. No model
  is called, unless the person turned the meaning search on: `project_meaning` then computes the vectors after the words.

Indexed text is data: `rappeler` returns it as quoted passages, and `prompt_injection` flags an instruction in them.
"""

from __future__ import annotations

import fnmatch
import hashlib
import itertools
import re
import threading
import time
from datetime import datetime
from pathlib import Path, PurePosixPath

from . import app_context as _context
from . import map_store, project_meaning, provenance, recall_meaning, vector_store
from .core_proxy import lazy_core as _m  # core imports this module back: see core_proxy
from .i18n import t as _t

SETTING = "index_fichiers_projet"

MAX_FILE_BYTES = 1_000_000  # a bigger file is listed (too_big), never read
MAX_FILES = 5000  # files looked at per project
MAX_TOTAL_BYTES = 64_000_000  # text indexed per project
WAIT_S = 2.0  # what `rappeler` waits for a run before it searches what is there
RUN_S = 300.0  # one run at most; the next call goes on
FRESH_S = 30.0  # a run that reached the end less than this ago is not started again
CHUNK_CHARS = 1200  # a chunk ends at the first blank line after this many characters...
CHUNK_MAX = 2400  # ...or here at the latest (a very long line is cut)
POOL = 50  # candidates read from each index before they are merged

# Names that usually hold a key or a password: never read, whatever their content.
SECRET_NAMES = (
    ".env",
    ".env.*",
    "*.pem",
    "*.key",
    "*.p12",
    "*.pfx",
    "*.kdbx",
    "id_rsa*",
    "id_dsa*",
    "id_ecdsa*",
    "id_ed25519*",
    ".netrc",
    ".npmrc",
    ".pypirc",
    "credentials*",
    "secrets.*",
)
# Binary types the file tools do not already leave out (tools.search.BINARY_EXTENSIONS).
BINARY_EXTENSIONS = (
    ".so",
    ".dylib",
    ".bin",
    ".onnx",
    ".woff",
    ".woff2",
    ".ttf",
    ".otf",
    ".ico",
    ".bmp",
    ".tif",
    ".tiff",
    ".7z",
    ".tar",
    ".gz",
    ".tgz",
    ".bz2",
    ".xz",
    ".rar",
    ".db",
    ".sqlite",
    ".sqlite3",
    ".jar",
    ".class",
    ".o",
    ".obj",
    ".a",
    ".lib",
    ".pdb",
    ".docx",
    ".xlsx",
    ".pptx",
    ".odt",
    ".avi",
    ".mov",
    ".mkv",
    ".flac",
    ".ogg",
    ".webm",
    ".npy",
    ".npz",
    ".pkl",
    ".parquet",
    ".h5",
)

# project -> {"thread", "stop", "ended", "report"}: the run of each project, one at a time
RUNS = {}
RUNS_LOCK = threading.Lock()


def enabled() -> bool:
    return bool(_m.settings().get(SETTING)) and map_store.ready()


# ------------------------------------------------------------------------------------------------------- the walk
def left_out(rel: str) -> bool:
    """True for a file of the folder the index never reads, before the guard of the file tools: a name that usually
    holds a key, a binary type, or a file the recall already reads itself."""
    from . import recall

    name = PurePosixPath(rel).name.lower()
    if any(fnmatch.fnmatch(name, pattern) for pattern in SECRET_NAMES):
        return True
    if PurePosixPath(name).suffix in BINARY_EXTENSIONS:
        return True
    return recall.indexed_by_recall(rel)


def _writable(name: str) -> bool:
    """False for a file name that is not text (a half character, bytes of another encoding): the database refuses it,
    and one such file kept every other one out of the index."""
    try:
        name.encode("utf-8")
        return True
    except UnicodeEncodeError:
        return False


def _files(folder: Path):
    """(file, path in the folder) of the files the index may read, in the order of the walk. The caller runs it with
    `folder` as the root of the thread: `walk_files` and `safe_path` read it there."""
    from .tools.paths import safe_path
    from .tools.search import walk_files

    root = _context.root()
    for f in walk_files(root):
        try:
            rel = f.relative_to(root).as_posix()
        except ValueError:
            continue
        if left_out(rel) or not _writable(rel):
            continue
        try:
            checked = safe_path(rel)
        except _m.ToolError:  # the same refusal as `lire`
            continue
        if checked.is_file():
            yield checked, rel


def split_lines(text: str, markdown: bool = False) -> list[tuple[int, int, str, str]]:
    """(first line, last line, title, text) of the chunks of a file: about CHUNK_CHARS characters, cut at a blank line
    (and before a heading in Markdown), CHUNK_MAX at most. Lines count from 1. A chunk of blanks is dropped."""
    chunks, current, first, size, title = [], [], 1, 0, ""

    def close(last):
        nonlocal current, size
        body = "\n".join(current)
        if body.strip():
            chunks.append((first, last, title, body))
        current, size = [], 0

    number = 0
    for number, line in enumerate(text.splitlines(), 1):
        if markdown and line.startswith("#"):
            if current:
                close(number - 1)
            title = line.lstrip("# ").strip()[:80]
        # a minified line is cut by characters: each piece fills a chunk, on the same line number
        for piece in [line[i : i + CHUNK_MAX] for i in range(0, len(line), CHUNK_MAX)] or [""]:
            if not current:
                first = number
            current.append(piece)
            size += len(piece) + 1
            if size >= CHUNK_MAX or (size >= CHUNK_CHARS and not piece.strip()):
                close(number)
    if current:
        close(number)
    return chunks


# ---------------------------------------------------------------------------------------------------- the indexing
def _known(project: str) -> dict:
    from . import store

    with store.LOCK:  # one connection for every thread: a query at a time
        rows = (
            store.connection()
            .execute("SELECT path, size, mtime_ns, hash, status FROM map_sources WHERE project = ?", (project,))
            .fetchall()
        )
    return {path: (size, mtime, digest, status) for path, size, mtime, digest, status in rows}


def _drop_chunks(connection, project: str, path: str, found: set) -> None:
    rows = connection.execute(
        "SELECT id, title, text FROM map_chunks WHERE project = ? AND path = ?", (project, path)
    ).fetchall()
    for ident, title, text in rows:  # external content: the index is told what it held
        if map_store.WORDS in found:
            connection.execute(
                f"INSERT INTO {map_store.WORDS} ({map_store.WORDS}, rowid, title, text) VALUES ('delete', ?, ?, ?)",
                (ident, title, text),
            )
        if map_store.TRIGRAM in found:
            connection.execute(
                f"INSERT INTO {map_store.TRIGRAM} ({map_store.TRIGRAM}, rowid, text) VALUES ('delete', ?, ?)",
                (ident, text),
            )
    connection.execute("DELETE FROM map_chunks WHERE project = ? AND path = ?", (project, path))


def _write(project: str, rel: str, size: int, mtime: int, digest: str, status: str, chunks=None) -> None:
    """One file in one transaction: its row, and its chunks when `chunks` is given (None keeps those it has)."""
    from . import store

    now = datetime.now().isoformat(timespec="seconds")
    with store.LOCK:
        connection = store.connection()
        found = map_store.indexes(connection)
        connection.execute("BEGIN IMMEDIATE")
        try:
            if chunks is not None:
                _drop_chunks(connection, project, rel, found)
                for first, last, title, text in chunks:
                    ident = connection.execute(
                        "INSERT INTO map_chunks (project, path, first_line, last_line, title, text)"
                        " VALUES (?, ?, ?, ?, ?, ?)",
                        (project, rel, first, last, title, text),
                    ).lastrowid
                    if map_store.WORDS in found:
                        connection.execute(
                            f"INSERT INTO {map_store.WORDS} (rowid, title, text) VALUES (?, ?, ?)", (ident, title, text)
                        )
                    if map_store.TRIGRAM in found:
                        connection.execute(
                            f"INSERT INTO {map_store.TRIGRAM} (rowid, text) VALUES (?, ?)", (ident, text)
                        )
                count = len(chunks)
            else:
                (count,) = connection.execute(
                    "SELECT count(*) FROM map_chunks WHERE project = ? AND path = ?", (project, rel)
                ).fetchone()
            connection.execute(
                "INSERT OR REPLACE INTO map_sources (project, path, size, mtime_ns, hash, status, chunks, indexed)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (project, rel, size, mtime, digest, status, count, now),
            )
            connection.execute("COMMIT")
        except BaseException:
            connection.execute("ROLLBACK")
            raise


def _remove(project: str, paths) -> None:
    from . import store

    with store.LOCK:
        connection = store.connection()
        found = map_store.indexes(connection)
        connection.execute("BEGIN IMMEDIATE")
        try:
            for rel in paths:
                _drop_chunks(connection, project, rel, found)
                connection.execute("DELETE FROM map_sources WHERE project = ? AND path = ?", (project, rel))
            connection.execute("COMMIT")
        except BaseException:
            connection.execute("ROLLBACK")
            raise


def _read(f: Path, rel: str, project: str, known, size: int, mtime: int, report: dict) -> int:
    """Index one file that is new or changed. Returns the bytes of text it adds to the project's index."""
    from . import secret_detector

    if size > MAX_FILE_BYTES:
        _write(project, rel, size, mtime, "", map_store.TOO_BIG, [])
        report["skipped"][map_store.TOO_BIG] = report["skipped"].get(map_store.TOO_BIG, 0) + 1
        return 0
    try:
        with open(f, "rb") as handle:
            data = handle.read(MAX_FILE_BYTES + 1)
    except OSError:
        _write(project, rel, size, mtime, "", map_store.UNREADABLE, [])
        report["skipped"][map_store.UNREADABLE] = report["skipped"].get(map_store.UNREADABLE, 0) + 1
        return 0
    report["read"] += 1
    digest = hashlib.sha256(data).hexdigest()
    if known is not None and known[2] == digest and known[3] != map_store.UNREADABLE:
        _write(project, rel, size, mtime, digest, known[3])  # touched, not changed: the chunks stay
        return len(data) if known[3] == map_store.INDEXED else 0
    status = map_store.INDEXED
    if len(data) > MAX_FILE_BYTES:
        status = map_store.TOO_BIG
    elif b"\x00" in data[:8192]:
        status = map_store.BINARY
    else:
        text = data.decode("utf-8-sig", errors="replace")
        if secret_detector.contains(text):
            status = map_store.SECRET  # none of its text is stored
    if status != map_store.INDEXED:
        _write(project, rel, size, mtime, digest, status, [])
        report["skipped"][status] = report["skipped"].get(status, 0) + 1
        return 0
    _write(project, rel, size, mtime, digest, status, split_lines(text, PurePosixPath(rel).suffix.lower() == ".md"))
    report["indexed"] += 1
    return len(data)


def new_report() -> dict:
    return {"complete": False, "seen": 0, "read": 0, "indexed": 0, "removed": 0, "skipped": {}, "capped": False}


def refresh(project: str, folder, budget_s: float | None = None, stop=None, report: dict | None = None) -> dict:
    """Bring the index of `project` up to date with its folder: the files that changed are read again, those that
    left are removed once the walk reached the end. `budget_s`: seconds at most (None: no limit); `stop`: an event that
    ends the run. Returns (and fills, when given) the report: complete, seen, read, indexed, removed, skipped by status,
    capped."""
    report = new_report() if report is None else report
    folder = Path(folder)
    if not map_store.ready() or not folder.is_dir():
        return report  # a folder that is not there (a disk unplugged): the index stays as it was
    deadline = None if budget_s is None else time.monotonic() + budget_s
    known = _known(project)
    seen, total = set(), 0
    with _context.turn_root(folder):
        for f, rel in _files(folder):
            if stop is not None and stop.is_set():
                return report  # stopped: nothing removed, the next run goes on
            if len(seen) >= MAX_FILES or total >= MAX_TOTAL_BYTES:
                report["capped"] = True
                break
            try:
                st = f.stat()
            except OSError:
                continue
            seen.add(rel)
            report["seen"] = len(seen)
            row = known.get(rel)
            if row is not None and row[0] == st.st_size and row[1] == st.st_mtime_ns:
                total += st.st_size if row[3] == map_store.INDEXED else 0
                continue
            total += _read(f, rel, project, row, st.st_size, st.st_mtime_ns, report)
            # >=, not >: a coarse clock (15 ms on Windows) may not move during one read, and a budget of 0 still ends here
            if deadline is not None and time.monotonic() >= deadline:
                return report  # time is up after a file read: each run moves on by one file at least
    gone = [rel for rel in known if rel not in seen]
    if gone:
        _remove(project, gone)
        report["removed"] = len(gone)
    report["complete"] = True
    return report


def _run(project: str, folder, run: dict) -> None:
    try:
        refresh(project, folder, RUN_S, run["stop"], run["report"])
        if run["report"].get("complete"):
            project_meaning.start(project)  # in its own thread: a file that changes meanwhile is still indexed at once
    except Exception as error:  # never let a run end in silence: the next call starts again
        _m.log_event(f"index of the project files ({project}): {error}")
        run["report"]["error"] = str(error)
    finally:
        run["ended"] = time.monotonic()


def ensure_fresh(project: str, folder, wait_s: float = WAIT_S) -> dict:
    """Start a run for `project` unless one is running or one reached the end less than FRESH_S ago, wait for it
    `wait_s` at most, and return its report (`running` while it goes on)."""
    with RUNS_LOCK:
        run = RUNS.get(project)
        if run is not None and not run["thread"].is_alive():
            if run["report"].get("complete") and time.monotonic() - run["ended"] < FRESH_S:
                return dict(run["report"])
            run = None
        if run is None:
            run = {"stop": threading.Event(), "ended": 0.0, "report": new_report()}
            run["thread"] = threading.Thread(
                target=_run, args=(project, folder, run), daemon=True, name="index-fichiers-projet"
            )
            RUNS[project] = run
            run["thread"].start()
    run["thread"].join(max(0.0, wait_s))
    return dict(run["report"], running=run["thread"].is_alive())


def _close():
    with RUNS_LOCK:
        runs = list(RUNS.values())
    for run in runs:
        run["stop"].set()
    return [run["thread"] for run in runs]


def state(project: str) -> dict:
    """What the index holds for `project`: files by status, chunks, and the run going on (`running`)."""
    from . import store

    with store.LOCK:
        connection = store.connection()
        rows = connection.execute(
            "SELECT status, count(*), coalesce(sum(chunks), 0) FROM map_sources WHERE project = ? GROUP BY status",
            (project,),
        ).fetchall()
    run = RUNS.get(project)
    return {
        "files": {status: count for status, count, _ in rows},
        "chunks": sum(chunks for _, _, chunks in rows),
        "running": bool(run and run["thread"].is_alive()),
    }


def clear(project: str) -> None:
    """Forget the index of `project` (derived data: the next run computes it again from the files)."""
    from . import store

    with store.LOCK:
        paths = [
            path
            for (path,) in store.connection()
            .execute("SELECT path FROM map_sources WHERE project = ?", (project,))
            .fetchall()
        ]
    _remove(project, paths)
    if vector_store.ready():
        vector_store.remove(project_meaning.source_of(project))
        vector_store.remove(recall_meaning.source_of(project))


# --------------------------------------------------------------------------------------------------------- search
RE_IDENTIFIER = re.compile(r"[\w./-]{3,}")


def _identifiers(query: str) -> list[str]:
    """The parts of the query that look like a name in code (an underscore, a dot, a slash, a digit or a capital
    inside): searched as they are, by trigrams."""
    return [
        token
        for token in dict.fromkeys(RE_IDENTIFIER.findall(query))
        if re.search(r"[_./\d-]", token) or re.search(r"[a-z][A-Z]", token)
    ][:6]


def _quote(term: str) -> str:
    return '"' + term.replace('"', "") + '"'


def _ranked(connection, project: str, terms: list[str], identifiers: list[str], found: set) -> list[list]:
    """Rows (id, path, first, last, title, text) from each index, the best first: words, then trigrams; one LIKE scan
    when the database has no index."""
    select = "SELECT c.id, c.path, c.first_line, c.last_line, c.title, c.text FROM map_chunks c"
    lists = []
    if map_store.WORDS in found and terms:
        lists.append(
            connection.execute(
                f"{select} JOIN {map_store.WORDS} f ON f.rowid = c.id WHERE {map_store.WORDS} MATCH ? AND c.project = ?"
                f" ORDER BY bm25({map_store.WORDS}) LIMIT ?",
                (" OR ".join(_quote(t) + "*" for t in terms), project, POOL),
            ).fetchall()
        )
    if map_store.TRIGRAM in found and identifiers:
        lists.append(
            connection.execute(
                f"{select} JOIN {map_store.TRIGRAM} f ON f.rowid = c.id WHERE {map_store.TRIGRAM} MATCH ?"
                f" AND c.project = ? ORDER BY bm25({map_store.TRIGRAM}) LIMIT ?",
                (" OR ".join(_quote(t) for t in identifiers), project, POOL),
            ).fetchall()
        )
    if map_store.WORDS not in found:
        needles = list(dict.fromkeys(terms + identifiers))
        if needles:
            likes = " OR ".join("c.text LIKE ?" for _ in needles)
            lists.append(
                connection.execute(
                    f"{select} WHERE c.project = ? AND ({likes}) LIMIT ?",
                    [project, *("%" + n + "%" for n in needles), POOL * 4],
                ).fetchall()
            )
    return lists


def search(project: str, query: str, count: int = 5) -> list[dict]:
    """The passages of the project's files that answer `query`, shaped as those of `recall` ({score, m, trouves,
    termes}): the word index, the trigram index and, when it is on, the meaning search, merged by reciprocal ranks. Each
    passage holds at least one of the words or names searched, or is close to the question in meaning."""
    from . import recall, store

    terms = list(dict.fromkeys(recall.words(query)))
    identifiers = _identifiers(query)
    if not (terms or identifiers) or not map_store.ready():
        return []
    close = project_meaning.ranked(project, query, POOL)  # before the lock: it asks the engine
    with store.LOCK:
        connection = store.connection()
        lists = _ranked(connection, project, terms, identifiers, map_store.indexes(connection))
        if close:
            marks = ", ".join("?" for _ in close)
            read = connection.execute(
                f"SELECT id, path, first_line, last_line, title, text FROM map_chunks WHERE id IN ({marks})", close
            ).fetchall()
            lists.append(sorted(read, key=lambda row: close.index(row[0])))
    scores, rows = {}, {}
    for ranked in lists:
        for rank, row in enumerate(ranked):
            scores[row[0]] = scores.get(row[0], 0.0) + 1.0 / (60 + rank)
            rows[row[0]] = row
    out = []
    for ident in sorted(scores, key=lambda i: -scores[i]):
        _, path, first, last, title, text = rows[ident]
        words = set(recall.words(title + " " + text))
        lowered = text.lower()
        found = sum(1 for t in terms if any(w.startswith(t) for w in words)) + sum(
            1 for name in identifiers if name.lower() in lowered
        )
        if not found and ident not in close:
            continue
        label = _t("lignes {}-{}").format(first, last)
        out.append(
            {
                "score": scores[ident],
                "trouves": found,
                "termes": set(terms) | {name.lower() for name in identifiers},
                "m": {
                    "source": path,
                    "titre": label + (" — " + title if title else ""),
                    "texte": text,
                    "chunk": ident,
                    "first_line": first,
                    "last_line": last,
                    "cite": f"file:{path}:{first}-{last}",
                    "tier": provenance.FILE,
                },
            }
        )
        if len(out) >= count:
            break
    return out


def recall_passages(conv_id: str, query: str, count: int) -> tuple[list[dict], str]:
    """What `rappeler` adds from the files of the conversation's project: (passages, a note when the index is not
    complete yet). Nothing when the setting is off, before M-7, or without a project."""
    from . import projects

    if not enabled():
        return [], ""
    project = projects.of_conversation_id(conv_id)
    found = projects.get(project) if project else None
    if not found or not found["folders"]:
        return [], ""
    report = ensure_fresh(project, found["folders"][0])
    note = ""
    if not report.get("complete"):
        note = _t(
            "\n\n(index des fichiers du projet en cours : {} fichiers vus pour l'instant ; la suite se fait en fond, relance « rappeler » plus tard pour en profiter)"
        ).format(report.get("seen", 0))
    return search(project, query, count), note


def merge(first: list, second: list, count: int) -> list:
    """Two rankings taken in turn (reciprocal ranks with equal weights), the first one ahead at the same rank."""
    return [p for pair in itertools.zip_longest(first, second) for p in pair if p is not None][:count]


# The state this module keeps, declared for a new context and its conformance test (ADR 0014, stage 3).
_context.register(__name__, RUNS, close=_close)
