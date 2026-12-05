"""Run the evaluation suite: every task of tests/eval/tasks in its own process (QUALITY-001, docs/v2/IMPLEMENTATION_PLAN.md F-1).

    python -B tests/eval/runner.py                  prints one line per task and the total
    python -B tests/eval/runner.py --json FILE      also writes the full report (every check, what was seen)
    python -B tests/eval/runner.py --baseline       rewrites tests/eval/baseline.json from this run (on purpose only)
    python -B tests/eval/runner.py --record         rewrites tests/eval/recordings/ from this run (on purpose only)

The model is scripted (`run_task.py`); a task measures what Lutin does around it: tools, approvals, stops, guards, modes.
`tests/test_eval_suite.py` fails when a task scores below its baseline, so a V2 change that makes Lutin worse is seen, and
when a task's turn differs from its recording (`recorder.py`), so a change of the prompt is seen even when the score holds.
"""

import json
import subprocess
import sys
from pathlib import Path

import recorder

HERE = Path(__file__).resolve().parent
TASKS = HERE / "tasks"
BASELINE = HERE / "baseline.json"
TASK_TIMEOUT_S = 120


def run_one(path):
    """The report of one task, or a report with score 0 when its process fails."""
    try:
        done = subprocess.run(
            [sys.executable, "-B", str(HERE / "run_task.py"), str(path)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=TASK_TIMEOUT_S,
        )
        lines = done.stdout.strip().splitlines()
        if done.returncode == 0 and lines:
            return json.loads(lines[-1])
        failure = (done.stderr or done.stdout)[-1500:]
    except subprocess.TimeoutExpired:
        failure = f"no answer after {TASK_TIMEOUT_S} s"
    except json.JSONDecodeError as error:
        failure = f"unreadable report: {error}"
    return {"id": path.stem, "score": 0, "max": 1, "results": [], "failure": failure}


def run_all():
    return [run_one(path) for path in sorted(TASKS.glob("*.json"))]


def replay(reports):
    """{task: differences from its recording}; None for a task with no recording, [] when the turn is the same."""
    out = {}
    for r in reports:
        recorded = recorder.load(r["id"])
        if recorded is None or "turn" not in r:
            out[r["id"]] = None if recorded is None else ["the task did not run: no turn to compare"]
        else:
            out[r["id"]] = recorder.compare(recorded, r["turn"])
    return out


def replay_label(diffs):
    if diffs is None:
        return "no recording"
    return "same turn" if not diffs else f"{len(diffs)} difference(s): {diffs[0][:160]}"


def summary(reports):
    return {r["id"]: {"score": r["score"], "max": r["max"]} for r in reports}


def main(argv):
    sys.stdout.reconfigure(encoding="utf-8")
    reports = run_all()
    replayed = replay(reports)
    for r in reports:
        print(
            f"{r['id']:<28} {r['score']}/{r['max']}  {replay_label(replayed[r['id']])}"
            + (f"  FAILED: {r['failure'][:200]}" if r.get("failure") else "")
        )
    print(f"{'total':<28} {sum(r['score'] for r in reports)}/{sum(r['max'] for r in reports)}")
    if "--json" in argv:
        Path(argv[argv.index("--json") + 1]).write_text(
            json.dumps(reports, ensure_ascii=False, indent=1, default=str), "utf-8"
        )
    if "--baseline" in argv:
        BASELINE.write_text(
            json.dumps(summary(reports), indent=1, sort_keys=True) + "\n", encoding="utf-8", newline="\n"
        )
    if "--record" in argv:
        for r in reports:
            if "turn" in r:
                recorder.save(r["turn"])
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
