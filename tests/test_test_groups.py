"""The test files run in one process give the same results as in a process each (ADR 0014, item 6 and acceptance).

`group_runner.py` runs the files that declare `GROUPED = True` one after the other in one process. This file checks:

- the runner cleans up after a file that leaves an environment variable, a working folder, module state, a running
  service and a changed setting behind it (`fixtures/groups/`);
- each grouped file gives the same counts (tests run, failures, errors, skipped) in the group, in both orders, as in a
  process of its own: a file whose result depends on what ran before it in the process does not belong to the group.
"""

import concurrent.futures
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import context  # noqa: F401

HERE = Path(__file__).resolve().parent
RUNNER = HERE / "group_runner.py"
sys.path.insert(0, str(HERE))
import group_runner  # noqa: E402

GROUPED = sorted(p.name for p in HERE.glob("test_*.py") if group_runner.is_grouped(p))


def run_group(files, extra_env=None):
    """{file: outcome} from group_runner run in a new process on `files`, in that order."""
    env = {**os.environ, **(extra_env or {})}
    result = subprocess.run(
        [sys.executable, "-B", str(RUNNER), *files],
        cwd=tempfile.gettempdir(),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
        timeout=900,
    )
    outcomes = {}
    for line in result.stdout.splitlines():
        if line.startswith("{"):
            outcome = json.loads(line)
            outcomes[outcome["file"]] = outcome
    if len(outcomes) != len(files):
        raise AssertionError(f"the group runner stopped: {result.stderr[-3000:]}")
    return outcomes


def run_alone(file):
    """(run, failures, errors, skipped) of `file` run in a process of its own, as run_tests.py runs it."""
    result = subprocess.run(
        [sys.executable, "-B", str(HERE / file)],
        cwd=tempfile.gettempdir(),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=900,
    )
    text = result.stderr
    ran = re.findall(r"^Ran (\d+) tests?", text, re.M)
    status = re.findall(r"^(OK|FAILED)(?: \((.*)\))?$", text, re.M)
    if not ran or not status:
        return (0, 0, 1, 0)
    detail = dict(item.split("=") for item in (status[-1][1] or "").split(", ") if "=" in item)
    return (
        int(ran[-1]),
        int(detail.get("failures", 0)) + int(detail.get("unexpected successes", 0)),
        int(detail.get("errors", 0)),
        int(detail.get("skipped", 0)),
    )


def counts(outcome):
    return (outcome["run"], outcome["failures"], outcome["errors"], outcome["skipped"])


class GroupRunner(unittest.TestCase):
    def test_a_file_finds_nothing_of_the_one_before(self):
        fixtures = HERE / "fixtures" / "groups"
        start = tempfile.gettempdir()
        outcomes = run_group(
            [str(fixtures / "leaves_traces.py"), str(fixtures / "finds_nothing.py")], {"LUTIN_GROUP_START": start}
        )
        self.assertEqual(counts(outcomes["leaves_traces.py"]), (1, 0, 0, 0), outcomes["leaves_traces.py"]["output"])
        self.assertEqual(counts(outcomes["finds_nothing.py"]), (5, 0, 0, 0), outcomes["finds_nothing.py"]["output"])

    def test_the_marker_is_read_at_the_top_level_only(self):
        with tempfile.TemporaryDirectory() as folder:
            marked, quoted = Path(folder) / "a.py", Path(folder) / "b.py"
            marked.write_text('"""x"""\n\nGROUPED = True  # one process\n', encoding="utf-8")
            quoted.write_text('def f():\n    GROUPED = True\n    text = "GROUPED = True"\n', encoding="utf-8")
            self.assertTrue(group_runner.is_grouped(marked))
            self.assertFalse(group_runner.is_grouped(quoted))


class SameResults(unittest.TestCase):
    def test_the_group_has_files(self):
        self.assertGreaterEqual(len(GROUPED), 10, "the first group of ADR 0014 stage 5")

    def test_each_grouped_file_gives_the_same_results_as_alone(self):
        with concurrent.futures.ThreadPoolExecutor(3) as pool:
            alone = dict(zip(GROUPED, pool.map(run_alone, GROUPED), strict=True))
            forward, backward = pool.map(run_group, [GROUPED, GROUPED[::-1]])
        for file in GROUPED:
            with self.subTest(file=file):
                self.assertGreater(alone[file][0], 0, f"{file} runs tests on its own")
                self.assertEqual(counts(forward[file]), alone[file], forward[file]["output"][-2000:])
                self.assertEqual(counts(backward[file]), alone[file], backward[file]["output"][-2000:])


if __name__ == "__main__":
    unittest.main()
