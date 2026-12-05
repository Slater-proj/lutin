"""The nightly report (V2 phase 8, QUALITY-006): figures comparable from one version to the next.

    python -B tools/nightly.py collect REPORT.json          runs every part, writes the report
    python -B tools/nightly.py compare OLD.json NEW.json OUT.md
                                                            writes the comparison; exit 1 on a regression

Parts, each in its own process with a temporary Lutin home (nothing of a person's data is read):
- eval: the deterministic evaluation suite (tests/eval/runner.py), score per task and the turns like their recording;
- memory: the memory benchmark (tests/eval/memory_bench.py) on its fixed dataset;
- timing: the meaning search over many passages (tests/eval/vector_timing.py);
- repeats: the concurrency and recovery test files run several times in a row (a file that fails once is flaky).

A score that drops, a task that disappears, a leak, fewer turns like their recording or a heavy file that failed once is
a regression. A time that grows is only noted: shared CI machines vary from one night to the next. A part that did not
run keeps its error in the report and counts as a regression, never as a figure. The workflow `nightly.yml` keeps each
report as an artifact and compares it with the previous successful night.
"""

import json
import os
import platform
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TESTS = ROOT / "tests"
SCHEMA = 1
PASSAGES = 20_000
TIMES = 3
# The files that exercise threads, interrupted calls, recovery after a stop and the task model.
HEAVY = (
    "test_events.py",
    "test_interrupted_call.py",
    "test_background_work.py",
    "test_app_context.py",
    "test_followed_jobs.py",
    "test_api_v1_tasks.py",
)
SLOWER = 1.5  # a time this many times the previous one is noted
PART_TIMEOUT_S = 3600


def _run(code, cwd, timeout=PART_TIMEOUT_S):
    """Run Python `code` in `cwd` with a temporary Lutin home; the JSON its last line prints."""
    home = tempfile.mkdtemp(prefix="lutin-nightly-")
    env = dict(os.environ, LUTIN_HOME=home, PYTHONIOENCODING="utf-8")
    done = subprocess.run(
        [sys.executable, "-B", "-c", code],
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
    )
    lines = done.stdout.strip().splitlines()
    if done.returncode != 0 or not lines:
        raise RuntimeError((done.stderr or done.stdout)[-1500:] or f"exit code {done.returncode}")
    return json.loads(lines[-1])


def eval_part():
    code = (
        "import json, runner\n"
        "reports = runner.run_all()\n"
        "replayed = runner.replay(reports)\n"
        "print(json.dumps({\n"
        " 'tasks': {r['id']: [r['score'], r['max']] for r in reports},\n"
        " 'total': [sum(r['score'] for r in reports), sum(r['max'] for r in reports)],\n"
        " 'same_turn': sum(1 for d in replayed.values() if d == []),\n"
        " 'recorded': sum(1 for d in replayed.values() if d is not None),\n"
        " 'failures': {r['id']: r['failure'][:300] for r in reports if r.get('failure')},\n"
        "}))\n"
    )
    return _run(code, TESTS / "eval")


def memory_part():
    code = (
        "import json, sys\n"
        "sys.path.insert(0, 'eval')\n"
        "import test_projects\n"
        "import memory_bench\n"
        "result = memory_bench.measure()\n"
        "result.pop('details', None)\n"
        "print(json.dumps(result))\n"
    )
    return _run(code, TESTS)


def timing_part():
    code = f"import json, vector_timing\nprint(json.dumps(vector_timing.main({PASSAGES})))\n"
    return _run(code, TESTS / "eval")


def repeats_part(files=HEAVY, times=TIMES):
    """How many of `times` runs of each file passed."""
    passed = {}
    for name in files:
        passed[name] = 0
        for _ in range(times):
            home = tempfile.mkdtemp(prefix="lutin-nightly-")
            done = subprocess.run(
                [sys.executable, "-B", name],
                cwd=TESTS,
                env=dict(os.environ, LUTIN_HOME=home),
                capture_output=True,
                timeout=PART_TIMEOUT_S,
            )
            passed[name] += done.returncode == 0
    return {"times": times, "files": passed}


def _commit():
    try:
        return subprocess.run(
            ["git", "-c", "safe.directory=*", "rev-parse", "--short", "HEAD"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=30,
        ).stdout.strip()
    except OSError:
        return ""


def collect():
    """Every part; a part that fails keeps its error instead of figures."""
    out = {
        "schema": SCHEMA,
        "commit": os.environ.get("GITHUB_SHA", "")[:7] or _commit() or "unknown",
        "date": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "platform": platform.platform(),
        "python": platform.python_version(),
    }
    for key, part in (("eval", eval_part), ("memory", memory_part), ("timing", timing_part), ("repeats", repeats_part)):
        try:
            out[key] = part()
        except Exception as error:  # noqa: BLE001  (a part that did not run is reported, the others still run)
            out[key] = {"error": f"{type(error).__name__}: {error}"[:1500]}
    return out


def _failed(part):
    return not isinstance(part, dict) or "error" in part


def compare(old, new):
    """(regressions, Markdown text) between two reports; `old` None for the first night."""
    lines = [f"# Nightly report {new.get('commit', '?')} ({new.get('date', '?')}, {new.get('platform', '?')})", ""]
    regressions = []
    for key in ("eval", "memory", "timing", "repeats"):
        if _failed(new.get(key)):
            regressions.append(f"{key}: did not run")
            lines.append(f"- **{key} did not run**: {(new.get(key) or {}).get('error', 'missing')}")
    # Failures that need no previous night: a heavy file that failed once, a leak.
    if not _failed(new.get("repeats")):
        times = new["repeats"]["times"]
        for name, passed in sorted(new["repeats"]["files"].items()):
            if passed < times:
                regressions.append(f"repeats: {name} passed {passed} of {times} runs")
        lines.append(f"- repeats: {len(new['repeats']['files'])} files x {times} runs")
    if not _failed(new.get("memory")) and new["memory"].get("leaks", 0) > 0:
        regressions.append(f"memory: leaks {new['memory']['leaks']} between projects")
    if old is None:
        lines.append("")
        lines.append("First report: nothing to compare with.")
        lines += [f"- {r}" for r in regressions]
        return regressions, "\n".join(lines) + "\n"
    if old.get("schema") != new.get("schema"):
        lines.append("")
        lines.append(f"The previous report has schema {old.get('schema')}, this one {new.get('schema')}: not compared.")
        return regressions, "\n".join(lines) + "\n"
    lines += ["", f"Compared with {old.get('commit', '?')} ({old.get('date', '?')}).", ""]
    if not _failed(old.get("eval")) and not _failed(new.get("eval")):
        before, after = old["eval"]["tasks"], new["eval"]["tasks"]
        for task in sorted(before):
            if task not in after:
                regressions.append(f"eval: task {task} is gone")
            elif after[task][0] < before[task][0]:
                regressions.append(
                    f"eval: task {task} {before[task][0]}/{before[task][1]} -> {after[task][0]}/{after[task][1]}"
                )
        if new["eval"]["same_turn"] < old["eval"]["same_turn"]:
            regressions.append(f"eval: same turn {old['eval']['same_turn']} -> {new['eval']['same_turn']}")
        lines.append(
            f"- eval: {new['eval']['total'][0]}/{new['eval']['total'][1]} (was {old['eval']['total'][0]}/"
            f"{old['eval']['total'][1]}), same turn {new['eval']['same_turn']}/{new['eval']['recorded']}"
        )
    if not _failed(old.get("memory")) and not _failed(new.get("memory")):
        for metric in ("context_recall", "context_precision", "mrr", "core_recall"):
            a, b = old["memory"].get(metric), new["memory"].get(metric)
            if a is not None and (b is None or b < a - 0.0005):
                regressions.append(f"memory: {metric} {a} -> {b}")
        lines.append(
            "- memory: "
            + ", ".join(
                f"{m} {new['memory'].get(m)}" for m in ("context_recall", "context_precision", "mrr", "core_recall")
            )
            + f", leaks {new['memory'].get('leaks')}"
        )
    if not _failed(old.get("timing")) and not _failed(new.get("timing")):
        for metric, value in sorted(new["timing"].items()):
            before = old["timing"].get(metric)
            if metric.endswith("_s") and before:
                note = " (slower, noted only)" if value > before * SLOWER else ""
                lines.append(f"- {metric}: {value:.2f} s (was {before:.2f} s){note}")
    lines.append("")
    lines.append("Regressions:" if regressions else "No regression.")
    lines += [f"- {r}" for r in regressions]
    return regressions, "\n".join(lines) + "\n"


def _read(path):
    try:
        return json.loads(Path(path).read_bytes().decode("utf-8"))
    except (OSError, ValueError):
        return None


def main(argv):
    if len(argv) == 3 and argv[1] == "collect":
        Path(argv[2]).write_bytes(json.dumps(collect(), indent=1).encode("utf-8"))
        return 0
    if len(argv) == 5 and argv[1] == "compare":
        new = _read(argv[3])
        if new is None:
            print(f"unreadable report: {argv[3]}", file=sys.stderr)
            return 2
        regressions, text = compare(_read(argv[2]), new)
        Path(argv[4]).write_bytes(text.encode("utf-8"))
        print(text)
        return 1 if regressions else 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
