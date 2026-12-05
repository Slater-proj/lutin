"""The events of a conversation: one envelope, a sequence number, kept to catch up (V2 F-6, ADR 0027).

Every event a turn emits (`agent/turn._TurnState.emit`, whoever launched the turn) gets the envelope of ADR 0027:
`id`, `type`, `version`, `time`, `conversation`, `seq` (increasing per conversation, never reused), `task`,
`workspace`, `correlation` (the turn that caused it), `category` (`failures`, for a failure), `duration`, and its fields
as `payload`. The event the stream sends keeps its 1.x shape and gains `seq`: a client that ignores it reads the same
stream as before.

The log keeps the last events of each conversation in memory (`RING`), so that a client that lost its stream asks
`GET /conversations/{id}/events?since=<seq>` and gets exactly what it missed, then follows live. What is written to the
store, and how much of it, is the trace level's business (`traces`, ADR 0027 item 5); the memory log holds what the
page needs to rebuild an answer in progress, for as long as the process runs.
"""

import collections
import secrets
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime

from . import failures, stages

VERSION = 1
# Events kept in memory per conversation: a long answer streams one event per piece of text.
RING = 20000
# A conversation whose last event is older than this leaves the memory log (its turn is long over).
IDLE_S = 3600
# The event that ends a turn: a follower stops after it.
END = "fin"


@dataclass(frozen=True)
class Envelope:
    id: str
    type: str
    version: int
    time: str
    conversation: str
    seq: int
    payload: dict = field(default_factory=dict)
    task: str = ""
    workspace: str = ""
    correlation: str = ""
    category: str = ""
    duration: float | None = None
    stage: str = ""  # the fixed stage of the runtime the event comes from (`stages`), not stored: its type gives it

    def event(self):
        """The event as the stream sends it: its 1.x fields, plus `seq`."""
        return dict(self.payload, type=self.type, seq=self.seq)


class _Stream:
    def __init__(self, first_seq):
        self.next_seq = first_seq
        self.ring = collections.deque(maxlen=RING)
        self.last = time.monotonic()
        self.turn_first = 0  # the seq of the first event after the last end: where the turn in progress began
        self.after_end = True


class Log:
    """The events of the conversations, in memory, with a condition to follow them live."""

    def __init__(self, first_seq=None):
        # first_seq(conversation) -> the first seq of a conversation new to this log (the store's head + 1)
        self._first_seq = first_seq or (lambda conversation: 1)
        self._streams = {}
        self._changed = threading.Condition()
        self._appended = 0
        self._sink = None

    def attach(self, first_seq=None, sink=None):
        """Plug the store in: `first_seq(conversation)` gives the seq a conversation new to this log starts at (after
        what the store holds), `sink(envelope)` keeps each event (`traces.record`). Either may be None."""
        if first_seq is not None:
            self._first_seq = first_seq
        self._sink = sink

    def append(self, conversation, event, **envelope):
        """Record one event of `conversation` and return its envelope. `event` is the 1.x dict (`type` and fields).

        An event's `category` (the failure taxonomy, RUNTIME-011) goes to the envelope, not to the payload: the page
        reads the same event as before. An error event that gives none is `internal`."""
        payload = {k: v for k, v in event.items() if k not in ("type", "seq", "category")}
        if not envelope.get("category"):
            envelope["category"] = failures.event_category(event)
        envelope.setdefault("stage", stages.of(str(event.get("type", ""))))
        with self._changed:
            stream = self._streams.get(conversation)
            if stream is None:
                stream = self._streams[conversation] = _Stream(self._first_seq(conversation))
            envelope = Envelope(
                id=secrets.token_hex(8),
                type=str(event.get("type", "")),
                version=VERSION,
                time=datetime.now().isoformat(timespec="milliseconds"),
                conversation=conversation,
                seq=stream.next_seq,
                payload=payload,
                **envelope,
            )
            stream.next_seq += 1
            if stream.after_end:
                stream.turn_first, stream.after_end = envelope.seq, False
            if envelope.type == END:
                stream.after_end = True
            stream.ring.append(envelope)
            stream.last = time.monotonic()
            self._changed.notify_all()
        if self._sink is not None:
            self._sink(envelope)
        return envelope

    def head(self, conversation):
        """The seq of the last event of `conversation` this log holds (0: none)."""
        with self._changed:
            stream = self._streams.get(conversation)
            return stream.next_seq - 1 if stream else 0

    def since(self, conversation, seq):
        """The envelopes of `conversation` after `seq`, in order (those the memory still holds)."""
        with self._changed:
            stream = self._streams.get(conversation)
            return [e for e in stream.ring if e.seq > seq] if stream else []

    def turn_since(self, conversation):
        """The `since` that replays the turn of `conversation` in progress, or the last one when none runs: the seq just
        before its first event (a page reloaded during an answer rejoins it from there)."""
        with self._changed:
            stream = self._streams.get(conversation)
            return (
                max(0, stream.turn_first - 1)
                if stream and stream.turn_first
                else (stream.next_seq - 1 if stream else 0)
            )

    def oldest(self, conversation):
        """The seq of the oldest event still in memory (0: none): a client asking from before it missed some."""
        with self._changed:
            stream = self._streams.get(conversation)
            return stream.ring[0].seq if stream and stream.ring else 0

    def wait(self, conversation, seq, timeout):
        """Block until `conversation` has an event after `seq`, or `timeout` seconds; return those events."""
        deadline = time.monotonic() + timeout
        with self._changed:
            while True:
                stream = self._streams.get(conversation)
                found = [e for e in stream.ring if e.seq > seq] if stream else []
                left = deadline - time.monotonic()
                if found or left <= 0:
                    return found
                self._changed.wait(left)

    def forget_idle(self, now=None):
        """Drop the conversations whose last event is older than IDLE_S. Returns how many."""
        now = time.monotonic() if now is None else now
        with self._changed:
            idle = [c for c, s in self._streams.items() if now - s.last > IDLE_S]
            for conversation in idle:
                del self._streams[conversation]
        return len(idle)

    def clear(self):
        with self._changed:
            self._streams.clear()
            self._changed.notify_all()

    def wrap(self, conversation, send, **envelope):
        """`emit` that records each event first and sends it with its `seq`. An emit already wrapped is returned as is:
        the page's stream wraps its own (its head comes before the turn), the turn's seat wraps the others'."""
        if getattr(send, "logged", False):
            return send

        def logged(event):
            self._appended += 1
            if self._appended % 1000 == 0:
                self.forget_idle()
            send(self.append(conversation, event, **envelope).event())

        logged.logged = True
        return logged
