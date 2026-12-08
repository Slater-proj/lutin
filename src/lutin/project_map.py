"""The project map: the map of the files and of their functions, given to the model.

The map is built in the background and cached: a file is read again only when its modification time or size changes.

Ranked by references (V2 E-6, `code_map`): in each folder the files the others use most come first, and in each file the
symbols the others use most; a file nobody uses keeps its place by name. When a folder does not fit its share of the
budget, the cut keeps its most used files instead of the first ones by name.
"""

from pathlib import Path
from .i18n import t as _t
import os
import re
import threading
import time
from . import app_context as _context
from . import code_map
from . import fs_guard
from .core_proxy import lazy_core as _m  # core imports this module back: see core_proxy


# --- The project map: what the model is given, the files and their functions ---------------------------------------
# One per work folder (F-3a: two turns in two folders each read their own); keys are internal, not stored.
PLAN = _context.PerRoot(lambda: {"sections": {}, "date": 0.0, "valide": False, "en_cours": False})


PLAN_MAX = 6500  # characters at most in the prompt (about 2,000 tokens)


PLAN_TIMEOUT = 300  # seconds before the map is rebuilt when nothing changed


PLAN_EXT = {".py", ".js", ".html", ".md", ".bat", ".ps1", ".txt", ".json"} | set(code_map.LANGUAGES)


# path -> (mtime, size, summary, code): only the modified files are read again. `code` is (lines, definitions,
# references) for a file `code_map` reads, else None.
PLAN_CACHE = {}


MAX_NAMES = 12  # symbols shown per file


RE_SYM_PY = re.compile(r"^(?:async\s+)?def\s+(\w+)|^class\s+(\w+)", re.M)


RE_SYM_JS = re.compile(
    r"^[ \t]*(?:async\s+)?function\s+(\w+)|^[ \t]*(?:const|let|var)\s+(\w+)\s*=\s*(?:async\s*)?(?:\([^)\n]*\)|\w+)\s*=>",
    re.M,
)


def file_summary(path, size):
    """One line for the map: "120 l.: function1, function2...".

    Python and JavaScript show their function names; Markdown shows its first title. Data files (JSON, text, scripts)
    show their size only, and files over 800 KB are not read.
    """
    suffix = path.suffix.lower()
    if suffix in (".json", ".txt", ".bat", ".ps1"):
        return f"{max(1, round(size / 1024))} Ko"
    if size > 800_000:
        return _t("gros fichier, {} Ko").format(round(size / 1024))
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    names = []
    if suffix in (".py", ".js", ".html"):
        for match in (RE_SYM_PY if suffix == ".py" else RE_SYM_JS).finditer(text):
            name = match.group(1) or match.group(2)
            if name and not name.startswith("_") and name not in names:
                names.append(name)
            if len(names) >= 12:
                break
    elif suffix == ".md":
        match = re.search(r"^#\s+(.+)$", text, re.M)
        if match:
            names.append(match.group(1).strip()[:70])
    return "{} l.".format(text.count("\n") + 1) + (" : " + ", ".join(names) if names else "")


def _read(f, size):
    """(summary, code) of a file, as PLAN_CACHE keeps them: `code` is (lines, definitions, references) for a file
    `code_map` reads (the summary is then written once the project is ranked), else None."""
    suffix = f.suffix.lower()
    if suffix not in code_map.LANGUAGES or size > code_map.MAX_FILE:
        return file_summary(f, size), None
    try:
        text = f.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return "", None
    definitions, references, _how = code_map.read(suffix, text)
    return "", (text.count("\n") + 1, definitions, references)


def build_plan():
    """Walks the project and returns {top-level folder: [lines]}. Files that did not change are not read again.

    The code files are ranked by the references between them (`code_map.rank`): in a folder, the files the others use
    come first (the most used first), then the others by name; at most 25 files per folder."""
    folders, code = [], {}
    for current, subfolders, names in os.walk(str(_context.root())):
        subfolders[:] = sorted(
            s
            for s in subfolders
            if s not in _m.IGNORED_FOLDERS
            and not s.startswith(".")
            and not _m.path_ignored(Path(current) / s)
            and not fs_guard.skipped_in_walk(Path(current) / s, _context.root())
        )
        folder = Path(current)
        files = [
            n
            for n in sorted(names)
            if Path(n).suffix.lower() in PLAN_EXT
            and not n.startswith(".")
            and not fs_guard.skipped_in_walk(Path(current) / n, _context.root())
        ]
        if not files:
            continue
        entries = []
        for n in files:
            f = folder / n
            try:
                st = f.stat()
            except OSError:
                continue
            cached = PLAN_CACHE.get(str(f))
            if not (cached and cached[0] == st.st_mtime_ns and cached[1] == st.st_size):
                cached = (st.st_mtime_ns, st.st_size, *_read(f, st.st_size))
                PLAN_CACHE[str(f)] = cached
            if cached[3] is not None:
                code[str(f)] = (cached[3][1], cached[3][2])
            entries.append((n, str(f), cached))
        folders.append((folder.relative_to(_context.root()).as_posix(), entries, len(files)))
    ranks, uses = code_map.rank(code)
    sections = {}
    for relative, entries, count in folders:
        section = relative.split("/")[0] if relative != "." else "."
        lines = sections.setdefault(section, [])
        lines.append("" if relative == "." else relative + "/")

        def used(entry):
            return ranks[entry[1]] if uses.get(entry[1]) else 0.0

        for n, path, cached in sorted(entries, key=lambda entry: (-used(entry), entry[0]))[:25]:
            summary, found = cached[2], cached[3]
            if found is not None:
                names = code_map.ordered_symbols(found[1], uses.get(path, {}))[:MAX_NAMES]
                summary = f"{found[0]} l." + (" : " + ", ".join(names) if names else "")
            lines.append(f"  {n} ({summary})" if summary else "  " + n)
        if count > 25:
            lines.append(f"  ... +{count - 25} autres fichiers")
    return sections


def refresh_plan(force=False):
    """Rebuilds the map in the background. Never blocks: the turn in progress uses the last version."""
    state = PLAN.state()  # the map of this folder, written by the thread below whatever folder it would see
    if state["en_cours"] or (not force and state["valide"] and time.time() - state["date"] < PLAN_TIMEOUT):
        return
    state["en_cours"] = True

    def work():
        try:
            state["sections"], state["date"], state["valide"] = build_plan(), time.time(), True
        except Exception as error:  # noqa: BLE001
            _m.log_event(f"Plan du projet impossible : {error!r}")
        finally:
            state["en_cours"] = False

    threading.Thread(target=_context.carry(work), daemon=True).start()


# (folder, conversation) -> (names, sections): the map a conversation started with, kept while the files stay the same
# (see `conversation_sections`). Oldest dropped beyond STICKY_MAX.
STICKY = {}
STICKY_MAX = 64


def _names(sections):
    """The files and folders of a map without what is said of them (lines, functions): what makes it a different map."""
    return tuple(
        (name, tuple(re.sub(r" \(.*\)$", "", line) for line in lines)) for name, lines in sorted(sections.items())
    )


def conversation_sections(conversation):
    """The map to show in a conversation: the one it already has while the same files are there, else the current one.

    An edit changes a line count or a function name in the map; it sits in the system message, so the engine would read the
    whole conversation again at the next turn (ADR 0013). The model made the edit and has it in front of it, and the map
    already says it may be late: so the map of the conversation changes when a file appears or disappears, not when one
    is edited. Without a conversation (a task with no history), the current map."""
    current = PLAN["sections"]
    if not conversation:
        return current
    key = (str(_context.root()), str(conversation))
    names = _names(current)
    kept = STICKY.get(key)
    if kept and kept[0] == names:
        return kept[1]
    STICKY.pop(key, None)
    STICKY[key] = (names, current)
    while len(STICKY) > STICKY_MAX:
        del STICKY[next(iter(STICKY))]
    return current


def plan_text(budget, cut_note=None, sections=None):
    """The map, shared out equally between the top-level folders so that it fits in `budget` characters.

    A big folder does not crowd out the others. `cut_note` is written where a folder is cut (default: "use lister"; when
    the `lister` tool is not offered, the small window says what to do instead). `sections` is a map already taken
    (a turn keeps the one it started with); by default, the current map of the folder.
    """
    cut_note = cut_note or "  ... (suite : utilise « lister »)"
    sections = {k: "\n".join(v) for k, v in (PLAN["sections"] if sections is None else sections).items() if v}
    if not sections or budget < 300:
        return ""
    remaining, free, parts = budget, len(sections), {}
    # Small folders take what they need; the rest goes to the big ones.
    for name, text in sorted(sections.items(), key=lambda kv: len(kv[1])):
        part = max(200, remaining // free)
        if len(text) > part:
            cut = text[:part].rsplit("\n", 1)[0]
            text = cut + "\n" + cut_note
        parts[name] = text
        remaining -= len(text)
        free -= 1
    return "\n".join(parts[k] for k in sorted(parts, key=lambda k: (k != ".", k)))


# The state this module keeps, declared for a new context and its conformance test (ADR 0014, stage 3).
_context.register(__name__, PLAN_CACHE)
_context.register(__name__, STICKY)
