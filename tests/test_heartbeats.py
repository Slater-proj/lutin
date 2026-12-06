"""Heartbeats (V2 RUNTIME-021, ADR 0025): a periodic check inside an existing conversation, only when it is idle, on a fake
engine (the model answers `HEARTBEAT_OK` or something that needs attention, as the test says).

What is fixed here:
- OFF by default: a heartbeat is created disabled, nothing runs for it, and enabling it arms the first tick one period away;
- only when the session is idle: no turn running, no message waiting, nothing written for `idle_min` minutes; it stays due and
  runs once when the session is free;
- missed ticks coalesce: ticks that fell while Lutin was off or the session busy make ONE heartbeat, whose history says how many
  it stands for, and the next one is a full period later;
- the person comes first: a message that arrives during the turn stops it and the turn is undone; a message waiting holds it back;
- `HEARTBEAT_OK` leaves no trace in the conversation, anything else stays in it and is told to the owner;
- unattended, so read-only; short (a time limit); distinct from goals, missions and scheduled tasks (its own kind of row);
- it survives a restart: a tick cut by a stop is recovered, and being off never makes it run at once or once per missed period.
"""

import json
import os
import tempfile
import threading
import unittest
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

import context  # noqa: F401

_TEMP = Path(tempfile.mkdtemp(prefix="lutin-heartbeats-"))
for key, value in {
    "LUTIN_RACINE": str(_TEMP / "projet"),
    "LUTIN_DONNEES": str(_TEMP / "donnees"),
    "LUTIN_MEMOIRE": str(_TEMP / "memoire"),
    "LUTIN_SANS_DEMARRAGE": "1",
    "LUTIN_SANS_GARDE": "1",
}.items():
    os.environ.setdefault(key, value)
(_TEMP / "projet").mkdir(exist_ok=True)

from lutin import core as _m  # noqa: E402
from lutin import goals, heartbeats, scheduled_tasks, storage, store, task_tree, tasks, turn_runner  # noqa: E402

SEEN, ANSWER = [], {"v": "ok"}
START = 2_000_000_000.0  # the fake clock starts here (a date far from the real one)


def tool_call(name, **args):
    return {"role": "assistant", "content": "", "tool_calls": [{"function": {"name": name, "arguments": args}}]}


class FakeEngine(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send(self, data):
        body = json.dumps(data).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        self.send({"models": [{"name": "qwen3.8:27b"}]})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        if self.path == "/api/show":
            self.send({"capabilities": ["completion", "tools"]})
            return
        msgs = body.get("messages", [])
        system = msgs[0].get("content", "") if msgs else ""
        last = msgs[-1] if msgs else {}
        if system.startswith("Tu tiens la fiche"):
            self.send({"message": {"role": "assistant", "content": "{}"}, "done": True})
            return
        if last.get("role") == "user" and str(last.get("content", "")).startswith("BATTEMENT"):
            SEEN.append(last["content"])
            mode = ANSWER["v"]
            if mode == "fail":
                self.send_response(500)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            reply = {
                "ok": {"role": "assistant", "content": "HEARTBEAT_OK"},
                "ok_words": {"role": "assistant", "content": "**HEARTBEAT_OK** rien à signaler."},
                "attention": {"role": "assistant", "content": "Le disque de sauvegarde est presque plein."},
                "chatty": {"role": "assistant", "content": "HEARTBEAT_OK " + "bla " * 100},
                "write": tool_call("ecrire", chemin="beat.txt", contenu="written"),
            }[mode]
        else:
            reply = {"role": "assistant", "content": "Point : fait."}
        if body.get("stream", True):
            self.send_response(200)
            self.send_header("Content-Type", "application/x-ndjson")
            self.end_headers()
            self.wfile.write((json.dumps({"message": reply, "done": True}) + "\n").encode("utf-8"))
        else:
            self.send({"message": reply, "done": True})


class Heartbeats(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), FakeEngine)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.real_ollama, _m.OLLAMA = _m.OLLAMA, "http://127.0.0.1:%d" % cls.server.server_address[1]
        cls.folder = _TEMP / "travail"
        cls.folder.mkdir()
        cls.real_config = _m.read_config
        _m.read_config = lambda: {"emplacements": {"travail": str(cls.folder)}}

    @classmethod
    def tearDownClass(cls):
        _m.OLLAMA, _m.read_config = cls.real_ollama, cls.real_config
        cls.server.shutdown()

    def setUp(self):
        SEEN.clear()
        ANSWER["v"] = "ok"
        _m.ACTIVE_TURNS.clear()
        _m.TURNS_ROOT.clear()
        tasks.save("heartbeat", [])
        self.addCleanup(tasks.save, "heartbeat", [])
        self.clock = [START]
        patch = mock.patch.object(heartbeats, "_now", lambda: self.clock[0])
        patch.start()
        self.addCleanup(patch.stop)
        notify = mock.patch.object(heartbeats, "_notify")
        self.notified = notify.start()
        self.addCleanup(notify.stop)
        for f in self.folder.glob("*"):
            f.unlink()

    def conversation(self, silent_minutes=60, messages=2):
        """A conversation whose last message was written `silent_minutes` before the fake now."""
        conv = _m.conv_new()
        then = datetime.fromtimestamp(self.clock[0]) - timedelta(minutes=silent_minutes)
        conv["messages"] = [
            {
                "role": "user" if n % 2 == 0 else "assistant",
                "content": "Message %d" % n,
                "ts": (then - timedelta(seconds=messages - n)).isoformat(timespec="seconds"),
            }
            for n in range(messages)
        ]
        _m.conv_write_as_is(conv)
        return conv["id"]

    def beat(self, conv=None, **kw):
        record = heartbeats.create(
            conv or self.conversation(),
            kw.get("every_minutes", 30),
            kw.get("idle_minutes", 10),
            kw.get("checklist"),
            kw.get("enabled", True),
        )
        return heartbeats.row_id(record)

    def get(self, ident):
        return heartbeats.find(ident)

    def due(self, ident, periods=1.0):
        """Moves the fake clock to just after the heartbeat is due."""
        record = self.get(ident)
        self.clock[0] = float(record["due_at"]) + 1 + (periods - 1) * record["every_min"] * 60

    def ticks(self, ident):
        return [e["detail"] for e in tasks.events(ident) if e["type"] == "tick"]

    def messages(self, conv):
        return _m.conv_read(conv)["messages"]

    def test_a_heartbeat_is_off_by_default_and_enabling_arms_it_one_period_away(self):
        conv = self.conversation()
        ident = self.beat(conv, enabled=False)
        record = self.get(ident)
        self.assertEqual((record["enabled"], record["state"], record["due_at"]), (False, "paused", 0))
        self.assertEqual(heartbeats.view(record)["next_tick"], "")
        self.clock[0] += 10 * 3600
        self.assertFalse(heartbeats.one_step(), "nothing runs for a heartbeat nobody enabled")
        self.assertEqual(SEEN, [])
        enabled = heartbeats.change(ident, {"enabled": True})
        self.assertEqual((enabled["state"], enabled["due_at"]), ("pending", self.clock[0] + 30 * 60))
        self.assertFalse(heartbeats.one_step(), "not at the moment it is enabled")
        self.clock[0] += 30 * 60 + 1
        self.assertTrue(heartbeats.one_step())
        heartbeats.change(ident, {"enabled": False})
        self.assertEqual((self.get(ident)["state"], self.get(ident)["due_at"]), ("paused", 0))
        self.clock[0] += 10 * 3600
        self.assertFalse(heartbeats.one_step(), "switched off again")
        self.assertEqual(len(SEEN), 1)

    def test_created_without_saying_so_it_is_disabled(self):
        record = heartbeats.create(self.conversation())
        self.assertEqual((record["enabled"], record["state"], record["due_at"]), (False, "paused", 0))

    def test_the_turn_is_unattended_read_only_and_without_the_conversations_permissions(self):
        conv = self.conversation()
        ident = self.beat(conv)
        self.due(ident)
        real = turn_runner.Seat.run
        seen = []

        def spy(seat, text, emit, settings=None, replace_from=None, **options):
            seen.append((dict(options), dict(settings or {})))
            return real(seat, text, emit, settings, replace_from, **options)

        with mock.patch.object(turn_runner.Seat, "run", spy):
            self.assertTrue(heartbeats.one_step())
        options, settings = seen[0]
        self.assertEqual((options.get("identity"), options.get("read_only")), ("heartbeat", True))
        self.assertEqual((settings.get("auto_ecriture"), settings.get("auto_commandes")), (False, False))

    def test_it_runs_only_when_the_session_is_idle_and_stays_due_until_then(self):
        conv = self.conversation(silent_minutes=60)
        ident = self.beat(conv)
        self.due(ident)
        _m.ACTIVE_TURNS[conv] = threading.Event()  # a turn is running in the conversation
        self.assertFalse(heartbeats.one_step(), "a turn running")
        del _m.ACTIVE_TURNS[conv]
        ticket = turn_runner.enqueue(conv)  # a message waits for it
        self.addCleanup(turn_runner.withdraw, ticket)
        self.assertFalse(heartbeats.one_step(), "a message waiting: a heartbeat never queues ahead of it")
        turn_runner.withdraw(ticket)
        written = _m.conv_read(conv)
        written["messages"].append(
            {
                "role": "user",
                "content": "Just now",
                "ts": (datetime.fromtimestamp(self.clock[0]) - timedelta(minutes=2)).isoformat(timespec="seconds"),
            }
        )
        _m.conv_write_as_is(written)
        self.assertFalse(heartbeats.one_step(), "written to two minutes ago, the person is there (idle needs ten)")
        self.assertEqual(SEEN, [])
        self.assertEqual(self.get(ident)["state"], "pending", "still due")
        self.clock[0] += 9 * 60
        self.assertTrue(heartbeats.one_step(), "idle at last: it runs once")
        self.assertEqual(len(SEEN), 1)

    def test_an_answer_that_says_nothing_needs_attention_leaves_no_trace(self):
        conv = self.conversation()
        before = self.messages(conv)
        ident = self.beat(conv, checklist="Look at the backup folder.")
        self.due(ident)
        self.assertTrue(heartbeats.one_step())
        self.assertEqual(self.messages(conv), before, "the exchange is taken out again")
        self.assertIn("BATTEMENT", SEEN[0])
        self.assertIn("Look at the backup folder.", SEEN[0])
        self.assertIn("HEARTBEAT_OK", SEEN[0], "the model is told the token")
        record = self.get(ident)
        self.assertEqual((record["last_outcome"], record["runs"], record["state"]), ("ok", 1, "pending"))
        self.assertEqual(self.ticks(ident), [{"outcome": "ok", "missed": 0}])
        self.assertEqual(record["due_at"], self.clock[0] + 30 * 60, "the next one is a full period away")
        self.notified.assert_not_called()
        ANSWER["v"] = "ok_words"
        self.due(ident)
        heartbeats.one_step()
        self.assertEqual(
            (self.get(ident)["last_outcome"], self.messages(conv)), ("ok", before), "a few words around the token"
        )

    def test_something_that_needs_attention_stays_in_the_conversation_and_tells_the_owner(self):
        conv = self.conversation()
        before = self.messages(conv)
        ident = self.beat(conv)
        ANSWER["v"] = "attention"
        self.due(ident)
        self.assertTrue(heartbeats.one_step())
        after = self.messages(conv)
        self.assertEqual(len(after), len(before) + 2)
        self.assertEqual(after[-1]["content"], "Le disque de sauvegarde est presque plein.")
        self.assertTrue(after[-2]["content"].startswith("BATTEMENT"))
        record = self.get(ident)
        self.assertEqual(record["last_outcome"], "attention")
        self.assertEqual(record["history"][-1]["text"], "Le disque de sauvegarde est presque plein.")
        self.notified.assert_called_once()
        self.assertIn("presque plein", self.notified.call_args[0][1])
        ANSWER["v"] = "chatty"
        self.clock[0] += 3600
        self.due(ident)
        heartbeats.one_step()
        self.assertEqual(
            self.get(ident)["last_outcome"], "attention", "the token with a long text is something to read"
        )

    def test_missed_ticks_coalesce_into_one_and_the_next_is_a_full_period_later(self):
        conv = self.conversation()
        ident = self.beat(conv, every_minutes=10)
        self.due(ident, periods=10.5)  # Lutin was off for ten periods
        self.assertTrue(heartbeats.one_step())
        self.assertFalse(heartbeats.one_step(), "one heartbeat for all the ticks that fell, not one per period")
        self.assertEqual(len(SEEN), 1)
        self.assertEqual(self.ticks(ident), [{"outcome": "ok", "missed": 9}])
        self.assertEqual(self.get(ident)["history"][-1]["missed"], 9)
        self.assertEqual(self.get(ident)["due_at"], self.clock[0] + 600)
        self.clock[0] += 599
        self.assertFalse(heartbeats.one_step())
        self.clock[0] += 2
        self.assertTrue(heartbeats.one_step())

    def test_the_person_comes_first_a_message_during_the_turn_stops_it_and_undoes_it(self):
        conv = self.conversation()
        before = self.messages(conv)
        ident = self.beat(conv)
        ANSWER["v"] = "attention"
        self.due(ident)
        with mock.patch.object(turn_runner, "waiting", lambda conversation: 1 if SEEN else 0):
            self.assertTrue(heartbeats.one_step())
        record = self.get(ident)
        self.assertEqual(record["last_outcome"], "yielded")
        self.assertEqual(self.messages(conv), before, "even an answer worth reading is undone when the person came")
        self.notified.assert_not_called()
        self.assertEqual((record["state"], record["due_at"]), ("pending", self.clock[0] + 30 * 60))

    def test_a_turn_that_lasts_too_long_stops_and_is_undone(self):
        conv = self.conversation()
        before = self.messages(conv)
        ident = self.beat(conv)
        ANSWER["v"] = "attention"
        self.due(ident)
        later = [self.clock[0]]

        def clock():
            later[0] += heartbeats.TURN_MAX_S  # each look at the clock is a long wait
            return later[0]

        with mock.patch.object(heartbeats, "_now", clock):
            self.assertTrue(heartbeats.one_step())
        self.assertEqual((self.get(ident)["last_outcome"], self.messages(conv)), ("timeout", before))

    def test_the_turn_is_read_only_whatever_the_conversation_allows(self):
        conv = self.conversation()
        ident = self.beat(conv)
        ANSWER["v"] = "write"
        self.due(ident)
        worker = threading.Thread(target=heartbeats.one_step, daemon=True)
        worker.start()
        worker.join(30)
        if worker.is_alive():
            heartbeats.stop_heartbeats()
            self.fail("the heartbeat waited for an approval nobody can give: its turn was not read-only")
        heartbeats.ALIVE["stop"].clear()
        self.assertFalse((self.folder / "beat.txt").exists())
        self.assertFalse((_TEMP / "projet" / "beat.txt").exists())
        self.assertEqual(len(SEEN), 1)

    def test_an_engine_that_fails_is_an_error_and_leaves_nothing(self):
        conv = self.conversation()
        before = self.messages(conv)
        ident = self.beat(conv)
        ANSWER["v"] = "fail"
        self.due(ident)
        self.assertTrue(heartbeats.one_step())
        self.assertEqual((self.get(ident)["last_outcome"], self.messages(conv)), ("error", before))
        self.notified.assert_not_called()

    def test_a_conversation_that_is_gone_switches_its_heartbeat_off(self):
        conv = self.conversation()
        ident = self.beat(conv)
        self.due(ident)
        storage.conv_delete(conv)
        self.assertTrue(heartbeats.one_step())
        record = self.get(ident)
        self.assertEqual(
            (record["enabled"], record["state"], record["last_outcome"]), (False, "paused", "conversation_missing")
        )
        self.assertEqual(SEEN, [])
        self.assertFalse(heartbeats.one_step())

    def test_it_survives_a_restart_and_being_off_never_makes_it_run_at_once_or_once_per_period(self):
        conv = self.conversation()
        ident = self.beat(conv, every_minutes=10)
        first = dict(self.get(ident))
        store.close()  # a restart: the table is read again from the file
        again = self.get(ident)
        for field in ("conversation", "enabled", "every_min", "idle_min", "checklist", "due_at", "history"):
            self.assertEqual(again[field], first[field], field)
        # a tick cut by the stop: it goes back to pending, armed a full period away
        records = tasks.records("heartbeat")
        records[0]["state"] = "running"
        tasks.save("heartbeat", records)
        self.clock[0] = START + 100 * 600  # Lutin was off for a hundred periods
        self.assertEqual(heartbeats.recover(), 1)
        recovered = self.get(ident)
        self.assertEqual((recovered["state"], recovered["due_at"]), ("pending", self.clock[0] + 600))
        self.assertEqual([e["detail"] for e in tasks.events(ident) if e["type"] == "recovered"], [{"resumed": False}])
        self.assertFalse(heartbeats.one_step(), "not at once")
        self.assertEqual(heartbeats.recover(), 0)
        # a heartbeat that was simply pending while Lutin was off: ONE tick, standing for the missed ones
        records = tasks.records("heartbeat")
        records[0]["due_at"] = START + 600
        tasks.save("heartbeat", records)
        self.assertTrue(heartbeats.one_step())
        self.assertFalse(heartbeats.one_step())
        self.assertEqual(len(SEEN), 1)
        self.assertEqual(self.ticks(ident)[0]["missed"], 99)

    def test_a_heartbeat_is_its_own_kind_of_task_and_none_of_the_others(self):
        ident = self.beat()
        self.assertIn(ident, [t["id"] for t in tasks.listing() if t["kind"] == "heartbeat"])
        self.assertEqual((goals.read(), [n for n in task_tree.read() if n["kind"] != "heartbeat"]), ([], []))
        self.assertEqual(scheduled_tasks.read(), [])
        self.due(ident)
        heartbeats.one_step()
        self.assertEqual((goals.read(), scheduled_tasks.read()), ([], []), "a tick starts no goal and no scheduled run")

    def test_the_fields_are_checked_and_each_conversation_has_at_most_one(self):
        conv = self.conversation()
        for kwargs, code in (
            ({"every_minutes": 4}, "invalid"),
            ({"every_minutes": 1441}, "invalid"),
            ({"every_minutes": True}, "invalid"),
            ({"idle_minutes": 0}, "invalid"),
            ({"checklist": ""}, "invalid"),
            ({"checklist": "x" * 2001}, "invalid"),
            ({"checklist": 5}, "invalid"),
            ({"enabled": "yes"}, "invalid"),
        ):
            with self.assertRaises(heartbeats.HeartbeatError, msg=kwargs) as refused:
                heartbeats.create(conv, **{"every_minutes": None, "idle_minutes": None, "checklist": None, **kwargs})
            self.assertEqual(refused.exception.code, code, kwargs)
        with self.assertRaises(heartbeats.HeartbeatError) as unknown:
            heartbeats.create("ffffffff")
        self.assertEqual(unknown.exception.code, "not_found")
        self.assertEqual(heartbeats.read(), [])
        self.beat(conv)
        with self.assertRaises(heartbeats.HeartbeatError) as twice:
            self.beat(conv)
        self.assertEqual(twice.exception.code, "conflict")
        with mock.patch.object(heartbeats, "MAX_HEARTBEATS", 1), self.assertRaises(heartbeats.HeartbeatError):
            self.beat(self.conversation())
        ident = heartbeats.row_id(heartbeats.read()[0])
        for fields in ({}, {"conversation": "x"}, {"every_minutes": 0}, {"enabled": 1}):
            with self.assertRaises(heartbeats.HeartbeatError, msg=fields):
                heartbeats.change(ident, fields)
        with self.assertRaises(heartbeats.HeartbeatError) as gone:
            heartbeats.change("heartbeat-ffffffff", {"enabled": False})
        self.assertEqual(gone.exception.code, "not_found")
        heartbeats.remove(ident)
        self.assertEqual(heartbeats.read(), [])

    def test_before_the_data_migration_nothing_is_read_or_written(self):
        conv = self.conversation()
        with mock.patch.object(tasks, "available", return_value=False):
            self.assertEqual(heartbeats.read(), [])
            self.assertFalse(heartbeats.one_step())
            self.assertEqual(heartbeats.recover(), 0)
            with self.assertRaises(heartbeats.HeartbeatError) as refused:
                heartbeats.create(conv)
            self.assertEqual(refused.exception.code, "tasks_not_migrated")


if __name__ == "__main__":
    unittest.main()
