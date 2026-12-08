"""The events of a conversation (V2 F-6, ADR 0027): one envelope, a sequence per conversation, catching up with `since`.

The first class tests the log itself; the second goes through the real server with the fake engine of
tests/test_engine.py: every event of the stream carries `seq`, and `GET /conversations/{id}/events?since=` gives a
client that lost its stream exactly what it missed, nothing twice, then follows the turn live.
"""

import json
import threading
import time
import unittest
import urllib.error
import urllib.request
from unittest import mock

import test_engine as T  # the fake engine, its temporary folders and a server (imported as a module: its tests do not run here)

from lutin import events  # noqa: E402

A = T.A


class TheLog(unittest.TestCase):
    def test_the_envelope_of_adr_0027(self):
        log = events.Log()
        e = log.append("c1", {"type": "texte", "texte": "Hello"}, correlation="turn-1", workspace="/w")
        self.assertEqual(
            (e.type, e.version, e.conversation, e.seq, e.payload, e.correlation, e.workspace),
            ("texte", events.VERSION, "c1", 1, {"texte": "Hello"}, "turn-1", "/w"),
        )
        self.assertEqual(len(e.id), 16)
        self.assertRegex(e.time, r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}$")
        self.assertEqual(e.event(), {"type": "texte", "texte": "Hello", "seq": 1}, "the 1.x event, plus seq")

    def test_seq_increases_per_conversation_and_is_never_reused(self):
        log = events.Log()
        seqs = [log.append("c1", {"type": "texte"}).seq for _ in range(3)]
        self.assertEqual(seqs, [1, 2, 3])
        self.assertEqual(log.append("c2", {"type": "texte"}).seq, 1, "each conversation has its own sequence")
        log.forget_idle(now=time.monotonic() + events.IDLE_S + 1)
        self.assertEqual(log.head("c1"), 0)

    def test_a_new_conversation_starts_after_the_stored_head(self):
        log = events.Log(first_seq=lambda conversation: 41)
        self.assertEqual(log.append("c1", {"type": "debut"}).seq, 41, "seq goes on after what the store holds")

    def test_since_gives_what_was_missed_and_nothing_twice(self):
        log = events.Log()
        for i in range(5):
            log.append("c1", {"type": "texte", "texte": str(i)})
        self.assertEqual([e.seq for e in log.since("c1", 2)], [3, 4, 5])
        self.assertEqual(log.since("c1", 5), [])
        self.assertEqual(log.since("unknown", 0), [])

    def test_the_memory_is_bounded(self):
        log = events.Log()
        with mock.patch.object(events, "RING", 10):
            log = events.Log()
            for _ in range(25):
                log.append("c1", {"type": "texte"})
        self.assertEqual(log.oldest("c1"), 16)
        self.assertEqual(len(log.since("c1", 0)), 10)

    def test_turn_since_points_before_the_first_event_of_the_last_turn(self):
        log = events.Log()
        self.assertEqual(log.turn_since("c1"), 0)
        for kind in ("debut", "texte", events.END, "debut", "texte"):
            log.append("c1", {"type": kind})
        self.assertEqual(log.turn_since("c1"), 3, "the second turn began at seq 4")
        log.append("c1", {"type": events.END})
        self.assertEqual(log.turn_since("c1"), 3, "no turn running: the last one")

    def test_a_follower_is_woken_by_a_new_event(self):
        log = events.Log()
        got = []
        thread = threading.Thread(target=lambda: got.extend(log.wait("c1", 0, 5)), daemon=True)
        thread.start()
        time.sleep(0.1)
        log.append("c1", {"type": "texte"})
        thread.join(5)
        self.assertEqual([e.seq for e in got], [1])
        self.assertEqual(log.wait("c1", 1, 0.05), [], "nothing new: the wait ends at its timeout")


class Stream(unittest.TestCase):
    """Through the server: the stream's `seq`, then `GET …/events?since=`."""

    def new_conversation(self):
        return T.appel("POST", "/conversations", {}, attendu=201)["id"]

    def read_events(self, path, timeout=30):
        request = urllib.request.Request(T.BASE + path, headers={"X-Token": A.TOKEN})
        with urllib.request.urlopen(request, timeout=timeout) as response:
            self.assertEqual(response.headers.get("Content-Type"), "application/x-ndjson; charset=utf-8")
            return [json.loads(raw) for raw in response if raw.strip()]

    def test_every_event_of_the_stream_carries_its_seq(self):
        conv = self.new_conversation()
        seen = T.chat("Hello", conv, reponses=[[{"content": "Hi "}, {"content": "there."}]])
        seqs = [e.get("seq") for e in seen]
        self.assertTrue(all(isinstance(s, int) for s in seqs), seen)
        self.assertEqual(seqs, sorted(seqs))
        self.assertEqual(len(set(seqs)), len(seqs), "no seq twice")

    def test_since_after_a_lost_connection_gives_the_rest_once(self):
        conv = self.new_conversation()
        seen = T.chat("Hello", conv, reponses=[[{"content": "One. "}, {"content": "Two. "}, {"content": "Three."}]])
        cut = seen[2]["seq"]
        rest = self.read_events(f"/api/v1/conversations/{conv}/events?since={cut}")
        self.assertEqual([e["seq"] for e in rest], [e["seq"] for e in seen[3:]], "exactly what was missed")
        self.assertEqual(rest[-1]["type"], "end")
        self.assertEqual(self.read_events(f"/api/v1/conversations/{conv}/events?since={rest[-1]['seq']}"), [])

    def test_a_follower_gets_a_turn_in_progress_live(self):
        conv = self.new_conversation()
        started = threading.Event()
        T.REPONDEUR[:] = [lambda body: (started.set(), time.sleep(0.5), [{"content": "Late answer."}])[2]]
        self.addCleanup(T.REPONDEUR.clear)
        done = []
        sender = threading.Thread(target=lambda: done.append(T.chat("Hello", conv)), daemon=True)
        sender.start()
        self.assertTrue(started.wait(20))
        followed = self.read_events(f"/api/v1/conversations/{conv}/events?since=0", timeout=60)
        sender.join(60)
        self.assertEqual(followed[0]["type"], "start")
        self.assertEqual(followed[-1]["type"], "end", "the follower stays until the turn ends")
        self.assertIn("Late answer.", "".join(e.get("text", "") for e in followed if e["type"] == "text"))
        self.assertEqual([e["seq"] for e in followed], [e["seq"] for e in done[0]], "the same events as the sender")

    def test_a_page_reloaded_during_an_answer_rejoins_that_turn_only(self):
        conv = self.new_conversation()
        T.chat("First", conv, reponses=[[{"content": "First answer."}]])
        started = threading.Event()
        T.REPONDEUR[:] = [lambda body: (started.set(), time.sleep(0.5), [{"content": "Second answer."}])[2]]
        self.addCleanup(T.REPONDEUR.clear)
        done = []
        sender = threading.Thread(target=lambda: done.append(T.chat("Second", conv)), daemon=True)
        sender.start()
        self.assertTrue(started.wait(20))
        (running,) = [t for t in T.appel("GET", "/status")["turns"] if t["conversation"] == conv]
        self.assertEqual(running["messages_from"], 2, "the turn's messages begin after the first question and answer")
        rejoined = self.read_events(f"/api/v1/conversations/{conv}/events?since=turn", timeout=60)
        sender.join(60)
        self.assertEqual((rejoined[0]["type"], rejoined[-1]["type"]), ("start", "end"))
        texts = "".join(e.get("text", "") for e in rejoined if e["type"] == "text")
        self.assertIn("Second answer.", texts)
        self.assertNotIn("First answer.", texts, "the turn before is not replayed")
        self.assertEqual([e["seq"] for e in rejoined], [e["seq"] for e in done[0]])

    def test_a_turn_not_launched_by_the_page_is_recorded_too(self):
        # an automatic reply, a scheduled task, the CLI: they take a seat without the page's stream
        from lutin import core, turn_runner

        conv = self.new_conversation()
        T.SCENARIO[:] = [[{"content": "From a task."}]]
        sent = []
        turn_runner.run_turn(core.conv_read(conv), "Hello", sent.append, work="")
        self.assertTrue(sent and all(isinstance(e.get("seq"), int) for e in sent), sent)
        replay = self.read_events(f"/api/v1/conversations/{conv}/events?since=0")
        self.assertEqual([e["seq"] for e in replay], [e["seq"] for e in sent])
        self.assertEqual(replay[-1]["type"], "end")

    def test_a_bad_since_is_refused(self):
        conv = self.new_conversation()
        for bad in ("-1", "x"):
            with self.assertRaises(urllib.error.HTTPError) as refused:
                self.read_events(f"/api/v1/conversations/{conv}/events?since={bad}")
            self.assertEqual(refused.exception.code, 400)
            refused.exception.close()


if __name__ == "__main__":
    unittest.main()
