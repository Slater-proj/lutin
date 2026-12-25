"""P-2, durable memory in the store (ADR 0023): one module writes it, every change is a version, restore, real deletion,
and MEMOIRE.md stays current as an export so that 1.x still reads the notes.

What is fixed here: add, change, forget and restore each write one version and the history is complete; a secret is
refused and nothing is written; a real deletion leaves no trace after VACUUM; the word index can be rebuilt and finds the
same; after M-4 the notes of the page, the tool and the editor go through this module, MEMOIRE.md keeps its free head and
lists the current notes; before M-4 nothing changes (1.x behaviour); nothing else in the code writes these tables.
"""

import random
import re
import shutil
import string
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

# Before `test_engine` starts its threads: when the import path changes, coverage forgets every module that appears while it
# looks at it again, in whatever thread, and the import under way fails (KeyError: 'lutin_v1_2_0.store').
sys.path.insert(0, str(Path(__file__).resolve().parent / "fixtures"))

import test_engine as T  # noqa: F401, E402  (the environment of the tests: temporary folders, offline)

from lutin import core as A  # noqa: E402
from lutin import memory_core, memory_store, schema_migrations, storage, store  # noqa: E402

SRC = Path(__file__).resolve().parent.parent / "src" / "lutin"
from lutin_v1_2_0 import core as old_core  # noqa: E402
from lutin_v1_2_0 import store as old_store  # noqa: E402

# shaped like a key, drawn when the test runs: no key-like text in the repository (gitleaks reads it)
KEY = "".join(("gh", "p_", "".join(random.Random(7).choice(string.ascii_letters + string.digits) for _ in range(36))))


class Base(unittest.TestCase):
    def setUp(self):
        self.data = Path(tempfile.mkdtemp(prefix="lutin-memory-"))
        self.addCleanup(shutil.rmtree, self.data, ignore_errors=True)
        self.memory = self.data / "memoire"
        self.memory.mkdir()
        for patch in (mock.patch.object(A, "DATA", self.data), mock.patch.object(A, "MEMORY", self.memory)):
            patch.start()
            self.addCleanup(patch.stop)
        store.close()
        self.addCleanup(store.close)
        store.connection()  # a new database: every migration at once, M-4 included
        self.assertTrue(schema_migrations.has("M-4"))

    def file(self):
        path = self.memory / "MEMOIRE.md"
        return path.read_text(encoding="utf-8") if path.exists() else ""

    def rows(self, sql, *args):
        return [tuple(row) for row in store.connection().execute(sql, args).fetchall()]


class Versions(Base):
    def test_a_memory_is_added_with_its_first_version_and_written_to_the_export(self):
        memory = memory_store.add("Alice préfère les réponses courtes", author="user", source="page")
        self.assertEqual((memory["scope"], memory["kind"], memory["version"]), ("user", "fact", 1))
        (version,) = memory_store.history(memory["id"])
        self.assertEqual(
            (version["version"], version["author"], version["source"], version["before"]), (1, "user", "page", None)
        )
        self.assertIn("- {} : Alice préfère les réponses courtes".format(memory["created"][:10]), self.file())
        self.assertGreaterEqual(storage.notes_position(self.file()), 0, "under the notes heading 1.x reads")

    def test_change_forget_and_restore_each_add_a_version_and_nothing_is_lost(self):
        memory = memory_store.add("Le serveur de test est sur le port 8080", author="model", source="0000000a")
        memory_store.change(memory["id"], text="Le serveur de test est sur le port 9090", author="user", reason="moved")
        self.assertIn("9090", self.file())
        self.assertNotIn("8080", self.file())
        memory_store.forget(memory["id"], author="user")
        self.assertNotIn("9090", self.file(), "a forgotten memory leaves the export")
        self.assertEqual(memory_store.listing(), [])
        restored = memory_store.restore(memory["id"], 1, author="user")
        self.assertEqual((restored["text"], restored["status"], restored["version"]), (memory["text"], "active", 4))
        history = memory_store.history(memory["id"])
        self.assertEqual([v["version"] for v in history], [1, 2, 3, 4])
        self.assertEqual(history[1]["before"]["text"], memory["text"])
        self.assertEqual(history[1]["after"]["text"], "Le serveur de test est sur le port 9090")
        self.assertEqual(history[1]["reason"], "moved")
        self.assertEqual(history[2]["after"]["status"], "deleted")
        self.assertIn("8080", self.file(), "restored: back in the export")
        with self.assertRaises(LookupError):
            memory_store.restore(memory["id"], 9, author="user")

    def test_a_secret_is_refused_and_nothing_is_written(self):
        with self.assertRaises(ValueError):
            memory_store.add("la clé GitHub est " + KEY, author="model", source="test")
        memory = memory_store.add("le jeton GitHub est dans les secrets, nom github", author="user", source="test")
        with self.assertRaises(ValueError):
            memory_store.change(memory["id"], text="le jeton GitHub est " + KEY, author="model")
        self.assertNotIn(
            KEY, repr(self.rows("SELECT * FROM memories")) + repr(self.rows("SELECT * FROM memory_versions"))
        )
        self.assertNotIn(KEY, self.file())
        self.assertEqual(len(memory_store.history(memory["id"])), 1)

    def test_the_same_note_twice_is_kept_once(self):
        first = memory_store.add("Le projet utilise Python 3.14", author="model", source="test")
        again = memory_store.add("  le projet utilise  python 3.14 ", author="model", source="test")
        self.assertEqual(again["id"], first["id"])
        self.assertEqual(len(memory_store.listing()), 1)

    def test_deleting_for_real_leaves_no_trace_after_vacuum(self):
        secret_like = "mon code de casier est " + "".join(
            random.Random(3).choice(string.ascii_lowercase) for _ in range(12)
        )
        memory = memory_store.add(secret_like, author="user", source="test")
        memory_store.change(memory["id"], text=secret_like + " (bis)", author="user")
        memory_store.purge(memory["id"])
        self.assertEqual(self.rows("SELECT count(*) FROM memories"), [(0,)])
        self.assertEqual(self.rows("SELECT count(*) FROM memory_versions"), [(0,)])
        store.close()
        raw = b"".join(p.read_bytes() for p in self.data.glob("lutin.db*"))
        self.assertNotIn(secret_like[-12:].encode(), raw, "gone from the file itself, not only from the tables")
        self.assertNotIn(secret_like[-12:], self.file())

    def test_the_word_index_finds_and_can_be_rebuilt_to_the_same(self):
        memory_store.add("Le déploiement se fait avec Ansible", author="user", source="test")
        memory_store.add("Les tests tournent avec unittest", author="user", source="test")
        self.assertEqual(
            [m["text"] for m in memory_store.search("deploiement")], ["Le déploiement se fait avec Ansible"]
        )
        before = [m["id"] for m in memory_store.search("tests")]
        memory_store.rebuild_index()
        self.assertEqual([m["id"] for m in memory_store.search("tests")], before)
        self.assertEqual(memory_store.search("introuvable"), [])

    def test_the_export_keeps_the_free_head_and_the_last_forty_notes(self):
        (self.memory / "MEMOIRE.md").write_text("# Ma mémoire\n\nDécisions : toujours en français.\n", encoding="utf-8")
        for n in range(45):
            memory_store.add("note numéro %02d" % n, author="model", source="test")
        text = self.file()
        self.assertTrue(
            text.startswith("# Ma mémoire\n\nDécisions : toujours en français.\n"), "the head is the person's"
        )
        notes = [line for line in text.split("\n") if line.startswith("- ")]
        self.assertEqual(len(notes), 40)
        self.assertTrue(notes[-1].endswith("note numéro 44"))
        self.assertEqual(len(memory_store.listing()), 45, "the store keeps them all")


class Notes(Base):
    """After M-4 the notes of 1.x (page, tool, editor) are memories. The tool's notes are written here without asking (the
    kind « fact » set to automatic): what a proposal does before it is accepted is tested in test_proposals.py."""

    def setUp(self):
        super().setUp()
        A.save_settings({"apprentissage_auto": ["fact"]})
        self.addCleanup(A.save_settings, {"apprentissage_auto": []})

    def test_the_page_and_the_tool_add_list_and_delete_through_the_store(self):
        storage.add_note("Le client veut un export PDF", author="user", source="test")
        storage.add_note("Le build casse sans Node 26", author="model", source="test")
        notes = storage.list_notes()
        self.assertEqual([n["texte"] for n in notes], ["Le client veut un export PDF", "Le build casse sans Node 26"])
        self.assertEqual(
            [(v["author"]) for m in memory_store.listing() for v in memory_store.history(m["id"])], ["user", "model"]
        )
        storage.delete_note(notes[0]["ligne"])
        self.assertEqual([n["texte"] for n in storage.list_notes()], ["Le build casse sans Node 26"])
        self.assertNotIn("export PDF", self.file())
        with self.assertRaises(ValueError):
            storage.delete_note(notes[0]["ligne"])
        with self.assertRaises(A.ToolError):
            storage.add_note("le jeton est " + KEY, author="model", source="test")

    def test_an_edit_of_the_file_becomes_versions_and_keeps_the_head(self):
        storage.add_note("première note", author="model", source="test")
        storage.add_note("deuxième note", author="model", source="test")
        text = self.file()
        head = text[: storage.notes_position(text)]
        edited = text.replace("# Mémoire de l'assistant", "# Ma mémoire, relue").replace(
            next(line for line in text.split("\n") if line.endswith("première note")) + "\n", ""
        )
        edited = edited.rstrip("\n") + "\n- 2026-12-01 : ajoutée à la main\n"
        storage.write_memory("MEMOIRE.md", edited)
        self.assertEqual(sorted(m["text"] for m in memory_store.listing()), ["ajoutée à la main", "deuxième note"])
        added = next(m for m in memory_store.listing() if m["text"] == "ajoutée à la main")
        self.assertEqual((added["created"], memory_store.history(added["id"])[0]["author"]), ("2026-12-01", "user"))
        self.assertTrue(self.file().startswith(head.replace("# Mémoire de l'assistant", "# Ma mémoire, relue")))
        self.assertNotIn("première note", self.file())

    def test_an_edit_made_outside_lutin_is_taken_before_the_next_write(self):
        """A text editor, or 1.x started again, changed MEMOIRE.md: nothing it did is lost at the next export."""
        storage.add_note("gardée", author="model", source="test")
        storage.add_note("retirée à la main", author="model", source="test")
        text = self.file()
        removed = next(line for line in text.split("\n") if line.endswith("retirée à la main")) + "\n"
        outside = text.replace(removed, "") + "- 2026-11-30 : écrite par la 1.x\n- 2026-11-30 : sa clé " + KEY + "\n"
        (self.memory / "MEMOIRE.md").write_text(outside, encoding="utf-8")
        storage.add_note("ajoutée ensuite", author="model", source="test")
        self.assertEqual([n["texte"] for n in storage.list_notes()], ["écrite par la 1.x", "gardée", "ajoutée ensuite"])
        gone = next(m for m in memory_store.listing("user", status="deleted"))
        self.assertEqual(
            (gone["text"], memory_store.history(gone["id"])[-1]["author"]), ("retirée à la main", "user"), "restorable"
        )
        self.assertNotIn(KEY, self.file(), "a key written outside is not taken, and the export leaves it out")
        self.assertNotIn(KEY, repr(self.rows("SELECT * FROM memories")))

    def test_a_file_saved_by_an_editor_that_does_not_write_utf8_is_read(self):
        storage.add_note("gardée", author="model", source="test")
        for n, encoding in enumerate(("cp1252", "utf-16")):
            text = self.file().rstrip("\n") + "\n- 2026-11-30 : écrite à la main, %d\n" % n
            (self.memory / "MEMOIRE.md").write_bytes(text.replace("\n", "\r\n").encode(encoding))
            storage.add_note("ajoutée ensuite %d" % n, author="model", source="test")
            texts = [m["texte"] for m in storage.list_notes()]
            self.assertIn("écrite à la main, %d" % n, texts)
            self.assertIn("gardée", texts)
            self.assertIn("ajoutée ensuite %d" % n, self.file(), "written again in UTF-8")

    def test_an_edit_in_the_page_with_a_key_is_refused_before_anything_is_written(self):
        storage.add_note("une note", author="model", source="test")
        before = self.file()
        with self.assertRaises(ValueError):
            storage.write_memory(
                "MEMOIRE.md", before.replace("# Mémoire", "# Changé") + "- 2026-12-01 : clé " + KEY + "\n"
            )
        self.assertEqual(self.file(), before, "not even the head changed")
        self.assertEqual([m["text"] for m in memory_store.listing()], ["une note"])

    def test_what_the_person_wrote_after_the_notes_is_kept(self):
        """The export wrote the section again to the end of the file: a chapter written under it, or a line in it, was lost."""
        storage.add_note("première note", author="model", source="test")
        by_hand = "Je travaille le mardi et le jeudi.\n\n## Mes projets\n- le potager\n\nLe potager est au nord.\n"
        with open(self.memory / "MEMOIRE.md", "a", encoding="utf-8") as f:
            f.write(by_hand)
        for n in range(3):
            storage.add_note("note suivante %d" % n, author="model", source="test")
        self.assertTrue(self.file().endswith("note suivante 2\n\n" + by_hand), self.file())
        self.assertEqual(len(storage.list_notes()), 4, "a list of the person is not a note of Lutin")
        self.assertIn("Le potager est au nord.", memory_core.user_block(self.file(), 8192), "and the model reads it")
        storage.write_memory("MEMOIRE.md", self.file().replace("au nord", "au sud"))
        self.assertIn("Le potager est au sud.", self.file())

    def test_a_long_line_written_by_hand_is_not_cut(self):
        long = " ".join("mot%d" % n for n in range(200))
        storage.add_note("une note", author="model", source="test")
        with open(self.memory / "MEMOIRE.md", "a", encoding="utf-8") as f:
            f.write("- " + long + "\n")
        storage.add_note("une autre", author="model", source="test")
        self.assertIn(long, self.file())

    def test_a_note_too_long_is_refused_never_cut(self):
        for add in (lambda text: memory_store.add(text, author="user", source="page"), storage.add_note):
            with self.assertRaisesRegex(Exception, "601 caractères, 600 au maximum"):
                add("x" * 601)
        self.assertEqual(memory_store.listing("user"), [])
        self.assertEqual(len(memory_store.add("x" * 600, author="user", source="page")["text"]), 600)

    def test_a_reading_between_the_store_and_the_file_forgets_nothing(self):
        """The list of the page reads MEMOIRE.md while a note is added: the file not written yet is not an edit."""
        storage.add_note("ancienne", author="model", source="test")
        with mock.patch.object(memory_store, "export_user"):  # a stop between the commit and the export
            storage.add_note("nouvelle", author="user", source="test")
        self.assertNotIn("nouvelle", self.file())
        self.assertEqual([n["texte"] for n in storage.list_notes()], ["ancienne", "nouvelle"])
        text = self.file().replace("ancienne", "ancienne, corrigée à la main")
        (self.memory / "MEMOIRE.md").write_text(text, encoding="utf-8")
        self.assertEqual(
            sorted(n["texte"] for n in storage.list_notes()),
            ["ancienne, corrigée à la main", "nouvelle"],
            "an edit made since is taken, and only what it could see is removed",
        )
        self.assertIn("nouvelle", self.file())

    def test_adding_and_listing_at_the_same_time_loses_no_note(self):
        stop, problems = threading.Event(), []

        def read():
            while not stop.is_set():
                try:
                    storage.list_notes()
                except Exception as error:  # noqa: BLE001
                    problems.append(error)

        reader = threading.Thread(target=read)
        reader.start()
        try:
            for n in range(60):
                storage.add_note("note %d" % n, author="user", source="test")
        finally:
            stop.set()
            reader.join()
        self.assertEqual(problems, [])
        self.assertEqual(memory_store.listing("user", status="deleted"), [])
        self.assertEqual(len(memory_store.listing("user")), 60)

    def test_a_file_that_cannot_be_read_is_not_written_again_without_its_head(self):
        (self.memory / "MEMOIRE.md").write_text("# Mes règles\n\nJamais de tutoiement.\n", encoding="utf-8")
        real = Path.read_text

        def held(path, *args, **kwargs):
            if path.name == "MEMOIRE.md":
                raise PermissionError(13, "held")
            return real(path, *args, **kwargs)

        with mock.patch.object(storage, "READ_ATTEMPTS", 2), mock.patch.object(Path, "read_text", held):
            storage.add_note("pendant ce temps", author="model", source="test")
            self.assertEqual([n["texte"] for n in storage.list_notes()], ["pendant ce temps"])
        self.assertIn("Jamais de tutoiement.", self.file())
        storage.add_note("ensuite", author="model", source="test")
        self.assertTrue(self.file().startswith("# Mes règles\n\nJamais de tutoiement.\n"))
        self.assertIn("pendant ce temps", self.file())

    def test_with_no_note_a_file_without_notes_section_stays_as_written(self):
        storage.write_memory("MEMOIRE.md", "Aime le thé.")
        self.assertEqual(self.file(), "Aime le thé.", "no empty section added")

    def test_an_edit_without_the_notes_heading_keeps_every_memory(self):
        storage.add_note("à garder", author="model", source="test")
        storage.write_memory("MEMOIRE.md", "# Tout réécrit à la main\n")
        self.assertEqual([m["text"] for m in memory_store.listing()], ["à garder"])
        self.assertIn("à garder", self.file(), "the notes section comes back, managed by Lutin")
        self.assertTrue(self.file().startswith("# Tout réécrit à la main\n"))


class Before(unittest.TestCase):
    """Before M-4 (a 1.x database not migrated yet) the notes stay in the file, as in 1.x."""

    def test_without_m4_the_file_is_the_memory(self):
        data = Path(tempfile.mkdtemp(prefix="lutin-memory-1x-"))
        self.addCleanup(shutil.rmtree, data, ignore_errors=True)
        (data / "memoire").mkdir()
        with mock.patch.object(
            old_core, "DATA", data
        ):  # an existing 1.x database: the migrations wait for the agreement
            old_store.close()
            old_store.write({"id": "0000000a", "titre": "1.x", "date": "", "maj": "", "messages": []})
            old_store.close()
        with mock.patch.object(A, "DATA", data), mock.patch.object(A, "MEMORY", data / "memoire"):
            store.close()
            self.addCleanup(store.close)
            store.connection()
            self.assertFalse(schema_migrations.has("M-4"))
            storage.add_note("note de la 1.x", author="model", source="test")
            self.assertIn("note de la 1.x", (data / "memoire" / "MEMOIRE.md").read_text(encoding="utf-8"))
            self.assertEqual([n["texte"] for n in storage.list_notes()], ["note de la 1.x"])
            tables = {name for (name,) in store.connection().execute("SELECT name FROM sqlite_master")}
            self.assertNotIn("memories", tables)
            with open(data / "memoire" / "MEMOIRE.md", "a", encoding="utf-8") as f:
                f.write("\n## Mes projets\nLe potager.\n")
            for n in range(45):
                storage.add_note("suite %d" % n, author="model", source="test")
            self.assertEqual([n["texte"] for n in storage.list_notes()], ["suite %d" % n for n in range(5, 45)])
            self.assertTrue(
                (data / "memoire" / "MEMOIRE.md")
                .read_text(encoding="utf-8")
                .endswith("\n## Mes projets\nLe potager.\n")
            )


class OneWriter(unittest.TestCase):
    def test_only_memory_store_writes_the_memory_tables(self):
        writes = re.compile(r"(INSERT\s+(OR\s+\w+\s+)?INTO|UPDATE|DELETE\s+FROM)\s+(memories|memory_versions)\b", re.I)
        offenders = [
            str(path.relative_to(SRC))
            for path in SRC.rglob("*.py")
            if path.name != "memory_store.py" and writes.search(path.read_text(encoding="utf-8"))
        ]
        self.assertEqual(offenders, [], "ADR 0023, decision 2: one module writes the memory")


if __name__ == "__main__":
    unittest.main()
