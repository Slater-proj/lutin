"""Deep research (ADR 0063, `lutin.research`): one question, a plan to agree on, pages read, a checked report beside the chat.

A session runs it, as it runs its conversations: the web is read under the rules of the web tools, the files under those
of the project of the conversation."""

from __future__ import annotations

from .. import research
from ..core_proxy import lazy_core as _m  # core imports this module back: see core_proxy
from ..i18n import t as _t
from .routing import SESSION, ApiError, route

STATUS = {"not_found": 404, "busy": 409, "wrong_state": 409}


def _do(action, *args, **options):
    try:
        return action(*args, **options)
    except research.ResearchError as error:
        code = "invalid_request" if error.code == "invalid" else error.code
        raise ApiError(STATUS.get(error.code, 400), code, str(error)) from None


def _conversation(request):
    ident = request.params["id"]
    if not _m.conv_exists(ident):
        raise ApiError(404, "not_found", _t("Conversation inconnue."))
    return ident


def _fields(request, allowed):
    body = request.body if isinstance(request.body, dict) else {}
    if set(body) - set(allowed):
        raise ApiError(400, "invalid_request", _t("Champs acceptés : {}.").format(", ".join(allowed)))
    return body


@route("GET", "/conversations/{id}/research", SESSION)
def research_of_conversation(request):
    """`{research}`: the last research of the conversation whose card is still open, without the passages, or null."""
    return {"research": research.of_conversation(_conversation(request))}


@route("POST", "/conversations/{id}/research", SESSION)
def start_research(request):
    """`{question, depth?: "quick"|"normal"|"full", sources?: {web, documents}, direct?}`: the plan is prepared by the model of this machine, then
    waits (`direct`: it goes on without waiting). 202 with the research. 409 `busy` while another one runs."""
    conversation = _conversation(request)
    body = _fields(request, ("question", "depth", "sources", "direct"))
    return 202, _do(
        research.start,
        conversation,
        body.get("question"),
        body.get("depth") or "normal",
        body.get("sources"),
        body.get("direct") is True,
    )


@route("GET", "/research/{id}", SESSION)
def read_research(request):
    """`{id, conversation, question, title, depth, limits, state, why, error, notes, parts: [{question, query, read, checks}],
    pages: [{n, part, url, title, site, date, cited}], now, preview, creation, seconds}`. `state`: `planning`, `plan` (waits for the person),
    `searching`, `writing`, `checking`, `done`, `paused`, `stopped`, `failed`. `?whole=1` adds the passage kept of each page
    (`text`) and the text of each part."""
    return _do(research.view, request.params["id"], request.query.get("whole") == "1")


@route("PATCH", "/research/{id}", SESSION)
def act_on_research(request):
    """`{action, parts?}`: `start` (with `parts: [{question, query}]` when the plan was changed), `pause`, `resume`, `finish` (write the
    report with what was read), `stop`, `close` (put the card away). 409 `wrong_state` when it does not apply now."""
    body = _fields(request, ("action", "parts"))
    return _do(research.act, request.params["id"], str(body.get("action") or ""), body.get("parts"))


@route("DELETE", "/research/{id}", SESSION)
def delete_research(request):
    """Stops it and forgets what was read. A report already written stays."""
    _do(research.remove, request.params["id"])
    return {"deleted": True}
