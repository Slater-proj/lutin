"""What the recall keeps from one start to the next (3.0, M-11): `recall_cache`.

What is fixed here: after a restart the index is the very same and nothing is cut again; a source that changed, or that
another version of the program cut, is; a deleted conversation or document leaves the file, its words too; a file that is
damaged, locked or cannot be created never stops a recall; the data of the person (`lutin.db`) is not touched.

Hermetic: the folders of tests/test_project_meaning.py."""

import contextlib
import sqlite3
import unittest
from unittest import mock

import test_recall_meaning as R  # imported as a module: its tests do not run here

from lutin import recall, recall_cache, storage, store

A = R.A


class Cache(R.Base):
    def setUp(self):
        super().setUp()
        self.write(
            "docs/garden.md", "# The well\n\nThe pump of the well is oiled in April, before the garden wakes up.\n"
        )
        self.talk(R.PAST, ("user", "When is the pump of the well oiled? I forgot what we said about it."))
        self.talk(R.ASKS, ("assistant", "The greenhouse is heated from November on, as the thermometer asks."))

    def restart(self):
        self.forget_index()
        recall.RECALL.update({"morceaux": [], "erreurs": []})

    def cut(self):
        """The sources cut again by the next recall."""
        with mock.patch.object(recall, "file_chunks", wraps=recall.file_chunks) as cutter:
            recall.index_recall()
        return sorted(str(call.args[0]).replace("\\", "/").rsplit("/", 1)[-1] for call in cutter.call_args_list)

    def everything(self):
        state = recall.RECALL
        return (list(state["morceaux"]), dict(state["df"]), state["moyenne"], state["erreurs"])

    def rows(self):
        with contextlib.closing(sqlite3.connect(recall_cache.path())) as connection:
            return sorted(
                source.replace("\\", "/").rsplit("/", 1)[-1]
                for (source,) in connection.execute("SELECT source FROM pieces")
            )

    ALL = ("conversation:" + R.ASKS, "conversation:" + R.PAST, "garden.md")

    def test_after_a_restart_the_index_is_the_same_and_nothing_is_cut(self):
        self.assertEqual(self.cut(), sorted(self.ALL))
        first = self.everything()
        passages = recall.recall_passages("pump of the well", 5)
        self.restart()
        self.assertEqual(self.cut(), [])
        self.assertEqual(self.everything(), first)
        self.assertEqual(recall.recall_passages("pump of the well", 5), passages)
        self.assertEqual(len(passages), 2)

    def test_only_what_changed_is_cut_again(self):
        self.cut()
        self.restart()
        store.write({**store.read(R.PAST), "maj": "2026-12-21T10:00:00.000"})
        self.write("docs/garden.md", "# The well\n\nThe pump is now oiled in May, and the well is covered in winter.\n")
        self.assertEqual(self.cut(), ["conversation:" + R.PAST, "garden.md"])
        self.restart()
        self.assertEqual(self.cut(), [])
        self.assertIn("in May", recall.recall_passages("pump oiled", 1)[0]["m"]["texte"])

    def test_a_conversation_rewritten_under_the_same_date_is_cut_again(self):
        self.cut()
        self.restart()
        self.talk(R.PAST, ("user", "When is the pump of the well painted? I forgot what we said about it."))
        self.assertEqual(self.cut(), ["conversation:" + R.PAST])

    def test_another_version_of_the_program_cuts_again(self):
        self.cut()
        self.restart()
        with mock.patch.object(recall_cache, "FORMAT", 0):
            self.assertEqual(self.cut(), sorted(self.ALL))

    def test_a_document_is_named_after_the_folder_it_is_read_from(self):
        self.cut()
        self.restart()
        other = (self.main / "docs").resolve()
        with mock.patch.object(A, "ROOT", other), mock.patch.object(recall, "DOCUMENT_FOLDERS", (".",)):
            self.assertEqual(self.cut(), ["garden.md"], "the conversations serve again, not the document")
        self.assertEqual(self.rows(), sorted([*self.ALL, "garden.md"]))

    def test_a_deleted_conversation_leaves_no_word_in_the_file(self):
        self.cut()
        storage.conv_delete(R.PAST)
        self.assertEqual(self.rows(), ["conversation:" + R.ASKS, "garden.md"])
        # the rows are compressed: what is looked for in the file is the row itself
        kept = recall_cache._packed([{"tf": {}, "texte": "secret " * 9}])
        with contextlib.closing(recall_cache._open()) as connection:
            connection.execute("INSERT INTO pieces VALUES ('', 'conversation:x', '', '', ?)", (kept,))
        self.assertIn(kept, recall_cache.path().read_bytes())
        recall_cache.forget_conversation("x")
        self.assertNotIn(kept, recall_cache.path().read_bytes())

    def test_what_is_gone_leaves_at_the_next_recall(self):
        self.cut()
        (self.main / "docs/garden.md").unlink()
        store.delete(R.PAST)  # behind the back of `storage.conv_delete`
        recall.index_recall()
        self.assertEqual(self.rows(), ["conversation:" + R.ASKS])

    def test_a_damaged_file_is_made_again(self):
        self.cut()
        recall_cache.path().write_bytes(b"not a database" * 100)
        self.restart()
        self.assertEqual(self.cut(), sorted(self.ALL))
        self.restart()
        self.cut()
        self.restart()
        self.assertEqual(self.cut(), [])

    def test_a_damaged_row_is_cut_again(self):
        self.cut()
        with contextlib.closing(recall_cache._open()) as connection:
            connection.execute("UPDATE pieces SET content = x'00' WHERE source LIKE '%garden.md'")
        self.restart()
        self.assertEqual(self.cut(), ["garden.md"])

    def test_a_file_that_cannot_be_used_does_not_stop_the_recall(self):
        for error in (sqlite3.OperationalError("database is locked"), OSError("no room")):
            with self.subTest(error=error), mock.patch.object(recall_cache, "_open", side_effect=error):
                self.restart()
                self.assertEqual(self.cut(), sorted(self.ALL))
                self.assertEqual(len(recall.recall_passages("pump of the well", 5)), 2)
                storage.conv_delete("0000000c")

    def test_a_locked_file_is_not_removed(self):
        self.cut()
        with mock.patch.object(recall_cache, "_open", side_effect=sqlite3.OperationalError("database is locked")):
            recall_cache.forget_conversation("x")
        self.assertEqual(self.rows(), sorted(self.ALL))

    def test_a_document_that_does_not_read_is_tried_again(self):
        self.write("docs/broken.pdf", "not a PDF")
        self.assertIn("broken.pdf", self.cut())
        self.restart()
        self.assertEqual(self.cut(), ["broken.pdf"])
        self.assertEqual(len(recall.RECALL["erreurs"]), 1)


if __name__ == "__main__":
    unittest.main()
