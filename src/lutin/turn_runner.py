"""One entry takes a seat for a turn, runs the turn and frees the seat, whoever launched it (ADR 0015).

A seat is the entry of a conversation in `core.ACTIVE_TURNS` (its stop event) and in `core.TURNS_ROOT` (the work
folder of the turn). The rules are the same for every launcher (the page, the missions, the scheduled tasks, Telegram,
the automatic replies):

- one turn per conversation, and at most `core.CONCURRENT_TURNS` turns at once (more while a team works, `EXTRA`);
- each turn has its own work folder (F-3a): the seat holds it, and the thread that runs the turn reads it with
  `app_context.root()` (set by `app_context.turn_root`); two turns in two folders run at the same time;
- a seat is freed only by the turn that holds it: a turn abandoned after "Stop" (`core._rendre_la_main`) has lost its
  seat, maybe to a newer turn;
- the thread that runs a turn is marked (`core.TURN_LOCAL.stop`), so that an abandoned turn never writes its
  conversation again (`storage.conv_ecrire`).

`reserve` then `Seat.run` is for a launcher that has something to do in between (the page sends the head of its
stream); `run_turn` does all of it.

A message sent to a conversation that is answering can wait for it instead of being refused (V2 F-9): `enqueue` gives
it a ticket, `take_turn` waits until the ticket is first and the conversation free, then takes the seat. The queue is
in order and bounded (`QUEUE_LIMIT` per conversation); while it holds a ticket, `reserve` refuses the conversation to
any other launcher, so that nobody passes in front. « Stop » empties it (`cancel_queued`).
"""

import threading
import time
from pathlib import Path

from . import app_context as _context
from . import turn_state
from .core_proxy import lazy_core as _m  # core imports this module back: see core_proxy

TURN_RUNNING = "turn_running"
TOO_MANY_TURNS = "too_many_turns"
WORKSPACE_CONFLICT = "workspace_conflict"
QUEUE_FULL = "queue_full"
CANCELLED = "cancelled"

# Messages that may wait for one conversation; one more is refused as before (409 `turn_running`).
QUEUE_LIMIT = 4
# Woken when a seat is freed or a ticket leaves; a waiter also looks again every `poll_s` (a seat freed elsewhere).
_WAKE = threading.Condition()
# Seats beside the usual ones, by who asked for them: a team whose agents work together (`team._hold`).
EXTRA = {"team": 0}
_context.register(__name__, EXTRA, initial=True)


class TurnRefused(Exception):
    """No seat: `code` is one of TURN_RUNNING, TOO_MANY_TURNS, WORKSPACE_CONFLICT, QUEUE_FULL, CANCELLED.

    `message` is the reason given by the work folder, if any. WORKSPACE_CONFLICT now only means that the work folder
    of the conversation cannot be used (removed from the list, missing): a turn in another folder no longer waits."""

    def __init__(self, code, message=""):
        super().__init__(message or code)
        self.code, self.message = code, message


def active():
    """The conversations that have a turn running (a copy, safe to iterate)."""
    with _m.TURNS_LOCK:
        return dict(_m.ACTIVE_TURNS)


def seats():
    """How many turns may run at once now."""
    return _m.CONCURRENT_TURNS + sum(EXTRA.values())


# Turns that wait for a person and compute nothing: how many may be kept beside those that answer.
MAX_WAITING = 8


def crowded():
    """True when no seat is free. To be called with TURNS_LOCK held.

    A turn that waits for an agreement holds no seat: two requests left unanswered used to refuse every other message."""
    waiting = sum(
        1 for ident in _m.ACTIVE_TURNS if (turn_state.of(ident) or {}).get("state") == turn_state.WAITING_APPROVAL
    )
    return len(_m.ACTIVE_TURNS) - min(waiting, MAX_WAITING) >= seats()


def full():
    """True when no seat is free.

    A cheap check before doing any work; the seat itself is taken by `reserve`."""
    with _m.TURNS_LOCK:
        return crowded()


class Seat:
    """The seat of one turn. Use it as a context manager: on exit it is freed, if it is still its own."""

    def __init__(self, conv, stop, root=None):
        self.conv, self.stop, self.root = conv, stop, root

    def run(self, text, emit, settings=None, replace_from=None, **options):
        """Run the turn (`core.turn`) in this thread, marked with the stop event of the seat during the turn, in the
        work folder of the seat."""
        before = getattr(_m.TURN_LOCAL, "stop", None)
        _m.TURN_LOCAL.stop = self.stop
        # Every event of the turn is recorded with its seq (V2 F-6), whoever launched it.
        emit = _m.EVENT_LOG.wrap(self.conv["id"], emit, workspace=str(self.root or ""))
        from .providers import budget  # imported here: the providers import the engines, which import this module

        if options.get("identity") not in budget.GOES_ON:
            budget.new_task(self.conv["id"])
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
        _wake()

    @property
    def abandoned(self):
        """True when the turn was abandoned after "Stop"."""
        return bool(getattr(self.stop, "abandonne", False))

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.release()
        return False


def reserve(conv, *, work=None, wait_s=0, give_up=None, poll_s=2, also=None, ephemeral=None):
    """Take a seat for a turn in `conv`, or raise TurnRefused.

    work: the work folder asked for (`core.activate_work`), or None for the folder in use (the process's).
    ephemeral: the id of an ephemeral workspace (ADR 0028, gap G-3): the turn works in its copy, never in the page's
    folder, and the folder the page shows does not change. Not together with `work`.
    wait_s: how long to wait for the conversation or a seat to be free, checking every `poll_s` seconds and giving up
    early when `give_up` (an event) is set.
    also(stop): called with the lock held once the seat is taken, for a launcher's own registry (a task at work, a
    running mission); if it raises, the seat is given back."""
    deadline = time.monotonic() + max(0, wait_s)
    while True:
        with _m.TURNS_LOCK:
            ident = conv["id"]
            if ident in _m.ACTIVE_TURNS or _m.TURN_QUEUES.get(ident):
                # a message waiting in the queue goes first (F-9)
                refused = TurnRefused(TURN_RUNNING)
            elif crowded():
                refused = TurnRefused(TOO_MANY_TURNS)
            else:
                return _take(conv, work, also, ephemeral)
        if time.monotonic() >= deadline or (give_up is not None and give_up.is_set()):
            raise refused
        time.sleep(poll_s)


def _workspace_root(ident, work):
    """The work folder of the ephemeral workspace `ident`, or TurnRefused (unknown, its copy gone, or a registered
    folder asked for as well)."""
    from . import ephemeral

    if work is not None:
        raise TurnRefused(WORKSPACE_CONFLICT, "a seat takes a registered folder or an ephemeral workspace, not both")
    try:
        root = Path(ephemeral.read(ident)["work"]).resolve()
    except (ephemeral.EphemeralError, KeyError, OSError):
        raise TurnRefused(WORKSPACE_CONFLICT, "unknown ephemeral workspace") from None
    if not root.is_dir():
        raise TurnRefused(WORKSPACE_CONFLICT, "the ephemeral workspace has no copy any more")
    return root


def _take(conv, work, also, ephemeral=None):
    """Take the seat of `conv` (TURNS_LOCK held, the conversation and a seat known to be free)."""
    ident, stop = conv["id"], threading.Event()
    root = _m.ROOT  # the process's folder
    if ephemeral is not None:
        root = _workspace_root(ephemeral, work)
    elif work is not None:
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


def _wake():
    with _WAKE:
        _WAKE.notify_all()


class Ticket:
    """A message waiting for its conversation (F-9). `cancelled` is set by « Stop » (`cancel_queued`)."""

    def __init__(self, conversation):
        self.conversation = conversation
        self.cancelled = threading.Event()


def enqueue(conversation):
    """A ticket at the end of the queue of `conversation`; TurnRefused(QUEUE_FULL) when QUEUE_LIMIT already wait."""
    with _m.TURNS_LOCK:
        line = _m.TURN_QUEUES.setdefault(conversation, [])
        if len(line) >= QUEUE_LIMIT:
            if not line:
                _m.TURN_QUEUES.pop(conversation, None)
            raise TurnRefused(QUEUE_FULL)
        ticket = Ticket(conversation)
        line.append(ticket)
        return ticket


def position(ticket):
    """1 for the next message to run, 2 after it...; 0 when the ticket is no longer in the queue."""
    with _m.TURNS_LOCK:
        line = _m.TURN_QUEUES.get(ticket.conversation) or []
        return line.index(ticket) + 1 if ticket in line else 0


def waiting(conversation):
    """How many messages wait for `conversation`."""
    with _m.TURNS_LOCK:
        return len(_m.TURN_QUEUES.get(conversation) or [])


def _leave(ticket):
    """Take the ticket out of its queue (TURNS_LOCK held)."""
    line = _m.TURN_QUEUES.get(ticket.conversation)
    if line is not None:
        if ticket in line:
            line.remove(ticket)
        if not line:
            _m.TURN_QUEUES.pop(ticket.conversation, None)


def withdraw(ticket):
    """The sender of `ticket` gives up before its turn: the ticket leaves the queue (nothing if it already left)."""
    with _m.TURNS_LOCK:
        _leave(ticket)
    _wake()


def cancel_queued(conversation):
    """« Stop »: every message waiting for `conversation` leaves the queue. Returns how many there were."""
    with _m.TURNS_LOCK:
        line = list(_m.TURN_QUEUES.pop(conversation, None) or [])
    for ticket in line:
        ticket.cancelled.set()
    _wake()
    return len(line)


def take_turn(ticket, conv, *, work=None, give_up=None, poll_s=0.25, on_move=None):
    """Wait until `ticket` is first in its queue and its conversation free, then take the seat (as `reserve` does).

    `give_up` (an event): the sender is gone. `on_move(position)` is called when the ticket moves up. Raises
    TurnRefused(CANCELLED) when the ticket was cancelled or the sender gave up (the ticket has left the queue), or
    WORKSPACE_CONFLICT as `reserve`."""
    seen = None
    while True:
        if ticket.cancelled.is_set() or (give_up is not None and give_up.is_set()):
            with _m.TURNS_LOCK:
                _leave(ticket)
            _wake()
            raise TurnRefused(CANCELLED)
        with _m.TURNS_LOCK:
            line = _m.TURN_QUEUES.get(ticket.conversation) or []
            if ticket not in line:
                ticket.cancelled.set()
                continue
            place = line.index(ticket) + 1
            if place == 1 and ticket.conversation not in _m.ACTIVE_TURNS and not crowded():
                _leave(ticket)
                try:
                    return _take(conv, work, None)
                finally:
                    _wake()
        if on_move is not None and place != seen and seen is not None:
            on_move(place)
        seen = place
        with _WAKE:
            _WAKE.wait(poll_s)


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
