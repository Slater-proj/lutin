"""`git init` in the work folder from the Health screen: the check of a folder git does not follow is information and not a failure, the
refusals (home folder, drive root, Lutin's data folder) and the action itself.

Hermetic: folders are temporary ones, what reads the computer is replaced, and the tests that run git skip when it is not installed."""

import contextlib
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import test_api_v1 as V  # its temporary folders, its server and its callers (imported as a module: its tests do not run here)

from lutin import api_v1, change_review  # noqa: E402

A = V.A
GB = 1024**3
HAS_GIT = bool(shutil.which("git"))


def setUpModule():
    V.setUpModule()


def call(method, path, body=None, who=None):
    return V.call(method, path, V.OWNER if who is None else who, body)


def measures(**changes):
    base = {
        "ram": {"total": 32 * GB, "libre": 20 * GB, "engagement_libre": 40 * GB},
        "vram": {"nom": "Card", "total": 12 * GB, "utilise": 2 * GB, "libre": 10 * GB},
        "comfy": {},
        "disques": {"Projet": {"libre": 300 * GB, "total": 1000 * GB, "racine": "C:\\"}},
        "donnees_octets": 1 * GB,
    }
    base.update(changes)
    return base


class InformationCheck(unittest.TestCase):
    def run_check(self, state):
        patches = [
            mock.patch.object(A, "engine_state", return_value={"actif": True, "installes": ["m1"]}),
            mock.patch.object(A, "capabilities", return_value=None),
            mock.patch.object(A, "git_state", return_value=state),
            mock.patch.object(A, "tool_web_search", return_value="resultats"),
            mock.patch.object(A, "system_measures", return_value=measures()),
            mock.patch.object(A, "model_ps", return_value=None),
            mock.patch.object(A, "settings", return_value=dict(A.settings(), modele="m1")),
        ]
        with contextlib.ExitStack() as stack:
            for patch in patches:
                stack.enter_context(patch)
            report = call("POST", "/api/v1/health/self-test", {})[1]
        return {c["name"]: c for c in report["checks"]}, report

    def test_a_folder_without_git_is_information_not_a_failure(self):
        checks, report = self.run_check({"dispo": False, "code": "not_repo", "raison": "pas un dépôt"})
        git = checks["Git"]
        self.assertEqual((git["kind"], git["ok"]), ("info", True))
        self.assertEqual(git["git"]["state"], "not_repo")
        self.assertEqual(git["git"]["folder"], str(A._context.root()))
        self.assertIn(git["git"]["platform"], ("windows", "mac", "linux"))
        self.assertNotIn("pas un dépôt", git["detail"])
        self.assertTrue(report["ok"], [c for c in report["checks"] if not c["ok"]])

    def test_the_check_says_why_git_may_not_be_turned_on_in_the_home_folder(self):
        root = Path(A._context.root()).resolve()
        with mock.patch.object(Path, "home", return_value=root):
            checks, _ = self.run_check({"dispo": False, "code": "not_repo", "raison": "pas un dépôt"})
        self.assertEqual(checks["Git"]["kind"], "info")
        self.assertIn("dossier personnel", checks["Git"]["git"]["refusal"])
        # and says nothing of the kind for an ordinary folder
        with mock.patch.object(Path, "home", return_value=Path(root.anchor) / "lutin-elsewhere" / "home"):
            checks, _ = self.run_check({"dispo": False, "code": "not_repo", "raison": "pas un dépôt"})
        self.assertEqual(checks["Git"]["git"]["refusal"], "")

    def test_git_not_installed_is_information_and_says_so(self):
        checks, _ = self.run_check({"dispo": False, "code": "no_git", "raison": "pas installé"})
        self.assertEqual((checks["Git"]["kind"], checks["Git"]["git"]["state"]), ("info", "no_git"))
        self.assertEqual(checks["Git"]["git"]["refusal"], "")


class Refusals(unittest.TestCase):
    def setUp(self):
        self.home = Path(tempfile.mkdtemp(prefix="lutin-home-")).resolve()
        self.addCleanup(shutil.rmtree, self.home, True)
        (self.home / "projects" / "mine").mkdir(parents=True)
        # Lutin's data folder is somewhere unrelated unless a test says otherwise
        for patch in (
            mock.patch.object(Path, "home", return_value=self.home),
            mock.patch.object(A, "DATA", Path(self.home.anchor) / "lutin-nowhere" / "data"),
        ):
            patch.start()
            self.addCleanup(patch.stop)

    def test_the_home_folder_and_the_folders_that_hold_it_are_refused(self):
        self.assertIn("dossier personnel", change_review.git_init_refusal(self.home))
        self.assertIn("dossier personnel", change_review.git_init_refusal(self.home.parent), "a folder that holds home")
        self.assertEqual(change_review.git_init_refusal(self.home / "projects" / "mine"), "", "a project under home")

    def test_the_root_of_a_drive_is_refused_even_when_home_is_elsewhere(self):
        elsewhere = Path(self.home.anchor) / "lutin-elsewhere" / "home"
        with mock.patch.object(Path, "home", return_value=elsewhere):
            self.assertIn("racine d'un disque", change_review.git_init_refusal(Path(self.home.anchor)))

    def test_the_data_folder_is_refused_and_so_is_what_holds_it(self):
        data = self.home / "projects" / "data"
        data.mkdir()
        with mock.patch.object(A, "DATA", data):
            self.assertIn("données", change_review.git_init_refusal(data))
            self.assertIn("données", change_review.git_init_refusal(data / "sub"), "inside the data folder")
            self.assertIn("données", change_review.git_init_refusal(self.home / "projects"), "a folder that holds it")
            self.assertEqual(change_review.git_init_refusal(self.home / "projects" / "mine"), "")


class ProjectGitScreen(unittest.TestCase):
    """Projects › Git said only « not a repository »: it gives the same explanation and action as the Health check."""

    def test_a_folder_without_git_offers_to_set_it_up(self):
        with mock.patch.object(
            change_review, "git_state", return_value={"dispo": False, "code": "not_repo", "raison": "pas un dépôt"}
        ):
            answer = call("GET", "/api/v1/git")[1]
        self.assertFalse(answer["available"])
        self.assertEqual(answer["setup"]["state"], "not_repo")
        self.assertEqual(answer["setup"]["folder"], str(A._context.root()))
        self.assertIn(answer["setup"]["platform"], ("windows", "mac", "linux"))
        self.assertIn("refusal", answer["setup"])

    def test_git_missing_says_how_to_install_it(self):
        with mock.patch.object(
            change_review, "git_state", return_value={"dispo": False, "code": "no_git", "raison": "git absent"}
        ):
            answer = call("GET", "/api/v1/git")[1]
        self.assertEqual((answer["setup"]["state"], answer["setup"]["refusal"]), ("no_git", ""))

    def test_a_real_git_error_offers_nothing(self):
        with mock.patch.object(
            change_review, "git_state", return_value={"dispo": False, "code": "failed", "raison": "boom"}
        ):
            answer = call("GET", "/api/v1/git")[1]
        self.assertEqual((answer["reason"], answer["setup"]), ("boom", None))


@unittest.skipUnless(HAS_GIT, "git is not installed")
class GitInit(unittest.TestCase):
    def setUp(self):
        base = Path(tempfile.mkdtemp(prefix="lutin-git-init-")).resolve()
        self.addCleanup(shutil.rmtree, base, True)
        self.home = base / "home"
        self.folder = self.home / "work"
        self.folder.mkdir(parents=True)
        (self.folder / "notes.txt").write_bytes(b"keep me\n")
        for patch in (
            mock.patch.object(Path, "home", return_value=self.home),
            mock.patch.object(A, "ROOT", self.folder),
        ):
            patch.start()
            self.addCleanup(patch.stop)

    def body(self, folder=None):
        return {"folder": str(self.folder) if folder is None else folder}

    def test_it_creates_the_repository_and_touches_nothing_else(self):
        status, answer = call("POST", "/api/v1/health/git-init", self.body())
        self.assertEqual((status, answer), (200, {"folder": str(self.folder)}))
        self.assertTrue((self.folder / ".git").is_dir())
        self.assertEqual((self.folder / "notes.txt").read_bytes(), b"keep me\n")
        self.assertEqual(sorted(p.name for p in self.folder.iterdir()), [".git", "notes.txt"])
        log = subprocess.run(["git", "-C", str(self.folder), "log"], capture_output=True)
        self.assertNotEqual(log.returncode, 0, "no commit was made")
        # and the check now finds a repository
        self.assertTrue(A.git_state()["dispo"])

    def test_a_second_call_says_it_is_already_followed(self):
        call("POST", "/api/v1/health/git-init", self.body())
        status, answer = call("POST", "/api/v1/health/git-init", self.body())
        self.assertEqual((status, answer["error"]["code"]), (409, "git_init_refused"))
        self.assertIn("déjà suivi", answer["error"]["message"])

    def test_another_folder_than_the_current_one_is_refused(self):
        other = self.home / "other"
        other.mkdir()
        status, answer = call("POST", "/api/v1/health/git-init", self.body(str(other)))
        self.assertEqual((status, answer["error"]["code"]), (409, "git_init_refused"))
        self.assertFalse((other / ".git").exists())
        self.assertFalse((self.folder / ".git").exists())

    def test_the_home_folder_is_refused_even_when_it_is_the_work_folder(self):
        with mock.patch.object(A, "ROOT", self.home):
            status, answer = call("POST", "/api/v1/health/git-init", self.body(str(self.home)))
        self.assertEqual((status, answer["error"]["code"]), (409, "git_init_refused"))
        self.assertFalse((self.home / ".git").exists())

    def test_without_git_it_says_how_and_does_nothing(self):
        with mock.patch.object(change_review.shutil, "which", return_value=None):
            status, _ = call("POST", "/api/v1/health/git-init", self.body())
        self.assertEqual(status, 409)
        self.assertFalse((self.folder / ".git").exists())

    def test_the_body_is_read_and_checked(self):
        for body in ({}, {"folder": 3}, {"folder": str(self.folder), "more": 1}):
            self.assertEqual(call("POST", "/api/v1/health/git-init", body)[1]["error"]["code"], "invalid_request", body)
        self.assertFalse((self.folder / ".git").exists())

    def test_a_paired_device_may_not_do_it(self):
        status, _ = call("POST", "/api/v1/health/git-init", self.body(), V.DEVICE)
        self.assertIn(status, (401, 403))
        self.assertFalse((self.folder / ".git").exists())

    def test_the_right_is_declared_in_the_table(self):
        entry = next(e for e in api_v1.table() if e["path"] == "/api/v1/health/git-init")
        self.assertEqual((entry["method"], entry["right"]), ("POST", "configurator"))


if __name__ == "__main__":
    unittest.main()
