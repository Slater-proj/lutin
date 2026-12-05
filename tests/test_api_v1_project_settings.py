"""`PATCH /api/v1/projects/{id}` with the settings of a project (P-1, ADR 0029), on the real server of tests/test_api_v1.py.

What is fixed here: the list shows each project's instructions, model preset, secret ids, conversations and whether its
folder has an AGENTS.md; the owner changes them; a value refused says why; a paired device may not; before the data
update M-4 the settings wait (409).
"""

import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import test_api_v1 as V  # its temporary folders, its server and its callers (imported as a module: its tests do not run here)

from lutin import storage  # noqa: E402

A = V.A


def setUpModule():
    V.setUpModule()


def call(method, path, body=None, who=None):
    return V.call(method, path, V.OWNER if who is None else who, body)


class Settings(unittest.TestCase):
    def setUp(self):
        self.path = tempfile.mkdtemp(prefix="lutin-project-settings-")
        self.addCleanup(shutil.rmtree, self.path, ignore_errors=True)
        (Path(self.path) / "AGENTS.md").write_text("Lance les tests avant de conclure.\n", encoding="utf-8")
        status, answer = call("POST", "/api/v1/projects", {"path": self.path, "name": "Réglages"})
        self.assertEqual(status, 201)
        self.ident = self.mine(answer)["id"]
        self.addCleanup(lambda: call("DELETE", "/api/v1/projects/" + self.ident))

    def mine(self, answer):
        return next(p for p in answer["projects"] if Path(p["path"]).resolve() == Path(self.path).resolve())

    def test_the_list_shows_the_settings_and_the_owner_changes_them(self):
        project = self.mine(call("GET", "/api/v1/projects")[1])
        self.assertEqual(
            (project["instructions"], project["preset"], project["secret_ids"], project["agents_md"]),
            ("", {}, [], True),
        )
        status, answer = call(
            "PATCH",
            "/api/v1/projects/" + self.ident,
            {
                "instructions": "Écris en anglais.",
                "preset": {"mode": "technique", "num_ctx": 8192},
                "secret_ids": ["github"],
            },
        )
        self.assertEqual(status, 200)
        project = self.mine(answer)
        self.assertEqual(project["instructions"], "Écris en anglais.")
        self.assertEqual(project["preset"], {"mode": "technique", "num_ctx": 8192})
        self.assertEqual(project["secret_ids"], ["github"])

    def test_what_is_refused_says_why(self):
        for body in ({"preset": {"colour": "blue"}}, {"secret_ids": "github"}, {"instructions": 3}, {"path": ""}, {}):
            status, answer = call("PATCH", "/api/v1/projects/" + self.ident, body)
            self.assertEqual((status, answer["error"]["code"]), (400, "invalid_request"), body)
        status, answer = call("PATCH", "/api/v1/projects/nowhere", {"instructions": "x"})
        self.assertEqual((status, answer["error"]["code"]), (404, "not_found"))
        status, answer = call("PATCH", "/api/v1/projects/" + self.ident, {"instructions": "x"}, who=V.DEVICE)
        self.assertEqual((status, answer["error"]["code"]), (403, "configurator"), "a paired device does not")

    def test_before_m4_the_settings_wait(self):
        with mock.patch.object(storage, "_memory_in_store", lambda: False):
            status, answer = call("PATCH", "/api/v1/projects/" + self.ident, {"instructions": "x"})
            self.assertEqual((status, answer["error"]["code"]), (409, "projects_not_migrated"))
            self.assertIsNone(self.mine(call("GET", "/api/v1/projects")[1])["instructions"], "null before M-4")


if __name__ == "__main__":
    unittest.main()
