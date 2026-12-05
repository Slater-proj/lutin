"""A queue per conversation (V2 F-9, RUNTIME-002, ADR 0015): a message sent while its conversation answers waits for
its turn, in order, instead of being refused; the queue is bounded, « Stop » empties it, and two conversations do not
wait for each other.

The first class tests `turn_runner` itself; the second goes through the real server with the fake engine of
tests/test_engine.py: the stream says `queued`, then the turn runs once the answer in progress ends.
"""

import json
import threading
import time
import unittest
import urllib.error
import urllib.request

import test_engine as T  # the fake engine, its temporary folders and a server (imported as a module: its tests do not run here)

from lutin import turn_runner  # noqa: E402

A = T.A


def conversation(ident):
    return {"id": ident, "messages": []}


class Clean(unittest.TestCase):
    def setUp(self):
        for table in (A.ACTIVE_TURNS, A.TURNS_ROOT, A.TURN_QUEUES):
            table.clear()
            self.addCleanup(table.clear)

    def answering(self, ident):
        """A turn of `ident` in progress, its seat taken as the page takes it."""
        return turn_runner.reserve(conversation(ident))

    def take_in_thread(self, ticket, ident, got, **kwargs):
        def run():
            try:
                got.append(turn_runner.take_turn(ticket, conversation(ident), poll_s=0.05, **kwargs))
            except turn_runner.TurnRefused as refused:
                got.append(refused.code)

        thread = threading.Thread(target=run, daemon=True)
        thread.start()
        return thread


class Queue(Clean):
    def test_two_sends_on_one_conversation_run_one_after_the_other_in_order(self):
        seat = self.answering("c1")
        first, second = turn_runner.enqueue("c1"), turn_runner.enqueue("c1")
        self.assertEqual((turn_runner.position(first), turn_runner.position(second)), (1, 2))
        got_first, got_second = [], []
        t2 = self.take_in_thread(second, "c1", got_second)
        t1 = self.take_in_thread(first, "c1", got_first)
        time.sleep(0.3)
        self.assertEqual((got_first, got_second), ([], []), "nothing starts while the conversation answers")
        seat.release()
        t1.join(5)
        self.assertEqual(len(got_first), 1, "the first in the queue gets the seat")
        time.sleep(0.3)
        self.assertEqual(got_second, [], "the second waits for the first turn, not only for the first answer")
        self.assertEqual(turn_runner.position(second), 1)
        got_first[0].release()
        t2.join(5)
        self.assertIsInstance(got_second[0], turn_runner.Seat)
        got_second[0].release()
        self.assertEqual(A.TURN_QUEUES, {}, "an empty queue leaves no entry")

    def test_the_second_never_takes_the_seat_before_the_first(self):
        seat = self.answering("c1")
        first, second = turn_runner.enqueue("c1"), turn_runner.enqueue("c1")
        got = []
        waiter = self.take_in_thread(second, "c1", got)
        seat.release()
        time.sleep(0.5)
        self.assertEqual(got, [], "the conversation is free, but the first message has not run yet")
        self.assertNotIn("c1", A.ACTIVE_TURNS)
        turn_runner.withdraw(first)
        waiter.join(5)
        self.assertIsInstance(got[0], turn_runner.Seat, "once the first left, the second runs")
        got[0].release()

    def test_nobody_passes_in_front_of_a_waiting_message(self):
        seat = self.answering("c1")
        ticket = turn_runner.enqueue("c1")
        with A.TURNS_LOCK:
            A.ACTIVE_TURNS.pop("c1")  # the answer ended, the waiting message has not taken its seat yet
        with self.assertRaises(turn_runner.TurnRefused) as refused:
            turn_runner.reserve(conversation("c1"))
        self.assertEqual(refused.exception.code, turn_runner.TURN_RUNNING, "a scheduled task or a mission waits too")
        got = []
        self.take_in_thread(ticket, "c1", got).join(5)
        self.assertIsInstance(got[0], turn_runner.Seat)
        got[0].release()
        seat.release()

    def test_two_conversations_do_not_wait_for_each_other(self):
        seat = self.answering("c1")
        turn_runner.enqueue("c1")
        other = turn_runner.reserve(conversation("c2"))
        self.assertIsInstance(other, turn_runner.Seat, "a queue in one conversation does not block another")
        other.release()
        seat.release()

    def test_the_queue_is_bounded(self):
        seat = self.answering("c1")
        for _ in range(turn_runner.QUEUE_LIMIT):
            turn_runner.enqueue("c1")
        with self.assertRaises(turn_runner.TurnRefused) as refused:
            turn_runner.enqueue("c1")
        self.assertEqual(refused.exception.code, turn_runner.QUEUE_FULL)
        self.assertEqual(turn_runner.waiting("c1"), turn_runner.QUEUE_LIMIT)
        seat.release()

    def test_stop_empties_the_queue(self):
        seat = self.answering("c1")
        ticket, got = turn_runner.enqueue("c1"), []
        thread = self.take_in_thread(ticket, "c1", got)
        A.stop_conversation("c1")
        thread.join(5)
        self.assertEqual(got, [turn_runner.CANCELLED])
        self.assertEqual(turn_runner.waiting("c1"), 0)
        seat.release()

    def test_a_sender_that_is_gone_leaves_the_queue_and_the_next_moves_up(self):
        seat = self.answering("c1")
        gone, first, second = threading.Event(), turn_runner.enqueue("c1"), turn_runner.enqueue("c1")
        moves, got = [], []
        self.take_in_thread(first, "c1", got, give_up=gone)
        waiter = self.take_in_thread(second, "c1", [], on_move=moves.append)
        gone.set()
        deadline = time.monotonic() + 5
        while turn_runner.position(second) != 1 and time.monotonic() < deadline:
            time.sleep(0.05)
        self.assertEqual(got, [turn_runner.CANCELLED])
        self.assertEqual(turn_runner.position(second), 1)
        time.sleep(0.2)
        self.assertEqual(moves, [1], "the waiting sender is told it moved up")
        turn_runner.withdraw(second)
        waiter.join(5)
        seat.release()


class Stream(Clean):
    """Through the server: `queue: true` on a conversation that answers."""

    def send(self, conv, body, events):
        request = urllib.request.Request(
            f"{T.BASE}/api/v1/conversations/{conv}/turns",
            data=json.dumps(body).encode("utf-8"),
            headers={"Content-Type": "application/json", "X-Token": A.TOKEN},
        )

        def run():
            seqs = []
            with urllib.request.urlopen(request, timeout=60) as response:
                for raw in response:
                    if raw.strip():
                        events.append(T.drop_seq(json.loads(raw.decode("utf-8")), seqs))

        thread = threading.Thread(target=run, daemon=True)
        thread.start()
        return thread

    def wait_for(self, events, kind, seconds=10):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            if any(e["type"] == kind for e in events):
                return True
            time.sleep(0.05)
        return False

    def new_conversation(self):
        return T.appel("POST", "/conversations", {}, attendu=201)["id"]

    def test_the_stream_says_queued_then_the_turn_runs_after_the_answer_in_progress(self):
        conv = self.new_conversation()
        T.SCENARIO[:] = [[{"content": "Second answer."}]]
        seat = self.answering(conv)
        events = []
        thread = self.send(conv, {"message": "And this too", "queue": True}, events)
        self.assertTrue(self.wait_for(events, "queued"), [e["type"] for e in events])
        queued = next(e for e in events if e["type"] == "queued")
        self.assertEqual(queued, {"type": "queued", "position": 1})
        self.assertIn("status", [e["type"] for e in events], "the page shows a readable state")
        self.assertNotIn("text", [e["type"] for e in events], "the turn waits")
        seat.release()
        thread.join(30)
        kinds = [e["type"] for e in events]
        self.assertEqual(kinds[0], "start")
        self.assertIn("text", kinds)
        self.assertEqual(kinds[-1], "end")
        A.wait_scribe(conv)
        stored = T.appel("GET", f"/conversations/{conv}")["messages"]
        self.assertEqual([m["content"] for m in stored if m["role"] == "user"], ["And this too"])

    def test_without_queue_the_refusal_stays_for_older_clients(self):
        conv = self.new_conversation()
        seat = self.answering(conv)
        request = urllib.request.Request(
            f"{T.BASE}/api/v1/conversations/{conv}/turns",
            data=json.dumps({"message": "Hello"}).encode("utf-8"),
            headers={"Content-Type": "application/json", "X-Token": A.TOKEN},
        )
        with self.assertRaises(urllib.error.HTTPError) as refused:
            urllib.request.urlopen(request, timeout=30)
        self.assertEqual(refused.exception.code, 409)
        self.assertEqual(json.loads(refused.exception.read())["error"]["code"], "turn_running")
        refused.exception.close()
        seat.release()

    def test_stop_takes_the_waiting_message_out_and_ends_its_stream(self):
        conv = self.new_conversation()
        seat = self.answering(conv)
        events = []
        thread = self.send(conv, {"message": "Later", "queue": True}, events)
        self.assertTrue(self.wait_for(events, "queued"))
        T.appel("POST", f"/conversations/{conv}/stop", {})
        thread.join(15)
        kinds = [e["type"] for e in events]
        self.assertEqual(kinds[-1], "end")
        self.assertIn("notice", kinds)
        self.assertNotIn("text", kinds)
        seat.release()
        stored = T.appel("GET", f"/conversations/{conv}")["messages"]
        self.assertEqual(stored, [], "a message taken out of the queue is not written in the conversation")


if __name__ == "__main__":
    unittest.main()
