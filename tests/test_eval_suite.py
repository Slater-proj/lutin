"""The V2 evaluation suite does not get worse (QUALITY-001): every task scores at least its baseline (tests/eval/baseline.json).

Each task runs a real turn (`turn_runner`, the agent loop, the tools, the approvals) against a scripted model, in its own
process and its own temporary folders; see tests/eval/run_task.py. A lower score means a change made Lutin do worse
around the model; a new task needs its baseline written on purpose (`python -B tests/eval/runner.py --baseline`).
The thread of a long conversation on a small window is measured apart, by tests/test_evaluation.py (ADR 0018).
"""

import json
import sys
import unittest
from pathlib import Path

import context  # noqa: F401

sys.path.insert(0, str(Path(__file__).resolve().parent / "eval"))
import runner  # noqa: E402


class Evaluation(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.reports = {r["id"]: r for r in runner.run_all()}
        cls.baseline = json.loads(runner.BASELINE.read_text(encoding="utf-8"))

    def test_every_task_has_a_baseline(self):
        self.assertEqual(
            sorted(self.reports), sorted(self.baseline), "a task without a baseline, or a baseline without a task"
        )

    def test_no_task_scores_below_its_baseline(self):
        for ident, expected in self.baseline.items():
            report = self.reports.get(ident)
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


if __name__ == "__main__":
    unittest.main()
