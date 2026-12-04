"""The state of the turns that are running (plan step 5, item 2).

A turn is what `agent.tour` runs for one request of one conversation. Its state used to be implicit, and spread: a
conversation was "active" when its stop event was in `core.ACTIVE_TURNS` (set by whoever launched the turn),
"waiting" when an approval card or a memory question carried its id, and nothing told a turn that loads a model from
one that is frozen. The turn now says where it is, and the interface, the scheduler and the add-ons read it instead of
guessing.

The turn itself keeps this record: whoever launches it (the web server, a scheduled task, a mission, an add-on) has
nothing to do.
Every function is keyed by the conversation, and does nothing when no turn of that conversation is recorded: the parts
of a turn can be called alone.
"""

import threading
import time
from contextlib import contextmanager
from . import app_context as _context

# The turn works: it builds its context, the model writes, a tool runs.
RUNNING = "running"
# The turn waits for a person: an approval card, or the memory question.
WAITING_APPROVAL = "waiting_approval"
# The turn works but nothing has come out for STALL_AFTER_S: a model that loads, a long command, or something frozen.
STALLED = "stalled"
# Stop was asked: the turn is winding down.
CANCELLED = "cancelled"
STATES = (RUNNING, WAITING_APPROVAL, STALLED, CANCELLED)

# What a running turn is doing: the parts of the loop.
CONTEXT, MODEL, TOOL = "context", "model", "tool"
PHASES = (CONTEXT, MODEL, TOOL)

STALL_AFTER_S = 90

_LOCK = threading.Lock()
# Conversation id -> _Turn.
_TURNS = {}


class _Turn:
    """The record of one running turn."""

    def __init__(self, conversation, stop, clock, messages_from=None):
        self.conversation, self.stop, self.clock = conversation, stop, clock
        # where this turn's messages begin among the stored ones (its user message, once stored): a page that rejoins
        # the answer shows what comes before as stored and the rest live (V2 F-6)
        self.messages_from = messages_from
        self.started = self.active = clock()
        self.phase, self.step, self.detail = CONTEXT, 0, ""
        # What the turn waits for, the newest last: a turn can only wait for one thing at a time, a list keeps the
        # code honest if that changes.
        self.waiting = []

    def state(self):
        """One of STATES, from the stop event, the waits and the time since the last sign of life."""
        if self.stop is not None and self.stop.is_set():
            return CANCELLED
        if self.waiting:
            return WAITING_APPROVAL
        return STALLED if self.clock() - self.active >= STALL_AFTER_S else RUNNING

    def view(self):
        """The public form of the record (what `of` and `snapshot` return)."""
        now = self.clock()
        return {
            "conversation": self.conversation,
            "state": self.state(),
            "phase": self.phase,
            "step": self.step,
            "detail": self.waiting[-1] if self.waiting else self.detail,
            "elapsed_s": round(now - self.started, 1),
            "idle_s": round(now - self.active, 1),
            "messages_from": self.messages_from,
        }


def begin(conversation, stop=None, clock=time.monotonic, messages_from=None):
    """Record a turn of this conversation and return its record, to give back to `end`.

    A conversation runs one turn at a time: a turn recorded before (abandoned after Stop, see
    `core._rendre_la_main`) is replaced."""
    turn = _Turn(str(conversation), stop, clock, messages_from)
    with _LOCK:
        _TURNS[turn.conversation] = turn
    return turn


def end(turn):
    """The turn is over.

    Only the turn that is recorded leaves: an abandoned turn that ends late does not erase the one that replaced it."""
    with _LOCK:
        if _TURNS.get(turn.conversation) is turn:
            del _TURNS[turn.conversation]


def _turn(conversation):
    """The record of the turn of this conversation, or None."""
    return _TURNS.get(str(conversation))


def touch(conversation):
    """A sign of life: something was sent to the page."""
    turn = _turn(conversation)
    if turn is not None:
        turn.active = turn.clock()


def phase(conversation, name, detail="", step=None):
    """The turn enters a part of the loop: `context`, `model` or `tool` (with the name of the tool).

    `step` is the number of the model call, from 0."""
    if name not in PHASES:
        raise ValueError(f"unknown phase: {name!r}")
    turn = _turn(conversation)
    if turn is None:
        return
    with _LOCK:
        turn.phase, turn.detail = name, str(detail)[:120]
        if step is not None:
            turn.step = int(step)
        turn.active = turn.clock()


@contextmanager
def waiting(conversation, detail=""):
    """For as long as the block lasts, the turn waits for a person.

    Time spent waiting is not time without a sign of life."""
    turn = _turn(conversation)
    if turn is None:
        yield
        return
    label = str(detail)[:120]
    with _LOCK:
        turn.waiting.append(label)
    try:
        yield
    finally:
        with _LOCK:
            if label in turn.waiting:
                turn.waiting.remove(label)
            turn.active = turn.clock()


def of(conversation):
    """The state of the turn of this conversation, or None when it runs none.

    The state is {conversation, state, phase, step, detail, elapsed_s, idle_s}."""
    turn = _turn(conversation)
    return turn.view() if turn is not None else None


def snapshot():
    """The turns that run now, oldest first."""
    with _LOCK:
        turns = sorted(_TURNS.values(), key=lambda turn: turn.started)
    return [turn.view() for turn in turns]


# The state this module keeps, declared for a new context and its conformance test (ADR 0014, stage 3).
_context.register(__name__, _TURNS)
