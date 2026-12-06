"""Merging an ephemeral workspace safely (ADR 0028 gap G-2): one writer at a time, a journal and an idempotent merge after a
crash, atomic files, a refusal when the disk cannot hold the copy, and a workspace opened from another one."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

import context  # noqa: F401

_TEMP = Path(tempfile.mkdtemp(prefix="lutin-ephemeral-merge-"))
for key, value in {
    "LUTIN_RACINE": str(_TEMP / "projet"),
    "LUTIN_DONNEES": str(_TEMP / "donnees"),
    "LUTIN_MEMOIRE": str(_TEMP / "memoire"),
    "LUTIN_SANS_DEMARRAGE": "1",
    "LUTIN_SANS_GARDE": "1",
}.items():
    os.environ.setdefault(key, value)
(_TEMP / "projet").mkdir(exist_ok=True)

from lutin import ephemeral  # noqa: E402

GIT = shutil.which("git")


def git(folder, *args):
    subprocess.run(
        [GIT, "-c", "user.name=test", "-c", "user.email=test@example.invalid", *args],
        cwd=folder,
        check=True,
        capture_output=True,
    )


FIXTURE = Path(__file__).resolve().parent / "fixtures" / "crash_merge.py"
NAMES = ("a1", "a2", "a3", "b1", "b2", "b3")


def dead_pid():
    run = subprocess.Popen([sys.executable, "-c", "pass"])
    run.wait()
    return run.pid


class MergeSafety(unittest.TestCase):
    """ADR 0028 gap G-2: a merge takes a lock, a crash in the middle leaves a journal, running it again finishes it."""

    def setUp(self):
        self.original = Path(tempfile.mkdtemp(dir=_TEMP))
        for name in NAMES:
            (self.original / f"{name}.txt").write_bytes(f"{name} old\n".encode())
        self.ws = ephemeral.open_workspace(self.original, "merge-safety")
        self.addCleanup(lambda: Path(ephemeral.folder(), self.ws["id"]).exists() and ephemeral.destroy(self.ws["id"]))
        self.work = Path(self.ws["work"])
        for name in NAMES:
            (self.work / f"{name}.txt").write_bytes(f"{name} new\n".encode())
        (self.work / "c.txt").write_bytes(b"c new\n")

    def patch(self, name, value):
        real = getattr(ephemeral, name)
        setattr(ephemeral, name, value)
        self.addCleanup(setattr, ephemeral, name, real)
        return real

    def test_a_file_already_written_with_the_same_bytes_is_not_a_conflict(self):
        (self.original / "a1.txt").write_bytes(b"a1 new\n")
        self.assertEqual(ephemeral.diff(self.ws["id"])["conflicts"], [])
        report = ephemeral.merge(self.ws["id"])
        self.assertIn("a1.txt", report["applied"])
        self.assertEqual(report["conflicts"], [])
        self.assertEqual((self.original / "a1.txt").read_bytes(), b"a1 new\n")
        # a file the person wrote with other text is still a conflict
        (self.work / "a2.txt").write_bytes(b"a third text\n")
        (self.original / "a2.txt").write_bytes(b"the person's own text\n")
        self.assertEqual(ephemeral.diff(self.ws["id"])["conflicts"], ["a2.txt"])

    def test_a_merge_killed_between_two_files_is_finished_by_running_it_again(self):
        run = subprocess.run([sys.executable, "-B", str(FIXTURE), self.ws["id"], "2"], capture_output=True, timeout=120)
        self.assertEqual(run.returncode, 9, run.stderr.decode("utf-8", "replace")[-400:])
        journal = ephemeral.folder() / self.ws["id"] / "merge.journal"
        self.assertTrue(journal.is_file(), "a crash leaves its journal")
        placed = [n for n in NAMES if (self.original / f"{n}.txt").read_bytes().endswith(b"new\n")]
        self.assertEqual(len(placed), 2, "two files were placed, no more")
        self.assertEqual(ephemeral.diff(self.ws["id"])["conflicts"], [], "the files already written are not conflicts")
        report = ephemeral.merge(self.ws["id"])
        self.assertEqual(report["conflicts"], [])
        self.assertEqual(report["refused"], [])
        self.assertEqual(report["applied"], sorted(f"{n}.txt" for n in (*NAMES, "c")))
        self.assertTrue(report.get("resumed"))
        self.assertFalse(journal.exists(), "the journal goes once the merge is done")
        for relative in report["applied"]:
            self.assertEqual((self.original / relative).read_bytes(), (self.work / relative).read_bytes())
        left = [p.name for p in self.original.iterdir() if p.name not in {f"{n}.txt" for n in (*NAMES, "c")}]
        self.assertEqual(left, [], "no temporary file is left")
        again = ephemeral.merge(self.ws["id"])
        self.assertEqual((again["applied"], again["conflicts"]), ([], []), "running it once more changes nothing")

    def test_a_merge_of_chosen_files_after_a_crash_still_finishes_the_journal(self):
        run = subprocess.run([sys.executable, "-B", str(FIXTURE), self.ws["id"], "2"], capture_output=True, timeout=120)
        self.assertEqual(run.returncode, 9)
        report = ephemeral.merge(self.ws["id"], ["c.txt"])
        self.assertEqual(report["conflicts"], [])
        for name in NAMES:
            self.assertTrue((self.original / f"{name}.txt").read_bytes().endswith(b"new\n"), name)
        self.assertTrue(report.get("resumed"))

    def test_two_merges_into_one_folder_never_interleave(self):
        other = ephemeral.open_workspace(self.original, "second")
        self.addCleanup(ephemeral.destroy, other["id"])
        for name in ("b1", "b2", "b3"):
            (Path(other["work"]) / f"{name}.txt").write_bytes(b"other writer\n")
        order = []
        real = self.patch("_place", None)

        def slow(source, target):
            order.append("one" if self.ws["id"] in str(source) else "two")
            time.sleep(0.05)
            return real(source, target)

        self.patch("_place", slow)
        threads = [
            threading.Thread(target=ephemeral.merge, args=(self.ws["id"], ["a1.txt", "a2.txt", "a3.txt"])),
            threading.Thread(target=ephemeral.merge, args=(other["id"], ["b1.txt", "b2.txt", "b3.txt"])),
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(60)
        self.assertEqual(len(order), 6)
        runs = [o for i, o in enumerate(order) if i == 0 or order[i - 1] != o]
        self.assertEqual(len(runs), 2, f"each merge wrote all its files before the other began: {order}")

    def test_a_live_lock_makes_the_merge_wait_then_refuse_and_a_dead_one_is_removed(self):
        lock = ephemeral._lock_path(self.original)
        lock.parent.mkdir(parents=True, exist_ok=True)
        lock.write_bytes(json.dumps({"pid": os.getpid(), "started": time.time()}).encode())
        self.addCleanup(lambda: lock.exists() and lock.unlink())
        self.patch("LOCK_WAIT_S", 0.3)
        with self.assertRaises(ephemeral.EphemeralError) as raised:
            ephemeral.merge(self.ws["id"])
        self.assertEqual(raised.exception.code, "busy")
        self.assertTrue((self.original / "a1.txt").read_bytes().endswith(b"old\n"), "nothing written without the lock")
        lock.write_bytes(json.dumps({"pid": dead_pid(), "started": time.time()}).encode())
        report = ephemeral.merge(self.ws["id"])
        self.assertEqual(len(report["applied"]), 7)
        self.assertFalse(lock.exists(), "the lock is released after the merge")

    def test_a_merge_removes_only_its_own_lock(self):
        lock = ephemeral._lock_path(self.original)
        real = ephemeral._place
        calls = []

        def meanwhile(source, target):
            if not calls:  # our lock was judged stale and another process took the place
                lock.write_bytes(json.dumps({"pid": os.getpid(), "started": time.time(), "token": "theirs"}).encode())
            calls.append(target)
            return real(source, target)

        self.patch("_place", meanwhile)
        self.addCleanup(lambda: lock.exists() and lock.unlink())
        ephemeral.merge(self.ws["id"])
        self.assertTrue(lock.exists(), "the other holder's lock is not ours to remove")
        self.assertEqual(json.loads(lock.read_bytes())["token"], "theirs")

    def test_a_long_merge_keeps_its_lock_fresh(self):
        lock = ephemeral._lock_path(self.original)
        real = ephemeral._place
        stale = []

        def slow(source, target):
            if lock.exists():
                stale.append(ephemeral._lock_is_stale(lock))
                old = time.time() - ephemeral.LOCK_STALE_S - 60
                os.utime(lock, (old, old))  # the time the merge has taken so far
            return real(source, target)

        self.patch("_place", slow)
        ephemeral.merge(self.ws["id"])
        self.assertGreater(len(stale), 3)
        self.assertEqual(set(stale), {False}, "the lock is touched between two files: it never ages during a merge")

    def test_the_lock_is_released_when_the_merge_fails(self):
        def broken(source, target):
            raise OSError(28, "No space left on device")

        self.patch("_place", broken)
        with self.assertRaises(OSError):
            ephemeral.merge(self.ws["id"])
        self.assertFalse(ephemeral._lock_path(self.original).exists())

    def test_meta_json_is_replaced_atomically(self):
        meta_file = ephemeral.folder() / self.ws["id"] / "meta.json"
        before = meta_file.read_bytes()
        real = os.replace

        def failing(source, target, *args, **kwargs):
            raise OSError("disk full")

        os.replace = failing
        try:
            with self.assertRaises(OSError):
                ephemeral._write(dict(ephemeral.read(self.ws["id"]), label="changed"))
        finally:
            os.replace = real
        self.assertEqual(meta_file.read_bytes(), before, "the old description is intact")
        self.assertEqual([p.name for p in meta_file.parent.iterdir() if p.name.endswith(".tmp")], [])

    def test_not_enough_free_space_refuses_the_opening_with_the_numbers(self):
        real = shutil.disk_usage
        shutil.disk_usage = lambda path: shutil._ntuple_diskusage(10**9, 10**9 - 10_000_000, 10_000_000)
        try:
            with self.assertRaises(ephemeral.EphemeralError) as raised:
                ephemeral.open_workspace(self.original, "no room")
        finally:
            shutil.disk_usage = real
        self.assertIn("10.0", str(raised.exception))
        self.assertEqual([m for m in ephemeral.listing() if m["label"] == "no room"], [], "nothing is left behind")

    def test_a_workspace_opened_from_another_workspace_merges_into_it_and_is_destroyed_cleanly(self):
        integration = ephemeral.open_workspace(self.original, "integration")
        self.addCleanup(
            lambda: Path(ephemeral.folder(), integration["id"]).exists() and ephemeral.destroy(integration["id"])
        )
        worker = ephemeral.open_workspace(integration["work"], "worker")
        (Path(worker["work"]) / "a1.txt").write_bytes(b"from the worker\n")
        self.assertEqual(ephemeral.merge(worker["id"])["applied"], ["a1.txt"])
        self.assertEqual((Path(integration["work"]) / "a1.txt").read_bytes(), b"from the worker\n")
        self.assertEqual((self.original / "a1.txt").read_bytes(), b"a1 old\n", "the original waits for the person")
        ephemeral.destroy(worker["id"])
        self.assertEqual(ephemeral.diff(integration["id"])["changed"], ["a1.txt"])
        ephemeral.destroy(integration["id"])
        self.assertEqual((self.original / "a1.txt").read_bytes(), b"a1 old\n")


@unittest.skipUnless(GIT, "git is not installed")
class NestedWorktrees(unittest.TestCase):
    def test_a_worktree_opened_from_a_worktree_is_destroyed_cleanly(self):
        original = Path(tempfile.mkdtemp(dir=_TEMP))
        (original / "x.txt").write_bytes(b"x\n")
        git(original, "init", "-q")
        git(original, "add", "-A")
        git(original, "commit", "-q", "-m", "first")
        integration = ephemeral.open_workspace(original, "integration")
        worker = ephemeral.open_workspace(integration["work"], "worker")
        self.assertEqual((worker["kind"], integration["kind"]), ("worktree", "worktree"))
        (Path(worker["work"]) / "x.txt").write_bytes(b"y\n")
        self.assertEqual(ephemeral.merge(worker["id"])["applied"], ["x.txt"])
        ephemeral.destroy(worker["id"])
        ephemeral.destroy(integration["id"])
        branches = subprocess.run([GIT, "branch", "--list"], cwd=original, capture_output=True, text=True).stdout
        self.assertNotIn("lutin/ephemeral-", branches)
        self.assertEqual((original / "x.txt").read_bytes(), b"x\n")


if __name__ == "__main__":
    unittest.main()
