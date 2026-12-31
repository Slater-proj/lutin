"""`/api/v1/ephemeral-workspaces` (V2 X-1, ADR 0026), on the real server of tests/test_api_v1.py.

What is fixed here: a workspace is opened from a project only (never an arbitrary path), its changes are read with
the conflicts, chosen files are merged into the project, it is destroyed; an unknown id is 404; a device without the
configurator right reads but neither opens, merges nor destroys.
"""

import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock
from urllib.parse import quote

import test_api_v1 as V  # its temporary folders, its server and its callers (imported as a module: its tests do not run here)

from lutin import ephemeral  # noqa: E402


def setUpModule():
    V.setUpModule()


def call(method, path, body=None, who=None):
    return V.call(method, path, V.OWNER if who is None else who, body)


class Ephemeral(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp(prefix="lutin-ephemeral-project-"))
        (self.folder / "a.txt").write_bytes(b"one\n")
        self.addCleanup(lambda: shutil.rmtree(self.folder, ignore_errors=True))
        self.project = call("POST", "/api/v1/projects", {"path": str(self.folder), "name": "Ephemeral"})[1]["projects"][
            -1
        ]["id"]
        self.addCleanup(lambda: call("DELETE", "/api/v1/projects/" + self.project))

    def test_open_change_merge_and_destroy(self):
        status, ws = call("POST", "/api/v1/ephemeral-workspaces", {"project": self.project})
        self.assertEqual(status, 201, ws)
        self.assertEqual(ws["kind"], "copy")
        work = Path(ws["work"])
        (work / "a.txt").write_bytes(b"two\n")
        (work / "b.txt").write_bytes(b"new\n")
        listed = call("GET", "/api/v1/ephemeral-workspaces")[1]["workspaces"]
        self.assertIn(ws["id"], [w["id"] for w in listed])
        status, changes = call("GET", f"/api/v1/ephemeral-workspaces/{ws['id']}/changes")
        self.assertEqual((status, changes["added"], changes["changed"]), (200, ["b.txt"], ["a.txt"]))
        shown = call("GET", f"/api/v1/ephemeral-workspaces/{ws['id']}/diff?path=a.txt")[1]
        self.assertEqual((shown["how"], shown["readable"]), ("changed", True))
        changed, real = {"added": [], "changed": ["a.txt"], "deleted": []}, Path.read_bytes

        def read(file):
            self.assertNotEqual(file.name, "a.txt", "a file far too long to be shown is not even read")
            return real(file)

        with (
            mock.patch.object(ephemeral, "MAX_SHOWN", 0),
            mock.patch.object(ephemeral, "diff", lambda ident: changed),
            mock.patch.object(Path, "read_bytes", read),
        ):
            too_long = ephemeral.text_diff(ws["id"], "a.txt")
        self.assertEqual((too_long["text"], too_long["readable"]), ("", False))
        self.assertIn("-one", shown["text"])
        self.assertIn("+two", shown["text"])
        for path in ("c.txt", "../a.txt", str(self.folder / "a.txt")):
            status, answer = call("GET", f"/api/v1/ephemeral-workspaces/{ws['id']}/diff?path={quote(path)}")
            self.assertEqual((status, answer["error"]["code"]), (404, "not_found"), "only a listed change is read")
        status, report = call("POST", f"/api/v1/ephemeral-workspaces/{ws['id']}/merge", {"files": ["a.txt"]})
        self.assertEqual((status, report["applied"]), (200, ["a.txt"]))
        self.assertEqual((self.folder / "a.txt").read_bytes(), b"two\n")
        self.assertFalse((self.folder / "b.txt").exists())
        self.assertEqual(call("DELETE", f"/api/v1/ephemeral-workspaces/{ws['id']}")[0], 200)
        self.assertFalse(work.exists())
        self.assertEqual(call("GET", f"/api/v1/ephemeral-workspaces/{ws['id']}/changes")[0], 404)

    def test_only_a_project_and_bad_bodies(self):
        status, answer = call("POST", "/api/v1/ephemeral-workspaces", {"project": str(self.folder)})
        self.assertEqual((status, answer["error"]["code"]), (400, "unknown_project"), "a path is not a project")
        ws = call("POST", "/api/v1/ephemeral-workspaces", {"project": self.project})[1]
        self.addCleanup(lambda: call("DELETE", f"/api/v1/ephemeral-workspaces/{ws['id']}"))
        self.assertEqual(call("POST", f"/api/v1/ephemeral-workspaces/{ws['id']}/merge", {"files": "a.txt"})[0], 400)
        self.assertEqual(call("GET", "/api/v1/ephemeral-workspaces/../changes")[0], 404)

    def test_a_device_without_the_configurator_right_only_reads(self):
        ws = call("POST", "/api/v1/ephemeral-workspaces", {"project": self.project})[1]
        self.addCleanup(lambda: call("DELETE", f"/api/v1/ephemeral-workspaces/{ws['id']}"))
        self.assertEqual(call("GET", "/api/v1/ephemeral-workspaces", who=V.DEVICE)[0], 200)
        self.assertEqual(call("GET", f"/api/v1/ephemeral-workspaces/{ws['id']}/changes", who=V.DEVICE)[0], 200)
        for method, path, body in (
            ("POST", "/api/v1/ephemeral-workspaces", {"project": self.project}),
            ("POST", f"/api/v1/ephemeral-workspaces/{ws['id']}/merge", {}),
            ("DELETE", f"/api/v1/ephemeral-workspaces/{ws['id']}", None),
        ):
            self.assertEqual(call(method, path, body, who=V.DEVICE)[0], 403, path)
        self.assertTrue(Path(ws["work"]).exists())


if __name__ == "__main__":
    unittest.main()
