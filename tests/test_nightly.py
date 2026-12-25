"""The nightly report (V2 phase 8, QUALITY-006): what it collects and how two reports compare.

A score that drops is a regression and fails the comparison; a time that grows is only noted (shared CI machines vary);
a part that did not run says so instead of counting as a drop or a gain."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import context  # noqa: F401

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import nightly  # noqa: E402


def report(**changes):
    base = {
        "schema": nightly.SCHEMA,
        "commit": "aaaaaaa",
        "date": "2026-12-05T02:41:00",
        "platform": "Linux",
        "python": "3.12.0",
        "eval": {"tasks": {"read": [3, 3], "write": [4, 4]}, "total": [7, 7], "same_turn": 2, "recorded": 2},
        "memory": {"context_recall": 0.9, "context_precision": 0.8, "mrr": 0.85, "core_recall": 1.0, "leaks": 0},
        "timing": {"vector_write_s": 1.0, "vector_read_s": 0.5, "vector_search_s": 0.4, "passages": 20000},
        "repeats": {"times": 3, "files": {"test_events.py": 3, "test_interrupted_call.py": 3}},
    }
    base.update(changes)
    return base


class Workflow(unittest.TestCase):
    def test_the_night_installs_the_dependencies_as_the_ci_does_before_it_measures(self):
        """Lutin 3 does not start without them (ADR 0053): the measures would fail one after the other."""
        folder = ROOT / ".github" / "workflows"
        install = "python -m pip install --require-hashes --only-binary :all: -r src/lutin/data/requirements.txt"
        night = (folder / "nightly.yml").read_text(encoding="utf-8")
        self.assertIn(install, (folder / "ci.yml").read_text(encoding="utf-8"))
        self.assertIn(install, night)
        self.assertLess(night.index(install), night.index("tools/nightly.py collect"))


class Compare(unittest.TestCase):
    def test_the_same_figures_are_no_regression(self):
        regressions, text = nightly.compare(report(), report(commit="bbbbbbb"))
        self.assertEqual(regressions, [])
        self.assertIn("aaaaaaa", text)
        self.assertIn("bbbbbbb", text)

    def test_a_task_that_scores_lower_is_a_regression(self):
        new = report(eval={"tasks": {"read": [2, 3], "write": [4, 4]}, "total": [6, 7], "same_turn": 2, "recorded": 2})
        regressions, text = nightly.compare(report(), new)
        self.assertTrue(any("read" in r for r in regressions), regressions)
        self.assertIn("read", text)

    def test_a_task_that_disappears_is_a_regression(self):
        new = report(eval={"tasks": {"write": [4, 4]}, "total": [4, 4], "same_turn": 1, "recorded": 1})
        regressions, _text = nightly.compare(report(), new)
        self.assertTrue(any("read" in r for r in regressions), regressions)

    def test_fewer_turns_like_their_recording_is_a_regression(self):
        new = report(eval={"tasks": {"read": [3, 3], "write": [4, 4]}, "total": [7, 7], "same_turn": 1, "recorded": 2})
        regressions, _text = nightly.compare(report(), new)
        self.assertTrue(any("same turn" in r for r in regressions), regressions)

    def test_a_lower_memory_score_or_a_leak_is_a_regression(self):
        lower = dict(report()["memory"], mrr=0.80)
        regressions, _text = nightly.compare(report(), report(memory=lower))
        self.assertTrue(any("mrr" in r for r in regressions), regressions)
        leak = dict(report()["memory"], leaks=1)
        regressions, _text = nightly.compare(report(), report(memory=leak))
        self.assertTrue(any("leaks" in r for r in regressions), regressions)

    def test_a_flaky_heavy_file_is_a_regression(self):
        new = report(repeats={"times": 3, "files": {"test_events.py": 2, "test_interrupted_call.py": 3}})
        regressions, _text = nightly.compare(report(), new)
        self.assertTrue(any("test_events.py" in r for r in regressions), regressions)

    def test_a_slower_time_is_noted_not_failed(self):
        slower = dict(report()["timing"], vector_search_s=2.0)
        regressions, text = nightly.compare(report(), report(timing=slower))
        self.assertEqual(regressions, [])
        self.assertIn("vector_search_s", text)
        self.assertIn("slower", text)

    def test_a_part_that_did_not_run_says_so(self):
        regressions, text = nightly.compare(report(), report(memory={"error": "boom"}))
        self.assertTrue(any("memory" in r for r in regressions), regressions)
        self.assertIn("boom", text)

    def test_the_first_report_has_nothing_to_compare(self):
        regressions, text = nightly.compare(None, report())
        self.assertEqual(regressions, [])
        self.assertIn("first", text.lower())

    def test_the_first_report_still_fails_on_a_flaky_file_or_a_leak(self):
        flaky = report(repeats={"times": 3, "files": {"test_events.py": 0}})
        regressions, text = nightly.compare(None, flaky)
        self.assertTrue(any("test_events.py" in r for r in regressions), regressions)
        self.assertIn("test_events.py", text)
        leak = report(memory=dict(report()["memory"], leaks=1))
        regressions, _text = nightly.compare(None, leak)
        self.assertTrue(any("leaks" in r for r in regressions), regressions)

    def test_another_schema_is_not_compared(self):
        regressions, text = nightly.compare(report(schema=nightly.SCHEMA - 1), report())
        self.assertEqual(regressions, [])
        self.assertIn("schema", text.lower())


class Collect(unittest.TestCase):
    def test_a_report_gathers_every_part_and_a_failing_part_is_kept_as_an_error(self):
        with (
            mock.patch.object(nightly, "eval_part", return_value=report()["eval"]),
            mock.patch.object(nightly, "memory_part", side_effect=RuntimeError("no store")),
            mock.patch.object(nightly, "timing_part", return_value=report()["timing"]),
            mock.patch.object(nightly, "repeats_part", return_value=report()["repeats"]),
        ):
            got = nightly.collect()
        self.assertEqual(got["schema"], nightly.SCHEMA)
        self.assertEqual(got["eval"], report()["eval"])
        self.assertIn("no store", got["memory"]["error"])
        for key in ("commit", "date", "platform", "python"):
            self.assertTrue(got[key], key)

    def test_the_heavy_files_exist(self):
        for name in nightly.HEAVY:
            self.assertTrue((ROOT / "tests" / name).is_file(), name)

    def test_the_command_line_compares_two_files_and_fails_on_a_regression(self):
        folder = Path(tempfile.mkdtemp(prefix="lutin-nightly-"))
        old, new, out = folder / "old.json", folder / "new.json", folder / "compare.md"
        old.write_bytes(json.dumps(report()).encode("utf-8"))
        new.write_bytes(json.dumps(report(memory=dict(report()["memory"], leaks=2))).encode("utf-8"))
        run = [sys.executable, "-B", str(ROOT / "tools" / "nightly.py"), "compare", str(old), str(new), str(out)]
        self.assertEqual(subprocess.run(run, capture_output=True).returncode, 1)
        self.assertIn("leaks", out.read_bytes().decode("utf-8"))
        new.write_bytes(json.dumps(report()).encode("utf-8"))
        self.assertEqual(subprocess.run(run, capture_output=True).returncode, 0)
        missing = [sys.executable, "-B", str(ROOT / "tools" / "nightly.py"), "compare", str(folder / "none.json")]
        self.assertEqual(subprocess.run([*missing, str(new), str(out)], capture_output=True).returncode, 0)
        self.assertIn("first", out.read_bytes().decode("utf-8").lower())


if __name__ == "__main__":
    unittest.main()
