"""The compatibility matrix (V2 phase 8, MIGRATION-005): what was really run, where, on which commit.

    python -B tools/compat_matrix.py ci RUN_ID          reads the jobs of a GitHub Actions run, merges, writes the page
    python -B tools/compat_matrix.py ci-file JOBS.json [DATA PAGE]   the same from a saved jobs list
    python -B tools/compat_matrix.py local              runs the cases' tests on this machine, detects its GPUs, merges
    python -B tools/compat_matrix.py render             writes the page from the data file

The data file (`docs/v2/compatibility.json`) keeps one cell per place: table (cases or hardware), row, column (Windows,
Linux, macOS, Docker). A cell is executed (a test ran it for real), simulated (a test ran it on a fake or a fixture),
failed (its test failed there) or absent, shown as « not available ». Every cell carries the commit, the machine that
ran it (a CI runner label, or « local » with the system and the hardware, never a name of person or machine) and the
date. Nothing is ever « validated »: a cell says what ran, not what is promised. A newer cell replaces the older one of
the same place, a failure included.
"""

import json
import os
import platform
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TESTS = ROOT / "tests"
DATA = ROOT / "docs" / "v2" / "compatibility.json"
PAGE = ROOT / "docs" / "v2" / "COMPATIBILITY.md"
REPOSITORY = "Slater-proj/lutin"
STATUSES = ("executed", "simulated", "failed")
COLUMNS = ("Windows", "Linux", "macOS", "Docker")

# The migration and compatibility cases of docs/v2/MIGRATION_AND_ROLLBACK.md section 6, with the tests that run them.
CASES = [
    {
        "id": "fresh_install",
        "label": "Fresh install of V2",
        "kind": "executed",
        "tests": [
            "test_schema_migrations.py::Migrations.test_a_new_database_gets_every_migration_at_once",
            "test_blank_install.py",
        ],
    },
    {
        "id": "migrate_1x",
        "label": "1.2.x to V2, migrations M-2 to M-6 on fixtures",
        "kind": "executed",
        "tests": [
            "test_schema_migrations.py::Migrations.test_the_agreement_saves_a_backup_that_opens_then_migrates_once",
            "test_schema_migrations.py::Migrations.test_the_fixture_is_the_store_of_the_v1_2_0_tag",
            "test_migration_m4.py",
            "test_migration_m5.py",
        ],
    },
    {
        "id": "back_to_1x",
        "label": "V2 back to 1.2.x after the migrations",
        "kind": "executed",
        "tests": [
            "test_schema_migrations.py::Migrations.test_1x_reads_writes_and_deletes_in_the_migrated_database_then_v2_reads_it",
            "test_rollback.py",
        ],
    },
    {
        "id": "interrupted",
        "label": "Interrupted migration, then restart",
        "kind": "simulated",
        "tests": [
            "test_schema_migrations.py::Migrations.test_an_interrupted_migration_leaves_the_database_as_before_then_runs_again"
        ],
    },
    {
        "id": "network_share",
        "label": "Data folder on a network share (refused, never migrated)",
        "kind": "executed",
        "tests": ["test_schema_migrations.py::Migrations.test_a_network_share_is_refused_and_nothing_moves"],
    },
    {
        "id": "machines_versions",
        "label": "Paired machines of different versions",
        "kind": "simulated",
        "tests": ["test_machines.py::States.test_the_node_version_says_if_lutin_is_not_up_to_date"],
    },
]
# What Lutin does with the hardware, per processor or graphics vendor.
HARDWARE = [
    ("cpu", "Processor: the test suite and a model on the processor"),
    ("nvidia", "NVIDIA graphics: detection and memory reading"),
    ("amd", "AMD graphics: detection and memory reading"),
    ("intel", "Intel graphics: detection and memory reading"),
]
TEST_JOB_PREFIX = "tests / tests ("
DOCKER_JOB = "tests / image Docker (construction et démarrage)"


def cell(table, row, column, status, commit, runner, date, what=""):
    if status not in STATUSES:
        raise ValueError(f"unknown status {status!r}: one of {', '.join(STATUSES)}")
    if column not in COLUMNS:
        raise ValueError(f"unknown column {column!r}")
    return {
        "table": table,
        "row": row,
        "column": column,
        "status": status,
        "commit": commit,
        "runner": runner,
        "date": date,
        "what": what,
    }


def _system_of(label):
    label = label.lower()
    if label.startswith("windows"):
        return "Windows"
    if label.startswith(("ubuntu", "linux")):
        return "Linux"
    if label.startswith("macos"):
        return "macOS"
    return None


def from_ci_jobs(jobs, date):
    """The cells a run's jobs prove: the test jobs of a system fill every case of it (the cases' tests are in the suite)
    and the processor row, failed when one of its Python versions failed; the Docker job fills the fresh install on
    Docker."""
    cells, systems = [], {}
    for job in jobs:
        name, conclusion = job.get("name", ""), job.get("conclusion")
        if conclusion not in ("success", "failure"):
            continue
        commit = (job.get("head_sha") or "")[:7]
        label = (job.get("labels") or ["?"])[0]
        if name.startswith(TEST_JOB_PREFIX):
            inside = name[len(TEST_JOB_PREFIX) :].rstrip(")")
            system = _system_of(inside.split(",")[0].strip())
            if system is not None:
                systems.setdefault(system, []).append((inside, conclusion, commit))
        elif name == DOCKER_JOB:
            status = "executed" if conclusion == "success" else "failed"
            runner = f"GitHub {label}"
            cells.append(
                cell("cases", "fresh_install", "Docker", status, commit, runner, date, "image built and started")
            )
    for system, runs in systems.items():
        green = all(conclusion == "success" for _inside, conclusion, _commit in runs)
        runner = "GitHub " + "; ".join(inside + ("" if c == "success" else " FAILED") for inside, c, _commit in runs)
        commit = runs[0][2]
        for case in CASES:
            status = case["kind"] if green else "failed"
            cells.append(cell("cases", case["id"], system, status, commit, runner, date, ", ".join(case["tests"])))
        cells.append(
            cell("hardware", "cpu", system, "executed" if green else "failed", commit, runner, date, "the test suite")
        )
    return cells


def merge(old, new):
    """The newer cell of each place wins."""
    places = {(c["table"], c["row"], c["column"]): c for c in old}
    for c in new:
        places[(c["table"], c["row"], c["column"])] = c
    return sorted(places.values(), key=lambda c: (c["table"], c["row"], c["column"]))


def _run_test(test):
    """True if a test (a file, or file::Class.method) passes here, with a temporary Lutin home."""
    file, _, name = test.partition("::")
    command = [sys.executable, "-B", file, *([name] if name else [])]
    env = dict(os.environ, LUTIN_HOME=tempfile.mkdtemp(prefix="lutin-compat-"))
    try:
        return subprocess.run(command, cwd=TESTS, env=env, capture_output=True, timeout=1800).returncode == 0
    except subprocess.TimeoutExpired:
        return False


def _profile():
    sys.path.insert(0, str(ROOT / "src"))
    from lutin import hardware

    return hardware.detect()


def _commit():
    try:
        return subprocess.run(
            ["git", "-c", "safe.directory=*", "rev-parse", "--short=7", "HEAD"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=30,
        ).stdout.strip()
    except OSError:
        return ""


def local_cells(date):
    """Run the cases' tests on this machine and detect its graphics: cells for its system."""
    system = {"Windows": "Windows", "Linux": "Linux", "Darwin": "macOS"}.get(platform.system())
    if system is None:
        raise SystemExit(f"unknown system {platform.system()}")
    profile = _profile()
    gpus = list(getattr(profile, "gpus", []) or [])
    # The vendors only, never the models: the page is public and a machine's exact parts describe a person's setup.
    vendors = sorted({str(getattr(g, "fabricant", "") or "unknown") for g in gpus})
    hardware_text = "graphics: " + (", ".join(vendors) if vendors else "none")
    runner = f"local {system} {platform.release()}, Python {platform.python_version()}, {hardware_text}"
    commit = _commit() or "unknown"
    cells = []
    for case in CASES:
        passed = all(_run_test(test) for test in case["tests"])
        status = case["kind"] if passed else "failed"
        cells.append(cell("cases", case["id"], system, status, commit, runner, date, ", ".join(case["tests"])))
    for vendor in ("nvidia", "amd", "intel"):
        found = [g.nom for g in gpus if getattr(g, "fabricant", "") == vendor]
        if found:
            cells.append(
                cell("hardware", vendor, system, "executed", commit, runner, date, f"{len(found)} card(s) detected")
            )
    return cells


def render(cells):
    places = {(c["table"], c["row"], c["column"]): c for c in cells}

    def text(table, row, column):
        c = places.get((table, row, column))
        if c is None:
            return "not available"
        return f"{c['status']} ({c['commit']}, {c['runner']}, {c['date']})"

    lines = [
        "# Compatibility matrix",
        "",
        "Generated by `tools/compat_matrix.py` from `compatibility.json` (V2 phase 8, MIGRATION-005). A cell is",
        "**executed** (a test ran it for real), **simulated** (a test ran it on a fake or a fixture), **failed** (its test",
        "failed there) or **not available** (nothing ran it). Each cell gives the commit, the machine and the date. A cell",
        "is never « validated »: it says what ran, not what is promised.",
        "",
        "## Migration and compatibility cases",
        "",
        "| Case | " + " | ".join(COLUMNS) + " |",
        "|---|" + "---|" * len(COLUMNS),
    ]
    lines += [
        f"| {case['label']} | " + " | ".join(text("cases", case["id"], col) for col in COLUMNS) + " |" for case in CASES
    ]
    lines += ["", "## Hardware", "", "| Hardware | " + " | ".join(COLUMNS) + " |", "|---|" + "---|" * len(COLUMNS)]
    lines += [
        f"| {label} | " + " | ".join(text("hardware", row, col) for col in COLUMNS) + " |" for row, label in HARDWARE
    ]
    lines += ["", "## Tests behind each case", ""]
    lines += [f"- {case['label']}: " + ", ".join(f"`{t}`" for t in case["tests"]) for case in CASES]
    return "\n".join(lines) + "\n"


def _load(path):
    try:
        return json.loads(Path(path).read_bytes().decode("utf-8")).get("cells", [])
    except (OSError, ValueError):
        return []


def _save(cells, data, page):
    Path(data).write_bytes((json.dumps({"cells": cells}, ensure_ascii=False, indent=1) + "\n").encode("utf-8"))
    Path(page).write_bytes(render(cells).encode("utf-8"))


def _jobs_of_run(run_id):
    request = urllib.request.Request(
        f"https://api.github.com/repos/{REPOSITORY}/actions/runs/{int(run_id)}/jobs?per_page=100",
        headers={"Accept": "application/vnd.github+json", "User-Agent": "lutin-compat-matrix"},
    )
    token = os.environ.get("GITHUB_TOKEN")
    if token:
        request.add_header("Authorization", f"Bearer {token}")
    with urllib.request.urlopen(request, timeout=60) as answer:
        return json.loads(answer.read().decode("utf-8"))["jobs"]


def main(argv):
    date = time.strftime("%Y-%m-%d")
    command, args = (argv[1] if len(argv) > 1 else ""), argv[2:]
    if command in ("ci", "ci-file") and args:
        if command == "ci":
            jobs = _jobs_of_run(args[0])
        else:
            jobs = json.loads(Path(args[0]).read_bytes().decode("utf-8"))["jobs"]
        data, page = (args[1], args[2]) if len(args) >= 3 else (DATA, PAGE)
        _save(merge(_load(data), from_ci_jobs(jobs, date)), data, page)
        return 0
    if command == "local":
        _save(merge(_load(DATA), local_cells(date)), DATA, PAGE)
        return 0
    if command == "render":
        _save(_load(DATA), DATA, PAGE)
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
