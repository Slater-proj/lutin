"""`/api/v1/trash` (V2 SECURITY-004), on the real server of tests/test_api_v1.py.

What is fixed here: the trash lists the files Lutin's tools deleted, with their original path; restoring puts one back
and never overwrites; emptying removes them for good; a device without the configurator right reads but neither
restores nor empties.
"""

import json
import shutil
import tempfile
import time
import unittest
from pathlib import Path

import test_api_v1 as V  # its temporary folders, its server and its callers (imported as a module: its tests do not run here)

from lutin import trash  # noqa: E402


def setUpModule():
    V.setUpModule()


def call(method, path, body=None, who=None):
    return V.call(method, path, V.OWNER if who is None else who, body)


class TrashRoutes(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp(prefix="lutin-trash-project-")).resolve()
        self.addCleanup(lambda: shutil.rmtree(self.folder, ignore_errors=True))
        trash.empty()
        self.addCleanup(trash.empty)
        (self.folder / "a.txt").write_bytes(b"one\n")
        self.entry = trash.put(self.folder / "a.txt", self.folder, reason="undo")

    def test_list_restore_and_empty(self):
        status, body = call("GET", "/api/v1/trash")
        self.assertEqual(status, 200, body)
        self.assertEqual([e["id"] for e in body["items"]], [self.entry["id"]])
        self.assertEqual(body["items"][0]["path"], str(self.folder / "a.txt"))
        self.assertEqual((body["max_bytes"], body["max_days"]), (trash.max_bytes(), trash.max_days()))
        status, restored = call("POST", f"/api/v1/trash/{self.entry['id']}/restore", {})
        self.assertEqual((status, restored["path"]), (200, str(self.folder / "a.txt")), restored)
        self.assertEqual((self.folder / "a.txt").read_bytes(), b"one\n")
        status, answer = call("POST", f"/api/v1/trash/{self.entry['id']}/restore", {})
        self.assertEqual((status, answer["error"]["code"]), (404, "not_found"))
        (self.folder / "b.txt").write_bytes(b"two\n")
        trash.put(self.folder / "b.txt", self.folder)
        status, answer = call("DELETE", "/api/v1/trash")
        self.assertEqual((status, answer["removed"]), (200, 1))
        self.assertEqual(call("GET", "/api/v1/trash")[1]["items"], [])

    def setting(self, **values):
        before = call("GET", "/api/v1/settings")[1]
        status, answer = call("PATCH", "/api/v1/settings/tool-safety", values)
        self.assertEqual(status, 200, answer)
        self.addCleanup(call, "PATCH", "/api/v1/settings/tool-safety", {name: before[name] for name in values})

    def test_the_bounds_are_settings(self):
        settings = call("GET", "/api/v1/settings")[1]
        self.assertEqual((settings["trash_max_gb"], settings["trash_max_days"]), (1.0, 30), "the defaults of 1.x")
        self.setting(trash_max_gb=0.5, trash_max_days=7)
        body = call("GET", "/api/v1/trash")[1]
        self.assertEqual((body["max_bytes"], body["max_days"]), (500_000_000, 7))
        (self.folder / "old.txt").write_bytes(b"old\n")
        old = trash.put(self.folder / "old.txt", self.folder)
        meta_path = trash.folder() / old["id"] / "item.json"
        meta = json.loads(meta_path.read_bytes())
        meta["deleted"] = time.time() - 8 * 86400
        meta_path.write_bytes(json.dumps(meta).encode())
        self.assertEqual(trash.purge(), 1, "eight days old goes when the limit is seven")
        self.setting(trash_max_days=30)
        (self.folder / "new.txt").write_bytes(b"new\n")
        recent = trash.put(self.folder / "new.txt", self.folder)
        meta = json.loads(meta_path.parent.parent.joinpath(recent["id"], "item.json").read_bytes())
        meta["deleted"] = time.time() - 8 * 86400
        meta_path.parent.parent.joinpath(recent["id"], "item.json").write_bytes(json.dumps(meta).encode())
        self.assertEqual(trash.purge(), 0, "eight days old stays when the limit is thirty")

    def test_the_size_setting_drops_the_oldest_and_refuses_a_file_bigger_than_the_trash(self):
        trash.empty()
        self.setting(trash_max_gb=0.01)
        (self.folder / "first.bin").write_bytes(b"a" * 6_000_000)
        first = trash.put(self.folder / "first.bin", self.folder)
        time.sleep(0.01)
        (self.folder / "second.bin").write_bytes(b"b" * 6_000_000)
        second = trash.put(self.folder / "second.bin", self.folder)
        self.assertEqual([e["id"] for e in trash.listing()], [second["id"]], "the oldest went: 12 MB do not fit in 10")
        self.assertNotEqual(first["id"], second["id"])
        (self.folder / "big.bin").write_bytes(b"c" * 10_000_001)
        with self.assertRaises(trash.TrashError) as caught:
            trash.put(self.folder / "big.bin", self.folder)
        self.assertEqual(caught.exception.code, "too_large")
        self.assertTrue((self.folder / "big.bin").exists(), "a file bigger than the trash stays where it is")

    def test_the_settings_are_bounded(self):
        self.setting(trash_max_gb=1000, trash_max_days=0)
        settings = call("GET", "/api/v1/settings")[1]
        self.assertEqual((settings["trash_max_gb"], settings["trash_max_days"]), (100.0, 1))

    def test_restoring_over_a_file_is_a_conflict(self):
        (self.folder / "a.txt").write_bytes(b"new\n")
        status, answer = call("POST", f"/api/v1/trash/{self.entry['id']}/restore", {})
        self.assertEqual((status, answer["error"]["code"]), (409, "exists"))
        self.assertEqual((self.folder / "a.txt").read_bytes(), b"new\n")

    def test_a_device_without_the_configurator_right_only_reads(self):
        self.assertEqual(call("GET", "/api/v1/trash", who=V.DEVICE)[0], 200)
        self.assertEqual(call("POST", f"/api/v1/trash/{self.entry['id']}/restore", {}, who=V.DEVICE)[0], 403)
        self.assertEqual(call("DELETE", "/api/v1/trash", who=V.DEVICE)[0], 403)
        self.assertEqual(len(trash.listing()), 1)
        self.assertFalse((self.folder / "a.txt").exists())


if __name__ == "__main__":
    unittest.main()
