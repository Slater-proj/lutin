"""`/api/v1/projects/{id}/permissions` (2.2 step 7, ADR 0044), on the real server of tests/test_api_v1.py.

What is fixed here: the owner reads what a project is granted and what its files propose, grants exact commands and
edits, sees a refused command say why, and revokes; a paired device reads but never grants; taking the folder out of
the list takes its permissions back.
"""

import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import test_api_v1 as V  # its temporary folders, its server and its callers (imported as a module: its tests do not run here)

from lutin import project_permissions  # noqa: E402


def setUpModule():
    V.setUpModule()


def call(method, path, body=None, who=None):
    return V.call(method, path, V.OWNER if who is None else who, body)


class Permissions(unittest.TestCase):
    def setUp(self):
        self.path = tempfile.mkdtemp(prefix="lutin-project-permissions-")
        self.addCleanup(shutil.rmtree, self.path, ignore_errors=True)
        (Path(self.path) / "package.json").write_text(json.dumps({"scripts": {"test": "x", "build": "y"}}), "utf-8")
        status, answer = call("POST", "/api/v1/projects", {"path": self.path, "name": "Permissions"})
        self.assertEqual(status, 201)
        self.ident = next(p for p in answer["projects"] if Path(p["path"]).resolve() == Path(self.path).resolve())["id"]
        self.addCleanup(lambda: call("DELETE", "/api/v1/projects/" + self.ident))
        self.url = "/api/v1/projects/" + self.ident + "/permissions"

    def test_the_owner_grants_reads_and_revokes(self):
        status, answer = call("GET", self.url)
        self.assertEqual(status, 200)
        self.assertEqual(
            answer,
            {
                "project": self.ident,
                "commands": [],
                "edits": False,
                "granted": 0,
                "applies": False,
                "proposed": ["npm test", "npm run build"],
            },
        )
        status, answer = call("PUT", self.url, {"commands": ["npm test"], "edits": True})
        self.assertEqual(status, 200)
        self.assertEqual(
            (answer["commands"], answer["edits"], answer["proposed"]), (["npm test"], True, ["npm run build"])
        )
        self.assertGreater(answer["granted"], 0)
        self.assertTrue(answer["applies"], "granted for the project's current folder")
        with mock.patch.object(
            project_permissions, "_main_folder", lambda project: Path(self.path).resolve() / "moved"
        ):
            self.assertFalse(call("GET", self.url)[1]["applies"], "not once the project points elsewhere")
        self.assertEqual(project_permissions.get(self.ident)["commands"], ["npm test"])
        status, answer = call("DELETE", self.url)
        self.assertEqual((status, answer["commands"], answer["edits"]), (200, [], False))

    def test_what_is_refused_says_why(self):
        for body in ({"commands": ["npm *"], "edits": False}, {"commands": ["git push --force"], "edits": False}):
            status, answer = call("PUT", self.url, body)
            self.assertEqual((status, answer["error"]["code"]), (400, "invalid_permission"), body)
            self.assertTrue(answer["error"]["message"])
        for body in (
            {"commands": []},
            {"commands": [], "edits": False, "more": 1},
            {"commands": "npm test", "edits": 1},
        ):
            status, answer = call("PUT", self.url, body)
            self.assertEqual(status, 400, body)
        status, answer = call("GET", "/api/v1/projects/nowhere/permissions")
        self.assertEqual((status, answer["error"]["code"]), (404, "not_found"))
        self.assertEqual(project_permissions.get(self.ident)["commands"], [])

    def test_a_paired_device_reads_but_never_grants(self):
        self.assertEqual(call("GET", self.url, who=V.DEVICE)[0], 200)
        for method, body in (("PUT", {"commands": ["npm test"], "edits": True}), ("DELETE", None)):
            status, answer = call(method, self.url, body, who=V.DEVICE)
            self.assertEqual((status, answer["error"]["code"]), (403, "configurator"), method)
        self.assertEqual(
            project_permissions.get(self.ident), {"commands": [], "edits": False, "granted": 0, "folder": ""}
        )

    def test_taking_the_folder_out_of_the_list_takes_its_permissions_back(self):
        call("PUT", self.url, {"commands": ["npm test"], "edits": True})
        self.assertEqual(call("DELETE", "/api/v1/projects/" + self.ident)[0], 200)
        self.assertEqual(project_permissions.get(self.ident)["commands"], [])


if __name__ == "__main__":
    unittest.main()
