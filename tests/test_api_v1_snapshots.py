"""`/api/v1/snapshots` (V2 EXECUTION-007), on the real server of tests/test_api_v1.py.

What is fixed here: a snapshot is taken of a project or of an ephemeral workspace (never an arbitrary path), listed,
compared, and restored (all or chosen files); a device without the configurator right reads but neither takes nor
restores.
"""

import shutil
import tempfile
import unittest
from pathlib import Path

import test_api_v1 as V  # its temporary folders, its server and its callers (imported as a module: its tests do not run here)

from lutin import snapshots, trash  # noqa: E402


def setUpModule():
    V.setUpModule()


def call(method, path, body=None, who=None):
    return V.call(method, path, V.OWNER if who is None else who, body)


class SnapshotRoutes(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp(prefix="lutin-snapshot-project-")).resolve()
        (self.folder / "a.txt").write_bytes(b"one\n")
        (self.folder / "b.txt").write_bytes(b"two\n")
        self.addCleanup(lambda: shutil.rmtree(self.folder, ignore_errors=True))
        self.addCleanup(lambda: shutil.rmtree(snapshots.folder(), ignore_errors=True))
        self.addCleanup(trash.empty)
        self.project = call("POST", "/api/v1/projects", {"path": str(self.folder), "name": "Snapshots"})[1]["projects"][
            -1
        ]["id"]
        self.addCleanup(lambda: call("DELETE", "/api/v1/projects/" + self.project))

    def test_take_list_compare_and_restore(self):
        status, snap = call("POST", "/api/v1/snapshots", {"project": self.project, "label": "before"})
        self.assertEqual((status, snap["files"], snap["label"]), (201, 2, "before"), snap)
        (self.folder / "a.txt").write_bytes(b"changed\n")
        (self.folder / "b.txt").unlink()
        status, listed = call("GET", "/api/v1/snapshots")
        self.assertEqual(status, 200)
        self.assertIn(snap["id"], [s["id"] for s in listed["snapshots"]])
        self.assertEqual(listed["max_files"], snapshots.MAX_FILES)
        status, changes = call("GET", f"/api/v1/snapshots/{snap['id']}/changes")
        self.assertEqual((status, changes["changed"], changes["deleted"]), (200, ["a.txt"], ["b.txt"]))
        status, report = call("POST", f"/api/v1/snapshots/{snap['id']}/restore", {"files": ["b.txt"]})
        self.assertEqual((status, report["restored"]), (200, ["b.txt"]))
        self.assertEqual((self.folder / "a.txt").read_bytes(), b"changed\n", "only the chosen file")
        status, report = call("POST", f"/api/v1/snapshots/{snap['id']}/restore", {})
        self.assertEqual((status, report["restored"]), (200, ["a.txt"]))
        self.assertEqual((self.folder / "a.txt").read_bytes(), b"one\n")

    def setting(self, **values):
        before = call("GET", "/api/v1/settings")[1]
        status, answer = call("PATCH", "/api/v1/settings/tool-safety", values)
        self.assertEqual(status, 200, answer)
        self.addCleanup(call, "PATCH", "/api/v1/settings/tool-safety", {name: before[name] for name in values})

    def test_the_size_settings_refuse_a_big_folder_and_drop_the_oldest_past_the_total(self):
        self.setting(snapshot_max_gb=0.05, snapshots_total_gb=0.05)
        big = self.folder / "big.bin"
        big.write_bytes(b"a" * 30_000_000)
        first = call("POST", "/api/v1/snapshots", {"project": self.project})
        self.assertEqual(first[0], 201, first)
        big.write_bytes(b"b" * 30_000_000)
        second = call("POST", "/api/v1/snapshots", {"project": self.project})
        self.assertEqual(second[0], 201, second)
        kept = [s["id"] for s in call("GET", "/api/v1/snapshots")[1]["snapshots"]]
        self.assertEqual(kept, [second[1]["id"]], "60 MB do not fit in the 50 MB of the total")
        self.setting(snapshot_max_gb=0.01)
        status, answer = call("POST", "/api/v1/snapshots", {"project": self.project})
        self.assertEqual(
            (status, answer["error"]["code"]), (413, "too_large"), "30 MB are over the 10 MB of one snapshot"
        )

    def test_the_bounds_are_settings(self):
        settings = call("GET", "/api/v1/settings")[1]
        self.assertEqual(
            (settings["snapshot_max_gb"], settings["snapshots_per_folder"], settings["snapshots_total_gb"]),
            (1.0, 20, 5.0),
            "the defaults of 1.x",
        )
        self.setting(snapshot_max_gb=0.25, snapshots_per_folder=2, snapshots_total_gb=0.5)
        listed = call("GET", "/api/v1/snapshots")[1]
        self.assertEqual(
            (listed["max_bytes"], listed["max_per_folder"], listed["max_total_bytes"]), (250_000_000, 2, 500_000_000)
        )
        ids = [call("POST", "/api/v1/snapshots", {"project": self.project})[1]["id"] for _ in range(3)]
        kept = [s["id"] for s in call("GET", "/api/v1/snapshots")[1]["snapshots"]]
        self.assertEqual(sorted(kept), sorted(ids[1:]), "the oldest of a folder goes past the setting")
        self.setting(snapshots_per_folder=1000, snapshots_total_gb=0)
        settings = call("GET", "/api/v1/settings")[1]
        self.assertEqual((settings["snapshots_per_folder"], settings["snapshots_total_gb"]), (200, 0.05))

    def test_an_ephemeral_workspace_can_be_a_snapshot(self):
        ws = call("POST", "/api/v1/ephemeral-workspaces", {"project": self.project})[1]
        self.addCleanup(lambda: call("DELETE", f"/api/v1/ephemeral-workspaces/{ws['id']}"))
        status, snap = call("POST", "/api/v1/snapshots", {"ephemeral": ws["id"]})
        self.assertEqual((status, snap["folder"]), (201, str(Path(ws["work"]).resolve())))

    def test_bad_requests(self):
        for body, code in (
            ({}, "bad_source"),
            ({"project": self.project, "ephemeral": "x"}, "bad_source"),
            ({"project": str(self.folder)}, "unknown_project"),
        ):
            status, answer = call("POST", "/api/v1/snapshots", body)
            self.assertEqual((status, answer["error"]["code"]), (400, code), body)
        self.assertEqual(call("POST", "/api/v1/snapshots", {"ephemeral": "000000000000"})[0], 404)
        self.assertEqual(call("GET", "/api/v1/snapshots/s-000000000000/changes")[0], 404)
        self.assertEqual(call("POST", "/api/v1/snapshots/s-000000000000/restore", {})[0], 404)
        snap = call("POST", "/api/v1/snapshots", {"project": self.project})[1]
        status, answer = call("POST", f"/api/v1/snapshots/{snap['id']}/restore", {"files": "a.txt"})
        self.assertEqual((status, answer["error"]["code"]), (400, "bad_files"))

    def test_a_device_without_the_configurator_right_only_reads(self):
        snap = call("POST", "/api/v1/snapshots", {"project": self.project})[1]
        (self.folder / "a.txt").write_bytes(b"changed\n")
        self.assertEqual(call("GET", "/api/v1/snapshots", who=V.DEVICE)[0], 200)
        self.assertEqual(call("GET", f"/api/v1/snapshots/{snap['id']}/changes", who=V.DEVICE)[0], 200)
        self.assertEqual(call("POST", "/api/v1/snapshots", {"project": self.project}, who=V.DEVICE)[0], 403)
        self.assertEqual(call("POST", f"/api/v1/snapshots/{snap['id']}/restore", {}, who=V.DEVICE)[0], 403)
        self.assertEqual((self.folder / "a.txt").read_bytes(), b"changed\n")


if __name__ == "__main__":
    unittest.main()
