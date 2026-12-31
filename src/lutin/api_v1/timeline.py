"""What happened on this machine, in lanes (3.0 C.5)."""

from __future__ import annotations

from .. import timeline as _timeline
from ..i18n import t as _t
from .routing import ApiError, SESSION, route


@route("GET", "/timeline", SESSION)
def timeline(request):
    """What happened in the last `?hours=` (24, from 1 to 168): `{from, to, lanes: [{id, more, blocks: [{start, end, state, title, conversation,
    count, ...}]}]}`. The lanes: `answers` (with `model`, `tokens`), `agents` (missions), `automations` (runs of scheduled tasks), `changes`
    (with `targets`: files and commands), `outside` (what left the machine, with `place`, `send`, `cost`). Times in seconds, blocks oldest
    first; `state`: done, failed, stopped, running or waiting. Never the text of a message."""
    try:
        hours = int(request.query.get("hours") or 24)
    except ValueError:
        hours = 0
    if not 1 <= hours <= _timeline.MAX_HOURS:
        raise ApiError(
            400, "invalid_request", _t("Valeur invalide pour « {} » (attendu : {}).").format("hours", "1-168")
        )
    return _timeline.read(hours)
