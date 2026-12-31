"""One clock for the work Lutin does by itself: missions, goals, the team, scheduled tasks, heartbeats, documents, maps.

Each of them had a thread of its own that looked every few seconds for something to do. They are now clients of this
scheduler: a name, a step, and how long to wait after a step that found nothing. The rules, the same for all:

- one step of a client at a time; the steps of different clients never wait for each other (a goal that thinks for ten
  minutes does not delay a scheduled task), and the turns they run stay counted by `turn_runner`;
- a step that did something is followed by the next one at once (or after `after`); one that found nothing, after `period`;
- a step that fails is logged and tried again later each time (twice the wait, five minutes at most), and never stops the
  others;
- `wake` makes a client look now: what a person starts does not wait for the next look.

At rest there is one clock and one thread that looks. What a turn leaves on its thread (its work folder, `app_context`) is
forgotten before the thread looks for another client.

A client stops when its `stop` event is set. It answers `is_alive` and `join` as the thread it replaces did, so closing a
part stays the same (`app_context.stopping`)."""

import collections
import contextvars
import functools
import threading
import time

from . import app_context as _context

IDLE_S = 60.0  # a thread that looks and has nothing left to look at ends after this
LATEST_S = 300.0  # the longest wait after a step that keeps failing


class Client:
    """One kind of work: `step()` does one piece of it and returns True when it did something."""

    def __init__(self, name, step, period, stop, failed, after=0.0):
        self.name, self.step, self.period, self.stop = name, step, period, stop
        self.failed = failed  # called with the exception of a step that failed: writes it in the journal
        self.after = after
        self.next = 0.0
        self.running = self.woken = self.left = False
        self.failures = 0
        self.changed = None  # the condition of its scheduler

    def is_alive(self):
        """True while it can still work: not asked to stop, or in the middle of a step."""
        return self.running or not (self.left or self.stop.is_set())

    def join(self, timeout=None):
        """Waits for the step in progress of a client that was asked to stop."""
        end = None if timeout is None else time.monotonic() + timeout
        with self.changed:
            while self.is_alive():
                left = 0.2 if end is None else min(0.2, end - time.monotonic())
                if left <= 0:
                    return
                self.changed.wait(left)

    def look(self):
        """One step, on a thread that remembers nothing of the one before."""
        _context.fresh_thread()
        try:
            worked = contextvars.Context().run(self.step)
            self.failures = 0
            wait = self.after if worked else self.period
        except Exception as error:  # noqa: BLE001 — a step that fails never stops the scheduler
            self.failures += 1
            wait = min(LATEST_S, self.period * 2 ** min(self.failures - 1, 10))
            self.failed(error)
        with self.changed:
            self.next = 0.0 if self.woken else time.monotonic() + wait
            self.running = self.woken = False
            self.changed.notify_all()


class Scheduler:
    """The clock, its clients, and the threads it lends them."""

    def __init__(self):
        self.changed = threading.Condition()
        self.clients = {}
        self.due = collections.deque()
        self.clock = None
        self.lent = set()  # the threads that take the clients that are due
        self.idle = 0
        self.closed = False

    def add(self, client):
        client.changed = self.changed
        with self.changed:
            before = self.clients.get(client.name)
            if before is not None:
                before.left = True
            self.clients[client.name] = client
            if self.clock is None:
                self.clock = threading.Thread(target=self._tick, daemon=True, name="scheduler")
                self.clock.start()
            self.changed.notify_all()

    def _tick(self):
        """The clock: gives each client that is due to a thread, then sleeps until the next one."""
        with self.changed:
            while not self.closed:
                now = time.monotonic()
                for name, client in list(self.clients.items()):
                    if client.stop.is_set() and not client.running:
                        client.left = True
                        del self.clients[name]
                    elif not client.running and client.next <= now:
                        client.running = True
                        self.due.append(client)
                        if self.idle < len(self.due):
                            thread = threading.Thread(target=self._lend, daemon=True, name="scheduler-work")
                            self.lent.add(thread)
                            thread.start()
                        self.changed.notify_all()
                if not self.clients:
                    break
                waits = [client.next - now for client in self.clients.values() if not client.running]
                self.changed.wait(max(0.0, min(waits)) if waits else None)
            self.clock = None

    def _lend(self):
        """A thread that takes the clients that are due, until nothing is due and another one already waits."""
        try:
            while True:
                with self.changed:
                    if self.idle and not self.due:
                        return  # one thread that waits is enough
                    self.idle += 1
                    end = time.monotonic() + IDLE_S
                    while not self.due and not self.closed and time.monotonic() < end:
                        self.changed.wait(max(0.01, end - time.monotonic()))
                    self.idle -= 1
                    if not self.due:
                        return
                    client = self.due.popleft()
                client.look()
        finally:
            with self.changed:
                self.lent.discard(threading.current_thread())

    def close(self):
        """Asks the clock and the threads to end; returns them. The step in progress is stopped by its own part."""
        with self.changed:
            self.closed = True
            for client in self.due:
                client.running = False
            self.due.clear()
            for client in self.clients.values():
                client.left = True
            self.clients.clear()
            self.changed.notify_all()
            return [t for t in (self.clock, *self.lent) if t is not None]


ACTIVE = {"scheduler": None}
_LOCK = threading.Lock()


def join(name, step, period, stop, failed, *, after=0.0, first=0.0):
    """Adds a client and returns it. `stop`: the event that ends it. `failed(error)`: writes a failure. `after`: seconds
    between two steps that both worked. `first`: seconds before its first look."""
    client = Client(name, step, period, stop, failed, after)
    client.next = time.monotonic() + first
    with _LOCK:
        if ACTIVE["scheduler"] is None or ACTIVE["scheduler"].closed:
            ACTIVE["scheduler"] = Scheduler()
        ACTIVE["scheduler"].add(client)
    return client


def wake(name):
    """The client `name` looks for work now (at the end of its step when it is in one). Nothing when it is not there."""
    scheduler = ACTIVE["scheduler"]
    if scheduler is None:
        return
    with scheduler.changed:
        client = scheduler.clients.get(name)
        if client is None or client.failures:  # one that keeps failing waits its time
            return
        client.next, client.woken = 0.0, client.running
        scheduler.changed.notify_all()


def wakes(name):
    """Decorates what a person asks for: once it is done, the client `name` looks at once."""

    def around(function):
        @functools.wraps(function)
        def run(*args, **kwargs):
            result = function(*args, **kwargs)
            wake(name)
            return result

        return run

    return around


def _close():
    scheduler = ACTIVE["scheduler"]
    return scheduler.close() if scheduler is not None else []


_context.register(__name__, ACTIVE, initial=True, close=_close)
