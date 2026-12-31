"""The requests the person is asked about before they leave (ADR 0057, D.3), and the one-time permissions.

A conversation whose project lets nothing go to the Internet is refused by the gate, and the exact request is kept here,
in memory, so that the person reads what would leave rather than a description of it. They may then allow it for this
time: the permission is good for the next turn of that conversation, within ALLOWED_FOR seconds, and is used up by it. Or
for that conversation: it then holds for its next turns, until Lutin stops.
"""

from __future__ import annotations

import json
import secrets
import threading
import time
from collections import OrderedDict

from . import app_context as _context
from . import outbound_log

KEPT_MAX, KEPT_FOR = 20, 3600
ALLOWED_FOR = 600
_LOCK = threading.Lock()
_WAITING: OrderedDict[str, dict] = OrderedDict()
_ALLOWED: dict[str, float] = {}
_WHOLE: set[str] = set()  # the conversations allowed as a whole
_context.register(__name__, _WAITING, _ALLOWED, _WHOLE)


def keep(*, conversation, service, host, model, wire, masked, hidden, estimate) -> str:
    """Keep a request that did not leave. Returns its id."""
    ident = secrets.token_hex(8)
    text = json.dumps(outbound_log.without_pictures(wire), ensure_ascii=False, indent=1)
    with _LOCK:
        for old in [key for key, entry in _WAITING.items() if entry["conversation"] == conversation]:
            del _WAITING[old]
        _WAITING[ident] = {
            "id": ident,
            "conversation": conversation,
            "service": service,
            "host": host,
            "model": model,
            "text": text,
            "bytes": len(json.dumps(wire).encode("utf-8")),
            "masked": masked,
            "hidden": list(hidden),
            "estimate": estimate,
            "at": time.monotonic(),
        }
        while len(_WAITING) > KEPT_MAX:
            _WAITING.popitem(last=False)
    return ident


def get(ident) -> dict | None:
    """The request kept under this id, or None when it is unknown or too old."""
    with _LOCK:
        entry = _WAITING.get(ident)
        if entry is None or time.monotonic() - entry["at"] > KEPT_FOR:
            return None
        return {key: value for key, value in entry.items() if key != "at"}


def allow(ident, whole=False) -> str | None:
    """Let the conversation of this request send its next turn, or all of them (`whole`). Returns the conversation, or None
    when it is unknown."""
    entry = get(ident)
    if entry is None:
        return None
    with _LOCK:
        if whole:
            _WHOLE.add(entry["conversation"])
        else:
            _ALLOWED[entry["conversation"]] = time.monotonic() + ALLOWED_FOR
    return entry["conversation"]


def forget(conversation):
    """What was allowed for this conversation no longer is."""
    with _LOCK:
        _WHOLE.discard(conversation)
        _ALLOWED.pop(conversation, None)


def take_permission(conversation) -> bool:
    """Was the next turn of this conversation allowed? Asked once, at its start: a permission for one turn is used up."""
    with _LOCK:
        if conversation in _WHOLE:
            return True
        until = _ALLOWED.pop(conversation, None)
    return until is not None and time.monotonic() < until
