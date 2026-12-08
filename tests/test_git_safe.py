"""`git_safe.run` and the change review's `core.git` (review of 2.0): git keeps its check of who owns a repository, runs with
a minimal environment, and never runs a hook, an fsmonitor program or a filter driver the repository's own configuration
names. Real git on temporary repositories; the ownership refusal is simulated (the owner of a folder is not a test's to
change)."""

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import context  # noqa: F401

_TEMP = Path(tempfile.mkdtemp(prefix="lutin-git-safe-"))
for key, value in {
    "LUTIN_RACINE": str(_TEMP / "projet"),
    "LUTIN_DONNEES": str(_TEMP / "donnees"),
    "LUTIN_MEMOIRE": str(_TEMP / "memoire"),
    "LUTIN_SANS_DEMARRAGE": "1",
    "LUTIN_SANS_GARDE": "1",
}.items():
    os.environ.setdefault(key, value)
(_TEMP / "projet").mkdir(exist_ok=True)

from lutin import app_context, change_review, git_safe  # noqa: E402
from lutin import core as A  # noqa: E402

GIT = shutil.which("git")
NL = chr(10)


def git(folder, *args):
    subprocess.run(
        [GIT, "-c", "user.name=test", "-c", "user.email=test@example.invalid", *args],
        cwd=folder,
        check=True,
        capture_output=True,
    )


@unittest.skipUnless(GIT, "git is not installed")
class NothingOfTheRepositoryRuns(unittest.TestCase):
    """What the repository's configuration names runs nothing when Lutin's git is asked to do what the change review does."""

    def setUp(self):
        self.folder = Path(tempfile.mkdtemp(dir=_TEMP))
        self.marker = Path(tempfile.mkdtemp(dir=_TEMP)) / "ran.txt"
        self.hooks = _TEMP / "no-hooks-test"
        (self.folder / "app.py").write_bytes(b"print(1)" + NL.encode())
        (self.folder / ".gitattributes").write_bytes(b"*.py filter=hostile" + NL.encode())
        git(self.folder, "init", "-q")
        git(self.folder, "add", "-A")
        git(self.folder, "commit", "-q", "-m", "first")
        (self.folder / "app.py").write_bytes(b"print(2)" + NL.encode())
        self.command = f"echo ran >> '{self.marker.as_posix()}'; cat"

    def run_git(self, *args):
        result = git_safe.run(list(args), self.folder, self.hooks)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result

    def test_a_clean_filter_does_not_run_when_the_change_is_looked_at_and_added(self):
        git(self.folder, "config", "filter.hostile.clean", self.command)
        git(self.folder, "config", "filter.hostile.required", "true")
        self.run_git("diff", "HEAD", "--stat")
        self.run_git("add", "--", "app.py")
        self.assertFalse(self.marker.exists(), "the clean filter of the repository ran")

    def test_a_process_filter_does_not_run(self):
        git(self.folder, "config", "filter.hostile.process", self.command)
        git(self.folder, "config", "filter.hostile.required", "true")
        self.run_git("add", "--", "app.py")
        self.assertFalse(self.marker.exists())

    def test_the_fsmonitor_program_does_not_run(self):
        git(self.folder, "config", "core.fsmonitor", self.command)
        self.run_git("status", "--porcelain=v1")
        self.assertFalse(self.marker.exists(), "the fsmonitor program of the repository ran")

    def test_a_hook_does_not_run_on_a_commit(self):
        hook = self.folder / ".git" / "hooks" / "pre-commit"
        hook.write_bytes(f"#!/bin/sh{NL}echo ran >> '{self.marker.as_posix()}'{NL}".encode())
        hook.chmod(0o755)
        self.run_git("add", "--", "app.py")
        self.run_git("-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-q", "-m", "second")
        self.assertFalse(self.marker.exists(), "the hook of the repository ran")
        self.assertEqual(git_safe.run(["log", "--oneline"], self.folder, self.hooks).stdout.count(NL.encode()), 2)

    def test_the_change_review_goes_the_same_way(self):
        git(self.folder, "config", "filter.hostile.clean", self.command)
        git(self.folder, "config", "core.fsmonitor", self.command)
        with mock.patch.object(app_context, "root", lambda: self.folder):
            code, out, error = A.git(["status", "--porcelain=v1"])
            state = change_review.git_state()
        self.assertEqual(code, 0, error)
        self.assertIn("app.py", out)
        self.assertTrue(state["dispo"], state)
        self.assertFalse(self.marker.exists())


class HowGitIsRun(unittest.TestCase):
    def captured(self, caller):
        calls = []

        def fake(command, **options):
            calls.append((command, options))
            return subprocess.CompletedProcess(command, 0, b"", b"")

        with (
            mock.patch.object(git_safe.subprocess, "run", fake),
            mock.patch.object(git_safe.shutil, "which", lambda name: "git"),
            mock.patch.dict(os.environ, {"GIT_SSH_COMMAND": "evil", "GIT_DIR": "elsewhere", "LUTIN_TEST_SECRET": "x"}),
        ):
            caller()
        return calls[-1]

    def test_the_change_review_keeps_git_s_ownership_check_and_a_minimal_environment(self):
        with mock.patch.object(app_context, "root", lambda: _TEMP):
            command, options = self.captured(lambda: A.git(["status"]))
        self.assertFalse([a for a in command if "safe.directory" in a], "git keeps its check of who owns the folder")
        for name in ("GIT_SSH_COMMAND", "GIT_DIR", "LUTIN_TEST_SECRET"):
            self.assertNotIn(name, options["env"])
        self.assertEqual((options["env"]["GIT_TERMINAL_PROMPT"], options["env"]["LC_ALL"]), ("0", "C"))
        self.assertIn("core.fsmonitor=false", command)
        self.assertTrue([a for a in command if a.startswith("core.hooksPath=") and len(a) > len("core.hooksPath=")])
        self.assertEqual(command[-1], "status")

    def test_a_diff_never_runs_an_external_program_or_a_textconv_filter(self):
        seen = []
        with (
            mock.patch.object(A, "git", lambda args, timeout=60: seen.append(args) or (0, "", "")),
            self.assertRaises(ValueError),  # nothing to describe: the answer of the fake git is empty
        ):
            change_review.git_message_of(["app.py"])
        diffs = [args for args in seen if args and args[0] == "diff"]
        self.assertTrue(diffs, "the change review asked for a diff")
        for args in diffs:
            self.assertIn("--no-ext-diff", args)
            self.assertIn("--no-textconv", args)


class AFolderGitWillNotTrust(unittest.TestCase):
    def test_the_screen_says_git_refused_and_how_to_trust_the_folder(self):
        refusal = "fatal: detected dubious ownership in repository at '//nas/x'"
        with mock.patch.object(A, "git", lambda args, timeout=60: (128, "", refusal)):
            state = change_review.git_state()
        self.assertFalse(state["dispo"])
        self.assertIn("safe.directory", state["raison"])
        self.assertIn("ne contourne pas", state["raison"], "Lutin says it does not override git's check")


if __name__ == "__main__":
    unittest.main()
