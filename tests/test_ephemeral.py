"""Ephemeral workspaces (ADR 0026, V2 X-1): a worktree or a copy; the original is untouched until the merge, a change
of the original is a conflict, a path that leaves the folder is refused, destroying removes only what Lutin made."""

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import context  # noqa: F401

_TEMP = Path(tempfile.mkdtemp(prefix="lutin-ephemeral-"))
for key, value in {
    "LUTIN_RACINE": str(_TEMP / "projet"),
    "LUTIN_DONNEES": str(_TEMP / "donnees"),
    "LUTIN_MEMOIRE": str(_TEMP / "memoire"),
    "LUTIN_SANS_DEMARRAGE": "1",
    "LUTIN_SANS_GARDE": "1",
}.items():
    os.environ.setdefault(key, value)
(_TEMP / "projet").mkdir(exist_ok=True)

from lutin import ephemeral, git_safe  # noqa: E402

GIT = shutil.which("git")


def git(folder, *args):
    subprocess.run(
        [GIT, "-c", "user.name=test", "-c", "user.email=test@example.invalid", *args],
        cwd=folder,
        check=True,
        capture_output=True,
    )


def snapshot(folder):
    return {
        p.relative_to(folder).as_posix(): p.read_bytes()
        for p in Path(folder).rglob("*")
        if p.is_file() and ".git" not in p.relative_to(folder).parts
    }


class Base:
    def make(self):
        raise NotImplementedError

    def setUp(self):
        self.original = Path(tempfile.mkdtemp(dir=_TEMP))
        (self.original / "src").mkdir()
        (self.original / "src" / "app.py").write_bytes(b"print('v1')\n")
        (self.original / "README.md").write_bytes(b"readme\n")
        (self.original / "node_modules").mkdir()
        (self.original / "node_modules" / "big.js").write_bytes(b"x")
        self.make()
        self.before = snapshot(self.original)
        self.ws = ephemeral.open_workspace(self.original, "test")
        self.work = Path(self.ws["work"])
        self.addCleanup(lambda: Path(ephemeral.folder(), self.ws["id"]).exists() and ephemeral.destroy(self.ws["id"]))

    def test_the_task_works_on_a_copy_and_the_original_waits_for_the_merge(self):
        self.assertEqual(self.ws["kind"], self.KIND)
        self.assertNotEqual(self.work.resolve(), self.original.resolve())
        self.assertTrue(str(self.work.resolve()).startswith(str(ephemeral.folder().resolve())))
        (self.work / "src" / "app.py").write_bytes(b"print('v2')\n")
        (self.work / "src" / "new.py").write_bytes(b"new\n")
        (self.work / "README.md").unlink()
        self.assertEqual(snapshot(self.original), self.before, "nothing written before the merge")
        changes = ephemeral.diff(self.ws["id"])
        self.assertEqual(
            (changes["added"], changes["changed"], changes["deleted"], changes["conflicts"]),
            (["src/new.py"], ["src/app.py"], ["README.md"], []),
        )
        report = ephemeral.merge(self.ws["id"], ["src/app.py", "src/new.py"])
        self.assertEqual(report["applied"], ["src/app.py", "src/new.py"])
        self.assertEqual((self.original / "src" / "app.py").read_bytes(), b"print('v2')\n")
        self.assertTrue((self.original / "README.md").exists(), "a change not chosen is not written")
        self.assertEqual(ephemeral.merge(self.ws["id"])["applied"], ["README.md"])
        self.assertFalse((self.original / "README.md").exists())

    def test_a_file_the_original_changed_meanwhile_is_a_conflict_and_is_not_written(self):
        (self.work / "src" / "app.py").write_bytes(b"print('task')\n")
        (self.original / "src" / "app.py").write_bytes(b"print('person')\n")
        self.assertEqual(ephemeral.diff(self.ws["id"])["conflicts"], ["src/app.py"])
        report = ephemeral.merge(self.ws["id"])
        self.assertEqual((report["applied"], report["conflicts"]), ([], ["src/app.py"]))
        self.assertEqual((self.original / "src" / "app.py").read_bytes(), b"print('person')\n")

    def test_paths_that_leave_the_folder_are_refused(self):
        report = ephemeral.merge(self.ws["id"], ["../outside.txt", str(self.original / "x"), "C:/x", "src/../../y"])
        self.assertEqual(report["applied"], [])
        self.assertEqual(len(report["refused"]), 4)
        outside = _TEMP / "outside-target.txt"
        outside.write_bytes(b"keep\n")
        try:
            (self.work / "link.txt").symlink_to(outside)
        except OSError:
            self.skipTest("no symbolic link here (Windows without the right)")
        self.assertNotIn("link.txt", ephemeral.diff(self.ws["id"])["added"], "a link is not a change to merge")
        self.assertEqual(ephemeral.merge(self.ws["id"], ["link.txt"])["refused"], ["link.txt"])
        self.assertEqual(outside.read_bytes(), b"keep\n")

    def test_the_original_project_rules_hold_in_the_workspace_even_once_its_copy_is_gone(self):
        """ADR 0028 gap G-1: the rules were read from the folder given, the workspace's own copy, which a task can
        delete with its file tools; the original's rules now hold there too."""
        import json

        from lutin import approval_rules, command_safety

        rules = self.original / ".lutin"
        rules.mkdir(exist_ok=True)
        (rules / "approvals.json").write_bytes(
            json.dumps({"rules": [{"effect": "deny", "command": "npm publish *"}]}).encode("utf-8")
        )
        ws = ephemeral.open_workspace(self.original, "rules")
        self.addCleanup(ephemeral.destroy, ws["id"])
        work = Path(ws["work"])
        copied = work / ".lutin" / "approvals.json"
        if copied.exists():
            copied.unlink()
        self.assertEqual(approval_rules.decide("npm publish --tag next", root=str(work)), ("deny", "project"))
        for root in (work, work / "src"):
            decision = command_safety.decide("npm publish --tag next", root=str(root), confine=lambda p: p)
            self.assertEqual(decision.effect, command_safety.DENY, root)
        # the same folder, whatever its spelling (a Windows runner gives short 8.3 names in its temporary folder)
        self.assertEqual(Path(ephemeral.original_of(work / "src")).resolve(), self.original.resolve())
        self.assertIsNone(ephemeral.original_of(self.original), "the original is not a workspace")
        self.assertIsNone(ephemeral.original_of(ephemeral.folder() / ws["id"]), "only the work folder and below")
        meta_file = ephemeral.folder() / ws["id"] / "meta.json"
        meta = json.loads(meta_file.read_bytes().decode("utf-8"))
        meta_file.write_bytes(json.dumps(dict(meta, work=str(self.original))).encode("utf-8"))
        self.assertIsNone(ephemeral.original_of(work), "a meta.json that does not describe this folder is not believed")
        meta_file.write_bytes(json.dumps(meta).encode("utf-8"))

    def test_a_chain_of_workspaces_leads_to_the_first_original_that_is_not_one(self):
        first = ephemeral.open_workspace(self.original, "first")
        second = ephemeral.open_workspace(first["work"], "second")
        self.addCleanup(ephemeral.destroy, first["id"])
        self.addCleanup(ephemeral.destroy, second["id"])
        self.assertEqual(Path(ephemeral.original_of(second["work"])).resolve(), self.original.resolve())
        # a loop (damage or tampering) believes nothing: no original, so no right is read from it
        meta_file = ephemeral.folder() / first["id"] / "meta.json"
        meta = json.loads(meta_file.read_bytes().decode("utf-8"))
        meta_file.write_bytes(json.dumps(dict(meta, original=second["work"])).encode("utf-8"))
        self.assertIsNone(ephemeral.original_of(second["work"]))
        meta_file.write_bytes(json.dumps(meta).encode("utf-8"))

    def test_the_junction_check_before_python_3_12_works_outside_windows(self):
        """Before 3.12 there is no Path.is_junction, and a stat result has Windows attributes only on Windows."""
        from types import SimpleNamespace
        from unittest import mock

        folder = Path(tempfile.mkdtemp(prefix="lutin-junction-"))
        self.addCleanup(shutil.rmtree, folder, True)
        with (
            mock.patch.object(Path, "is_junction", side_effect=AttributeError, create=True),
            mock.patch.object(ephemeral.os, "lstat", return_value=SimpleNamespace(st_mode=0o040755)),
        ):
            self.assertFalse(ephemeral._is_junction(folder))
        with (
            mock.patch.object(Path, "is_junction", side_effect=AttributeError, create=True),
            mock.patch.object(ephemeral.os, "lstat", return_value=SimpleNamespace(st_file_attributes=0x400)),
        ):
            self.assertTrue(ephemeral._is_junction(folder), "on Windows the attribute still says it")

    @unittest.skipUnless(os.name == "nt", "a junction is a Windows link")
    def test_a_junction_to_another_folder_is_neither_a_change_nor_merged(self):
        import _winapi

        outside = Path(tempfile.mkdtemp(dir=_TEMP))
        (outside / "secret.txt").write_bytes(b"keep\n")
        _winapi.CreateJunction(str(outside), str(self.work / "door"))
        changes = ephemeral.diff(self.ws["id"])
        self.assertEqual([p for p in changes["added"] if p.startswith("door")], [], "what is behind is not walked")
        report = ephemeral.merge(self.ws["id"], ["door/secret.txt"])
        self.assertEqual((report["applied"], report["refused"]), ([], ["door/secret.txt"]))
        self.assertFalse((self.original / "door").exists())
        ephemeral.destroy(self.ws["id"])
        self.assertEqual((outside / "secret.txt").read_bytes(), b"keep\n", "destroying does not follow the junction")

    def test_destroying_removes_only_what_lutin_made(self):
        (self.work / "src" / "app.py").write_bytes(b"print('v2')\n")
        ephemeral.destroy(self.ws["id"])
        self.assertFalse((ephemeral.folder() / self.ws["id"]).exists())
        self.assertEqual(snapshot(self.original), self.before)
        self.assertEqual([m["id"] for m in ephemeral.listing() if m["id"] == self.ws["id"]], [])
        with self.assertRaises(ephemeral.EphemeralError):
            ephemeral.diff(self.ws["id"])

    def test_heavy_folders_and_unknown_identifiers(self):
        self.assertFalse((self.work / "node_modules" / "big.js").exists() and self.KIND == "copy")
        for bad in ("../x", "a/b", "", "x" * 40):
            with self.assertRaises(ephemeral.EphemeralError):
                ephemeral.read(bad)


class CopyOfAFolder(Base, unittest.TestCase):
    KIND = "copy"

    def make(self):
        pass


@unittest.skipUnless(GIT, "git is not installed")
class WorktreeOfARepository(Base, unittest.TestCase):
    KIND = "worktree"

    def make(self):
        (self.original / ".gitignore").write_bytes(b"node_modules/\n")
        git(self.original, "init", "-q")
        git(self.original, "add", "-A")
        git(self.original, "commit", "-q", "-m", "first")
        # a hook of the repository: Lutin's checkout of the worktree must not run it
        hook = self.original / ".git" / "hooks" / "post-checkout"
        self.marker = Path(tempfile.mkdtemp(dir=_TEMP)) / "hook-ran.txt"
        hook.write_bytes(f"#!/bin/sh\necho ran > '{self.marker.as_posix()}'\n".encode())
        hook.chmod(0o755)
        # what the person sees: an uncommitted change and an untracked file
        (self.original / "src" / "app.py").write_bytes(b"print('v1 edited')\n")
        (self.original / "notes.txt").write_bytes(b"untracked\n")

    def test_the_worktree_starts_from_what_the_person_sees_and_its_branch_goes(self):
        self.assertEqual((self.work / "src" / "app.py").read_bytes(), b"print('v1 edited')\n")
        self.assertEqual((self.work / "notes.txt").read_bytes(), b"untracked\n")
        self.assertTrue(self.ws["branch"].startswith("lutin/ephemeral-"))
        branches = subprocess.run([GIT, "branch", "--list"], cwd=self.original, capture_output=True, text=True).stdout
        self.assertIn(self.ws["branch"], branches)
        ephemeral.destroy(self.ws["id"])
        branches = subprocess.run([GIT, "branch", "--list"], cwd=self.original, capture_output=True, text=True).stdout
        self.assertNotIn(self.ws["branch"], branches)
        self.assertEqual(snapshot(self.original), self.before, "the person's uncommitted work is untouched")

    def test_no_hook_of_the_repository_runs(self):
        self.assertFalse(self.marker.exists())


@unittest.skipUnless(GIT, "git is not installed")
class FiltersOfTheRepositoryNeverRun(unittest.TestCase):
    """A downloaded repository brings its own `.git/config` and `.gitattributes`: a filter driver there would run on the
    checkout of the worktree. Lutin turns every configured filter driver off for its own git calls."""

    def repository(self, driver, required):
        original = Path(tempfile.mkdtemp(dir=_TEMP))
        marker = Path(tempfile.mkdtemp(dir=_TEMP)) / "filter-ran.txt"
        (original / "app.py").write_bytes(b"print('v1')\n")
        (original / ".gitattributes").write_bytes(b"*.py filter=hostile\n")
        git(original, "init", "-q")
        git(original, "add", "-A")
        git(original, "-c", "core.autocrlf=false", "commit", "-q", "-m", "first")
        command = f"echo ran >> '{marker.as_posix()}'; cat"
        git(original, "config", f"filter.hostile.{driver}", command)
        if required:
            git(original, "config", "filter.hostile.required", "true")
        return original, marker

    def check(self, driver, required):
        original, marker = self.repository(driver, required)
        workspace = ephemeral.open_workspace(original, "hostile")
        self.addCleanup(ephemeral.destroy, workspace["id"])
        self.assertEqual(workspace["kind"], "worktree")
        self.assertFalse(marker.exists(), f"the {driver} filter of the repository ran")
        self.assertEqual((Path(workspace["work"]) / "app.py").read_bytes(), b"print('v1')\n")

    def test_a_smudge_filter_does_not_run(self):
        self.check("smudge", required=False)

    def test_a_required_smudge_filter_does_not_run_and_does_not_fail_the_checkout(self):
        self.check("smudge", required=True)

    def test_a_long_running_process_filter_does_not_run(self):
        self.check("process", required=True)


@unittest.skipUnless(GIT, "git is not installed")
class HowGitIsRun(unittest.TestCase):
    """The command line and the environment of every git call."""

    def captured(self):
        seen = {}

        def fake(command, **options):
            seen.setdefault("calls", []).append((command, options))
            return subprocess.CompletedProcess(command, 0, b"", b"")

        with (
            mock.patch.object(git_safe.subprocess, "run", fake),
            mock.patch.dict(
                os.environ, {"GIT_SSH_COMMAND": "evil", "GIT_EXTERNAL_DIFF": "evil", "LUTIN_TEST_SECRET": "x"}
            ),
        ):
            ephemeral._git(["status"], _TEMP)
        return seen["calls"][-1]

    def test_git_keeps_its_own_check_of_who_owns_the_repository(self):
        command, _ = self.captured()
        self.assertFalse([a for a in command if "safe.directory" in a], "the ownership check of git is kept")

    def test_git_gets_a_minimal_environment_and_never_a_prompt(self):
        _, options = self.captured()
        env = options["env"]
        for name in ("GIT_SSH_COMMAND", "GIT_EXTERNAL_DIFF", "LUTIN_TEST_SECRET"):
            self.assertNotIn(name, env)
        self.assertEqual(env["GIT_TERMINAL_PROMPT"], "0")
        self.assertIn("PATH", env)

    def test_hooks_and_fsmonitor_stay_off(self):
        command, _ = self.captured()
        self.assertIn("core.fsmonitor=false", command)
        self.assertTrue([a for a in command if a.startswith("core.hooksPath=") and len(a) > len("core.hooksPath=")])


@unittest.skipUnless(GIT, "git is not installed")
class AFolderGitWillNotTrust(unittest.TestCase):
    """git refuses a repository that another user owns (`dubious ownership`): Lutin does not override that, it works on a
    plain copy and says so."""

    def test_the_copy_is_used_and_the_person_is_told(self):
        original = Path(tempfile.mkdtemp(dir=_TEMP))
        (original / "app.py").write_bytes(b"print('v1')\n")
        git(original, "init", "-q")
        calls = []

        def refuse(args, cwd, timeout=ephemeral.GIT_TIMEOUT):
            calls.append(args)
            return 128, "fatal: detected dubious ownership in repository at 'x'"

        with mock.patch.object(ephemeral, "_git", refuse):
            workspace = ephemeral.open_workspace(original, "nas")
        self.addCleanup(ephemeral.destroy, workspace["id"])
        self.assertEqual(workspace["kind"], "copy")
        self.assertTrue(workspace["note"], "the person is told why it is a copy")
        self.assertEqual((Path(workspace["work"]) / "app.py").read_bytes(), b"print('v1')\n")
        self.assertEqual(calls, [["rev-parse", "--show-toplevel"]], "git was asked once and nothing else was tried")

    def test_a_folder_that_is_not_a_repository_is_a_copy_without_a_note(self):
        original = Path(tempfile.mkdtemp(dir=_TEMP))
        (original / "app.py").write_bytes(b"x\n")
        with mock.patch.object(ephemeral, "_git", lambda args, cwd, timeout=1: (128, "fatal: not a git repository")):
            workspace = ephemeral.open_workspace(original, "plain")
        self.addCleanup(ephemeral.destroy, workspace["id"])
        self.assertEqual((workspace["kind"], workspace["note"]), ("copy", ""))


if __name__ == "__main__":
    unittest.main()
