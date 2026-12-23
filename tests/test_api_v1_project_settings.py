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

from lutin import map_jobs, mcp, storage, store  # noqa: E402
from lutin.agent import prompts, tool_calls  # noqa: E402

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

    def test_a_project_sets_aside_a_skill_and_a_connector(self):
        """The model is no longer shown the skill nor the connector's tools, and a call to it is refused; nothing is deleted, and the model of the
        project keeps its value."""
        (Path(self.path) / "skills").mkdir()
        for name in ("devis.md", "photos.md"):
            (Path(self.path) / "skills" / name).write_text("# Fiche " + name + "\n", encoding="utf-8")
        tool = {"autorise": True, "lecture": True, "description": "d", "schema": {}}
        server = {"nom": "Agenda", "actif": True, "lecture_seule": True, "type": "http", "url": "http://127.0.0.1:9"}
        mcp.write({"serveurs": {"agenda": dict(server, outils={"lister": tool})}})
        self.addCleanup(mcp.write, {"serveurs": {}})
        call("PATCH", "/api/v1/projects/" + self.ident, {"preset": {"mode": "technique"}})
        self.addCleanup(lambda: call("PATCH", "/api/v1/projects/" + self.ident, {"preset": {}}))
        url = "/api/v1/projects/%s/tools" % self.ident
        view = call("GET", url)[1]
        self.assertEqual([(s["name"], s["on"]) for s in view["skills"]], [("devis.md", True), ("photos.md", True)])
        self.assertEqual([(c["id"], c["on"], c["tools"]) for c in view["connectors"]], [("agenda", True, 1)])
        status, view = call("PUT", url, {"skills_off": ["photos.md"], "connectors_off": ["agenda"]})
        self.assertEqual(status, 200)
        self.assertEqual(
            [s["on"] for s in view["skills"]] + [c["on"] for c in view["connectors"]], [True, False, False]
        )
        project = self.mine(call("GET", "/api/v1/projects")[1])
        self.assertEqual(project["preset"]["mode"], "technique", "the rest of the preset is untouched")

        r = storage.apply_options(dict(A.settings(), num_ctx=32768), "", project=self.ident)
        with mock.patch.object(storage._context, "root", lambda: Path(self.path)):
            block = prompts._skills_block(r)
        self.assertIn("devis.md", block)
        self.assertNotIn("photos.md", block)
        shown = [t["function"]["name"] for t in tool_calls.mode_tools(r)]
        self.assertFalse([name for name in shown if name.startswith("mcp__")], "not shown to the model")
        with self.assertRaisesRegex(A.ToolError, "n'utilise pas ce connecteur"):
            mcp.call(mcp.name_tool("agenda", "lister"), {}, {"connectors_off": tuple(r["_connectors_off"])})

        stale = {"mode": "technique", "skills_off": ["other.md"]}  # a settings form read before the choice
        self.assertEqual(call("PATCH", url.removesuffix("/tools"), {"preset": stale})[0], 200)
        view = call("GET", url)[1]
        self.assertEqual([s["on"] for s in view["skills"] if s["name"] == "photos.md"], [False], "still set aside")
        self.assertEqual([c["on"] for c in view["connectors"] if c["id"] == "agenda"], [False])

        call("PUT", url, {"skills_off": [], "connectors_off": []})
        self.assertEqual(self.mine(call("GET", "/api/v1/projects")[1])["preset"], {"mode": "technique"})
        for body in ({}, {"skills_off": "photos.md"}, {"skills_off": [3]}, {"other": []}):
            self.assertEqual(call("PUT", url, body)[0], 400, body)
        self.assertEqual(call("GET", "/api/v1/projects/nowhere/tools")[0], 404)
        self.assertEqual(call("PUT", url, {"skills_off": []}, who=V.DEVICE)[0], 403, "a paired device does not choose")

    def test_a_conversation_moves_to_another_project_without_what_was_accepted_for_the_first(self):
        conversation = call("POST", "/api/v1/conversations", {})[1]["id"]
        self.addCleanup(storage.conv_delete, conversation)
        path = "/api/v1/conversations/" + conversation
        store.write(dict(storage.conv_read(conversation), messages=[{"role": "user", "content": "Bonjour"}]))
        call(
            "PATCH",
            path + "/options",
            {"auto_approve_writes": True, "auto_approve_commands": True, "mode": "technical"},
        )

        def listed():
            found = call("GET", "/api/v1/conversations")[1]["conversations"]
            return next(entry["project"] for entry in found if entry["id"] == conversation)

        self.assertEqual(listed(), "", "no project before its first answer")
        with mock.patch.object(map_jobs, "forget_conversation") as forgotten:
            self.assertEqual(call("PATCH", path, {"project": self.ident})[0], 200)
        forgotten.assert_called_once_with(conversation)
        self.assertEqual(listed(), self.ident)
        self.assertEqual(storage.work_folder_of(storage.conv_read(conversation)).resolve(), Path(self.path).resolve())
        options = call("GET", path + "/options")[1]
        self.assertEqual(
            (options["auto_approve_writes"], options["auto_approve_commands"], options["mode"]),
            (False, False, "technical"),
            "accepted for the folder it left, not for this one",
        )
        self.assertEqual(call("PATCH", path, {"project": "nowhere"})[0], 404)
        for wrong in ("", 3, None):
            self.assertEqual(call("PATCH", path, {"project": wrong})[0], 400, wrong)
        self.assertEqual(listed(), self.ident)

    def test_before_m4_the_settings_wait(self):
        with mock.patch.object(storage, "_memory_in_store", lambda: False):
            status, answer = call("PATCH", "/api/v1/projects/" + self.ident, {"instructions": "x"})
            self.assertEqual((status, answer["error"]["code"]), (409, "projects_not_migrated"))
            self.assertIsNone(self.mine(call("GET", "/api/v1/projects")[1])["instructions"], "null before M-4")


if __name__ == "__main__":
    unittest.main()
