"""One folder per conversation in the working folder: a readable, stable name, found again from the end of the identifier, announced to the model."""

import tempfile
import unittest
from pathlib import Path

import context  # noqa: F401
from lutin import produced_files, core as m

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


if __name__ == "__main__":
    unittest.main()
