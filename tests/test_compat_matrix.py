"""The compatibility matrix (V2 phase 8, MIGRATION-005): every cell says executed, simulated, failed or not available,
with the commit and the machine that ran it; nothing is ever « validated » without a run."""

import ast
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import context  # noqa: F401

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import compat_matrix as cm  # noqa: E402


def job(name, conclusion="success", label="ubuntu-latest"):
    return {"name": name, "conclusion": conclusion, "labels": [label], "head_sha": "abcdef1234567"}


JOBS = [
    job("tests / tests (ubuntu-latest, Python 3.10)"),
    job("tests / tests (windows-latest, Python 3.12)", label="windows-latest"),
    job("tests / tests (ubuntu-latest, Python 3.14)", conclusion="failure"),
    job("tests / image Docker (construction et démarrage)"),
    job("tests / style et erreurs évidentes (ruff)"),
]


class Cells(unittest.TestCase):
    def test_a_green_test_job_fills_every_case_of_its_system_with_commit_and_runner(self):
        cells = cm.from_ci_jobs([j for j in JOBS if j["conclusion"] == "success"], date="2026-12-05")
        linux = [c for c in cells if c["column"] == "Linux" and c["table"] == "cases"]
        self.assertEqual({c["row"] for c in linux}, {case["id"] for case in cm.CASES})
        for cell in linux:
            self.assertEqual(cell["commit"], "abcdef1")
            self.assertIn("ubuntu-latest", cell["runner"])
            self.assertIn(cell["status"], ("executed", "simulated"))
        kinds = {c["row"]: c["status"] for c in linux}
        for case in cm.CASES:
            self.assertEqual(kinds[case["id"]], case["kind"], case["id"])

    def test_a_failed_job_is_recorded_as_failed_never_as_executed(self):
        cells = cm.from_ci_jobs([job("tests / tests (ubuntu-latest, Python 3.14)", conclusion="failure")], "2026-12-05")
        self.assertTrue(cells)
        self.assertEqual({c["status"] for c in cells}, {"failed"})

    def test_one_failed_python_version_makes_the_cells_of_its_system_failed_and_names_it(self):
        cells = [c for c in cm.from_ci_jobs(JOBS, "2026-12-05") if c["column"] == "Linux"]
        self.assertEqual({c["status"] for c in cells}, {"failed"})
        self.assertIn("Python 3.14 FAILED", cells[0]["runner"])
        windows = [c for c in cm.from_ci_jobs(JOBS, "2026-12-05") if c["column"] == "Windows"]
        self.assertNotIn("failed", {c["status"] for c in windows})

    def test_jobs_that_test_nothing_of_the_matrix_add_no_cell(self):
        self.assertEqual(cm.from_ci_jobs([job("tests / style et erreurs évidentes (ruff)")], "2026-12-05"), [])
        for unfinished in ("skipped", "cancelled", None):
            jobs = [job("tests / tests (ubuntu-latest, Python 3.10)", conclusion=unfinished)]
            self.assertEqual(cm.from_ci_jobs(jobs, "2026-12-05"), [], f"a job {unfinished} ran nothing")

    def test_the_docker_job_fills_the_fresh_install_on_docker_only(self):
        cells = cm.from_ci_jobs([job("tests / image Docker (construction et démarrage)")], "2026-12-05")
        self.assertEqual(
            [(c["row"], c["column"], c["status"]) for c in cells], [("fresh_install", "Docker", "executed")]
        )

    def test_ci_runs_on_the_processor_only(self):
        cells = cm.from_ci_jobs(JOBS, "2026-12-05")
        hardware = {(c["row"], c["column"]) for c in cells if c["table"] == "hardware"}
        self.assertIn(("cpu", "Linux"), hardware)
        self.assertIn(("cpu", "Windows"), hardware)
        self.assertFalse({row for row, _column in hardware} - {"cpu"}, "no GPU on the CI machines")

    def test_a_newer_cell_replaces_the_older_one_of_the_same_place(self):
        old = cm.from_ci_jobs([job("tests / tests (ubuntu-latest, Python 3.10)", conclusion="failure")], "2026-12-01")
        new = cm.from_ci_jobs([job("tests / tests (ubuntu-latest, Python 3.10)")], "2026-12-05")
        merged = cm.merge(old, new)
        self.assertEqual(len(merged), len(new))
        self.assertTrue(all(c["date"] == "2026-12-05" for c in merged))

    def test_validated_is_never_a_status(self):
        with self.assertRaises(ValueError):
            cm.cell("cases", "fresh_install", "Linux", "validated", "abc", "runner", "2026-12-05")
        self.assertNotIn("validated", cm.STATUSES)


class Local(unittest.TestCase):
    def test_a_local_run_records_its_system_and_the_gpus_found_without_naming_the_machine(self):
        gpus = [mock.Mock(nom="Quadro P1000", fabricant="nvidia"), mock.Mock(nom="UHD Graphics 630", fabricant="intel")]
        profile = mock.Mock(gpus=gpus, cpu="Some CPU")
        with (
            mock.patch.object(cm, "_run_test", side_effect=lambda test: not test.startswith("test_rollback")),
            mock.patch.object(cm, "_profile", return_value=profile),
            mock.patch.object(cm, "_commit", return_value="1234567"),
            mock.patch.object(cm.platform, "system", return_value="Windows"),
        ):
            cells = cm.local_cells("2026-12-05")
        cases = {c["row"]: c["status"] for c in cells if c["table"] == "cases"}
        self.assertEqual(cases["back_to_1x"], "failed", "one of its tests failed")
        self.assertEqual(cases["interrupted"], "simulated")
        self.assertEqual(cases["fresh_install"], "executed")
        hardware = {(c["row"], c["column"]): c for c in cells if c["table"] == "hardware"}
        self.assertEqual(hardware[("nvidia", "Windows")]["status"], "executed")
        for c in cells:
            self.assertNotIn("Quadro", json.dumps(c), "vendors only, never the models of a person's machine")
            self.assertNotIn("Some CPU", json.dumps(c))
        self.assertIn("nvidia", hardware[("nvidia", "Windows")]["runner"])
        self.assertEqual(hardware[("intel", "Windows")]["status"], "executed")
        self.assertNotIn(("amd", "Windows"), hardware)
        for c in cells:
            self.assertEqual(c["commit"], "1234567")
            self.assertTrue(c["runner"].startswith("local"))


class Render(unittest.TestCase):
    def test_every_filled_cell_shows_its_status_commit_and_runner_and_the_rest_says_not_available(self):
        cells = cm.from_ci_jobs(JOBS, "2026-12-05")
        text = cm.render(cells)
        self.assertIn("abcdef1", text)
        self.assertIn("ubuntu-latest", text)
        row = next(line for line in text.splitlines() if line.startswith("| Fresh install of V2 |"))
        windows, _linux, macos, _docker = [part.strip() for part in row.split("|")[2:6]]
        self.assertEqual(macos, "not available", "nothing ran on macOS")
        self.assertIn("abcdef1", windows)
        self.assertIn("macOS", text)
        for vendor in ("NVIDIA", "AMD", "Intel"):
            self.assertIn(vendor, text)
        self.assertNotIn("validated", text.lower().replace("never « validated »", ""))

    def test_the_command_line_merges_into_the_data_file_and_writes_the_page(self):
        folder = Path(tempfile.mkdtemp(prefix="lutin-compat-"))
        data, page, jobs = folder / "compat.json", folder / "COMPAT.md", folder / "jobs.json"
        jobs.write_bytes(json.dumps({"jobs": JOBS}).encode("utf-8"))
        self.assertEqual(cm.main(["compat_matrix.py", "ci-file", str(jobs), str(data), str(page)]), 0)
        stored = json.loads(data.read_bytes().decode("utf-8"))
        self.assertTrue(stored["cells"])
        self.assertIn("abcdef1", page.read_bytes().decode("utf-8"))


class Cases(unittest.TestCase):
    def test_every_test_a_case_names_exists(self):
        for case in cm.CASES:
            self.assertIn(case["kind"], ("executed", "simulated"), case["id"])
            for test in case["tests"]:
                file, _, name = test.partition("::")
                path = ROOT / "tests" / file
                self.assertTrue(path.is_file(), test)
                if name:
                    cls, _, method = name.partition(".")
                    tree = ast.parse(path.read_bytes().decode("utf-8"))
                    found = any(
                        isinstance(node, ast.ClassDef)
                        and node.name == cls
                        and any(isinstance(f, ast.FunctionDef) and f.name == method for f in node.body)
                        for node in tree.body
                    )
                    self.assertTrue(found, test)


if __name__ == "__main__":
    unittest.main()
