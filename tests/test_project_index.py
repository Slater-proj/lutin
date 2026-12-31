"""The files of a project's folder in the recall (2.2, step 1 of the project map, ADR 0036).

What is fixed here: M-7 makes the map tables, derived data that can be cleared and computed again while the files stay
as they were; the text files of the project's main folder are indexed with their lines, by words and, when SQLite has
it, by trigrams; the index is incremental (an unchanged file is not opened, a touched one is hashed and not cut again,
a changed one is cut again, a removed one leaves); the walk keeps the guard of the file tools (ignored folders, links
and junctions that lead out, Lutin's data folder) and leaves out key files, secrets, binaries, big files and what the
recall already reads; a run that stops goes on from what is stored; the caps hold; `rappeler` adds the project's files
only when the setting is on, in a conversation of that project, never with `ici`. Everything is built in temporary
folders; no model is called.
"""

import json
import os
import random
import shutil
import sqlite3
import string
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

import test_engine as T  # the fake engine, its temporary folders and a server (imported as a module: its tests do not run here)

from lutin import map_store, project_index, recall, schema_migrations, store  # noqa: E402

A = T.A
# shaped like a key, drawn when the test runs: no key-like text in the repository (gitleaks reads it)
KEY = "".join(("gh", "p_", "".join(random.Random(7).choice(string.ascii_letters + string.digits) for _ in range(36))))

CONFIG_PY = """import json


def read_config_file(path):
    \"\"\"Read the settings of the pump controller.\"\"\"
    with open(path) as handle:
        return json.load(handle)
"""


class Base(unittest.TestCase):
    """A data folder and a project folder side by side (the data folder is never inside the project here), a new
    database (every migration, M-7 included) and the setting on."""

    setting = True

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="lutin-project-index-"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.data = self.tmp / "donnees"
        self.main = self.tmp / "travail"
        self.outside = self.tmp / "ailleurs"
        for folder in (self.data / "memoire", self.main, self.outside):
            folder.mkdir(parents=True)
        self.layout()
        self.config = self.tmp / "config.json"
        self.config.write_text(json.dumps({"emplacements": {"travail": str(self.main)}}), encoding="utf-8")
        for patch in (
            mock.patch.object(A, "DATA", self.data),
            mock.patch.object(A, "MEMORY", self.data / "memoire"),
            mock.patch.dict("os.environ", {"LUTIN_CONFIG": str(self.config)}),
        ):
            patch.start()
            self.addCleanup(patch.stop)
        (self.data / "reglages.json").write_text(json.dumps({project_index.SETTING: self.setting}), encoding="utf-8")
        store.close()
        self.addCleanup(store.close)
        self.addCleanup(self.stop_runs)
        store.connection()  # a new database: M-4 made the project « principal » of the main folder, M-7 the map

    def layout(self):
        """The data folder and the project folder (a subclass moves them)."""

    def stop_runs(self):
        for thread in project_index._close():
            thread.join(5)
        project_index.RUNS.clear()

    def write(self, rel, text, folder=None):
        path = (folder or self.main) / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode("utf-8") if isinstance(text, str) else text)
        return path

    def refresh(self, project="principal", folder=None, **kwargs):
        return project_index.refresh(project, folder or self.main, **kwargs)

    def sources(self, project="principal"):
        with store.LOCK:
            rows = (
                store.connection()
                .execute("SELECT path, status, chunks FROM map_sources WHERE project = ? ORDER BY path", (project,))
                .fetchall()
            )
        return {path: (status, chunks) for path, status, chunks in rows}

    def chunk_ids(self, rel, project="principal"):
        with store.LOCK:
            return [
                ident
                for (ident,) in store.connection()
                .execute("SELECT id FROM map_chunks WHERE project = ? AND path = ? ORDER BY id", (project, rel))
                .fetchall()
            ]

    def found(self, query, project="principal", count=5):
        return [
            (p["m"]["source"], p["m"]["first_line"], p["m"]["last_line"])
            for p in project_index.search(project, query, count)
        ]


class BadNames(Base):
    def test_a_file_name_that_is_not_text_does_not_stop_the_index(self):
        self.write("aaa.py", CONFIG_PY)
        bad = self.main / "bad\udce9name.py"
        try:
            bad.write_text(CONFIG_PY, encoding="utf-8")
        except (OSError, UnicodeEncodeError):
            self.skipTest("this file system refuses such a name")
        self.write("zzz.py", CONFIG_PY)
        self.assertTrue(self.refresh()["complete"])
        self.assertEqual(sorted(self.sources()), ["aaa.py", "zzz.py"])


class Schema(Base):
    def test_m7_makes_the_map_tables_and_their_indexes(self):
        con = sqlite3.connect(str(self.data / "lutin.db"))
        try:
            tables = {name for (name,) in con.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
            version = con.execute("PRAGMA user_version").fetchone()[0]
        finally:
            con.close()
        self.assertTrue({"map_nodes", "map_sources", "map_chunks"} <= tables)
        self.assertEqual((version, schema_migrations.LATEST, schema_migrations.MIGRATIONS[-1].name), (7, 7, "M-7"))
        self.assertTrue(map_store.ready())
        with store.LOCK:
            found = map_store.indexes(store.connection())
        if store._STATE["fts"]:  # this Python has FTS5: the word index is there
            self.assertIn(map_store.WORDS, found)
        if store._STATE["fts"] and sqlite3.sqlite_version_info >= (3, 34, 0):
            # what the CI checks on each of its Pythons: SQLite 3.34 or later gives the trigram index
            self.assertIn(map_store.TRIGRAM, found, "SQLite %s has the trigram tokenizer" % sqlite3.sqlite_version)

    def test_the_index_is_derived_cleared_and_computed_again_while_the_files_stay(self):
        path = self.write("src/config.py", CONFIG_PY)
        before = (path.read_bytes(), path.stat().st_mtime_ns)
        self.refresh()
        self.assertEqual(self.sources(), {"src/config.py": ("indexed", 1)})
        project_index.clear("principal")
        self.assertEqual((self.sources(), self.found("pump controller")), ({}, []))
        self.refresh()
        self.assertEqual(self.found("pump controller"), [("src/config.py", 1, 7)])
        self.assertEqual((path.read_bytes(), path.stat().st_mtime_ns), before, "the file is only read")

    def test_without_m7_nothing_is_indexed_nor_searched(self):
        self.write("src/config.py", CONFIG_PY)
        with mock.patch.object(map_store, "ready", return_value=False):
            self.assertEqual(self.refresh()["complete"], False)
            self.assertEqual(project_index.search("principal", "pump"), [])
            self.assertEqual(project_index.recall_passages(self.conversation(), "pump controller", 5), ([], ""))
        self.assertEqual(self.sources(), {})

    def conversation(self):
        store.write({"id": "0000000c", "titre": "x", "maj": "", "travail": "principal", "messages": []})
        return "0000000c"


class Indexing(Base):
    def test_text_files_are_indexed_with_their_lines(self):
        self.write("src/config.py", CONFIG_PY)
        self.write("README.md", "# Pompe\n\nLe contrôleur de la pompe.\n\n# Installation\n\nLancer setup.\n")
        report = self.refresh()
        self.assertEqual((report["complete"], report["seen"], report["indexed"]), (True, 2, 2))
        self.assertEqual(self.sources(), {"README.md": ("indexed", 2), "src/config.py": ("indexed", 1)})
        self.assertEqual(self.found("installation setup"), [("README.md", 5, 7)])
        (passage,) = project_index.search("principal", "controleur pompe", 1)  # accents ignored
        self.assertEqual((passage["m"]["source"], passage["m"]["titre"]), ("README.md", "lignes 1-4 — Pompe"))

    def test_an_unchanged_file_is_not_opened_again(self):
        self.write("src/config.py", CONFIG_PY)
        self.refresh()
        with mock.patch("builtins.open", side_effect=AssertionError("opened again")):
            report = self.refresh()
        self.assertEqual((report["complete"], report["read"], report["indexed"]), (True, 0, 0))

    def test_a_touched_file_is_hashed_and_not_cut_again(self):
        path = self.write("src/config.py", CONFIG_PY)
        self.refresh()
        ids = self.chunk_ids("src/config.py")
        later = path.stat().st_mtime_ns + 5_000_000_000
        os.utime(path, ns=(later, later))
        report = self.refresh()
        self.assertEqual((report["read"], report["indexed"]), (1, 0))
        self.assertEqual(self.chunk_ids("src/config.py"), ids, "same hash: the chunks stay")
        with mock.patch("builtins.open", side_effect=AssertionError("opened again")):
            self.assertEqual(self.refresh()["read"], 0, "the new mtime is stored")

    def test_a_changed_file_is_cut_again_and_a_removed_file_leaves(self):
        path = self.write("src/config.py", CONFIG_PY)
        gone = self.write("src/old.py", "def legacy_valve():\n    return 'closed valve'\n")
        self.refresh()
        path.write_text(CONFIG_PY.replace("pump controller", "boiler regulator"), encoding="utf-8")
        gone.unlink()
        report = self.refresh()
        self.assertEqual((report["indexed"], report["removed"]), (1, 1))
        self.assertEqual(self.found("pump controller"), [])
        self.assertEqual(self.found("boiler regulator"), [("src/config.py", 1, 7)])
        self.assertEqual((self.found("legacy valve"), list(self.sources())), ([], ["src/config.py"]))

    def test_key_files_secrets_binaries_big_files_and_recall_files_are_left_out(self):
        self.write("src/config.py", CONFIG_PY)
        self.write(".env", "PUMP_TOKEN=abc\n")
        self.write("certs/server.pem", "pump certificate\n")
        self.write("notes/tokens.txt", "pump token for the deploy: " + KEY + "\n")
        self.write("data/blob.dat", b"pump\x00\x01\x02binary")
        self.write("assets/logo.png", b"pump image")
        self.write("models/pump.onnx", "pump weights, no NUL byte in this one\n")
        self.write("dumps/big.txt", "pump " * 400)
        self.write("docs/guide.md", "# Pump guide\n\nThe pump guide, read by the recall itself.\n")
        self.write("CLAUDE.md", "Pump project rules, read by the recall itself.\n")
        with mock.patch.object(project_index, "MAX_FILE_BYTES", 1000):
            report = self.refresh()
        self.assertEqual(report["read"], 3, "opened: config.py, tokens.txt, blob.dat; never the big file")
        self.assertEqual(
            self.sources(),
            {
                "data/blob.dat": ("binary", 0),
                "dumps/big.txt": ("too_big", 0),
                "notes/tokens.txt": ("secret", 0),
                "src/config.py": ("indexed", 1),
            },
        )
        self.assertEqual([path for path, _, _ in self.found("pump")], ["src/config.py"])
        with store.LOCK:
            texts = " ".join(t for (t,) in store.connection().execute("SELECT text FROM map_chunks").fetchall())
        self.assertNotIn(KEY, texts, "none of a secret file's text is stored")

    def test_the_folders_the_file_tools_ignore_are_ignored(self):
        self.write("src/config.py", CONFIG_PY)
        self.write("node_modules/pump/index.js", "pump module\n")
        self.write(".git/config", "pump remote\n")
        self.write("generated/pump.txt", "pump generated\n")
        self.write("build/out/pump.txt", "pump build\n")
        with mock.patch.object(A, "IGNORED_FOLDERS", A.IGNORED_FOLDERS | {"generated"}):  # Settings > Tools adds one
            self.refresh()
        self.assertEqual(list(self.sources()), ["src/config.py"])

    def test_a_link_out_of_the_folder_is_not_followed(self):
        self.write("secret-notes.txt", "pump plans kept outside the project\n", folder=self.outside)
        self.write("src/config.py", CONFIG_PY)
        try:
            os.symlink(self.outside, self.main / "link", target_is_directory=True)
            os.symlink(self.outside / "secret-notes.txt", self.main / "notes-link.txt")
        except (OSError, NotImplementedError) as error:
            self.skipTest("symbolic links are not available here: %r" % (error,))
        self.refresh()
        self.assertEqual(list(self.sources()), ["src/config.py"])

    @unittest.skipUnless(sys.platform == "win32", "junctions exist on Windows only")
    def test_a_junction_out_of_the_folder_is_not_followed(self):
        self.write("secret-notes.txt", "pump plans kept outside the project\n", folder=self.outside)
        self.write("src/config.py", CONFIG_PY)
        made = subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(self.main / "junction"), str(self.outside)],
            capture_output=True,
            check=False,
        )
        if made.returncode != 0:
            self.skipTest("a junction cannot be made here")
        self.addCleanup(os.rmdir, self.main / "junction")  # the junction goes first, its target stays
        self.refresh()
        self.assertEqual(list(self.sources()), ["src/config.py"])

    def test_a_run_that_stops_goes_on_from_what_is_stored(self):
        for i in range(4):
            self.write(f"src/part{i}.py", f"def pump_part_{i}():\n    return {i}\n")
        self.write("src/stale.py", "stale pump\n")
        self.refresh()
        (self.main / "src" / "stale.py").unlink()
        for i in range(4):
            self.write(f"src/part{i}.py", f"def valve_part_{i}():\n    return {i}\n")
        # a clock that does not move between two reads, as Windows' monotonic clock of 15 ms often does: the time is
        # still up once a file is read
        frozen = types.SimpleNamespace(monotonic=lambda: 100.0)
        with mock.patch.object(project_index, "time", frozen):
            first = self.refresh(budget_s=0)
            self.assertEqual((first["complete"], first["indexed"], first["removed"]), (False, 1, 0))
            self.assertIn("src/stale.py", self.sources(), "a run that stops removes nothing")
            runs = 1
            while not self.refresh(budget_s=0)["complete"]:
                runs += 1
                self.assertLess(runs, 10)
        self.assertEqual(runs, 4, "one file read per run at least, the files done are not read again")
        self.assertEqual(len(self.found("valve part")), 4)
        self.assertNotIn("src/stale.py", self.sources())

    def test_a_stop_request_ends_the_run(self):
        self.write("src/config.py", CONFIG_PY)
        stop = project_index.threading.Event()
        stop.set()
        self.assertEqual(self.refresh(stop=stop)["complete"], False)
        self.assertEqual(self.sources(), {})

    def test_the_caps_per_project_hold(self):
        for i in range(5):
            self.write(f"src/part{i}.py", f"def pump_part_{i}():\n    return {i}\n")
        with mock.patch.object(project_index, "MAX_FILES", 2):
            report = self.refresh()
        self.assertEqual((report["capped"], len(self.sources())), (True, 2))
        with mock.patch.object(project_index, "MAX_TOTAL_BYTES", 1):
            report = self.refresh()
        self.assertEqual((report["capped"], len(self.sources())), (True, 1))

    def test_a_folder_that_is_gone_keeps_the_index(self):
        self.write("src/config.py", CONFIG_PY)
        self.refresh()
        report = self.refresh(folder=self.tmp / "unplugged")
        self.assertEqual((report["complete"], list(self.sources())), (False, ["src/config.py"]))

    def test_long_lines_and_markdown_are_cut_in_bounded_chunks(self):
        chunks = project_index.split_lines("x" * 5000 + "\nend\n")
        self.assertEqual([(a, b) for a, b, _, _ in chunks], [(1, 1), (1, 1), (1, 2)])
        self.assertTrue(all(len(text) <= project_index.CHUNK_MAX + 4 for _, _, _, text in chunks))
        md = project_index.split_lines("# One\ntext\n## Two\nmore\n", markdown=True)
        self.assertEqual([(a, b, title) for a, b, title, _ in md], [(1, 2, "One"), (3, 4, "Two")])


class DataFolderInside(Base):
    """Lutin's data folder inside the project folder: the file tools refuse it, so the index never reads it."""

    def layout(self):
        shutil.rmtree(self.data)
        self.data = self.main / "lutin-donnees"
        (self.data / "memoire").mkdir(parents=True)

    def test_lutin_s_own_data_folder_is_never_read(self):
        self.write("src/config.py", CONFIG_PY)
        self.write("lutin-donnees/pump-notes.txt", "pump notes kept by Lutin\n")
        self.refresh()
        self.assertEqual(list(self.sources()), ["src/config.py"])


class Search(Base):
    def setUp(self):
        super().setUp()
        self.write("src/config.py", CONFIG_PY)
        self.write("src/valve.py", "class ValveDriver:\n    def open_valve(self):\n        return 'open'\n")
        self.refresh()

    def test_a_part_of_an_identifier_is_found(self):
        self.assertEqual(self.found("read_conf"), [("src/config.py", 1, 7)])
        self.assertEqual(self.found("ValveDriv"), [("src/valve.py", 1, 3)])

    def test_without_trigrams_the_words_still_find_the_identifier(self):
        with mock.patch.object(map_store, "indexes", return_value={map_store.WORDS}):
            self.assertEqual(self.found("read_conf"), [("src/config.py", 1, 7)])
            self.assertEqual(self.found("valve"), [("src/valve.py", 1, 3)])

    def test_without_fts5_a_scan_finds_the_passages(self):
        with mock.patch.object(map_store, "indexes", return_value=set()):
            self.assertEqual(self.found("read_config"), [("src/config.py", 1, 7)])
            self.assertEqual(self.found("controller"), [("src/config.py", 1, 7)])

    def test_a_database_made_without_trigrams_is_indexed_and_searched(self):
        store.close()
        shutil.rmtree(self.data)
        (self.data / "memoire").mkdir(parents=True)
        (self.data / "reglages.json").write_text(json.dumps({project_index.SETTING: True}), encoding="utf-8")
        with mock.patch.object(map_store.sqlite3, "sqlite_version_info", (3, 33, 0)):
            store.connection()
        with store.LOCK:
            self.assertEqual(map_store.indexes(store.connection()) & {map_store.TRIGRAM}, set())
        self.refresh()
        self.assertEqual(self.found("read_conf"), [("src/config.py", 1, 7)])

    def test_each_project_searches_its_own_files(self):
        other = self.tmp / "autre"
        self.write("pump.py", "def pump_controller_two():\n    pass\n", folder=other)
        self.refresh(project="autre", folder=other)
        self.assertEqual(self.found("pump controller", project="autre"), [("pump.py", 1, 2)])
        self.assertEqual([p for p, _, _ in self.found("pump controller")], ["src/config.py"])

    def test_a_query_without_words_finds_nothing(self):
        self.assertEqual(project_index.search("principal", "le la de"), [])


class Rappeler(Base):
    def conversation(self, project="principal"):
        store.write({"id": "0000000c", "titre": "x", "maj": "", "travail": project, "messages": []})
        return "0000000c"

    def test_rappeler_adds_the_project_s_files(self):
        self.write("src/config.py", CONFIG_PY)
        out = recall.recall_tool("pump controller settings", 5, self.conversation())
        self.assertIn("src/config.py — lignes 1-7", out)
        self.assertNotIn("index des fichiers du projet en cours", out)

    def test_never_with_ici_nor_in_a_quick_chat(self):
        self.write("src/config.py", CONFIG_PY)
        self.assertNotIn("src/config.py", recall.recall_tool("pump controller", 5, self.conversation(), ici=True))
        store.write({"id": "0000000d", "titre": "y", "maj": "", "messages": []})
        self.assertNotIn("src/config.py", recall.recall_tool("pump controller", 5, "0000000d"))
        self.assertEqual(project_index.RUNS, {}, "no run without a project")

    def test_a_run_not_finished_says_so_and_goes_on_in_the_background(self):
        self.write("src/config.py", CONFIG_PY)
        gate = project_index.threading.Event()
        real = project_index.refresh

        def slow(*args, **kwargs):
            gate.wait(10)
            return real(*args, **kwargs)

        with mock.patch.object(project_index, "refresh", slow), mock.patch.object(project_index, "WAIT_S", 0.05):
            out = recall.recall_tool("pump controller", 5, self.conversation())
            self.assertIn("index des fichiers du projet en cours", out)
            gate.set()
            project_index.RUNS["principal"]["thread"].join(10)
        self.assertIn("src/config.py — lignes 1-7", recall.recall_tool("pump controller", 5, self.conversation()))

    def test_a_fresh_run_is_not_started_again(self):
        self.write("src/config.py", CONFIG_PY)
        first = project_index.ensure_fresh("principal", self.main, 10)
        thread = project_index.RUNS["principal"]["thread"]
        again = project_index.ensure_fresh("principal", self.main, 10)
        self.assertEqual((first["complete"], again["complete"]), (True, True))
        self.assertIs(project_index.RUNS["principal"]["thread"], thread)
        with mock.patch.object(project_index, "FRESH_S", 0):
            project_index.ensure_fresh("principal", self.main, 10)
        self.assertIsNot(project_index.RUNS["principal"]["thread"], thread, "an old run is started again")


class Off(Base):
    setting = False

    def test_off_by_default_rappeler_reads_no_project_file(self):
        self.assertFalse(A.DEFAULT_SETTINGS[project_index.SETTING])
        self.write("src/config.py", CONFIG_PY)
        store.write({"id": "0000000c", "titre": "x", "maj": "", "travail": "principal", "messages": []})
        self.assertNotIn("src/config.py", recall.recall_tool("pump controller", 5, "0000000c"))
        self.assertEqual((project_index.RUNS, self.sources()), ({}, {}), "nothing indexed while it is off")


if __name__ == "__main__":
    unittest.main()
