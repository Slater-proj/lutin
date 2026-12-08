"""The prompt library in `/api/v1`: prompts saved under a name and called with a slash in the Chat (`/recap text`). They are text files of
the data folder; `/project-commands` lists them with the commands of a Claude project and gives their text the same way, so the Chat needs
nothing else to run them.

Hermetic: the temporary data folder and the real server of tests/test_api_v1.py; no engine is started."""

import unittest

import test_api_v1 as V  # its temporary folders, its server and its callers (imported as a module: its tests do not run here)

from lutin import prompt_library

A = V.A


def setUpModule():
    V.setUpModule()


def save(name, text, who=None):
    return V.call("PUT", "/api/v1/prompts/" + name, who or V.OWNER, {"text": text})


class Prompts(unittest.TestCase):
    def tearDown(self):
        for entry in prompt_library.listing():
            prompt_library.delete(entry["name"])

    def test_a_prompt_is_saved_listed_called_replaced_and_deleted(self):
        status, answer = save("recap", "Résume ce texte en 5 points :\n$ARGUMENTS")
        self.assertEqual((status, answer), (200, {"name": "recap", "created": True}))
        status, answer = save("recap", "Résume en 3 points : $ARGUMENTS")
        self.assertEqual((status, answer["created"]), (200, False), "saving again replaces")
        status, listed = V.call("GET", "/api/v1/prompts", V.DEVICE)
        self.assertEqual(status, 200, listed)
        self.assertEqual(
            listed["prompts"],
            [
                {
                    "name": "recap",
                    "description": "Résume en 3 points : $ARGUMENTS",
                    "text": "Résume en 3 points : $ARGUMENTS",
                }
            ],
        )
        status, called = V.call("GET", "/api/v1/project-commands/recap?args=le%20budget%202027", V.DEVICE)
        self.assertEqual((status, called["text"]), (200, "Résume en 3 points : le budget 2027"))
        status, answer = V.call("DELETE", "/api/v1/prompts/recap", V.OWNER)
        self.assertEqual(status, 200, answer)
        self.assertEqual(V.call("GET", "/api/v1/prompts", V.DEVICE)[1]["prompts"], [])
        self.assertEqual(V.call("GET", "/api/v1/project-commands/recap", V.DEVICE)[0], 404)
        self.assertEqual(V.call("DELETE", "/api/v1/prompts/recap", V.OWNER)[0], 404)

    def test_the_arguments_fill_dollar_one_and_the_rest(self):
        save("trad", "Traduis en $1 : $ARGUMENTS")
        _, called = V.call("GET", "/api/v1/project-commands/trad?args=anglais%20bonjour", V.DEVICE)
        self.assertEqual(called["text"], "Traduis en anglais : anglais bonjour")
        self.assertEqual(V.call("GET", "/api/v1/project-commands/trad", V.DEVICE)[1]["text"], "Traduis en  : ")

    def test_the_chat_lists_them_with_the_commands_of_the_project(self):
        save("recap", "Résume.\nSuite.")
        status, answer = V.call("GET", "/api/v1/project-commands", V.DEVICE)
        self.assertEqual(status, 200, answer)
        self.assertIn({"name": "recap", "description": "Résume."}, answer["commands"])

    def test_a_bad_request_is_refused_and_writes_nothing(self):
        for name in ("Recap%20Final", "-x", "a" * 41, "a.b", "..", "con/fig"):
            status, answer = save(name, "texte")
            self.assertIn(status, (400, 404), name)
        for body in (
            {},
            {"text": ""},
            {"text": "   "},
            {"text": 5},
            {"text": "x" * (prompt_library.MAX_TEXT + 1)},
            {"text": "a", "extra": 1},
        ):
            status, answer = V.call("PUT", "/api/v1/prompts/ok", V.OWNER, body)
            self.assertEqual((status, answer["error"]["code"]), (400, "invalid_request"), body)
        self.assertEqual(V.call("GET", "/api/v1/prompts", V.DEVICE)[1]["prompts"], [])

    def test_a_name_is_lower_cased_so_that_the_slash_finds_it(self):
        status, answer = save("Recap", "Résume.")
        self.assertEqual((status, answer["name"]), (200, "recap"))

    def test_the_number_of_prompts_is_bounded(self):
        for number in range(prompt_library.MAX_PROMPTS):
            prompt_library.write("p%d" % number, "x")
        status, answer = save("one-more", "x")
        self.assertEqual((status, answer["error"]["code"]), (400, "invalid_request"))
        status, answer = save("p0", "replaced")
        self.assertEqual(status, 200, "replacing one is still allowed")

    def test_only_this_machines_owner_writes_a_prompt_a_paired_device_reads(self):
        status, answer = save("recap", "Résume.", V.DEVICE)
        self.assertEqual(status, 403, answer)
        save("recap", "Résume.")
        self.assertEqual(V.call("DELETE", "/api/v1/prompts/recap", V.DEVICE)[0], 403)
        self.assertEqual(V.call("GET", "/api/v1/prompts", V.DEVICE)[0], 200)

    def test_a_command_of_the_claude_project_keeps_its_name(self):
        from unittest import mock

        from lutin import claude_project

        save("review", "Mon prompt à moi.")
        found = {"commandes": [{"nom": "review", "description": "Revue du projet", "chemin": "review.md"}]}
        with mock.patch.object(claude_project, "detect", return_value=found):
            _, answer = V.call("GET", "/api/v1/project-commands", V.DEVICE)
        names = [entry["name"] for entry in answer["commands"]]
        self.assertEqual(names.count("review"), 1, "one entry per name: the project's")
        self.assertEqual(next(e for e in answer["commands"] if e["name"] == "review")["description"], "Revue du projet")

    def test_the_backup_keeps_the_prompts_and_a_restore_accepts_them(self):
        import io
        import zipfile

        from lutin import backup

        save("recap", "Résume : $ARGUMENTS")
        buffer = io.BytesIO()
        backup.export({"donnees": str(A.DATA)}, buffer)
        with zipfile.ZipFile(buffer) as archive:
            self.assertIn("donnees/prompts/recap.json", archive.namelist())
        self.assertTrue(backup._valid_name("donnees/prompts/recap.json"))
        self.assertFalse(backup._valid_name("donnees/prompts/../x.json"))

    def test_a_damaged_file_in_the_folder_is_not_a_prompt(self):
        save("recap", "Résume.")
        (prompt_library._folder() / "broken.json").write_bytes(b"{not json")
        (prompt_library._folder() / "empty.json").write_bytes(b'{"text": "  "}')
        self.assertEqual([p["name"] for p in prompt_library.listing()], ["recap"])
        self.assertEqual(V.call("GET", "/api/v1/project-commands/broken", V.DEVICE)[0], 404)

    def test_the_routes_declare_their_right(self):
        from lutin.api_v1 import routing

        rights = {(r.method, r.template): r.right for r in routing.ROUTES}
        self.assertEqual(rights[("GET", "/prompts")], routing.SESSION)
        self.assertEqual(rights[("PUT", "/prompts/{name}")], routing.CONFIGURATOR)
        self.assertEqual(rights[("DELETE", "/prompts/{name}")], routing.CONFIGURATOR)


if __name__ == "__main__":
    unittest.main()
