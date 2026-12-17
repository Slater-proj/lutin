"""GET /api/v1/sources: the exact passage a chip of the chat opens (2.2 step 6.2, plan §3.8).

On the real server of tests/test_api_v1_turns.py, with the conversations and files of tests/test_source_reading.py: the text is the one the tool
`lire_source` returns (a range of messages, a part, a file as it is now with its warning), masked, and a file is read through the guard of the
file tools, in the main folder of the project of the conversation that cites it. What is not a source is refused before anything is read.
"""

import shutil
import tempfile
import unittest
import urllib.parse
from pathlib import Path

import test_source_reading as R  # its conversations, files and server (imported as a module: its tests do not run here)

from lutin import store  # noqa: E402

A, api, KEY = R.A, R.api, R.KEY


def read(ident, **query):
    return api("GET", "/api/v1/sources?" + urllib.parse.urlencode({"id": ident, **query}))


class Conversations(R.Base):
    def test_the_exact_messages_of_a_conversation(self):
        status, body = read("conv:0000src1", **{"from": 0, "to": 1})
        self.assertEqual(status, 200, body)
        self.assertEqual(body["id"], "conv:0000src1")
        self.assertIn("#0 Personne : Règle la pompe à 3 bars", body["text"])
        self.assertIn("#1 Lutin : La pompe est réglée à 3 bars.", body["text"])
        self.assertNotIn("#3", body["text"], "only the range asked for")
        status, whole = read("conv:0000src1")
        self.assertIn("#3 Lutin : C'est noté.", whole["text"])
        self.assertIn("(projet : ", whole["text"], "the project is named, as the tool says it")

    def test_a_part_of_a_conversation(self):
        status, body = read("part:0000src1:0")
        self.assertEqual(status, 200, body)
        self.assertIn("#0 Personne : Règle la pompe", body["text"])
        status, body = read("part:0000src1:9")
        self.assertEqual((status, body["error"]["code"]), (404, "not_found"))

    def test_a_secret_of_an_older_conversation_is_masked(self):
        self.saved("0000src2", self.project, [{"role": "user", "content": "la clé est " + KEY}])
        status, body = read("conv:0000src2")
        self.assertEqual(status, 200, body)
        self.assertNotIn(KEY, body["text"])
        self.assertIn("clé masquée", body["text"])

    def test_what_is_gone_is_not_found(self):
        status, body = read("conv:0000gone")
        self.assertEqual((status, body["error"]["code"]), (404, "not_found"))
        status, body = read("conv:0000src1", conversation="0000nope")
        self.assertEqual((status, body["error"]["code"]), (404, "not_found"), "the conversation that cites it")

    def test_a_temporary_chat_opens_the_sources_it_cites(self):
        status, temporary = api("POST", "/api/v1/conversations", {"temporary": True})
        self.assertEqual(status, 201, temporary)
        self.addCleanup(api, "DELETE", "/api/v1/conversations/" + temporary["id"])
        status, body = read("conv:0000src1", conversation=temporary["id"])
        self.assertEqual(status, 200, body)
        self.assertIn("Règle la pompe", body["text"])


class Refusals(R.Base):
    def test_what_is_not_a_source_is_refused_before_reading(self):
        for ident in ("", "topic:3", "project:principal", "conv:", "nimporte", "file:" + "a" * 1000):
            with self.subTest(ident=ident[:20]):
                status, body = read(ident)
                self.assertEqual((status, body["error"]["code"]), (400, "invalid_request"), body)
        status, body = api("GET", "/api/v1/sources")
        self.assertEqual((status, body["error"]["code"]), (400, "invalid_request"))

    def test_a_file_the_file_tools_refuse(self):
        outside = R.T.PROJET.parent / "dehors-source.txt"
        outside.write_text("secret du voisin", encoding="utf-8")
        self.addCleanup(outside.unlink)
        for ident in ("file:../dehors-source.txt", "file:" + str(outside), "file:.git/config"):
            with self.subTest(ident=ident):
                status, body = read(ident, conversation=self.conversation)
                self.assertEqual((status, body["error"]["code"]), (403, "path_refused"), body)
                self.assertNotIn("secret du voisin", str(body))


class Files(R.Base):
    def test_a_file_as_it_is_now_with_its_warning(self):
        self.file("notes/pompe.md", "ligne un\nla pompe à 4 bars\n", indexed_text="ligne un\nla pompe à 3 bars\n")
        status, body = read("file:notes/pompe.md", conversation=self.conversation)
        self.assertEqual(status, 200, body)
        self.assertTrue(body["text"].startswith("⚠ Ce fichier a changé depuis que la carte l'a lu"), body["text"])
        self.assertIn("2\tla pompe à 4 bars", body["text"])
        status, body = read("file:notes/pompe.md", conversation=self.conversation, **{"from": 1, "to": 1})
        self.assertIn("1\tligne un", body["text"])
        self.assertNotIn("2\t", body["text"])

    def test_a_secret_in_a_file_is_masked(self):
        self.file("config.txt", "token = " + KEY + "\n")
        status, body = read("file:config.txt", conversation=self.conversation)
        self.assertEqual(status, 200, body)
        self.assertNotIn(KEY, body["text"])

    def test_a_file_is_read_in_the_main_folder_of_the_project_of_the_conversation(self):
        folder = Path(tempfile.mkdtemp(prefix="lutin-source-folder-"))
        self.addCleanup(shutil.rmtree, folder, True)
        (folder / "plan.md").write_text("étape un\nétape deux\n", encoding="utf-8")
        with store.LOCK:
            store.connection().execute(
                "INSERT OR REPLACE INTO project_folders (project, path, main) VALUES ('autre', ?, 1)", (str(folder),)
            )
        self.addCleanup(self.forget_folder)
        self.saved("0000src9", "autre", [{"role": "user", "content": "Lis le plan"}])
        status, body = read("file:plan.md", conversation="0000src9")
        self.assertEqual(status, 200, body)
        self.assertIn("2\tétape deux", body["text"])
        status, body = read("file:plan.md", conversation=self.conversation)
        self.assertEqual(status, 404, "another project: its own folder, where the file is not")
        status, body = read("file:../" + R.T.PROJET.name + "/config.txt", conversation="0000src9")
        self.assertEqual((status, body["error"]["code"]), (403, "path_refused"), "never outside the project's folder")

    def forget_folder(self):
        with store.LOCK:
            store.connection().execute("DELETE FROM project_folders WHERE project = 'autre'")


if __name__ == "__main__":
    unittest.main()
