"""Operations that run inside one request (removing a model, deleting a conversation), shown in the activity bar of every screen.

Downloads and installations are background tasks that report their own progress. These operations end with their request,
so only the screen that made the request would see them. The maintainer asked (2026-11-21) that a removal of a model or of
a conversation be seen wherever the person is. `track` registers the operation while it runs (removing a 20 GB model from a
network disk takes a while) and keeps how it ended for a moment afterwards, as the engine tasks do.
"""

import itertools
import threading
import time
from contextlib import contextmanager
from . import app_context as _context

KEEP_DONE_S = 8  # what ended well goes by itself
KEEP_FAILED_S = 120  # a failure stays longer: the bar keeps it until it is closed, or until this delay

_LOCK = threading.Lock()
_NEXT = itertools.count(1)
_ITEMS = {}  # id -> {id, kind, name, action, state, text, done, total, finished_at, ends}


@contextmanager
def track(kind, name, action):
    """Lists the operation while the `with` block runs, as "done" or "failed" (with the error text if it raises).

    Usage: `with track("model", "qwen3:8b", "remove"):`. The exception still propagates after it is recorded. The block
    receives `follow(text, done, total)`, to say how far it is when it knows.
    """
    ident = f"{kind}:{name}#{next(_NEXT)}"
    with _LOCK:
        _ITEMS[ident] = {
            "id": ident,
            "kind": kind,
            "name": str(name),
            "action": action,
            "state": "running",
            "text": "",
            "done": 0,
            "total": 0,
            "finished_at": 0,
            "ends": 0,
        }

    def follow(text="", done=0, total=0):
        with _LOCK:
            item = _ITEMS.get(ident)
            if item is not None:
                item.update(text=str(text or ""), done=int(done or 0), total=int(total or 0))

    try:
        yield follow
    except BaseException as failed:
        _end(ident, "failed", str(failed) or type(failed).__name__, KEEP_FAILED_S)
        raise
    _end(ident, "done", "", KEEP_DONE_S)


def _end(ident, state, text, keep):
    now = time.time()
    with _LOCK:
        item = _ITEMS.get(ident)
        if item is not None:
            item.update(state=state, text=text, finished_at=int(now), ends=now + keep)


def items(now=None):
    """The operations running, and those that ended a moment ago, oldest first, in the shape of GET /activity.

    Entries whose keep-delay has passed are dropped here (`now` defaults to the current time).
    """
    now = time.time() if now is None else now
    with _LOCK:
        for ident in [ident for ident, item in _ITEMS.items() if item["ends"] and item["ends"] < now]:
            del _ITEMS[ident]
        return [{key: value for key, value in item.items() if key != "ends"} for item in _ITEMS.values()]


def forget():
    """For tests: forgets every operation."""
    with _LOCK:
        _ITEMS.clear()


# The state this module keeps, declared for a new context and its conformance test (ADR 0014, stage 3).
_context.register(__name__, _ITEMS)
