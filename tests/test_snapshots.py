"""Snapshots of a working folder (V2 EXECUTION-007, ADR 0026 point 6, scenarios S5-2 and S6-7).

A snapshot of a folder that is not a git repository, then changes, then a restore: the deleted and changed files come
back byte for byte, a file added since goes to Lutin's trash (restorable), nothing outside the folder is touched, not
even through a junction or a link put in the folder since. A snapshot is bounded (files and bytes), refused on Lutin's
data, and the oldest go first past the total; merging an ephemeral workspace takes one of the files it writes first.
"""

import json
import os
import shutil
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import context  # noqa: F401

_TEMP = Path(tempfile.mkdtemp(prefix="lutin-snapshots-"))
for key, value in {
    "LUTIN_RACINE": str(_TEMP / "projet"),
    "LUTIN_DONNEES": str(_TEMP / "donnees"),
    "LUTIN_MEMOIRE": str(_TEMP / "memoire"),
    "LUTIN_SANS_DEMARRAGE": "1",
    "LUTIN_SANS_GARDE": "1",
}.items():
    os.environ.setdefault(key, value)
(_TEMP / "projet").mkdir(exist_ok=True)

from lutin import core as _m  # noqa: E402
from lutin import ephemeral, snapshots, trash  # noqa: E402


def state(folder):
    return {
        p.relative_to(folder).as_posix(): p.read_bytes()
        for p in Path(folder).rglob("*")
        if p.is_file() and not p.is_symlink()
    }


class Snapshots(unittest.TestCase):
    def setUp(self):
        base = Path(tempfile.mkdtemp(dir=_TEMP)).resolve()
        self.folder, self.outside = base / "project", base / "outside"
        (self.folder / "src").mkdir(parents=True)
        self.outside.mkdir()
        (self.folder / "README.md").write_bytes(b"readme\r\n")
        (self.folder / "src" / "app.py").write_bytes(b"print('v1')\n")
        (self.folder / "src" / "same.txt").write_bytes(b"same\n")
        (self.folder / "src" / "copy.txt").write_bytes(b"same\n")
        (self.folder / "node_modules").mkdir()
        (self.folder / "node_modules" / "dep.js").write_bytes(b"dependency\n")
        (self.outside / "secret.txt").write_bytes(b"outside\n")
        self.before = state(self.folder)
        self.addCleanup(lambda: shutil.rmtree(snapshots.folder(), ignore_errors=True))
        self.addCleanup(trash.empty)

    def test_restore_brings_back_deleted_and_changed_files_of_a_folder_without_git(self):
        snap = snapshots.take(self.folder, "before the risky step")
        self.assertEqual((snap["files"], snap["folder"]), (4, str(self.folder)))
        self.assertFalse((self.folder / ".git").exists())
        (self.folder / "README.md").unlink()
        (self.folder / "src" / "app.py").write_bytes(b"print('v2')\n")
        (self.folder / "src" / "new.py").write_bytes(b"added\n")
        (self.folder / "src" / "copy.txt").unlink()
        changes = snapshots.changes(snap["id"])
        self.assertEqual(
            (changes["added"], changes["changed"], changes["deleted"]),
            (["src/new.py"], ["src/app.py"], ["README.md", "src/copy.txt"]),
        )
        outside_before = state(self.outside)
        report = snapshots.restore(snap["id"])
        self.assertEqual(report["restored"], ["README.md", "src/app.py", "src/copy.txt"])
        self.assertEqual((report["removed"], report["refused"]), (["src/new.py"], []))
        self.assertEqual(state(self.folder), self.before, "byte for byte, line endings included")
        self.assertEqual(state(self.outside), outside_before)
        in_trash = {e["relative"]: e for e in trash.listing()}
        self.assertEqual(set(in_trash), {"src/new.py", "src/app.py"}, "what the restore replaced or removed is kept")
        trash.restore(in_trash["src/new.py"]["id"])
        self.assertEqual((self.folder / "src" / "new.py").read_bytes(), b"added\n")

    def test_a_partial_restore_touches_only_the_chosen_files(self):
        snap = snapshots.take(self.folder)
        (self.folder / "README.md").write_bytes(b"changed\n")
        (self.folder / "src" / "app.py").write_bytes(b"changed\n")
        report = snapshots.restore(snap["id"], ["README.md"])
        self.assertEqual(report["restored"], ["README.md"])
        self.assertEqual((self.folder / "README.md").read_bytes(), b"readme\r\n")
        self.assertEqual((self.folder / "src" / "app.py").read_bytes(), b"changed\n")

    def test_the_skipped_folders_are_neither_kept_nor_touched(self):
        snap = snapshots.take(self.folder)
        (self.folder / "node_modules" / "dep.js").write_bytes(b"updated dependency\n")
        snapshots.restore(snap["id"])
        self.assertEqual((self.folder / "node_modules" / "dep.js").read_bytes(), b"updated dependency\n")

    def test_identical_contents_are_kept_once(self):
        snap = snapshots.take(self.folder)
        blobs = list((snapshots.folder() / snap["id"] / "blobs").iterdir())
        self.assertEqual(len(blobs), 3, "same.txt and copy.txt share one copy")

    @unittest.skipUnless(os.name == "nt", "a junction is a Windows link")
    def test_a_junction_put_in_the_folder_since_is_never_followed(self):
        snap = snapshots.take(self.folder)
        shutil.rmtree(self.folder / "src")
        import _winapi

        _winapi.CreateJunction(str(self.outside), str(self.folder / "src"))
        outside_before = state(self.outside)
        report = snapshots.restore(snap["id"])
        self.assertEqual(sorted(report["refused"]), ["src/app.py", "src/copy.txt", "src/same.txt"])
        self.assertEqual(state(self.outside), outside_before, "nothing written through the junction")
        self.assertFalse((self.outside / "app.py").exists())

    def test_a_symlink_put_in_the_folder_since_is_never_followed(self):
        snap = snapshots.take(self.folder)
        shutil.rmtree(self.folder / "src")
        try:
            os.symlink(self.outside, self.folder / "src", target_is_directory=True)
        except (OSError, NotImplementedError) as error:
            self.skipTest(f"no right to make a symbolic link here: {error}")
        outside_before = state(self.outside)
        report = snapshots.restore(snap["id"])
        self.assertEqual(len(report["refused"]), 3)
        self.assertEqual(state(self.outside), outside_before)

    def test_a_tampered_snapshot_cannot_write_outside_its_folder(self):
        snap = snapshots.take(self.folder)
        record = snapshots.folder() / snap["id"] / "snapshot.json"
        meta = json.loads(record.read_bytes())
        entry = meta["files"].pop("README.md")
        meta["files"]["../outside/secret.txt"] = entry
        meta["files"][str(self.outside / "other.txt")] = entry
        record.write_bytes(json.dumps(meta).encode())
        report = snapshots.restore(snap["id"])
        self.assertEqual(len(report["refused"]), 2)
        self.assertEqual((self.outside / "secret.txt").read_bytes(), b"outside\n")
        self.assertFalse((self.outside / "other.txt").exists())

    def test_bounds(self):
        with mock.patch.object(snapshots, "MAX_FILES", 2), self.assertRaises(snapshots.SnapshotError) as caught:
            snapshots.take(self.folder)
        self.assertEqual(caught.exception.code, "too_large")
        with mock.patch.object(snapshots, "max_bytes", return_value=10), self.assertRaises(snapshots.SnapshotError):
            snapshots.take(self.folder)
        self.assertEqual(snapshots.listing(), [], "nothing is kept of a snapshot refused")
        first = snapshots.take(self.folder)
        second = snapshots.take(self.folder)
        with mock.patch.object(snapshots, "max_per_folder", return_value=2):
            third = snapshots.take(self.folder)
        self.assertEqual([s["id"] for s in snapshots.listing()], [third["id"], second["id"]], "the oldest go first")
        with mock.patch.object(snapshots, "max_total", return_value=1):
            fourth = snapshots.take(self.folder)
        self.assertEqual([s["id"] for s in snapshots.listing()], [fourth["id"]])
        self.assertNotIn(first["id"], os.listdir(snapshots.folder()))

    def test_what_a_stop_left_goes_after_a_day(self):
        """Lutin stopped while it copied: the folder has no record, so nothing counted it nor removed it."""
        cut, recent = snapshots.folder() / "s-00000000000a", snapshots.folder() / "s-00000000000b"
        damaged = snapshots.folder() / "s-00000000000c"
        for base in (cut, recent, damaged):
            (base / "blobs").mkdir(parents=True)
            (base / "blobs" / "x").write_bytes(b"part")
        (damaged / "snapshot.json").write_text("{cut", encoding="utf-8")
        for base in (cut, damaged):
            os.utime(base, (time.time() - 2 * 86400,) * 2)
        snap = snapshots.take(self.folder)
        left = sorted(p.name for p in snapshots.folder().iterdir())
        self.assertEqual(left, sorted([recent.name, damaged.name, snap["id"]]), "what may still be read stays")

    def test_lutin_data_is_never_a_snapshot(self):
        for path in (_m.DATA, _m.DATA / "sub", _m.DATA.parent):
            Path(path).mkdir(parents=True, exist_ok=True)
            with self.assertRaises(snapshots.SnapshotError, msg=str(path)):
                snapshots.take(path)

    def test_a_record_changed_to_point_at_lutin_data_is_refused(self):
        snap = snapshots.take(self.folder)
        record = snapshots.folder() / snap["id"] / "snapshot.json"
        meta = json.loads(record.read_bytes())
        meta["folder"] = str(_m.DATA.resolve())
        record.write_bytes(json.dumps(meta).encode())
        with self.assertRaises(snapshots.SnapshotError):
            snapshots.restore(snap["id"])
        self.assertFalse((_m.DATA / "README.md").exists())

    def test_an_ephemeral_work_folder_can_be_a_snapshot(self):
        ws = ephemeral.open_workspace(self.folder, "test")
        self.addCleanup(lambda: ephemeral.destroy(ws["id"]))
        work = Path(ws["work"]).resolve()
        snap = snapshots.take(work)
        (work / "README.md").unlink()
        self.assertEqual(snapshots.restore(snap["id"])["restored"], ["README.md"])
        with self.assertRaises(snapshots.SnapshotError, msg="the workspace's own folder, beside its work, is data"):
            snapshots.take(work.parent)

    def test_unknown_ids(self):
        for ident in ("s-000000000000", "../x", ""):
            with self.assertRaises(snapshots.SnapshotError) as caught:
                snapshots.restore(ident)
            self.assertEqual(caught.exception.code, "not_found")

    def test_merging_an_ephemeral_workspace_takes_a_snapshot_of_what_it_writes(self):
        ws = ephemeral.open_workspace(self.folder, "test")
        self.addCleanup(lambda: ephemeral.destroy(ws["id"]))
        work = Path(ws["work"])
        (work / "src" / "app.py").write_bytes(b"print('task')\n")
        (work / "src" / "task.py").write_bytes(b"new\n")
        ephemeral.merge(ws["id"])
        self.assertEqual((self.folder / "src" / "app.py").read_bytes(), b"print('task')\n")
        (snap,) = snapshots.listing()
        self.assertEqual((snap["reason"], snap["partial"]), ("merge", True))
        snapshots.restore(snap["id"])
        self.assertEqual(state(self.folder), self.before, "the merge is undone, the new file removed")


if __name__ == "__main__":
    unittest.main()
