"""`/api/v1/trash` (V2 SECURITY-004), on the real server of tests/test_api_v1.py.

What is fixed here: the trash lists the files Lutin's tools deleted, with their original path; restoring puts one back
and never overwrites; emptying removes them for good; a device without the configurator right reads but neither
restores nor empties.
"""

import shutil
import tempfile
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
        self.assertEqual((body["max_bytes"], body["max_days"]), (trash.MAX_BYTES, trash.MAX_DAYS))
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
