"""Runs each test file in ITS OWN process (the engine keeps global settings: two files in one process would disturb each other).

    python tests/run_tests.py            every file
    python tests/run_tests.py security   only the files whose name contains "security"
    python tests/run_tests.py --group    the files that declare `GROUPED = True` together in one process (group_runner.py),
                                         the others each in its own (LUTIN_TESTS_GROUPE=1 does the same)
Several files at a time (LUTIN_TESTS_PARALLELES=1 runs them one after the other). Exit code 0 when everything passes. Used as is by continuous integration.
"""

import concurrent.futures
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
FILE_TIMEOUT_S = 900  # the longest file (browser) takes about 5 minutes on a slow machine
sys.path.insert(0, str(HERE))
from group_runner import is_grouped  # noqa: E402


def run_file(f):
    """Runs one file. On continuous integration (shared, sometimes slow machine) it tries a second time when the first fails:
    a test that only passes on the second try is flagged "instable" but does not block; two failures do."""
    start = time.time()
    f, r, _ = run_once(f)
    if r.returncode != 0 and os.environ.get("GITHUB_ACTIONS"):
        first, first_took = r, time.time() - start
        f, r, _ = run_once(f)
        if r.returncode == 0:
            r = subprocess.CompletedProcess(
                r.args,
                0,
                (r.stdout or "")
                + "\ninstable : a échoué au premier essai, réussi au second. "
                + (first.stderr or first.stdout or "")[-400:],
                r.stderr,
            )
            print(f"::warning title={f.name} instable::{annotation(first, first_took)}", flush=True)
        else:  # the end of the output says the last failure; the one that led to the others is the first of each try
            took = time.time() - start - first_took
            print(f"::error title={f.name} (essai 1)::{annotation(first, first_took, 'a échoué')}", flush=True)
            print(f"::error title={f.name} (essai 2)::{annotation(r, took, 'a échoué encore')}", flush=True)
    return f, r, time.time() - start


def annotation(first, took, verdict="a échoué une fois puis réussi"):
    """What a failure says in the annotation of continuous integration (readable without the logs): how long it took, the tests that failed, and
    the end of what the first of them says. One line: the line breaks are written as GitHub wants them."""
    said = (first.stdout or "") + "\n" + (first.stderr or "")
    blocks = re.split(r"\n={20,}\n", said)[1:]
    failed = [block.splitlines()[0] for block in blocks if block.strip()]
    detail = blocks[0].split("\n" + "-" * 70)[-2 if blocks[0].count("\n" + "-" * 70) > 1 else -1] if blocks else said
    text = "{} ({:.0f} s)\n{}\n{}".format(verdict, took, "\n".join(failed[:12]), detail.strip()[-1200:])
    return text.replace("%", "%25").replace("\r", "").replace("\n", "%0A")


def run_once(f):
    start = time.time()
    try:
        r = subprocess.run(
            [sys.executable, "-B", str(f)],
            cwd=tempfile.gettempdir(),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=FILE_TIMEOUT_S,
        )
    except (
        subprocess.TimeoutExpired
    ) as e:  # a blocked test must not freeze the whole suite: it counts as a failure, with what it had written
        output = e.stdout or e.stderr or ""
        r = subprocess.CompletedProcess(
            e.cmd,
            1,
            "",
            "Délai dépassé ({} s) : {}".format(
                FILE_TIMEOUT_S, output if isinstance(output, str) else output.decode("utf-8", "replace")
            ),
        )
    return f, r, time.time() - start


def run_group(files):
    """Runs `files` in one process (group_runner.py) and returns one (file, result, duration) per file. On continuous
    integration a failed group runs a second time, as a failed file does."""
    results = _run_group_once(files)
    if any(r.returncode for _, r, _ in results) and os.environ.get("GITHUB_ACTIONS"):
        first = {f: r for f, r, _ in results}
        results = _run_group_once(files)
        if not any(r.returncode for _, r, _ in results):
            print("::warning title=groupe instable::a échoué une fois puis réussi", flush=True)
            results = [
                (f, subprocess.CompletedProcess(r.args, 0, r.stdout + "\ninstable : " + first[f].stdout[-400:], ""), d)
                for f, r, d in results
            ]
    return results


def _run_group_once(files):
    start = time.time()
    try:
        r = subprocess.run(
            [sys.executable, "-B", str(HERE / "group_runner.py"), *(str(f) for f in files)],
            cwd=tempfile.gettempdir(),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=FILE_TIMEOUT_S,
        )
        stdout, stderr = r.stdout, r.stderr
    except subprocess.TimeoutExpired as e:
        output = e.stdout or ""
        stdout = output if isinstance(output, str) else output.decode("utf-8", "replace")
        stderr = f"Délai dépassé ({FILE_TIMEOUT_S} s) pour le groupe"
    outcomes = {}
    for line in stdout.splitlines():
        if line.startswith("{"):
            outcome = json.loads(line)
            outcomes[outcome["file"]] = outcome
    results = []
    for f in files:
        outcome = outcomes.get(f.name)
        if outcome is None:  # the group stopped before this file: it counts as failed, with what the group said
            results.append(
                (f, subprocess.CompletedProcess([f.name], 1, "", "groupe interrompu : " + stderr[-3000:]), 0.0)
            )
            continue
        failed = outcome["failures"] or outcome["errors"] or not outcome["run"]
        results.append(
            (f, subprocess.CompletedProcess([f.name], 1 if failed else 0, outcome["output"], ""), outcome["duration"])
        )
    if outcomes:
        print(f"  (groupe : {len(outcomes)} fichier(s) en un processus, {time.time() - start:.1f} s)", flush=True)
    return results


def worker_count():
    """How many files run at a time: LUTIN_TESTS_PARALLELES, otherwise 3 (2 when there are few processors), 1 to run everything
    one after the other. Each file has its own process, its ports (chosen by the system) and its temporary folders: they do not
    disturb each other."""
    try:
        return max(1, int(os.environ.get("LUTIN_TESTS_PARALLELES", "")))
    except ValueError:
        return max(1, min(3, (os.cpu_count() or 2) - 1))


def main(name_filter="", grouped=False):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    # Local working folder: on Windows, cmd.exe refuses to start in a network path (UNC share) and adds a message to the output of commands.
    files = sorted(f for f in HERE.glob("test_*.py") if name_filter in f.name)
    group = [f for f in files if is_grouped(f)] if grouped else []
    # The longest first: the total time approaches that of the longest file rather than the sum. The group goes first.
    order = sorted((f for f in files if f not in group), key=lambda f: -f.stat().st_size)
    jobs = ([lambda: run_group(group)] if group else []) + [lambda f=f: [run_file(f)] for f in order]
    failures = []
    with concurrent.futures.ThreadPoolExecutor(worker_count()) as pool:
        for f, r, duration in (item for results in pool.map(lambda job: job(), jobs) for item in results):
            last = [line for line in (r.stderr or r.stdout).strip().splitlines() if line.strip()][-1:] or [""]
            print(
                "{} {:<34} {:>5.1f} s  {}".format("✔" if r.returncode == 0 else "✘", f.name, duration, last[0]),
                flush=True,
            )
            if r.returncode != 0:
                failures.append(f.name)
                output = (r.stderr or r.stdout)[-6000:]
                print(output)
                if os.environ.get(
                    "GITHUB_ACTIONS"
                ):  # annotation visible on the run page (and through the API) even without access to the logs
                    message = output[-3500:].replace("%", "%25").replace(chr(13), "%0D").replace(chr(10), "%0A")
                    print(f"::error title={f.name}::{message}")
    print(
        "\n{} fichier(s), {} en échec{}".format(
            len(files), len(failures), " : " + ", ".join(sorted(failures)) if failures else ""
        )
    )
    return 1 if failures or not files else 0


if __name__ == "__main__":
    arguments = [a for a in sys.argv[1:] if a != "--group"]
    sys.exit(
        main(
            arguments[0] if arguments else "",
            grouped="--group" in sys.argv[1:] or os.environ.get("LUTIN_TESTS_GROUPE") == "1",
        )
    )
