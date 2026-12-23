"""The requests the person is asked about before they leave (ADR 0057, D.3), and the one-time permissions.

A conversation whose project lets nothing go to the Internet is refused by the gate, and the exact request is kept here,
in memory, so that the person reads what would leave rather than a description of it. They may then allow it for this
time: the permission is good for the next turn of that conversation, within ALLOWED_FOR seconds, and is used up by it.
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
_context.register(__name__, _WAITING, _ALLOWED)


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


def allow_once(ident) -> str | None:
    """Let the conversation of this request send its next turn. Returns the conversation, or None when it is unknown."""
    entry = get(ident)
    if entry is None:
        return None
    with _LOCK:
        _ALLOWED[entry["conversation"]] = time.monotonic() + ALLOWED_FOR
    return entry["conversation"]


def take_permission(conversation) -> bool:
    """Was the next turn of this conversation allowed? Asked once, at its start: the permission is used up."""
    with _LOCK:
        until = _ALLOWED.pop(conversation, None)
    return until is not None and time.monotonic() < until
