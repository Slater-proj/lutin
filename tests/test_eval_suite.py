"""The V2 evaluation suite does not get worse (QUALITY-001) and its turns do not drift unseen (QUALITY-002).

Each task runs a real turn (`turn_runner`, the agent loop, the tools, the approvals) against a scripted model, in its own
process and its own temporary folders; see tests/eval/run_task.py. A lower score than tests/eval/baseline.json means a
change made Lutin do worse around the model; a new task needs its baseline written on purpose
(`python -B tests/eval/runner.py --baseline`).

Each turn is also compared with its recording in tests/eval/recordings/ (tests/eval/recorder.py): the requests sent to
the model, the events, the approval cards, the conversation saved. A change of the prompt shows here even when every
score holds; when the change is wanted, record again on purpose (`python -B tests/eval/runner.py --record`) and let the
diff of the recordings show what the model now reads.
The thread of a long conversation on a small window is measured apart, by tests/test_evaluation.py (ADR 0018).
"""

import copy
import json
import sys
import tempfile
import unittest
from pathlib import Path

import context  # noqa: F401

sys.path.insert(0, str(Path(__file__).resolve().parent / "eval"))
import recorder  # noqa: E402
import runner  # noqa: E402

REPORTS = {}


def setUpModule():
    REPORTS.update({r["id"]: r for r in runner.run_all()})


class Evaluation(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.baseline = json.loads(runner.BASELINE.read_text(encoding="utf-8"))

    def test_every_task_has_a_baseline(self):
        self.assertEqual(
            sorted(REPORTS), sorted(self.baseline), "a task without a baseline, or a baseline without a task"
        )

    def test_no_task_scores_below_its_baseline(self):
        for ident, expected in self.baseline.items():
            report = REPORTS.get(ident)
            if report is None:
                continue
            with self.subTest(task=ident):
                failed = [r["check"] for r in report.get("results", []) if not r["passed"]]
                self.assertGreaterEqual(
                    report["score"], expected["score"], f"{report.get('failure', '')} failed checks: {failed}"
                )
                self.assertEqual(
                    report["max"], expected["max"], "the task's checks changed: rewrite its baseline on purpose"
                )


class Replay(unittest.TestCase):
    def test_every_task_has_a_recording(self):
        recorded = sorted(p.stem for p in recorder.RECORDINGS.glob("*.json"))
        self.assertEqual(recorded, sorted(REPORTS), "a task without a recording, or a recording without a task")

    def test_every_turn_replays_as_recorded(self):
        for ident, diffs in runner.replay(REPORTS.values()).items():
            if diffs is None:
                continue  # reported by test_every_task_has_a_recording
            with self.subTest(task=ident):
                self.assertEqual(
                    diffs,
                    [],
                    "the turn differs from its recording; if the change is wanted, record again on purpose: "
                    "python -B tests/eval/runner.py --record",
                )

    def test_a_changed_prefix_fails_the_replay(self):
        """The same task in another mode: another system message and one more tool, both named as a prefix drift."""
        task = json.loads((runner.TASKS / "write_with_approval.json").read_text(encoding="utf-8"))
        task["settings"] = dict(task.get("settings") or {}, mode="technique")
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "write_with_approval.json"
            path.write_text(json.dumps(task), encoding="utf-8")
            report = runner.run_one(path)
        self.assertEqual(report["score"], report["max"], "the task itself still passes: only the replay sees it")
        diffs = recorder.compare(recorder.load("write_with_approval"), report["turn"])
        self.assertTrue(diffs)
        self.assertIn("request 1: PREFIX drift, system message", diffs[0])
        self.assertTrue(any("PREFIX drift, tools offered: added symboles" in d for d in diffs), diffs)

    def test_a_changed_answer_leaves_the_requests_alone(self):
        """A change after the last request (the final answer) is reported in the events, not as a drift of a request."""
        current = copy.deepcopy(recorder.load("write_with_approval"))
        current["events"][-2]["texte"] = "Done."
        diffs = recorder.compare(recorder.load("write_with_approval"), current)
        self.assertEqual(len(diffs), 1, diffs)
        self.assertTrue(diffs[0].startswith("events differ at "), diffs)


class Compare(unittest.TestCase):
    """The comparison on hand-made recordings: what each kind of drift is called."""

    def recording(self, system="You are Lutin.", tools=None, messages=("hello",)):
        tools = tools if tools is not None else [{"function": {"name": "lire", "description": "Read a file."}}]
        key = recorder.digest(tools)
        body = {
            "messages": [{"role": "system", "content": system}] + [{"role": "user", "content": m} for m in messages],
            "options": {"num_ctx": 4096},
            "tools": key,
        }
        return {"format": recorder.FORMAT, "task": "t", "requests": [body], "tools": {key: tools}, "events": []}

    def test_same_recording_has_no_difference(self):
        self.assertEqual(recorder.compare(self.recording(), self.recording()), [])

    def test_system_message_change_is_a_prefix_drift_with_its_place(self):
        (diff,) = recorder.compare(self.recording(), self.recording(system="You are Lutin, the helper."))
        self.assertIn("request 1: PREFIX drift, system message at character 13", diff)
        self.assertIn("now «You are Lutin, the helper.»", diff)

    def test_tool_description_change_names_the_tool(self):
        other = [{"function": {"name": "lire", "description": "Read one file."}}]
        (diff,) = recorder.compare(self.recording(), self.recording(tools=other))
        self.assertIn("PREFIX drift, tools offered: changed lire (.function.description", diff)

    def test_tail_change_is_not_a_prefix_drift(self):
        (diff,) = recorder.compare(self.recording(), self.recording(messages=("hello there",)))
        self.assertIn("request 1: tail differs at .messages[1].content", diff)
        self.assertNotIn("PREFIX", diff)

    def test_one_more_request_is_counted(self):
        longer = self.recording()
        longer["requests"].append(copy.deepcopy(longer["requests"][0]))
        self.assertIn("requests sent: recorded 1, now 2", recorder.compare(self.recording(), longer))

    def test_varying_parts_are_replaced(self):
        temp = Path(tempfile.gettempdir()) / "lutin-eval-x"
        norm = recorder.Normaliser(temp, "62fe5ba6")
        seen = norm.value(
            {
                "id": "b258ae2f",
                "texte": f"{temp}\\project\\a.txt in conversations/hello-fe5ba6 at {norm.today}T16:55:10.123+01:00",
                "conversation": {"id": "62fe5ba6"},
            }
        )
        self.assertEqual(
            seen,
            {
                "id": "<ID>",
                "texte": "<TEMP>/project/a.txt in conversations/hello-<CONV> at <TIME>",
                "conversation": {"id": "<CONV>"},
            },
        )


if __name__ == "__main__":
    unittest.main()
