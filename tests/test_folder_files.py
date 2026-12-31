"""The files of a project's folder, for the person: listed, found, changed, renamed, sent to the trash; never one outside the folder,
nor one that may hold a key."""

import tempfile
import unittest
from pathlib import Path
from unittest import mock

import context  # noqa: F401
from lutin import core as m, folder_files, produced_files, shown_files
from lutin.folder_files import FolderFileError

GROUPED = True  # runs with other files in one process: group_runner.py (ADR 0014, stage 5)


class TheFilesOfAProject(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="lutin-files-")).resolve()
        for name, text in {
            "index.html": "<p>un</p>\n",
            "notes/Idées.md": "# Idées\r\nune\r\n",
            "notes/b.txt": "b",
            ".env": "SECRET=1",
            "node_modules/x/index.js": "x",
            "photo.png": "not text",
        }.items():
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(text.encode("utf-8"))
        places = {"travaux": [{"id": "jeu", "nom": "Jeu", "chemin": str(self.root)}], "travail_actif": "jeu"}
        config = {"emplacements": places}
        patched = mock.patch.object(m, "read_config", lambda: config)
        patched.start()
        self.addCleanup(patched.stop)
        before = m.ROOT
        m.ROOT = self.root
        self.addCleanup(setattr, m, "ROOT", before)

    def refused(self, code, function, *args):
        with self.assertRaises(FolderFileError) as raised:
            function(*args)
        self.assertEqual(raised.exception.code, code, str(raised.exception))

    def test_a_folder_shows_its_folders_and_its_files_without_the_technical_ones(self):
        seen = folder_files.listing("jeu")
        self.assertEqual([f["path"] for f in seen["folders"]], ["notes"])
        self.assertEqual([f["name"] for f in seen["files"]], [".env", "index.html", "photo.png"])
        self.assertEqual([f["text"] for f in seen["files"]], [True, True, False])
        self.assertEqual([f["keys"] for f in seen["files"]], [True, False, False])
        inside = folder_files.listing("jeu", "notes")
        self.assertEqual((inside["path"], len(inside["files"])), ("notes", 2))

    def test_files_are_found_by_their_name_in_the_folders_below(self):
        self.assertEqual(
            [f["path"] for f in folder_files.listing("jeu", query="idées MD")["files"]], ["notes/Idées.md"]
        )
        self.assertEqual([f["path"] for f in folder_files.listing("jeu", query="index")["files"]], ["index.html"])

    def test_nothing_outside_the_folder_nor_of_an_unknown_project(self):
        (self.root / "module/.git/hooks").mkdir(parents=True)
        (self.root / "module/.git/hooks/pre-commit").write_text("echo", encoding="utf-8")
        self.refused("path_refused", folder_files.text_of, "jeu", "module/.git/hooks/pre-commit")
        for asked in ("..", "../x", str(self.root.parent), ".git", "module/.git"):
            with self.subTest(asked=asked), self.assertRaises(FolderFileError):
                folder_files.listing("jeu", asked)
        self.refused("path_refused", folder_files.text_of, "jeu", "../secret.txt")
        self.refused("not_found", folder_files.listing, "autre")

    def test_a_file_that_may_hold_a_key_is_neither_read_nor_changed(self):
        self.refused("path_refused", folder_files.text_of, "jeu", ".env")
        self.refused("path_refused", folder_files.delete, "jeu", ".env")
        self.refused("path_refused", folder_files.rename, "jeu", ".env", "env.txt")
        self.refused("path_refused", folder_files.to_show, "jeu", ".env")
        self.refused("path_refused", folder_files.rename, "jeu", "index.html", "../index.html")

    def test_a_text_is_changed_and_keeps_its_line_ends(self):
        read = folder_files.text_of("jeu", "notes/Idées.md")
        done = folder_files.write("jeu", "notes/Idées.md", "# Idées\ndeux\n", read["stamp"])
        self.assertEqual((self.root / "notes/Idées.md").read_bytes().decode("utf-8"), "# Idées\r\ndeux\r\n")
        self.assertEqual(folder_files.text_of("jeu", "notes/Idées.md")["stamp"], done["stamp"])
        self.assertEqual(sorted(p.name for p in (self.root / "notes").iterdir()), ["Idées.md", "b.txt"])

    def test_a_file_changed_elsewhere_is_not_written_over(self):
        read = folder_files.text_of("jeu", "index.html")
        (self.root / "index.html").write_text("ailleurs", encoding="utf-8")
        self.refused("changed", folder_files.write, "jeu", "index.html", "ici", read["stamp"])
        self.assertEqual((self.root / "index.html").read_text(encoding="utf-8"), "ailleurs")

    def test_what_is_not_text_is_not_changed_here(self):
        (self.root / "data.txt").write_bytes(b"a\0b")
        self.refused("not_text", folder_files.text_of, "jeu", "data.txt")

    def test_a_file_takes_another_name_never_the_one_of_another(self):
        self.assertEqual(folder_files.rename("jeu", "notes/b.txt", "c.txt")["path"], "notes/c.txt")
        self.assertEqual(folder_files.rename("jeu", "notes/c.txt", "C.txt")["name"], "C.txt")
        self.assertIn("C.txt", [p.name for p in (self.root / "notes").iterdir()])
        self.refused("exists", folder_files.rename, "jeu", "notes/C.txt", "Idées.md")
        for name in ("", "a/b", "a:b", "..", "fin.", "nul.txt"):
            with self.subTest(name=name), self.assertRaises(FolderFileError):
                folder_files.rename("jeu", "notes/C.txt", name)

    def test_the_card_of_the_conversation_follows_the_new_name(self):
        conv = m.conv_new()
        item = produced_files.entry(self.root / "index.html")
        conv["messages"] = [{"role": "assistant", "content": "fait", "fichiers_joints": [item]}]
        m.conv_write(conv)
        produced_files.save([item], conv["id"])
        folder_files.rename("jeu", "index.html", "jeu.html")
        self.assertEqual(produced_files.read(conv["id"], item["id"])[2], "jeu.html")
        with mock.patch.dict(m.ACTIVE_TURNS, {conv["id"]: object()}):
            self.refused("path_refused", folder_files.rename, "jeu", "jeu.html", "autre.html")
            self.refused("path_refused", folder_files.delete, "jeu", "jeu.html")

    def test_the_files_a_conversation_wrote_outside_its_folder(self):
        conv = m.conv_new()
        conv["titre"] = "Un flipper"
        m.conv_write(conv)
        inside = self.root / produced_files.place_of(conv)["path"] / "dedans.txt"
        inside.parent.mkdir(parents=True)
        inside.write_text("x", encoding="utf-8")
        produced_files.save([produced_files.entry(self.root / "index.html"), produced_files.entry(inside)], conv["id"])
        self.assertEqual([f["path"] for f in folder_files.written_by("jeu", conv["id"])["files"]], ["index.html"])

    def test_a_deleted_file_comes_back_from_the_trash(self):
        kept = folder_files.delete("jeu", "index.html")
        self.assertFalse((self.root / "index.html").exists())
        self.refused("not_found", folder_files.restore, "jeu", "t-000000000000")
        folder_files.restore("jeu", kept["id"])
        self.assertEqual((self.root / "index.html").read_text(encoding="utf-8"), "<p>un</p>\n")

    def test_the_rules_of_a_project_are_changed_in_the_settings_only(self):
        (self.root / ".lutin").mkdir()
        (self.root / ".lutin/rules.json").write_text("{}", encoding="utf-8")
        read = folder_files.text_of("jeu", ".lutin/rules.json")
        self.refused("path_refused", folder_files.write, "jeu", ".lutin/rules.json", "[]", read["stamp"])

    def test_a_file_opens_with_its_application_and_a_folder_in_the_explorer(self):
        with mock.patch.object(produced_files, "launch") as launched:
            self.assertEqual(folder_files.open_here("jeu", "index.html"), "file")
            self.assertEqual(folder_files.open_here("jeu", "index.html", True), "folder")
            self.assertEqual(folder_files.open_here("jeu", "notes"), "folder")
        self.assertEqual(
            [call.args[0].name for call in launched.call_args_list], ["index.html", self.root.name, "notes"]
        )

    def test_the_browser_shows_a_file_of_the_project(self):
        self.assertRegex(shown_files.address("@jeu", "index.html"), r"^/shown/[\w-]{20,}/index\.html$")
        with self.assertRaises(ValueError):
            shown_files.address("@jeu", ".env")

    def test_a_conversation_knows_its_folder_in_the_project(self):
        conv = m.conv_new()
        conv["titre"] = "Un flipper"
        place = produced_files.place_of(conv)
        self.assertEqual((place["project"], place["exists"]), ("jeu", False))
        self.assertTrue(place["path"].startswith("conversations/un-flipper-"))

    def test_only_the_folder_of_a_conversation_is_looked_for_under_another_name(self):
        base = self.root / "conversations"
        for name in ("side-list", "un-flipper-ab12cd"):
            (base / name).mkdir(parents=True)
        self.assertEqual(
            produced_files.moved(base / "chat-list/a.ts"), base / "chat-list/a.ts", "a folder of the project"
        )
        self.assertEqual(produced_files.moved(base / "page-ab12cd/a.html"), base / "un-flipper-ab12cd/a.html")


if __name__ == "__main__":
    unittest.main()
