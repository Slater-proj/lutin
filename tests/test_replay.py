"""Replay of a stored conversation (lutin.replay, OBS-002, ADR 0027 item 6): what the person saw, step by step.

Fixed here, on recorded fixtures (events as the store keeps them, and the recordings of the evaluation suite) and through
the real server: the turns are cut at their end event; consecutive pieces of text are one step; a tool call knows its
result, and a call with none is shown as never completed (and is not run); a failure carries its category and its
strategy; at the metadata level only lengths appear and at the content level the text; a replay runs nothing (no
process, no socket, no write: the store holds the same events after); the route and the command answer the same thing.
"""

import contextlib
import io
import json
import socket
import sqlite3
import subprocess
import unittest
from pathlib import Path
from unittest import mock

import test_engine as T  # the fake engine, its temporary folders and a server (imported as a module: its tests do not run here)

from lutin import failures, replay, traces  # noqa: E402

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "replay_stored_events.json"
RECORDINGS = Path(__file__).resolve().parent / "eval" / "recordings"
TASKS = RECORDINGS.parent / "tasks"


def stored():
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


class Turns(unittest.TestCase):
    def setUp(self):
        self.replay = replay.build(stored(), "c1")
        self.turns = self.replay["turns"]

    def test_the_events_are_cut_into_turns_and_each_says_how_it_ended(self):
        self.assertEqual([t["outcome"] for t in self.turns], ["completed", "failed", "unfinished"])
        self.assertEqual([(t["first_seq"], t["last_seq"]) for t in self.turns], [(1, 8), (9, 11), (12, 13)])
        self.assertEqual(self.replay["level"], "mixed")
        self.assertEqual(self.replay["events"], 13)

    def test_a_turn_has_its_duration_from_the_event_times(self):
        self.assertEqual(self.turns[0]["duration"], 2.3)
        self.assertIsNone(self.turns[2]["duration"], "a turn that never ended has no duration")

    def test_consecutive_pieces_of_text_are_one_step(self):
        kinds = [s["kind"] for s in self.turns[0]["steps"]]
        self.assertEqual(kinds, ["start", "context", "tool_call", "tool_result", "text", "tokens", "end"])
        text = self.turns[0]["steps"][4]
        self.assertEqual((text["chars"], text["pieces"], text["seq"], text["last_seq"]), (42, 2, 5, 6))

    def test_a_tool_call_knows_its_result_and_how_long_it_took(self):
        call = self.turns[0]["steps"][2]
        self.assertEqual((call["completed"], call["result_seq"], call["duration"]), (True, 4, 0.75))
        self.assertEqual(self.turns[0]["never_completed"], [])

    def test_a_call_without_a_result_is_never_completed_and_says_so(self):
        last = self.turns[2]
        self.assertEqual(last["never_completed"], [13])
        self.assertIs(last["steps"][-1]["completed"], False)
        self.assertIn("pas relancé", last["steps"][-1]["summary"])

    def test_a_failure_carries_its_category_and_its_strategy(self):
        failure = self.turns[1]["failure"]
        strategy = failures.strategy("provider")
        self.assertEqual((failure["category"], failure["seq"]), ("provider", 10))
        self.assertEqual(
            (failure["retry"], failure["person"], failure["model"]), (strategy.retry, strategy.person, strategy.model)
        )
        self.assertIsNone(self.turns[0]["failure"])

    def test_an_error_step_names_its_kind_in_words(self):
        """2.0.0rc1 showed « Erreur (dependency) » to the person: the code of the category, not what it means."""
        events = stored()
        events[9]["category"] = "dependency"
        summary = next(s for s in replay.build(events)["turns"][1]["steps"] if s["kind"] == "error")["summary"]
        self.assertIn("élément manquant", summary)
        self.assertNotIn("dependency", summary)

    def test_the_page_knows_every_category(self):
        """The page has a sentence per category (diagnostics.ts FAILURE_CATEGORIES): a new one must be added there."""
        import re
        from pathlib import Path

        source = (Path(__file__).resolve().parents[1] / "frontend" / "src" / "lib" / "diagnostics.ts").read_text(
            encoding="utf-8"
        )
        listed = re.search(r"FAILURE_CATEGORIES = \[([^\]]*)\]", source).group(1)
        self.assertEqual(tuple(re.findall(r'"([a-z_]+)"', listed)), tuple(failures.CATEGORIES))

    def test_an_error_without_a_known_category_is_internal(self):
        events = stored()
        events[9]["category"] = "no-such-category"
        self.assertEqual(replay.build(events)["turns"][1]["failure"]["category"], "internal")

    def test_a_stopped_turn_is_not_a_failure(self):
        events = [
            {"type": "debut", "seq": 1, "time": "2026-12-01T10:00:00.000", "payload": {}},
            {
                "type": "info",
                "seq": 2,
                "time": "2026-12-01T10:00:01.000",
                "category": "cancel",
                "payload": {"texte": "Stopped."},
            },
            {"type": "fin", "seq": 3, "time": "2026-12-01T10:00:01.100", "payload": {}},
        ]
        found = replay.build(events)["turns"][0]
        self.assertEqual((found["outcome"], found["failure"]), ("stopped", None))

    def test_a_debut_after_a_turn_that_never_ended_starts_a_new_turn(self):
        events = [{"type": t, "seq": n, "payload": {}} for n, t in enumerate(["debut", "texte", "debut", "fin"], 1)]
        self.assertEqual([t["outcome"] for t in replay.build(events)["turns"]], ["unfinished", "completed"])

    def test_an_unknown_event_type_is_a_step_that_keeps_its_name(self):
        events = [{"type": "from-the-future", "seq": 1, "payload": {"x": 1}}, {"type": "fin", "seq": 2, "payload": {}}]
        step = replay.build(events)["turns"][0]["steps"][0]
        self.assertEqual((step["kind"], step["data"]), ("from-the-future", {"x": 1}))

    def test_a_stand_in_for_a_damaged_event_keeps_its_place(self):
        events = stored()
        events[4].update(type="damaged", payload={"type": "texte"})
        kinds = [s["kind"] for s in replay.build(events)["turns"][0]["steps"]]
        self.assertEqual(kinds[4], "damaged")
        self.assertEqual(len(kinds), 8)


class Levels(unittest.TestCase):
    def test_at_the_metadata_level_only_lengths_appear(self):
        shown = json.dumps(replay.build(stored()[:8])["turns"][0], ensure_ascii=False)
        self.assertNotIn("The engine", shown)
        self.assertEqual(replay.build(stored()[:8])["level"], "metadata")

    def test_at_the_content_level_the_text_is_there_and_pieces_join(self):
        events = [
            {"type": "texte", "seq": 1, "level": "content", "payload": {"texte": "Hel"}},
            {"type": "texte", "seq": 2, "level": "content", "payload": {"texte": "lo."}},
            {"type": "fin", "seq": 3, "level": "content", "payload": {}},
        ]
        built = replay.build(events)
        self.assertEqual(built["level"], "content")
        self.assertEqual(built["turns"][0]["steps"][0]["data"], {"texte": "Hello."})
        self.assertEqual(built["turns"][0]["steps"][0]["chars"], 6)


class Recordings(unittest.TestCase):
    """The recordings of the evaluation suite are events as the page received them: they replay too."""

    def test_every_recording_replays_into_its_turns_with_its_tool_calls_completed(self):
        names = sorted(RECORDINGS.glob("*.json"))
        self.assertTrue(names)
        for path in names:
            recorded = json.loads(path.read_text(encoding="utf-8"))
            task = json.loads((TASKS / path.name).read_text(encoding="utf-8"))
            # a task runs one turn; a mission task runs its turns before the restart, then one after it
            expected = task["mission"]["turns_before_restart"] + 1 if "mission" in task else 1
            built = replay.build(recorded["events"], path.stem)
            self.assertEqual(len(built["turns"]), expected, path.stem)
            self.assertEqual(built["events"], len(recorded["events"]), path.stem)
            # every turn of a recording reached its end event (a failure is an outcome, not an unfinished turn)
            self.assertNotIn("unfinished", [t["outcome"] for t in built["turns"]], path.stem)
            calls = [e for e in recorded["events"] if e["type"] == "outil"]
            steps = [s for t in built["turns"] for s in t["steps"] if s["kind"] == "tool_call"]
            self.assertEqual(len(steps), len(calls), path.stem)

    def test_a_recorded_turn_replays_the_way_the_page_saw_it(self):
        recorded = json.loads((RECORDINGS / "command_with_approval.json").read_text(encoding="utf-8"))
        turn = replay.build(recorded["events"])["turns"][0]
        kinds = [s["kind"] for s in turn["steps"]]
        self.assertEqual(
            kinds,
            ["context", "status", "tool_call", "approval_request", "notice", "tool_result", "status", "text", "end"],
        )
        self.assertEqual(turn["outcome"], "completed")
        self.assertEqual(
            [s["data"].get("texte") for s in turn["steps"] if s["kind"] == "text"], ["The folder made exists."]
        )

    def test_a_recorded_error_is_a_failed_turn(self):
        for path in sorted(RECORDINGS.glob("*.json")):
            recorded = json.loads(path.read_text(encoding="utf-8"))
            if any(e["type"] == "erreur" for e in recorded["events"]):
                turn = replay.build(recorded["events"])["turns"][0]
                self.assertEqual((turn["outcome"], turn["failure"]["category"]), ("failed", "internal"), path.stem)
                return
        self.fail("no recording with an error")


class ReadOnly(unittest.TestCase):
    def test_a_replay_starts_no_process_and_opens_no_connection(self):
        with (
            mock.patch.object(subprocess, "Popen", side_effect=AssertionError("a process was started")),
            mock.patch.object(socket.socket, "connect", side_effect=AssertionError("a connection was opened")),
        ):
            built = replay.build(stored(), "c1")
            lines = replay.describe(built)
        self.assertTrue(lines)

    def test_describe_gives_one_line_per_step_and_the_failure(self):
        lines = replay.describe(replay.build(stored(), "c1"), turn=2)
        self.assertEqual(len([line for line in lines if line.startswith("Tour")]), 1)
        self.assertTrue(any("provider" in line for line in lines))
        self.assertFalse(any("model-a" in line for line in lines), "only the asked turn")


class Route(unittest.TestCase):
    def setUp(self):
        self.conv = T.appel("POST", "/conversations", {}, attendu=201)["id"]
        T.chat(
            "Read it",
            self.conv,
            reponses=[[T.appel_outil("lire", chemin="missing-file.txt")], [{"content": "It is not there."}]],
        )

    def test_the_route_replays_the_turn_the_page_saw(self):
        found = T.appel("GET", f"/conversations/{self.conv}/replay")
        self.assertEqual((found["conversation"], found["level"], found["stored"]), (self.conv, "metadata", True))
        (turn,) = found["turns"]
        kinds = [s["kind"] for s in turn["steps"]]
        self.assertEqual((kinds[0], kinds[-1]), ("start", "end"))
        call = next(s for s in turn["steps"] if s["kind"] == "tool_call")
        self.assertTrue(call["completed"])
        self.assertEqual(call["data"]["nom"], "lire")
        self.assertEqual(turn["outcome"], "completed")
        self.assertNotIn("missing-file", json.dumps(found), "the metadata level keeps no argument")

    def test_a_replay_changes_nothing_in_the_store(self):
        before = traces.read(self.conv)
        T.appel("GET", f"/conversations/{self.conv}/replay")
        self.assertEqual(traces.read(self.conv), before)

    def test_one_turn_by_its_number(self):
        found = T.appel("GET", f"/conversations/{self.conv}/replay?turn=1")
        self.assertEqual([t["turn"] for t in found["turns"]], [1])
        self.assertEqual(T.appel("GET", f"/conversations/{self.conv}/replay?turn=9", attendu=404)["code"], "not_found")
        for bad in ("x", "0", "-1"):
            self.assertEqual(
                T.appel("GET", f"/conversations/{self.conv}/replay?turn={bad}", attendu=400)["code"], "invalid_request"
            )

    def test_an_unknown_conversation_is_404(self):
        self.assertEqual(T.appel("GET", "/conversations/nope0000/replay", attendu=404)["code"], "not_found")


class Command(unittest.TestCase):
    """`lutin replay`, called as the command is (without main(): it would install the offline net in this process)."""

    def run_command(self, *argv):
        from lutin import cli

        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.command_replay(cli.parser().parse_args(["replay", *argv]))
        return code, out.getvalue(), err.getvalue()

    def conversation(self):
        conv = T.appel("POST", "/conversations", {}, attendu=201)["id"]
        T.chat("Hello", conv, reponses=[[{"content": "Hi."}]])
        traces.flush()
        return conv

    def test_the_command_prints_the_turns_of_a_conversation_from_the_store(self):
        code, out, _ = self.run_command(self.conversation())
        self.assertEqual(code, 0)
        self.assertIn("Tour 1 : completed", out)

    def test_the_command_can_answer_as_json_and_for_one_turn(self):
        code, out, _ = self.run_command(self.conversation(), "--json", "--turn", "1")
        self.assertEqual(code, 0)
        self.assertEqual([t["outcome"] for t in json.loads(out)["turns"]], ["completed"])

    def test_an_unknown_conversation_or_turn_is_an_error(self):
        self.assertEqual(self.run_command("nope0000")[0], 1)
        self.assertEqual(self.run_command(self.conversation(), "--turn", "7")[0], 1)

    def test_the_command_opens_the_database_file_read_only(self):
        opened = []
        real = sqlite3.connect

        def watching(target, *args, **kwargs):
            opened.append(target)
            return real(target, *args, **kwargs)

        conv = self.conversation()
        with mock.patch.object(traces.sqlite3, "connect", watching):
            self.assertEqual(self.run_command(conv)[0], 0)
        self.assertTrue(opened and all("mode=ro" in str(target) for target in opened), opened)

    def test_the_command_does_not_open_the_store_as_the_server_does(self):
        conv = self.conversation()
        with mock.patch("lutin.store.connection", side_effect=AssertionError("the store was opened")):
            self.assertEqual(self.run_command(conv)[0], 0)


if __name__ == "__main__":
    unittest.main()
