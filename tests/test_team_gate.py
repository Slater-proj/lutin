"""The gate of team mode (ADR 0028 §8, ADR 0051 « the gate first »): its tasks and its judge, without a model.

What is fixed here: each frozen task starts with its own check green and its held-out tests red, and a right answer turns
them green (a task that could not be failed, or not be passed, would measure nothing); a run that rewrites the tests does
not judge itself; one agent and a team go through the harness with a scripted model and give a full line; the verdict
follows the threshold of the ADR, and what was not run is said to be not run.

The real runs are opt-in and take hours: `python -B tests/eval/team_gate.py run --target H1`."""

import json
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import context  # noqa: F401

sys.path.insert(0, str(Path(__file__).resolve().parent / "eval"))
import team_gate as gate  # noqa: E402


def judged(task, files):
    with tempfile.TemporaryDirectory(prefix="lutin-gate-test-", ignore_cleanup_errors=True) as folder:
        gate.write_files(folder, files)
        return gate.judge(task, folder)


def line(arm, success, target="H1", task="t", seconds=100, tokens=1000, **more):
    base = {"arm": arm, "success": success, "target": target, "task": task, "seconds": seconds}
    base.update(prompt_tokens=tokens, completion_tokens=0, original_untouched=True, check_changed=[], model="m", run=1)
    return {**base, **more}


def arm(name, wins, runs=10, **more):
    return [line(name, index < wins, **more) for index in range(runs)]


class Tasks(unittest.TestCase):
    def test_each_task_can_be_failed_and_can_be_passed(self):
        tasks = gate.load_tasks()
        self.assertEqual(len(tasks), 8, "the eight of the ADR")

        def both(task):
            return judged(task, task["files"]), judged(task, {**task["files"], **task["reference"]})

        with ThreadPoolExecutor(4) as pool:
            for task, (start, right) in zip(tasks, pool.map(both, tasks), strict=True):
                with self.subTest(task["id"]):
                    self.assertEqual((start["check"], start["held_out"]), (True, False), "as it is given")
                    self.assertEqual((right["check"], right["held_out"]), (True, True), "with a right answer")
                    self.assertEqual(right["check_changed"], [])

    def test_a_run_that_rewrites_the_tests_does_not_judge_itself(self):
        task = next(one for one in gate.load_tasks() if one["id"] == "three_bugs")
        broken = {**task["files"], "dates.py": "def is_leap(year):\n    return False\n", "tests/test_known.py": ""}
        seen = judged(task, broken)
        self.assertEqual((seen["check"], seen["held_out"]), (False, False))
        self.assertEqual(seen["check_changed"], ["tests/test_known.py"])


class Runs(unittest.TestCase):
    """The harness itself, from the request to the line it writes, with a scripted model."""

    def spec(self, arm_name, script):
        base = {"task": "three_bugs", "arm": arm_name, "target": "H1", "model": "eval-model", "run": 1}
        return dict(base, script=script)

    def writes(self):
        task = next(one for one in gate.load_tasks() if one["id"] == "three_bugs")
        return [["ecrire", {"chemin": name, "contenu": text}] for name, text in task["reference"].items()]

    def test_one_agent(self):
        done = [["mission_terminer", {"bilan": "The three bugs are repaired."}]]
        seen = gate.start_child(self.spec("single", [{"calls": self.writes()}, {"calls": done}, {"text": "Done."}]))
        self.assertTrue(seen["held_out"], seen)
        self.assertTrue(seen["success"], seen)
        self.assertGreaterEqual(seen["requests"], 2)
        self.assertEqual(seen["prompt_tokens"], 100 * seen["requests"])

    def test_a_model_that_does_nothing_fails_without_touching_the_original(self):
        with ThreadPoolExecutor(2) as pool:
            lines = list(pool.map(lambda arm_name: gate.start_child(self.spec(arm_name, [])), gate.ARMS))
        for seen in lines:
            with self.subTest(seen["arm"]):
                self.assertEqual((seen["success"], seen["held_out"], seen["original_untouched"]), (False, False, True))
                self.assertNotEqual(seen["state"], "error", seen.get("reason"))
                self.assertGreaterEqual(seen["requests"], 1, seen)
                self.assertEqual(seen["prompt_tokens"], 100 * seen["requests"], "each answer was read to its end")


class Verdict(unittest.TestCase):
    H2 = arm("single", 6, target="H2") + arm("team", 6, target="H2")

    def test_nothing_run_is_not_a_result(self):
        self.assertEqual(gate.verdict([])[0], "not measured")
        self.assertIn("not run", gate.report([]))
        self.assertEqual(gate.verdict(arm("single", 5) + arm("team", 9))[0], "not measured", "H2 is missing")

    def test_ten_points_more_within_the_costs(self):
        self.assertEqual(
            gate.verdict(self.H2 + arm("single", 5) + arm("team", 6, seconds=150, tokens=2000))[0], "passed"
        )
        for cost in ({"seconds": 160}, {"tokens": 2100}):
            with self.subTest(cost):
                self.assertEqual(gate.verdict(self.H2 + arm("single", 5) + arm("team", 6, **cost))[0], "refused")
        self.assertEqual(gate.verdict(self.H2 + arm("single", 5) + arm("team", 5))[0], "refused")

    def test_a_quarter_faster_on_two_machines(self):
        base = self.H2 + arm("single", 5) + arm("team", 5) + arm("single", 5, target="H3")
        self.assertEqual(gate.verdict(base + arm("team", 5, target="H3", seconds=75))[0], "passed")
        self.assertEqual(gate.verdict(base + arm("team", 5, target="H3", seconds=80))[0], "refused")

    def test_a_larger_model_must_not_lose(self):
        lost = arm("single", 6, target="H2") + arm("team", 5, target="H2")
        self.assertEqual(gate.verdict(lost + arm("single", 5) + arm("team", 9))[0], "refused")

    def test_a_task_too_easy_or_too_hard_is_left_out(self):
        easy = arm("single", 10, task="easy") + arm("team", 0, task="easy")
        lines = self.H2 + arm("single", 5) + arm("team", 7) + easy
        self.assertEqual(gate.kept_tasks(lines), ["t"])
        self.assertEqual(gate.verdict(lines)[0], "passed")

    def test_one_broken_rule_refuses_the_gate(self):
        lines = self.H2 + arm("single", 5) + arm("team", 9)
        self.assertEqual(gate.verdict([*lines, line("team", True, original_untouched=False)])[0], "refused")
        self.assertEqual(gate.verdict([*lines, line("team", True, check_changed=["tests/a.py"])])[0], "refused")

    def test_the_lines_are_read_back(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "runs.jsonl"
            path.write_text("\n".join(json.dumps(one) for one in self.H2) + "\n", encoding="utf-8")
            self.assertEqual(gate.read_lines([path, Path(folder) / "absent"]), self.H2)


if __name__ == "__main__":
    unittest.main()
