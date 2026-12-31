"""One folder per conversation in the working folder: a readable, stable name, found again from the end of the identifier, announced to the model."""

import os
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import context  # noqa: F401
from lutin import change_review, produced_files, core as m

GROUPED = True  # runs with other files in one process: group_runner.py (ADR 0014, stage 5)

_TEMP = Path(tempfile.mkdtemp(prefix="lutin-dosconv-"))


class ConversationFolder(unittest.TestCase):
    def setUp(self):
        self.before = m.ROOT
        m.ROOT = _TEMP.resolve()
        self.addCleanup(setattr, m, "ROOT", self.before)

    def test_readable_name_without_accents_or_special_characters(self):
        name = produced_files._name_folder_conversation("Écrire un résumé : 100 % fiable !", "20261108-abc123def")
        self.assertTrue(name.startswith("ecrire-un-resume-100-fiable-"), name)
        self.assertTrue(name.endswith("123def"), name)
        self.assertEqual(produced_files._name_folder_conversation("", "x9"), "conversation-x9")

    def test_not_created_until_written_then_found_even_if_title_changes(self):
        d = produced_files.folder_of_conversation("abc-123456", "Mon titre")
        self.assertFalse(d.exists())
        produced_files.folder_of_conversation("abc-123456", "Mon titre", creer=True)
        self.assertTrue(d.is_dir())
        self.assertEqual(
            produced_files.folder_of_conversation("abc-123456", "Un tout autre titre"), d
        )  # found again by its identifier
        self.assertNotEqual(
            produced_files.folder_of_conversation("zzz-999999", "Mon titre"), d
        )  # another conversation, another folder

    def test_model_knows_where_to_store(self):
        text = produced_files.instruction_folder({"id": "abc-123456", "titre": "Rapport"})
        self.assertIn("conversations/rapport-123456", text)
        self.assertEqual(produced_files.instruction_folder({}), "")
        self.assertEqual(produced_files.instruction_folder(None), "")


class TheFolderFollowsTheTitle(unittest.TestCase):
    """Renaming a conversation renames its folder, and everything that leads to its files still does."""

    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="lutin-rename-")).resolve()
        before = m.ROOT
        m.ROOT = self.root
        self.addCleanup(setattr, m, "ROOT", before)
        config = mock.patch.object(m, "read_config", dict)
        config.start()
        self.addCleanup(config.stop)
        self.conv = m.conv_new()
        self.conv["titre"] = "Premier titre"
        self.folder = produced_files.folder_of_conversation(self.conv["id"], "Premier titre", creer=True)
        self.page = self.folder / "jeu.html"
        self.page.write_text("<p>un</p>", encoding="utf-8")
        self.old = self.page.relative_to(self.root).as_posix()
        entry = produced_files.entry(self.page)
        produced_files.save([dict(entry, genre="fichier")], self.conv["id"])
        self.conv["messages"] = [
            {"role": "user", "content": "un jeu"},
            {
                "role": "assistant",
                "content": f"Voici [jeu.html]({self.old}).",
                "tool_calls": [{"function": {"name": "ecrire", "arguments": {"chemin": self.old, "contenu": "x"}}}],
            },
            {"role": "tool", "content": f"Écrit : {self.old}", "fichiers_joints": [entry]},
        ]
        self.ident = entry["id"]
        turn = "20300101-101010"
        kept = m.DATA / "sauvegardes" / turn
        (kept / self.old).parent.mkdir(parents=True)
        (kept / self.old).write_text("<p>zéro</p>", encoding="utf-8")
        state = {"avant": True, "apres": m.file_sha(self.page)}
        (kept / "_tour.json").write_text(json.dumps({"fichiers": {self.old: state}}), encoding="utf-8")
        self.conv["annulables"] = [{"id": turn, "fichiers": [self.old], "commandes": [], "date": 1}]
        m.conv_write(self.conv)

    def test_the_folder_and_all_that_names_it(self):
        from lutin import shown_files

        link = shown_files.address(self.conv["id"], self.old)
        m.conv_rename(self.conv["id"], "Mon flipper")
        [folder] = (self.root / "conversations").iterdir()
        self.assertTrue(folder.name.startswith("mon-flipper-"), folder.name)
        self.assertEqual((folder / "jeu.html").read_text(encoding="utf-8"), "<p>un</p>")
        saved = json.dumps(m.conv_read(self.conv["id"]), ensure_ascii=False)
        self.assertNotIn("premier-titre", saved)
        self.assertIn(f"conversations/{folder.name}/jeu.html", saved)
        # the list of the files, the card of the message, the link of the answer (the old one too), a page already open
        [listed] = [f for f in produced_files.entries()["liste"] if f["conversation"] == self.conv["id"]]
        self.assertEqual(Path(listed["chemin"]), folder / "jeu.html")
        self.assertEqual(produced_files.read(self.conv["id"], self.ident)[0], b"<p>un</p>")
        self.assertEqual(produced_files.named_in(self.conv["id"], self.old), folder / "jeu.html")
        self.assertIn(b"<p>un</p>", shown_files.read(link[len("/shown/") :])[0])
        # the model that still has the old path in mind writes in the same folder
        self.assertEqual(m.safe_path(self.old, True), folder / "jeu.html")
        self.assertEqual(len(list((self.root / "conversations").iterdir())), 1)

    def test_a_request_is_still_undone(self):
        m.conv_rename(self.conv["id"], "Mon flipper")
        [change] = change_review.turn_review(self.conv["id"])["fichiers"]
        self.assertIn("/mon-flipper-", change["chemin"])
        self.assertIn("zéro", change["diff"])
        self.assertEqual(change_review.undo_turn(self.conv["id"])["retablis"], [change["chemin"]])
        [folder] = (self.root / "conversations").iterdir()
        self.assertEqual((folder / "jeu.html").read_text(encoding="utf-8"), "<p>zéro</p>")

    def test_a_folder_in_use_keeps_its_name_and_the_title_changes(self):
        with mock.patch.object(produced_files.config, "replace_retrying", side_effect=PermissionError("in use")):
            self.assertEqual(m.conv_rename(self.conv["id"], "Autre")["titre"], "Autre")
        self.assertTrue(self.page.is_file())
        self.assertEqual(produced_files.read(self.conv["id"], self.ident)[0], b"<p>un</p>")

    def test_a_folder_held_for_a_moment_still_takes_its_name(self):
        """An antivirus or an indexer reads a file just written: the folder kept its old name for good."""
        real, refused = os.replace, []

        def replace(before, after):
            if Path(before).is_dir() and len(refused) < 3:
                refused.append(before)
                raise PermissionError("held")
            real(before, after)

        with mock.patch("os.replace", replace):
            m.conv_rename(self.conv["id"], "Autre")
        self.assertEqual(len(refused), 3)
        [folder] = (self.root / "conversations").iterdir()
        self.assertTrue(folder.name.startswith("autre-"), folder.name)

    def test_a_link_that_leaves_the_project_is_not_followed(self):
        outside = Path(tempfile.mkdtemp(prefix="lutin-out-")).resolve()
        (outside / "secret.txt").write_text("s", encoding="utf-8")
        try:
            (self.root / "conversations" / "piege-ab12cd").symlink_to(outside, target_is_directory=True)
        except OSError:
            self.skipTest("this account may not make links")
        with self.assertRaises(m.ToolError):
            m.safe_path("conversations/autre-ab12cd/secret.txt")
        with self.assertRaises(ValueError):
            produced_files.named_in(self.conv["id"], "conversations/autre-ab12cd/secret.txt")


if __name__ == "__main__":
    unittest.main()
