"""One entry takes a seat for a turn, runs the turn and frees the seat, whoever launched it (ADR 0015).

A seat is the entry of a conversation in `core.ACTIVE_TURNS` (its stop event) and in `core.TURNS_ROOT` (the work
folder of the turn). The rules are the same for every launcher (the page, the missions, the scheduled tasks, Telegram,
the automatic replies):

- one turn per conversation, and at most `core.CONCURRENT_TURNS` turns at once;
- each turn has its own work folder (F-3a): the seat holds it, and the thread that runs the turn reads it with
  `app_context.root()` (set by `app_context.turn_root`); two turns in two folders run at the same time;
- a seat is freed only by the turn that holds it: a turn abandoned after "Stop" (`core._rendre_la_main`) has lost its
  seat, maybe to a newer turn;
- the thread that runs a turn is marked (`core.TURN_LOCAL.stop`), so that an abandoned turn never writes its
  conversation again (`storage.conv_ecrire`).

`reserve` then `Seat.run` is for a launcher that has something to do in between (the page sends the head of its
stream); `run_turn` does all of it.
"""

import threading
import time
from pathlib import Path

from . import app_context as _context
from .core_proxy import lazy_core as _m  # core imports this module back: see core_proxy

TURN_RUNNING = "turn_running"
TOO_MANY_TURNS = "too_many_turns"
WORKSPACE_CONFLICT = "workspace_conflict"


class TurnRefused(Exception):
    """No seat: `code` is one of TURN_RUNNING, TOO_MANY_TURNS, WORKSPACE_CONFLICT.

    `message` is the reason given by the work folder, if any. WORKSPACE_CONFLICT now only means that the work folder
    of the conversation cannot be used (removed from the list, missing): a turn in another folder no longer waits."""

    def __init__(self, code, message=""):
        super().__init__(message or code)
        self.code, self.message = code, message


def active():
    """The conversations that have a turn running (a copy, safe to iterate)."""
    with _m.TURNS_LOCK:
        return dict(_m.ACTIVE_TURNS)


def full():
    """True when no seat is free.

    A cheap check before doing any work; the seat itself is taken by `reserve`."""
    with _m.TURNS_LOCK:
        return len(_m.ACTIVE_TURNS) >= _m.CONCURRENT_TURNS


class Seat:
    """The seat of one turn. Use it as a context manager: on exit it is freed, if it is still its own."""

    def __init__(self, conv, stop, root=None):
        self.conv, self.stop, self.root = conv, stop, root

    def run(self, text, emit, settings=None, replace_from=None, **options):
        """Run the turn (`core.turn`) in this thread, marked with the stop event of the seat during the turn, in the
        work folder of the seat."""
        before = getattr(_m.TURN_LOCAL, "stop", None)
        _m.TURN_LOCAL.stop = self.stop
        try:
            with _context.turn_root(self.root):
                return _m.turn(self.conv, text, emit, settings, self.stop, replace_from, **options)
        finally:
            # A thread that runs several turns (a mission, an add-on) is not left marked by an abandoned one.
            _m.TURN_LOCAL.stop = before

    def release(self):
        """Free the seat, if it is still the one held by this turn."""
        with _m.TURNS_LOCK:
            ident = self.conv["id"]
            if _m.ACTIVE_TURNS.get(ident) is self.stop:
                _m.ACTIVE_TURNS.pop(ident, None)
                _m.TURNS_ROOT.pop(ident, None)

    @property
    def abandoned(self):
        """True when the turn was abandoned after "Stop"."""
        return bool(getattr(self.stop, "abandonne", False))

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.release()
        return False


def reserve(conv, *, work=None, wait_s=0, give_up=None, poll_s=2, also=None):
    """Take a seat for a turn in `conv`, or raise TurnRefused.

    work: the work folder asked for (`core.activate_work`), or None for the folder in use (the process's).
    wait_s: how long to wait for the conversation or a seat to be free, checking every `poll_s` seconds and giving up
    early when `give_up` (an event) is set.
    also(stop): called with the lock held once the seat is taken, for a launcher's own registry (a task at work, a
    running mission); if it raises, the seat is given back."""
    stop = threading.Event()
    deadline = time.monotonic() + max(0, wait_s)
    while True:
        with _m.TURNS_LOCK:
            ident = conv["id"]
            if ident in _m.ACTIVE_TURNS:
                refused = TurnRefused(TURN_RUNNING)
            elif len(_m.ACTIVE_TURNS) >= _m.CONCURRENT_TURNS:
                refused = TurnRefused(TOO_MANY_TURNS)
            else:
                root = _m.ROOT  # the process's folder
                if work is not None:
                    try:
                        entry = _m.activate_work(conv, work)
                    except ValueError as error:
                        raise TurnRefused(WORKSPACE_CONFLICT, str(error)) from None
                    if entry is not None:
                        root = Path(entry["chemin"]).resolve()
                _m.TURNS_ROOT[ident] = str(root)
                _m.ACTIVE_TURNS[ident] = stop
                if also is not None:
                    try:
                        also(stop)
                    except BaseException:
                        _m.ACTIVE_TURNS.pop(ident, None)
                        _m.TURNS_ROOT.pop(ident, None)
                        raise
                return Seat(conv, stop, root)
        if time.monotonic() >= deadline or (give_up is not None and give_up.is_set()):
            raise refused
        time.sleep(poll_s)


def run_turn(
    conv,
    text,
    emit,
    settings=None,
    *,
    work=None,
    wait_s=0,
    give_up=None,
    poll_s=2,
    also=None,
    replace_from=None,
    **options,
):
    """Take a seat (see `reserve`, which may raise TurnRefused), run the turn, free the seat.

    Returns the Seat, to read `stop` and `abandoned`."""
    with reserve(conv, work=work, wait_s=wait_s, give_up=give_up, poll_s=poll_s, also=also) as seat:
        seat.run(text, emit, settings, replace_from, **options)
    return seat
