"""The creations of a conversation (ADR 0062): a document, a page, a diagram or a piece of code kept beside the chat, with its versions.

A long text rewritten in the middle of a conversation is lost in it: the person scrolls, compares by eye, and the model
sends the whole thing again for one word. A creation has a place of its own. The model writes it with the tool
`creation`, changes only the words that change, and every change is a version; the person edits it too, goes back, or
saves it in a folder.

It is never a file of the person until they save it: the tool asks for no approval, touches no folder, and a page runs
in a frame without origin, session or network (`web_app.creation_page`). A creation belongs to its conversation and
goes away with it. One made in a temporary chat stays in memory.
"""

from __future__ import annotations

import re
import secrets
import sqlite3
from datetime import datetime

from . import app_context as _context
from .core_proxy import lazy_core as _m
from .i18n import t as _t

KINDS = ("document", "page", "diagram", "code")
TOOL_KINDS = {"document": "document", "page": "page", "schema": "diagram", "code": "code"}  # what the model says
AUTHORS = ("lutin", "person")
MAX_CONTENT = 1_000_000  # characters of one version
MAX_VERSIONS = 50  # of one creation: the oldest goes first
MAX_CREATIONS = 200  # in one conversation
MAX_TITLE = 120
MAX_REQUEST = 300
READ_MAX = 40_000  # what the model reads of one at once
RE_ID = re.compile(r"^[0-9a-f]{8}$")
RE_MENTION = re.compile(r"creation:([0-9a-f]{8})")
RE_LANGUAGE = re.compile(r"^[A-Za-z0-9+#.\-]{0,24}$")

_MEMORY = {}  # the connection that holds the creations of the temporary chats
_READY = {}  # the connection whose tables were looked for


class CreationError(ValueError):
    """What a caller did wrong. `code`: `not_found`, `invalid`, `changed` (a newer version exists), `too_big`."""

    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def _tables(connection):
    connection.execute(
        "CREATE TABLE IF NOT EXISTS creations (id TEXT PRIMARY KEY, conversation TEXT NOT NULL, kind TEXT NOT NULL,"
        " language TEXT NOT NULL DEFAULT '', title TEXT NOT NULL, created TEXT NOT NULL, updated TEXT NOT NULL,"
        " seen INTEGER NOT NULL DEFAULT 0)"  # `seen`: the last version the model wrote or read
    )
    connection.execute(
        "CREATE TABLE IF NOT EXISTS creation_versions (creation TEXT NOT NULL, n INTEGER NOT NULL, author TEXT NOT NULL,"
        " request TEXT NOT NULL DEFAULT '', content TEXT NOT NULL, created TEXT NOT NULL, PRIMARY KEY (creation, n))"
    )
    connection.execute("CREATE INDEX IF NOT EXISTS creations_by_conversation ON creations (conversation, updated)")


def _database():
    """The database in use, with the two tables. They are new and hold nothing of an older Lutin: no migration to accept."""
    from . import store

    connection = store.ready()
    if _READY.get("connection") is not connection:
        _tables(connection)
        _READY["connection"] = connection
    return connection


def _in_memory():
    if _MEMORY.get("connection") is None:
        _MEMORY["connection"] = sqlite3.connect(":memory:", check_same_thread=False, isolation_level=None)
        _tables(_MEMORY["connection"])
    return _MEMORY["connection"]


def _of_conversation(conversation):
    from . import storage

    return _in_memory() if storage.is_temporary(conversation) else _database()


def _lock():
    from . import store

    return store.LOCK


def _now():
    return datetime.now().isoformat(timespec="seconds")


def _where(ident):
    """(connection, row) of a creation, kept or in memory."""
    if isinstance(ident, str) and RE_ID.match(ident):
        for connection in (_database(), _MEMORY.get("connection")):
            row = (
                connection
                and connection.execute(
                    "SELECT id, conversation, kind, language, title, created, updated, seen FROM creations WHERE id = ?",
                    (ident,),
                ).fetchone()
            )
            if row:
                keys = ("id", "conversation", "kind", "language", "title", "created", "updated", "seen")
                return connection, dict(zip(keys, row, strict=True))
    raise CreationError("not_found", _t("Cette création n'existe plus."))


def _title(value):
    title = " ".join(str(value or "").split())[:MAX_TITLE]
    if not title:
        raise CreationError("invalid", _t("Donne un titre à la création."))
    return title


def page_of(content):
    """The page in what a model gave for one. Some write a title and a block of code around it, as in a conversation: the
    page would then show « ```html » and its own source."""
    text = str(content or "")
    if text.lstrip()[:1] == "<":
        return text
    block = re.search(r"```(?:html?|svg)?[ \t]*\r?\n(\s*<.*?)(?:\r?\n```|\Z)", text, re.S | re.I)
    if block:
        return block.group(1).strip() + "\n"
    titled = re.match(r"\s*(?:#{1,6} [^\n]*\n\s*)+(?=<)", text)
    return text[titled.end() :] if titled else text


def _content(value):
    if not isinstance(value, str) or not value.strip():
        raise CreationError("invalid", _t("La création est vide : donne son contenu complet."))
    if len(value) > MAX_CONTENT:
        raise CreationError("too_big", _t("Création trop longue ({} caractères au plus).").format(MAX_CONTENT))
    return value.replace("\r\n", "\n")


def _add_version(connection, ident, author, content, request):
    """Writes the next version (inside the caller's transaction) and returns its number."""
    last = connection.execute("SELECT MAX(n) FROM creation_versions WHERE creation = ?", (ident,)).fetchone()[0] or 0
    now = _now()
    connection.execute(
        "INSERT INTO creation_versions (creation, n, author, request, content, created) VALUES (?, ?, ?, ?, ?, ?)",
        (ident, last + 1, author, " ".join(str(request or "").split())[:MAX_REQUEST], content, now),
    )
    connection.execute("DELETE FROM creation_versions WHERE creation = ? AND n <= ?", (ident, last + 1 - MAX_VERSIONS))
    connection.execute("UPDATE creations SET updated = ? WHERE id = ?", (now, ident))
    if author == "lutin":  # it knows its own text, unless a change of the person it never read is under it
        connection.execute(
            "UPDATE creations SET seen = ? WHERE id = ? AND NOT EXISTS (SELECT 1 FROM creation_versions v"
            " WHERE v.creation = creations.id AND v.author = 'person' AND v.n > creations.seen)",
            (last + 1, ident),
        )
    return last + 1


def _transaction(connection, action):
    with _lock():
        connection.execute("BEGIN IMMEDIATE")
        try:
            result = action()
            connection.execute("COMMIT")
            return result
        except BaseException:
            connection.execute("ROLLBACK")
            raise


# --- reading
def view(ident, version=None):
    """One creation: its fields, its versions without their text (newest first), and the text of `version` (the last one
    by default)."""
    with _lock():
        connection, found = _where(ident)
        rows = connection.execute(
            "SELECT n, author, request, created, LENGTH(content) FROM creation_versions WHERE creation = ? ORDER BY n DESC",
            (ident,),
        ).fetchall()
        wanted = rows[0][0] if version is None else version
        row = connection.execute(
            "SELECT content FROM creation_versions WHERE creation = ? AND n = ?", (ident, wanted)
        ).fetchone()
    if row is None:
        raise CreationError("not_found", _t("Cette version n'existe plus."))
    found.pop("seen")
    versions = [dict(zip(("n", "author", "request", "created", "size"), r, strict=True)) for r in rows]
    return {**found, "version": wanted, "content": row[0], "versions": versions}


def listing(conversation="", query="", limit=200):
    """The creations, the last changed first: of one conversation, or all of the kept ones (the library). `query` is looked
    for in the title and the text of the last version. The start of a page is longer: its head and its styles come before what it shows."""
    connection = _of_conversation(conversation) if conversation else _database()
    sql = (
        "SELECT c.id, c.conversation, c.kind, c.language, c.title, c.created, c.updated, v.n, LENGTH(v.content),"
        " SUBSTR(v.content, 1, CASE c.kind WHEN 'page' THEN 4000 ELSE 600 END) FROM creations c JOIN creation_versions v ON v.creation = c.id AND v.n ="
        " (SELECT MAX(n) FROM creation_versions WHERE creation = c.id) WHERE 1 = 1"
    )
    values = []
    if conversation:
        sql += " AND c.conversation = ?"
        values.append(conversation)
    if query:
        sql += " AND (c.title LIKE ? ESCAPE '\\' OR v.content LIKE ? ESCAPE '\\')"
        like = "%" + re.sub(r"([\\%_])", r"\\\1", query) + "%"
        values += [like, like]
    with _lock():
        rows = connection.execute(sql + " ORDER BY c.updated DESC, c.id LIMIT ?", (*values, limit)).fetchall()
    keys = ("id", "conversation", "kind", "language", "title", "created", "updated", "version", "size", "start")
    return [dict(zip(keys, row, strict=True)) for row in rows]


def kept(conversation):
    """Everything there is of the creations of a conversation, for a backup."""
    connection = _of_conversation(conversation)
    with _lock():
        out = []
        for ident, kind, language, title, created, updated in connection.execute(
            "SELECT id, kind, language, title, created, updated FROM creations WHERE conversation = ?", (conversation,)
        ).fetchall():
            versions = connection.execute(
                "SELECT n, author, request, content, created FROM creation_versions WHERE creation = ? ORDER BY n",
                (ident,),
            ).fetchall()
            out.append(
                {
                    "id": ident,
                    "conversation": conversation,
                    "kind": kind,
                    "language": language,
                    "title": title,
                    "created": created,
                    "updated": updated,
                    "versions": [
                        dict(zip(("n", "author", "request", "content", "created"), v, strict=True)) for v in versions
                    ],
                }
            )
    return out


# --- writing
def create(conversation, kind, title, content, author="lutin", request="", language=""):
    """A new creation of a conversation; returns its id."""
    if kind not in KINDS:
        raise CreationError("invalid", _t("Type de création inconnu : {}.").format(kind))
    title, content = _title(title), _content(page_of(content) if kind == "page" else content)
    language = str(language or "").strip()
    if not RE_LANGUAGE.match(language):
        language = ""
    if not conversation:
        raise CreationError("invalid", _t("Une création appartient à une conversation."))
    connection = _of_conversation(conversation)
    ident = secrets.token_hex(4)

    def write():
        count = connection.execute("SELECT COUNT(*) FROM creations WHERE conversation = ?", (conversation,)).fetchone()
        if count[0] >= MAX_CREATIONS:
            raise CreationError(
                "invalid", _t("{} créations au plus par conversation : supprime-en une.").format(MAX_CREATIONS)
            )
        now = _now()
        connection.execute(
            "INSERT INTO creations (id, conversation, kind, language, title, created, updated) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (ident, conversation, kind, language, title, now, now),
        )
        _add_version(connection, ident, author, content, request)

    _transaction(connection, write)
    return ident


def change(ident, content, author="person", request="", base=None):
    """A new version; returns its number. `base`: the version the change was made from, refused when a newer one exists
    (nothing is lost behind the back of whoever wrote it). The same text again is no version."""
    content = _content(content)

    def write():
        connection, _ = _where(ident)
        last, text = connection.execute(
            "SELECT n, content FROM creation_versions WHERE creation = ? ORDER BY n DESC LIMIT 1", (ident,)
        ).fetchone()
        if base is not None and base != last:
            raise CreationError("changed", _t("Une version plus récente existe : regarde-la avant d'enregistrer."))
        return last if text == content else _add_version(connection, ident, author, content, request)

    with _lock():
        connection, _ = _where(ident)
        return _transaction(connection, write)


def restore(ident, version):
    """An older version becomes the last one, as a new version: what came after it stays."""
    return change(ident, view(ident, version)["content"], "person", _t("Version {} remise").format(version))


def rename(ident, title):
    title = _title(title)
    with _lock():
        connection, _ = _where(ident)
        connection.execute("UPDATE creations SET title = ? WHERE id = ?", (title, ident))


def _delete(connection, column, value):
    def write():
        connection.execute(
            f"DELETE FROM creation_versions WHERE creation IN (SELECT id FROM creations WHERE {column} = ?)", (value,)
        )
        connection.execute(f"DELETE FROM creations WHERE {column} = ?", (value,))

    _transaction(connection, write)


def remove(ident):
    with _lock():
        connection, _ = _where(ident)
        _delete(connection, "id", ident)


def _hand_over(conversation):
    connection = _database()
    with _lock():
        own = {row[0] for row in connection.execute("SELECT id FROM creations WHERE conversation = ?", (conversation,))}
        if not own:
            return
        cited = connection.execute(
            "SELECT m.conversation, m.body FROM messages m JOIN conversations c ON c.id = m.conversation"
            " WHERE m.conversation <> ? AND m.body LIKE '%creation:%' ORDER BY c.maj DESC",
            (conversation,),
        )
        heirs = {}
        for other, body in cited:
            for ident in own.intersection(RE_MENTION.findall(body)):
                heirs.setdefault(ident, other)  # the last used of those that show it
        for ident, other in heirs.items():
            connection.execute("UPDATE creations SET conversation = ? WHERE id = ?", (other, ident))


def forget_conversation(conversation):
    """The conversation is deleted: its creations too, wherever they are. One that another conversation still shows (a
    copy, a branch: the text cites it) goes to that one instead."""
    _hand_over(conversation)
    for connection in (_database(), _MEMORY.get("connection")):
        if connection is not None:
            _delete(connection, "conversation", conversation)


def put_back(records):
    """The creations of a backup: those that are missing come back with their versions. Returns how many."""
    came = 0
    for record in records:
        if not (
            isinstance(record, dict)
            and RE_ID.match(str(record.get("id", "")))
            and record.get("kind") in KINDS
            and isinstance(record.get("versions"), list)
            and record["versions"]
        ):
            continue
        versions = [
            (int(v["n"]), v["author"] if v.get("author") in AUTHORS else "lutin", str(v.get("request") or ""), v)
            for v in record["versions"][-MAX_VERSIONS:]
        ]
        connection = _of_conversation(str(record["conversation"]))

        def write(record=record, versions=versions, connection=connection):
            if connection.execute("SELECT 1 FROM creations WHERE id = ?", (record["id"],)).fetchone():
                return 0
            connection.execute(
                "INSERT INTO creations (id, conversation, kind, language, title, created, updated, seen)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, 0)",
                (
                    record["id"],
                    str(record["conversation"]),
                    record["kind"],
                    str(record.get("language") or "")[:24],
                    _title(record.get("title")),
                    str(record.get("created") or _now()),
                    str(record.get("updated") or _now()),
                ),
            )
            for n, author, request, version in versions:
                connection.execute(
                    "INSERT INTO creation_versions (creation, n, author, request, content, created) VALUES (?, ?, ?, ?, ?, ?)",
                    (record["id"], n, author, request, _content(version["content"]), str(version.get("created") or "")),
                )
            return 1

        came += _transaction(connection, write)
    return came


# --- the file of one: what a download or a save in a folder writes
EXTENSIONS = {"document": ".md", "page": ".html", "diagram": ".mmd", "code": ".txt"}
CODE_EXTENSIONS = {
    "python": ".py", "py": ".py", "javascript": ".js", "js": ".js", "typescript": ".ts", "ts": ".ts", "json": ".json",
    "css": ".css", "sql": ".sql", "bash": ".sh", "sh": ".sh", "powershell": ".ps1", "yaml": ".yaml", "yml": ".yaml",
    "toml": ".toml", "xml": ".xml", "svg": ".svg", "csv": ".csv", "java": ".java", "c": ".c", "cpp": ".cpp",
    "csharp": ".cs", "go": ".go", "rust": ".rs", "php": ".php", "ruby": ".rb", "kotlin": ".kt", "swift": ".swift",
    "svelte": ".svelte", "vue": ".vue", "html": ".html", "markdown": ".md", "ini": ".ini", "lua": ".lua", "r": ".r",
}  # fmt: skip


def file_name(found, extension=""):
    """A plain file name made from the title, with the extension of its kind."""
    name = re.sub(r"[^\w .()\-]", "", found["title"], flags=re.UNICODE).strip(" .")[:80] or "creation"
    kind = (
        CODE_EXTENSIONS.get(found["language"].lower(), ".txt") if found["kind"] == "code" else EXTENSIONS[found["kind"]]
    )
    extension = extension or kind
    return name if name.lower().endswith(extension) else name + extension


def as_file(ident, version=None, extension=""):
    """(name, bytes) of a creation, as it is or as a PDF or Word document (`.pdf`, `.docx`; a document only)."""
    from . import documents

    found = view(ident, version)
    if not extension:
        return file_name(found), found["content"].encode("utf-8")
    builder = documents.FORMATS.get(extension)
    if builder is None or found["kind"] != "document" or len(found["content"]) > documents.MAX_SIZE:
        raise CreationError("invalid", _t("Seul un document s'enregistre en PDF ou en Word."))
    return file_name(found, extension), builder(found["content"], "")


def save_to_folder(ident, path, version=None, replace=False):
    """Writes the creation in the working folder of the turn, where the person asked. The guard of the file tools decides
    of the path; a file that is there is replaced only when the person said so, and it is backed up first."""
    from . import storage
    from .tools import backups, paths

    target = paths.safe_path(path, ecriture=True)
    extension = target.suffix.lower()
    _, data = as_file(ident, version, extension if extension in (".pdf", ".docx") else "")
    if target.is_dir():
        raise CreationError("invalid", _t("« {} » est un dossier : donne un nom de fichier.").format(path))
    if target.exists() and not replace:
        raise CreationError("exists", _t("« {} » existe déjà.").format(paths.rel(target)))
    backup = backups.back_up(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(target.name + "." + secrets.token_hex(3) + ".tmp")
    temporary.write_bytes(data)
    storage.replace_file(temporary, target)
    return {"path": paths.rel(target), "backup": backup}


# --- the tool of the model
def _own(ident, conv):
    """The creation the model names, when it belongs to this conversation. A branch of a conversation speaks of the
    creations of the one it left: it gets a copy, so that the first one keeps its own."""
    found = view(ident)
    if found["conversation"] == conv.get("id"):
        return found, False
    said = any(ident in RE_MENTION.findall(str(m.get("content") or "")) for m in conv.get("messages") or ())
    if not said:
        raise CreationError("not_found", _t("Cette création n'existe plus."))
    copy = create(conv["id"], found["kind"], found["title"], found["content"], "lutin", "", found["language"])
    return view(copy), True


def _replaced(text, old, new):
    count = text.count(old)
    if not old or count == 0:
        raise CreationError(
            "invalid",
            _t(
                "« ancien » n'est pas dans la création : relis-la (creation avec son id seul) et recopie le passage exact."
            ),
        )
    if count > 1:
        raise CreationError(
            "invalid", _t("« ancien » s'y trouve {} fois : donne un passage plus long, unique.").format(count)
        )
    return text.replace(old, new)


def tool(args, ctx):
    """The tool `creation`: a new one (`titre`, `type`, `contenu`), a change (`id` with `ancien` and `nouveau`, or with a
    whole `contenu`), or its text read again (`id` alone)."""
    from . import turn_secrets

    conv = ctx.get("conv") or {}
    ident = str(args.get("id") or "").strip().removeprefix("creation:")
    content, old = args.get("contenu"), args.get("ancien")
    request = _last_request(conv)
    try:
        if not ident:
            kind = TOOL_KINDS.get(str(args.get("type") or "document").strip().lower())
            if kind is None:
                raise CreationError("invalid", _t("Type inconnu : choisis parmi {}.").format(", ".join(TOOL_KINDS)))
            made = create(
                conv.get("id", ""), kind, args.get("titre"), turn_secrets.mask(content or ""), "lutin", request,
                str(args.get("langage") or ""),
            )  # fmt: skip
            return told(made, 1, args.get("titre"))
        found, copied = _own(ident, conv)
        ident = found["id"]
        if content is None and old is None:
            _seen(ident, found["version"])
            text = found["content"]
            start = max(0, int(args.get("debut") or 0))
            part = text[start : start + min(READ_MAX, int(ctx.get("plafond_resultat") or READ_MAX))]
            more = _t("\n[suite : debut={}]").format(start + len(part)) if start + len(part) < len(text) else ""
            return f"creation:{ident} « {found['title']} » (version {found['version']})\n\n{part}{more}"
        if old is not None:
            text = _replaced(found["content"], str(old), str(args.get("nouveau") or ""))
        else:
            seen = _last_seen(ident)
            if not copied and any(v["author"] == "person" and v["n"] > seen for v in found["versions"]):
                raise CreationError(
                    "invalid",
                    _t(
                        "La personne a modifié cette création depuis : relis-la (creation avec son id seul) et garde ses changements."
                    ),
                )
            text = page_of(content) if found["kind"] == "page" else content
        number = change(ident, turn_secrets.mask(text), "lutin", request)
        if args.get("titre") and str(args["titre"]).strip():
            rename(ident, args["titre"])
        return told(ident, number, args.get("titre") or found["title"])
    except CreationError as error:
        raise _m.ToolError(str(error)) from None
    except (TypeError, ValueError) as error:
        raise _m.ToolError(str(error)) from None


RE_FILE_ASKED = re.compile(
    r"\.html?\b|\b(?:fichiers?|dossiers?|enregistre\w*|sauvegarde\w*|files?|folders?|director(?:y|ies)|save)\b", re.I
)


def meant(args, ctx):
    """Is this document rather a creation? A small model writes « make me a page » into the folder with the document tool: the
    page belongs beside the conversation, where the person sees it, unless they spoke of a file, a folder, or a page already worked on."""
    path = str(args.get("chemin") or "")
    if not re.search(r"\.html?$", path, re.I) or "creation" not in ctx.get("outils_autorises", ()):
        return False
    if RE_FILE_ASKED.search(_last_request(ctx.get("conv") or {})) or re.search(r"[\\/]", path):
        return False
    # a file this conversation already worked on is still that file
    known = any(path in str(m.get("content") or "") for m in (ctx.get("conv") or {}).get("messages") or ())
    return not known and bool(str(args.get("contenu") or "").strip())


def told(ident, number, title):
    """What the tool answers once a creation is written: the thread draws its card from the first words."""
    return _t(
        "creation:{} « {} », version {} : enregistrée et ouverte à côté de la conversation. Ne recopie pas son contenu dans ta réponse : dis en une ou deux phrases ce que tu as fait."
    ).format(ident, " ".join(str(title).split())[:MAX_TITLE], number)


def _last_seen(ident):
    with _lock():
        return _where(ident)[1]["seen"]


def _seen(ident, number):
    with _lock():
        connection, _ = _where(ident)
        connection.execute("UPDATE creations SET seen = ? WHERE id = ?", (number, ident))


def _last_request(conv):
    """What the person asked, kept with the version it gave."""
    for message in reversed(conv.get("messages") or ()):
        if message.get("role") == "user":
            return str(message.get("content") or "")
    return ""


def _reset():
    """A new context (the tests): the temporary creations go away, the tables are looked for again."""
    _READY.clear()
    if _MEMORY.get("connection") is not None:
        _MEMORY["connection"].close()
    _MEMORY.clear()


_context.register(__name__, _MEMORY, _READY, reset=_reset)
