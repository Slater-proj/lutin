"""/api/v1/heartbeats: periodic checks inside an existing conversation, only when it is idle (V2 RUNTIME-021, ADR 0025).

A heartbeat belongs to one conversation. It is OFF when created: nothing runs until it is enabled. Reading is `session`; every
change is `configurator`. The ids are row ids (`heartbeat-1a2b3c4d`). Before the data migration M-3 the list is empty with a
notice and a change answers 409 `tasks_not_migrated`.
"""

from __future__ import annotations

from .. import heartbeats as _hb
from .. import tasks as _tasks
from ..i18n import t as _t
from .routing import CONFIGURATOR, SESSION, ApiError, route

_STATUS = {
    "invalid": (400, "invalid_request"),
    "not_found": (404, "not_found"),
    "conflict": (409, "conflict"),
    "tasks_not_migrated": (409, "tasks_not_migrated"),
}
CREATE_FIELDS = ("conversation", "every_minutes", "idle_minutes", "checklist", "enabled")


def _failure(error):
    status, code = _STATUS.get(error.code, (400, "invalid_request"))
    return ApiError(status, code, str(error))


def _fields(body, allowed):
    if not isinstance(body, dict) or not body or set(body) - set(allowed):
        raise ApiError(400, "invalid_request", _t("Champs acceptés : {}.").format(", ".join(allowed)))
    return body


def _one(ident):
    try:
        record = _hb.find(ident)
    except _hb.HeartbeatError as error:
        raise _failure(error) from None
    if record is None:
        raise ApiError(404, "not_found", _t("Ce battement n'existe plus."))
    return record


@route("GET", "/heartbeats", SESSION)
def heartbeats_list(request):
    """`{available, notice, heartbeats}`: each with `id`, `conversation`, `title`, `enabled`, `state` (`paused` while
    disabled, `pending`, `running`), `every_minutes`, `idle_minutes`, `checklist`, `next_tick` (empty while disabled),
    `last_tick`, `last_outcome` (`ok`, `attention`, `yielded`, `timeout`, `error`, `conversation_missing`), `runs` and `history` (the last
    ten ticks with how many missed ticks each one stands for). Empty, with a notice, before the data migration M-3."""
    available = _tasks.available()
    return {
        "available": available,
        "notice": "" if available else _t("Les battements attendent la mise à jour des données (M-3)."),
        "heartbeats": [_hb.view(h) for h in _hb.read()],
    }


@route("POST", "/heartbeats", CONFIGURATOR)
def heartbeats_create(request):
    """`{conversation, every_minutes?: 5-1440 (30), idle_minutes?: 1-1440 (10), checklist?: a text, enabled?: false}`: a
    heartbeat for an existing conversation, OFF unless `enabled` is true; the first tick is one period after it is enabled.
    404 for an unknown conversation, 409 `conflict` when it already has one."""
    body = _fields(request.body, CREATE_FIELDS)
    try:
        record = _hb.create(
            body.get("conversation"),
            body.get("every_minutes"),
            body.get("idle_minutes"),
            body.get("checklist"),
            body.get("enabled", False),
        )
    except _hb.HeartbeatError as error:
        raise _failure(error) from None
    return 201, _hb.view(record)


@route("GET", "/heartbeats/{id}", SESSION)
def heartbeats_read(request):
    """One heartbeat with its `events` (`created`, `state`, `tick` with its outcome and what the model said when something
    needed attention, `edited`, `recovered`), oldest first."""
    ident = request.params["id"]
    record = _one(ident)
    return dict(_hb.view(record), events=_hb.history(ident))


@route("PATCH", "/heartbeats/{id}", CONFIGURATOR)
def heartbeats_change(request):
    """Any of `enabled`, `every_minutes`, `idle_minutes`, `checklist`. Enabling, or changing the period, arms the next tick one
    period away: a heartbeat never runs the moment it is enabled."""
    ident = request.params["id"]
    body = _fields(request.body, ("enabled", "every_minutes", "idle_minutes", "checklist"))
    _one(ident)
    try:
        return _hb.view(_hb.change(ident, body))
    except _hb.HeartbeatError as error:
        raise _failure(error) from None


@route("DELETE", "/heartbeats/{id}", CONFIGURATOR)
def heartbeats_delete(request):
    """Deletes the heartbeat (and its history): `{removed: id}`. The conversation is untouched."""
    ident = request.params["id"]
    _one(ident)
    try:
        return {"removed": _hb.remove(ident)}
    except _hb.HeartbeatError as error:
        raise _failure(error) from None
