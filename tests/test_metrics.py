"""Local metrics from the stored events (lutin.metrics, OBS-003): counts and durations per turn, tool, model, engine and
failure category, and the tokens the engine measured.

Fixed here, on a fixture of two conversations (stored events with their times): the turn counts and how they ended; a
duration only where both ends have a time (a turn that never ended has none); per tool the calls, the results that never
came and the failures; per model the turns, the measured calls and the written tokens; per engine the turns and the
answers after a fallback (every other turn is `default`); per failure category the count and the event types; the peak of
the window; `since` keeps the turns that started after it; nothing is read from, or sent to, anywhere else (no process, no
socket); the route and the command answer from the store, read-only.
"""

import contextlib
import io
import json
import socket
import subprocess
import unittest
from pathlib import Path
from unittest import mock

import test_engine as T  # the fake engine, its temporary folders and a server (imported as a module: its tests do not run here)

from lutin import metrics, traces  # noqa: E402

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "metrics_stored_events.json"


def stored():
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


class Counts(unittest.TestCase):
    def setUp(self):
        self.m = metrics.compute(stored())

    def test_events_conversations_and_turns(self):
        self.assertEqual((self.m["events"], self.m["conversations"]), (23, 2))
        self.assertEqual(self.m["turns"]["count"], 4)
        self.assertEqual(self.m["turns"]["by_outcome"], {"completed": 2, "failed": 1, "unfinished": 1})

    def test_a_turn_duration_needs_both_ends(self):
        seconds = self.m["turns"]["seconds"]
        self.assertEqual((seconds["count"], seconds["total"], seconds["mean"], seconds["max"]), (3, 6.6, 2.2, 4.0))

    def test_per_tool_calls_missing_results_failures_and_durations(self):
        read, run = self.m["tools"]["lire"], self.m["tools"]["executer"]
        self.assertEqual((read["calls"], read["completed"], read["never_completed"], read["failed"]), (2, 2, 0, 0))
        self.assertEqual((read["seconds"]["count"], read["seconds"]["total"]), (2, 1.25))
        self.assertEqual((run["calls"], run["completed"], run["never_completed"], run["failed"]), (2, 1, 1, 1))
        self.assertEqual((run["seconds"]["count"], run["seconds"]["max"]), (1, 2.0))

    def test_per_model_turns_calls_tokens_and_time(self):
        a, b, unknown = self.m["models"]["model-a"], self.m["models"]["model-b"], self.m["models"]["unknown"]
        self.assertEqual((a["turns"], a["model_calls"], a["generated_tokens"]), (2, 2, 50))
        self.assertEqual((a["seconds"]["count"], a["seconds"]["total"]), (2, 3.0))
        self.assertEqual((b["turns"], b["model_calls"], b["generated_tokens"]), (1, 0, 0))
        self.assertEqual(unknown["turns"], 1, "a turn that names no model is counted under unknown")

    def test_per_engine_default_unless_the_events_name_one(self):
        engines = self.m["engines"]
        self.assertEqual(engines["default"], {"turns": 3, "failed_turns": 0, "answers_after_fallback": 0})
        self.assertEqual(engines["llamacpp"], {"turns": 1, "failed_turns": 1, "answers_after_fallback": 1})

    def test_per_failure_category(self):
        self.assertEqual(self.m["failures"]["tool"], {"count": 1, "by_event": {"tool_result": 1}})
        self.assertEqual(self.m["failures"]["provider"], {"count": 1, "by_event": {"error": 1}})
        self.assertEqual(set(self.m["failures"]), {"tool", "provider"})

    def test_tokens_are_the_engines_own_figures(self):
        self.assertEqual(self.m["tokens"], {"generated": 50, "context_peak": 1500, "model_calls": 2})
        self.assertEqual(self.m["model_seconds"]["total"], 3.0)

    def test_nothing_measured_is_not_zero_seconds(self):
        empty = metrics.compute([])
        self.assertEqual(empty["turns"], {"count": 0, "by_outcome": {}, "seconds": metrics.stats([])})
        self.assertIsNone(metrics.stats([])["mean"])
        self.assertIsNone(metrics.stats([None, True])["mean"], "a boolean is not a duration")

    def test_since_keeps_the_turns_that_started_after_it(self):
        later = metrics.compute(stored(), since="2026-12-02")
        self.assertEqual(later["turns"]["count"], 1)
        self.assertEqual(later["tools"]["lire"]["calls"], 1)
        self.assertNotIn("executer", later["tools"])
        self.assertEqual(metrics.compute(stored(), since="2026-12-03")["turns"]["count"], 0)

    def test_the_same_events_give_the_same_figures_in_any_conversation_order(self):
        reordered = [e for e in stored() if e["conversation"] == "conv-b"] + [
            e for e in stored() if e["conversation"] == "conv-a"
        ]
        self.assertEqual(metrics.compute(reordered), self.m)

    def test_describe_gives_a_line_per_group(self):
        lines = metrics.describe(self.m)
        self.assertTrue(any("Outil lire" in line for line in lines))
        self.assertTrue(any("Moteur llamacpp" in line for line in lines))
        self.assertTrue(any("provider" in line for line in lines))

    def test_computing_starts_no_process_and_opens_no_connection(self):
        with (
            mock.patch.object(subprocess, "Popen", side_effect=AssertionError("a process was started")),
            mock.patch.object(socket.socket, "connect", side_effect=AssertionError("a connection was opened")),
        ):
            metrics.describe(metrics.compute(stored()))


class Route(unittest.TestCase):
    def setUp(self):
        self.conv = T.appel("POST", "/conversations", {}, attendu=201)["id"]
        T.chat(
            "Read it",
            self.conv,
            reponses=[[T.appel_outil("lire", chemin="missing-file.txt")], [{"content": "It is not there."}]],
        )

    def test_one_conversation(self):
        found = T.appel("GET", f"/metrics?conversation={self.conv}")
        self.assertEqual((found["stored"], found["conversations"], found["turns"]["count"]), (True, 1, 1))
        self.assertEqual(found["turns"]["by_outcome"], {"completed": 1})
        self.assertEqual(found["tools"]["lire"]["calls"], 1)
        self.assertEqual(found["tools"]["lire"]["completed"], 1)
        self.assertEqual(found["turns"]["seconds"]["count"], 1)

    def test_every_conversation_and_since(self):
        everything = T.appel("GET", "/metrics")
        self.assertGreaterEqual(everything["turns"]["count"], 1)
        self.assertEqual(T.appel("GET", "/metrics?since=2999-01-01")["turns"]["count"], 0)

    def test_a_bad_since_or_an_unknown_conversation_is_refused(self):
        self.assertEqual(T.appel("GET", "/metrics?since=yesterday", attendu=400)["code"], "invalid_request")
        self.assertEqual(T.appel("GET", "/metrics?conversation=nope0000", attendu=404)["code"], "not_found")

    def test_reading_the_metrics_changes_nothing(self):
        before = traces.read(self.conv)
        T.appel("GET", "/metrics")
        self.assertEqual(traces.read(self.conv), before)


class Command(unittest.TestCase):
    def run_command(self, *argv):
        from lutin import cli

        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.command_metrics(cli.parser().parse_args(["metrics", *argv]))
        return code, out.getvalue(), err.getvalue()

    def conversation(self):
        conv = T.appel("POST", "/conversations", {}, attendu=201)["id"]
        T.chat("Hello", conv, reponses=[[{"content": "Hi."}]])
        traces.flush()
        return conv

    def test_the_command_prints_the_figures_of_a_conversation(self):
        code, out, _ = self.run_command("--conversation", self.conversation())
        self.assertEqual(code, 0)
        self.assertIn("1 tour(s) : 1 completed", out)

    def test_the_command_can_answer_as_json(self):
        code, out, _ = self.run_command("--json", "--conversation", self.conversation())
        self.assertEqual((code, json.loads(out)["turns"]["count"]), (0, 1))

    def test_a_bad_since_is_an_error(self):
        self.assertEqual(self.run_command("--since", "yesterday")[0], 2)


if __name__ == "__main__":
    unittest.main()
