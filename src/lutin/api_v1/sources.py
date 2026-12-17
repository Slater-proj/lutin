"""A source of the map read by the person (2.2 step 6.2, plan §3.8): the chips of the chat open the exact passage that
`carte`, `rappeler`, `lire_source` or `sous_question` cited, in a side panel.

The text is read by the same path as the tool `lire_source` (`source_reading.read`, ADR 0039): a range of messages of a
saved conversation, masked, or a file of the project as it is now, through the guard of the file tools (`safe_path`),
with the warning when it changed since the map read it. A file is read in the main folder of the project of the
conversation that cites it, as the turn of that conversation reads it."""

from __future__ import annotations

from .. import app_context as _context
from .. import failures, source_reading, store
from .. import projects as _projects
from ..core_proxy import lazy_core as _m  # core imports this module back: see core_proxy
from ..i18n import t as _t
from .routing import ApiError, SESSION, route

ID_MAX = 1_000  # the longest id accepted (a path of a project file)


def _folder(project: str):
    """The main folder of `project`, or None (the process's folder, as for a turn without a project)."""
    found = _projects.get(project) if project else None
    return found["folders"][0] if found and found.get("folders") else None


@route("GET", "/sources", SESSION)
def read_source(request):
    """`?id=conv:<id> | part:<id>:<n> | file:<path>`, with `conversation` (the conversation that cites it: its project
    gives the folder of a file), `from` and `to` (message positions or file lines): `{id, text}`, the text the tool
    `lire_source` returns, masked. 400 `invalid_request` for an id that is not a source, 404 `not_found` for a source
    that no longer exists, 403 `path_refused` for a file the file tools refuse."""
    query = request.query
    ident = str(query.get("id") or "").strip()
    if not ident or len(ident) > ID_MAX:
        raise ApiError(400, "invalid_request", _t("Paramètre attendu : id (conv:…, part:…:n ou file:…)."))
    try:
        source_reading.parse(ident)
    except _m.ToolError as error:
        raise ApiError(400, "invalid_request", str(error)) from None
    project = ""
    if query.get("conversation"):
        conversation = store.read(query["conversation"])
        if not conversation and _m.conv_exists(query["conversation"]):
            conversation = _m.conv_read(query["conversation"])  # a temporary chat, kept in memory only
        if not conversation:
            raise ApiError(404, "not_found", _t("Conversation introuvable."))
        project = _projects.of_conversation(conversation)
    try:
        with _context.turn_root(_folder(project)):
            text = source_reading.read(ident, query.get("from"), query.get("to"), project, source_reading.MAX_CHARS)
    except _m.ToolError as error:
        if getattr(error, "category", "") == failures.SECURITY:
            raise ApiError(403, "path_refused", str(error)) from None
        raise ApiError(404, "not_found", str(error)) from None
    return {"id": ident, "text": text}
