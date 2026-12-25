"""`/api/v1/creations`: the documents, pages, diagrams and code kept beside a conversation (ADR 0062, `lutin.creations`).

A session reads and edits them, as it does its conversations. Writing one in a folder of this machine needs the right to
configure, like every other file route; the guard of the file tools decides of the path."""

from __future__ import annotations

import urllib.error
import urllib.parse

from .. import app_context as _context
from .. import creation_passage, creations, research
from .. import projects as _projects
from ..core_proxy import lazy_core as _m  # core imports this module back: see core_proxy
from ..i18n import t as _t
from .routing import CONFIGURATOR, READ, SESSION, ApiError, Binary, route

STATUS = {"not_found": 404, "changed": 409, "exists": 409, "too_big": 413, "empty": 502}


def _do(action, *args, **options):
    try:
        return action(*args, **options)
    except creations.CreationError as error:
        code = "invalid_request" if error.code == "invalid" else error.code
        raise ApiError(STATUS.get(error.code, 400), code, str(error)) from None


def _fields(request, allowed):
    body = request.body if isinstance(request.body, dict) else {}
    if set(body) - set(allowed):
        raise ApiError(400, "invalid_request", _t("Champs acceptés : {}.").format(", ".join(allowed)))
    return body


def _view(ident, version=None):
    return {**_do(creations.view, ident, version), "research": research.of_creation(ident)}


def _number(value, name):
    if value in (None, ""):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        raise ApiError(400, "invalid_request", _t("Valeur invalide pour « {} ».").format(name)) from None


@route("GET", "/creations", SESSION)
def list_creations(request):
    """The creations, the last changed first: `?conversation=` for those of one, `?q=` to look for words in the titles
    and the texts. `{creations: [{id, conversation, conversation_title, kind, language, title, created, updated, version,
    size, start}]}`; `start` is the beginning of the text."""
    from .. import store

    conversation = str(request.query.get("conversation") or "")
    found = creations.listing(conversation, str(request.query.get("q") or "").strip()[:200])
    titles = {}
    for one in found:
        ident = one["conversation"]
        if ident not in titles:
            titles[ident] = (store.summary(ident) or {}).get("titre", "")
        one["conversation_title"] = titles[ident]
    return {"creations": found}


@route("POST", "/creations", SESSION)
def create_creation(request):
    """`{conversation, kind, title, content, language?}`: what an answer holds (a long text, a code block), opened
    beside. 201 with the creation."""
    body = _fields(request, ("conversation", "kind", "title", "content", "language"))
    if not _m.conv_exists(str(body.get("conversation") or "")):
        raise ApiError(404, "not_found", _t("Conversation introuvable."))
    for one in creations.listing(body["conversation"]):  # opened twice: the same one
        if one["kind"] == body.get("kind") and creations.view(one["id"])["content"] == body.get("content"):
            return _view(one["id"])
    ident = _do(
        creations.create,
        body["conversation"],
        body.get("kind"),
        body.get("title"),
        body.get("content"),
        "lutin",
        "",
        body.get("language") or "",
    )
    return 201, _view(ident)


@route("GET", "/creations/{id}", SESSION)
def read_creation(request):
    """One creation with the text of `?version=` (the last one by default) and the list of its versions. `research`: the
    id of the research it is the report of, "" for any other."""
    return _view(request.params["id"], _number(request.query.get("version"), "version"))


@route("PATCH", "/creations/{id}", SESSION)
def change_creation(request):
    """`{content, base}` writes a version by the person (409 `changed` when a newer one than `base` exists), `{title}`
    renames, `{restore: n}` puts an older version back as a new one. Answers the creation."""
    body = _fields(request, ("content", "base", "title", "restore"))
    ident = request.params["id"]
    if "title" in body:
        _do(creations.rename, ident, body["title"])
    if "restore" in body:
        _do(creations.restore, ident, _number(body["restore"], "restore"))
    if "content" in body:
        _do(creations.change, ident, body["content"], "person", "", _number(body.get("base"), "base"))
    return _view(ident)


@route("POST", "/creations/{id}/passage", SESSION)
def passage_of_creation(request):
    """`{from, to, text, action, request?}`: the model of this machine works on the passage `text`, which stands between
    the two places in the last version (409 `changed` otherwise). `action`: `rewrite`, `shorten`, `longer`, `explain`,
    `fix`, or `ask` with a `request`. Answers `{text}`, a proposal: nothing is written, nothing leaves for the Internet.
    409 `turn_running` during an answer of the conversation, 503 `engine_unreachable`."""
    body = _fields(request, ("from", "to", "text", "action", "request"))
    ident = request.params["id"]
    if _do(creations.view, ident)["conversation"] in _m.ACTIVE_TURNS:
        raise ApiError(409, "turn_running", _t("Une réponse est en cours dans cette conversation."))
    try:
        text = _do(
            creation_passage.propose,
            ident,
            body.get("from"),
            body.get("to"),
            body.get("text"),
            body.get("action"),
            body.get("request") or "",
        )
    except (OSError, ValueError, urllib.error.URLError) as failed:
        raise ApiError(503, "engine_unreachable", str(failed)) from None
    return {"text": text}


@route("DELETE", "/creations/{id}", SESSION)
def delete_creation(request):
    """Deletes a creation and its versions for good. A file it was saved to stays."""
    _do(creations.remove, request.params["id"])
    return {"deleted": True}


@route("GET", "/creations/{id}/file", READ)
def download_creation(request):
    """The creation as a file: as it is, or `?format=pdf|docx` for a document. Always a download."""
    wanted = str(request.query.get("format") or "")
    if wanted not in ("", "pdf", "docx"):
        raise ApiError(400, "invalid_request", _t("Valeur invalide pour « {} ».").format("format"))
    version = _number(request.query.get("version"), "version")
    name, data = _do(creations.as_file, request.params["id"], version, "." + wanted if wanted else "")
    return Binary(
        data,
        "application/octet-stream",
        {
            "Content-Disposition": "attachment; filename*=UTF-8''" + urllib.parse.quote(name),
            "Content-Security-Policy": "default-src 'none'; sandbox",
            "X-Content-Type-Options": "nosniff",
        },
    )


@route("POST", "/creations/{id}/save", CONFIGURATOR)
def save_creation(request):
    """`{path, replace?, version?}` writes it in the working folder of its conversation (`.pdf` and `.docx` build the
    document). 409 `exists` unless `replace` is true (the file is then backed up first), 403 `path_refused` for a place
    the file tools refuse. Answers `{path, folder, backup}`."""
    from .. import store

    body = _fields(request, ("path", "replace", "version"))
    path = str(body.get("path") or "").strip()
    if not path:
        raise ApiError(400, "invalid_request", _t("Donne un nom de fichier."))
    ident = request.params["id"]
    conversation = _do(creations.view, ident)["conversation"]
    kept = store.read(conversation) or (_m.conv_read(conversation) if _m.conv_exists(conversation) else {})
    project = _projects.get(_projects.of_conversation(kept)) if kept else None
    folder = project["folders"][0] if project and project.get("folders") else None
    try:
        with _context.turn_root(folder):
            done = _do(
                creations.save_to_folder,
                ident,
                path,
                _number(body.get("version"), "version"),
                body.get("replace") is True,
            )
            return {**done, "folder": str(_context.root())}
    except _m.ToolError as error:
        raise ApiError(403, "path_refused", str(error)) from None
    except OSError as error:
        raise ApiError(400, "write_failed", _t("Le fichier n'a pas pu être écrit : {}").format(error)) from None
