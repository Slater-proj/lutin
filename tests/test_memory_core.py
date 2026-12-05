"""P-4, a small memory core always read and an index (MEMORY-012, ADR 0023).

What is fixed here: the memory read at every request is bounded by the window (5%, between 600 and 6,000 characters);
with 10,000 notes only the core and an index line are read (scenario S4-3); the most important notes come first, then the
most recent; the person's own head of MEMOIRE.md stays, cut with a marker when too long; « rappeler » reaches the notes the
core leaves out, the user's and those of the current project only; before M-4 the 1.x reading keeps the same bound.
"""

import unittest
from unittest import mock

import test_projects as P  # its temporary data folder with M-4 done (imported as a module: its tests do not run here)

from lutin import memory_core, memory_store, recall, storage, store  # noqa: E402

A = P.A


def fill(count, scope="user", project="", text="Note numéro {}"):
    """`count` notes written straight in the store, in one transaction (as M-4 imports them)."""
    connection = store.connection()
    with store.LOCK:
        connection.execute("BEGIN IMMEDIATE")
        for i in range(count):
            when = f"2026-01-01T00:00:00+{i:05d}"  # one apart, in the order of writing
            fields = {
                "scope": scope,
                "project": project,
                "kind": "fact",
                "text": text.format(i),
                "status": "active",
                "importance": 0,
                "created": when,
                "updated": when,
            }
            memory_store.insert(connection, fields, "user", "test", "", when)
        connection.execute("COMMIT")


class Core(P.Base):
    def test_the_budget_follows_the_window(self):
        self.assertEqual(memory_core.budget(0), memory_core.MAXIMUM, "unknown window: the 1.x budget")
        self.assertEqual(memory_core.budget(2048), 600, "never less than the minimum")
        self.assertEqual(memory_core.budget(8192), 1228)
        self.assertEqual(memory_core.budget(262144), memory_core.MAXIMUM, "never more than the maximum")

    def test_with_ten_thousand_notes_only_the_core_and_the_index_are_read(self):
        fill(10_000)
        for window in (2048, 4096, 8192, 32768, 0):
            block = memory_core.user_block(storage.read_memory("MEMOIRE.md"), window)
            self.assertLessEqual(len(block), memory_core.budget(window) + 80, window)
            self.assertIn("10000 notes en tout", block, window)
            self.assertIn("Note numéro 9999", block, "the most recent is read")
            self.assertNotIn("Note numéro 0\n", block)

    def test_an_important_note_comes_before_the_recent_ones(self):
        fill(500)
        connection = store.connection()
        with store.LOCK:
            connection.execute("UPDATE memories SET importance = 3 WHERE text = 'Note numéro 0'")
        block = memory_core.user_block(storage.read_memory("MEMOIRE.md"), 4096)
        self.assertIn("Note numéro 0\n", block)
        numbers = [int(line.rsplit(" ", 1)[1]) for line in block.splitlines() if "Note numéro" in line]
        self.assertEqual(numbers[0], 0)
        self.assertEqual(
            numbers, sorted(numbers), "shown in their order of writing: the same text while nothing changes"
        )

    def test_the_persons_head_stays_and_says_when_it_is_cut(self):
        head = "# Mémoire\n\nDécision : jamais de push le vendredi.\n" + "Détail. " * 600 + "\n"
        (self.data / "memoire" / "MEMOIRE.md").write_text(head, encoding="utf-8")
        fill(50)
        block = memory_core.user_block(storage.read_memory("MEMOIRE.md"), 8192)
        self.assertIn("jamais de push le vendredi", block)
        self.assertIn("caractères non relus", block, "never cut in silence")
        self.assertIn("Note numéro 49", block, "the notes keep their share")
        self.assertLessEqual(len(block), memory_core.budget(8192) + 80)

    def test_a_project_has_its_own_core(self):
        self.add_site()
        fill(300, scope="project", project="site", text="Le site {}")
        block = memory_core.project_block("site", 4096)
        self.assertIn("Le site 299", block)
        self.assertIn("300 notes en tout", block)
        self.assertLessEqual(len(block), memory_core.budget(4096) // 2 + 120)
        self.assertEqual(memory_core.project_block("principal", 4096), "")
        self.assertEqual(memory_core.project_block("", 4096), "")

    def test_the_system_message_reads_the_core_not_the_whole_memory(self):
        from lutin.agent import prompts

        fill(10_000)
        system = prompts.system_instructions({"mode": "technique", "num_ctx": 4096})
        self.assertIn("10000 notes en tout", system)
        self.assertEqual(system.count("Note numéro"), memory_core.user_block("", 4096).count("Note numéro"))
        self.add_site()
        fill(3, scope="project", project="site", text="Le site {}")
        in_project = prompts.system_instructions({"mode": "technique", "num_ctx": 4096, "_project": "site"})
        self.assertIn("Le site 2", in_project, "a project's conversation reads its notes")
        self.assertNotIn("Le site", system, "the others do not")

    def test_before_m4_the_reading_of_1x_keeps_the_bound(self):
        notes = "# Mémoire\n\n## Notes de l'assistant\n" + "".join(f"- 2026-01-01 : note {i}\n" for i in range(400))
        with mock.patch.object(storage, "_memory_in_store", lambda: False):
            block = memory_core.user_block(notes, 4096)
        self.assertLessEqual(len(block), memory_core.budget(4096))
        self.assertIn("note 399", block)


class Recall(P.Base):
    def test_rappeler_reaches_the_notes_the_core_leaves_out(self):
        fill(200)
        fill(1, text="La clé du garage est chez la voisine {}")
        self.add_site()
        fill(1, scope="project", project="site", text="Le site se publie avec Hugo {}")
        store.write({"id": "0000000d", "titre": "x", "maj": "", "travail": "site", "messages": []})
        store.write({"id": "0000000e", "titre": "y", "maj": "", "travail": "principal", "messages": []})
        with mock.patch.object(recall, "recall_passages", lambda *a, **k: []):
            found = recall.recall_tool("garage voisine", 5, "0000000e")
            self.assertIn("La clé du garage est chez la voisine", found)
            self.assertIn(
                "Hugo", recall.recall_tool("Hugo publie", 5, "0000000d"), "the project's note, in its project"
            )
            self.assertNotIn("Hugo", recall.recall_tool("Hugo publie", 5, "0000000e"), "not in another project")
            old = recall.recall_tool("numéro 3", 5, "0000000e")
        self.assertIn("Note numéro 3", old, "an old note, not in the core, is found")


if __name__ == "__main__":
    unittest.main()
