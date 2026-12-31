"""M-4, memory and projects (docs/v2/MIGRATION_AND_ROLLBACK.md §3, ADR 0023 and 0029), on data written by 1.2.0.

What is fixed here: the notes of MEMOIRE.md become memories (scope user, kind fact, author « import ») with a first version
and a word index, a note that holds a key is not copied and is counted; every work folder of config.json becomes a
project with its main folder, and a conversation that kept its folder is linked to it; nothing of 1.x is rewritten
(MEMOIRE.md and config.json are read, not written) and both are in the backup; 1.2.0 still reads and writes the migrated
database. The data are built by the code, never taken from a person's folder.
"""

import json
import random
import shutil
import sqlite3
import string
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

# Before `test_engine` starts its threads: when the import path changes, coverage forgets every module that appears while it
# looks at it again, in whatever thread, and the import under way fails (KeyError: 'lutin_v1_2_0.store').
FIXTURES = Path(__file__).resolve().parent / "fixtures"
sys.path.insert(0, str(FIXTURES))

import test_engine as T  # noqa: F401, E402  (the environment of the tests: temporary folders, offline)

from lutin import core as A  # noqa: E402
from lutin import schema_migrations, store  # noqa: E402

from lutin_v1_2_0 import core as old_core  # noqa: E402
from lutin_v1_2_0 import store as old_store  # noqa: E402

# shaped like a key, drawn when the test runs: no key-like text in the repository (gitleaks reads it)
KEY = "".join(
    ("sk", "-proj-", "".join(random.Random(4).choice(string.ascii_letters + string.digits) for _ in range(40)))
)

MEMORY_1X = (
    "# Mémoire de l'assistant\n\nNotes durables (ajoutées par l'assistant ou à la main).\n\n"
    "## Notes de l'assistant\n"
    "- 2026-10-01 : Alice préfère les réponses courtes\n"
    "- 2026-10-02 : la clé du service météo est " + KEY + "\n"
    "- 2026-10-03 : le projet docs se construit avec make html\n"
)


def conversation(ident, title, folder=None):
    c = {
        "id": ident,
        "titre": title,
        "date": "2026-11-01T10:00:00",
        "maj": "2026-11-01T10:00:00",
        "resume": "",
        "messages": [{"role": "user", "content": "Bonjour"}, {"role": "assistant", "content": "Salut"}],
    }
    if folder:
        c["travail"] = folder
    return c


class M4(unittest.TestCase):
    def setUp(self):
        self.data = Path(tempfile.mkdtemp(prefix="lutin-m4-"))
        self.addCleanup(shutil.rmtree, self.data, ignore_errors=True)
        self.memory = self.data / "memoire"
        self.memory.mkdir()
        (self.memory / "MEMOIRE.md").write_text(MEMORY_1X, encoding="utf-8")
        (self.memory / "CONTEXTE.md").write_text("# Contexte\nJe travaille sur Lutin.\n", encoding="utf-8")
        self.main_folder = self.data / "travail"
        self.docs_folder = self.data / "docs"
        self.main_folder.mkdir()
        self.docs_folder.mkdir()
        self.config_file = self.data / "config.json"
        self.config = {
            "emplacements": {
                "travail": str(self.main_folder),
                "travaux": [{"id": "docs", "nom": "Documentation", "chemin": str(self.docs_folder)}],
            }
        }
        self.config_file.write_text(json.dumps(self.config), encoding="utf-8")
        for patch in (
            mock.patch.object(A, "DATA", self.data),
            mock.patch.object(A, "MEMORY", self.memory),
            mock.patch.object(old_core, "DATA", self.data),
            mock.patch.dict("os.environ", {"LUTIN_CONFIG": str(self.config_file)}),
        ):
            patch.start()
            self.addCleanup(patch.stop)
        store.close()
        old_store.close()
        self.addCleanup(store.close)
        self.addCleanup(old_store.close)
        for c in (
            conversation("0000000a", "Docs", "docs"),
            conversation("0000000b", "Sans dossier"),
            conversation("0000000c", "Dossier disparu", "parti"),
        ):
            old_store.write(c)
        old_store.close()

    def query(self, sql, *args):
        con = sqlite3.connect(str(self.data / "lutin.db"))
        try:
            return con.execute(sql, args).fetchall()
        finally:
            con.close()

    def migrate(self):
        return schema_migrations.run("page")

    def test_m4_waits_with_the_others_and_says_what_it_reads(self):
        (m4,) = [m for m in schema_migrations.describe()["pending"] if m["name"] == "M-4"]
        self.assertEqual(m4["version"], 4)
        self.assertIn("MEMOIRE.md", m4["reads"])
        self.assertEqual(self.query("PRAGMA user_version"), [(1,)], "nothing moves before the agreement")

    def test_the_notes_become_memories_with_a_version_and_a_word_index(self):
        done = self.migrate()
        self.assertEqual((done["version"], "M-4" in done["done"]), (schema_migrations.LATEST, True))
        rows = self.query("SELECT scope, kind, text, status, version, created FROM memories ORDER BY created")
        self.assertEqual(
            rows,
            [
                ("user", "fact", "Alice préfère les réponses courtes", "active", 1, "2026-10-01"),
                ("user", "fact", "le projet docs se construit avec make html", "active", 1, "2026-10-03"),
            ],
        )
        versions = self.query("SELECT version, author, source, before FROM memory_versions")
        self.assertEqual(sorted(versions), [(1, "import", "MEMOIRE.md", None)] * 2, "a first version each")
        found = self.query(
            "SELECT m.text FROM memories_fts f JOIN memories m ON m.rowid = f.rowid WHERE memories_fts MATCH ?", "make"
        )
        self.assertEqual(found, [("le projet docs se construit avec make html",)])
        self.assertNotIn(KEY, json.dumps(self.query("SELECT * FROM memories")), "a key never enters the database")
        self.assertNotIn(KEY, json.dumps(self.query("SELECT * FROM memory_versions")))
        report = next(d for d in schema_migrations.describe()["done"] if d["name"] == "M-4")["report"]
        self.assertEqual((report["memories"], report["secrets_skipped"]), (2, 1))

    def test_every_work_folder_becomes_a_project_and_its_conversations_follow(self):
        self.migrate()
        self.assertEqual(
            self.query("SELECT id, name FROM projects ORDER BY id"),
            [("docs", "Documentation"), ("principal", "travail")],
        )
        self.assertEqual(
            self.query("SELECT project, path, main FROM project_folders ORDER BY project"),
            [("docs", str(self.docs_folder), 1), ("principal", str(self.main_folder), 1)],
        )
        self.assertEqual(
            dict(self.query("SELECT id, project FROM conversations")),
            {"0000000a": "docs", "0000000b": "", "0000000c": ""},
            "linked by the folder it kept; none, or a folder gone: no project",
        )
        report = next(d for d in schema_migrations.describe()["done"] if d["name"] == "M-4")["report"]
        self.assertEqual((report["projects"], report["conversations_linked"]), (2, 1))

    def test_nothing_of_1x_is_rewritten_and_both_files_are_in_the_backup(self):
        before = (self.memory / "MEMOIRE.md").read_bytes(), self.config_file.read_bytes()
        done = self.migrate()
        self.assertEqual(((self.memory / "MEMOIRE.md").read_bytes(), self.config_file.read_bytes()), before)
        with zipfile.ZipFile(done["backup"]) as z:
            names = z.namelist()
            self.assertIn("memoire/MEMOIRE.md", names)
            self.assertIn("memoire/CONTEXTE.md", names)
            self.assertIn("config.json", names)
            self.assertEqual(z.read("memoire/MEMOIRE.md"), before[0], "the notes as they were, key included")
        self.assertEqual(store.read("0000000a")["messages"][1]["content"], "Salut", "conversations untouched")

    def test_1x_still_reads_and_writes_the_migrated_database_and_keeps_the_link(self):
        self.migrate()
        store.close()
        self.assertEqual(old_store.read("0000000a")["titre"], "Docs")
        changed = old_store.read("0000000a")
        changed["titre"] = "Docs, relu par 1.2"
        old_store.write(changed)
        old_store.write(conversation("0000000d", "Écrite par 1.2", "docs"))
        old_store.close()
        self.assertEqual(store.read("0000000a")["titre"], "Docs, relu par 1.2")
        self.assertEqual(
            dict(self.query("SELECT id, project FROM conversations WHERE id IN ('0000000a', '0000000d')")),
            {"0000000a": "docs", "0000000d": ""},
            "a 1.x write keeps the link it does not know; a conversation it creates has no project yet",
        )

    def test_without_notes_or_folders_it_migrates_to_nothing(self):
        (self.memory / "MEMOIRE.md").unlink()
        self.config_file.write_text("{}", encoding="utf-8")
        self.migrate()
        self.assertEqual(self.query("SELECT count(*) FROM memories"), [(0,)])
        self.assertEqual(self.query("SELECT count(*) FROM projects"), [(0,)])
        self.assertFalse((self.memory / "MEMOIRE.md").exists(), "no file is created")

    def test_an_interrupted_m4_leaves_the_database_as_before(self):
        real = schema_migrations._APPLY["M-4"]

        def broken(connection):
            real(connection)
            raise RuntimeError("power cut")

        with mock.patch.dict(schema_migrations._APPLY, {"M-4": broken}), self.assertRaises(RuntimeError):
            self.migrate()
        self.assertEqual(self.query("PRAGMA user_version"), [(3,)], "M-2 and M-3 are done, M-4 is not")
        tables = {name for (name,) in self.query("SELECT name FROM sqlite_master WHERE type = 'table'")}
        self.assertNotIn("memories", tables)
        self.assertNotIn("project", [row[1] for row in self.query("PRAGMA table_info(conversations)")])
        self.assertEqual(self.migrate()["done"], ["M-4", "M-5", "M-6", "M-7"], "and it runs again, M-5 to M-7 after it")
        self.assertEqual(self.query("SELECT count(*) FROM memories"), [(2,)])


if __name__ == "__main__":
    unittest.main()
