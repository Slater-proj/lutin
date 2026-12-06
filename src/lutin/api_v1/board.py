"""/api/v1/board: the durable task board, cards with claims for workers (RUNTIME-020, ADR 0025).

The cards are the tasks of the tree (`/tasks` shows them too). Reading is `session`; every change is `configurator`: adding
a card, accepting it out of triage, claiming it for a worker, the worker's heartbeat, result and failure, the independent
review, taking back the claims that ran out. A claim is a token with an expiry (the worker keeps it alive with heartbeats);
a request that carries a token the board took back is refused (409 `lost_claim`).
"""

from __future__ import annotations

from .. import task_board as _board
from .. import task_tree as _tree
from ..i18n import t as _t
from .routing import CONFIGURATOR, SESSION, ApiError, route

STATUS = {"not_found": 404, "claimed": 409, "not_ready": 409, "lost_claim": 409, "not_independent": 409}


def _guard(call):
    try:
        return call()
    except _board.BoardError as error:
        raise ApiError(STATUS.get(error.code, 400), error.code, str(error)) from None
    except _tree.TreeError as error:
        raise ApiError(
            409 if error.code in ("transition_refused", "tasks_not_migrated") else 400, error.code, str(error)
        ) from None


def _body(request, allowed, required=()):
    body = request.body if request.body is not None else {}
    if not isinstance(body, dict) or set(body) - set(allowed) or any(name not in body for name in required):
        raise ApiError(400, "invalid_request", _t("Champs acceptés : {}.").format(", ".join(allowed) or "-"))
    return body


def _ttl(body):
    ttl = body.get("ttl", _board.CLAIM_TTL_S)
    if isinstance(ttl, bool) or not isinstance(ttl, int) or not 10 <= ttl <= 3600:
        raise ApiError(400, "invalid_request", _t("« ttl » est un nombre de secondes entre 10 et 3600."))
    return ttl


@route("GET", "/board", SESSION)
def board_columns(request):
    """`{columns: {triage, ready, running, blocked, review, completed, failed: [card]}}`: a card is a task of the tree with
    its `column`, its `claim` (`owner`, `expires`, `expired`) and who submitted its result."""
    return {"columns": _guard(_board.columns)}


@route("POST", "/board/cards", CONFIGURATOR)
def board_add(request):
    """`{title, goal?, parent?, depends?: [ids], budget?: {attempts?, hours?}, triage?}`: 201 and the card. It starts ready
    (the person adds it); `triage: true` keeps it out of reach until `accept`."""
    body = _body(request, ("title", "goal", "parent", "depends", "budget", "triage"), ("title",))
    depends = body.get("depends") or []
    if not isinstance(depends, list) or not all(isinstance(d, str) for d in depends):
        raise ApiError(400, "invalid_request", _t("« depends » est une liste d'identifiants."))
    return 201, _guard(
        lambda: _board.add(
            body["title"],
            goal=body.get("goal", ""),
            parent=body.get("parent", ""),
            depends=depends,
            budget=body.get("budget"),
            triage=bool(body["triage"]) if "triage" in body else None,
        )
    )


@route("POST", "/board/cards/{id}/accept", CONFIGURATOR)
def board_accept(request):
    """The person accepts a card out of triage."""
    _body(request, ())
    return _guard(lambda: _board.accept(request.params["id"]))


@route("POST", "/board/claim", CONFIGURATOR)
def board_claim(request):
    """`{worker, card?, ttl?: 10-3600 (300)}`: takes the card asked for, else the first ready one: `{id, token, expires,
    owner}`, or `{claim: null}` when nothing is ready. 409 `claimed` when another worker holds the card."""
    body = _body(request, ("worker", "card", "ttl"), ("worker",))
    taken = _guard(lambda: _board.claim(body["worker"], body.get("card"), ttl=_ttl(body)))
    return taken if taken is not None else {"claim": None}


@route("POST", "/board/cards/{id}/heartbeat", CONFIGURATOR)
def board_heartbeat(request):
    """`{token, ttl?}`: the worker is alive, the claim runs on: `{expires}`. 409 `lost_claim` once the board took it back."""
    body = _body(request, ("token", "ttl"), ("token",))
    return {"expires": _guard(lambda: _board.heartbeat(request.params["id"], str(body["token"]), ttl=_ttl(body)))}


@route("POST", "/board/cards/{id}/submit", CONFIGURATOR)
def board_submit(request):
    """`{token, result?, review?: true}`: the worker finished; the card waits in `review` (or is completed when `review` is
    false). 409 `lost_claim` for a claim the board took back."""
    body = _body(request, ("token", "result", "review"), ("token",))
    return _guard(
        lambda: _board.submit(
            request.params["id"], str(body["token"]), body.get("result", ""), review=bool(body.get("review", True))
        )
    )


@route("POST", "/board/cards/{id}/fail", CONFIGURATOR)
def board_fail(request):
    """`{token, error?}`: the worker's attempt failed; the card is tried again while its budget allows, else it fails."""
    body = _body(request, ("token", "error"), ("token",))
    return _guard(lambda: _board.fail(request.params["id"], str(body["token"]), body.get("error", "")))


@route("POST", "/board/cards/{id}/review", CONFIGURATOR)
def board_review(request):
    """`{reviewer, approve, note?}`: an independent review of a card in `review`; the reviewer is not the worker who
    submitted it (409 `not_independent`). Approved, the card is completed; refused, it is ready again with the note."""
    body = _body(request, ("reviewer", "approve", "note"), ("reviewer", "approve"))
    if not isinstance(body["approve"], bool):
        raise ApiError(400, "invalid_request", _t("« approve » est vrai ou faux."))
    return _guard(lambda: _board.review(request.params["id"], body["reviewer"], body["approve"], body.get("note", "")))


@route("POST", "/board/reclaim", CONFIGURATOR)
def board_reclaim(request):
    """Takes back the cards whose claim ran out: `{reclaimed: [ids]}`. Each counts a failed attempt and is tried again."""
    _body(request, ())
    return {"reclaimed": _guard(_board.reclaim_expired)}
