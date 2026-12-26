"""M-5, the vectors of the meaning search in the store (V2 P-7, docs/v2/MIGRATION_AND_ROLLBACK.md), on data written by 1.2.0.

What is fixed here: the vectors of the 1.x files `donnees/embeddings/<conversation>.json` become rows of `vectors`, a file
or a vector that does not read is skipped and counted; the files are read, never written or removed, and they are in the
backup; the meaning search gives the same similarities from the store as from the files; an interrupted M-5 leaves the
database as it was. The data are built by the code, never taken from a person's folder.
"""

import array
import base64
import json
import shutil
import sqlite3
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
from lutin import embeddings, schema_migrations, store  # noqa: E402

from lutin_v1_2_0 import core as old_core  # noqa: E402
from lutin_v1_2_0 import store as old_store  # noqa: E402

MODEL = "nomic-embed-text"
PASSAGES = ["La prison du roman est à Brest.", "Le chat dort sur le canapé.", "Les digues ont cédé en 2140."]


def vector(*values):
    return embeddings._normalize(values)


def encoded(v):
    return base64.b64encode(array.array("f", v).tobytes()).decode("ascii")


class M5(unittest.TestCase):
    def setUp(self):
        self.data = Path(tempfile.mkdtemp(prefix="lutin-m5-"))
        self.addCleanup(shutil.rmtree, self.data, ignore_errors=True)
        (self.data / "memoire").mkdir()
        for patch in (
            mock.patch.object(A, "DATA", self.data),
            mock.patch.object(A, "MEMORY", self.data / "memoire"),
            mock.patch.object(old_core, "DATA", self.data),
            mock.patch.dict("os.environ", {"LUTIN_CONFIG": str(self.data / "config.json")}),
        ):
            patch.start()
            self.addCleanup(patch.stop)
        store.close()
        old_store.close()
        self.addCleanup(store.close)
        self.addCleanup(old_store.close)
        old_store.write(
            {
                "id": "0000000a",
                "titre": "Roman",
                "date": "2026-11-01T10:00:00",
                "maj": "2026-11-01T10:00:00",
                "resume": "",
                "messages": [{"role": "user", "content": text} for text in PASSAGES],
            }
        )
        old_store.close()
        self.vectors = {
            embeddings._key(PASSAGES[0]): vector(1, 0, 0),
            embeddings._key(PASSAGES[1]): vector(0, 1, 0),
            embeddings._key(PASSAGES[2]): vector(0.6, 0, 0.8),
        }
        folder = self.data / "embeddings"
        folder.mkdir()
        (folder / "0000000a.json").write_text(
            json.dumps(
                {
                    "modele": MODEL,
                    "v": {key: encoded(v) for key, v in self.vectors.items()} | {"bad": "%%%", "short": "AAAA"},
                }
            ),
            encoding="utf-8",
        )
        (folder / "0000000b.json").write_text("{not json", encoding="utf-8")
        self.files = {p.name: p.read_bytes() for p in folder.iterdir()}

    def query(self, sql, *args):
        con = sqlite3.connect(str(self.data / "lutin.db"))
        try:
            return con.execute(sql, args).fetchall()
        finally:
            con.close()

    def similarities(self):
        """What the meaning search gives for the thread of 0000000a (only the question is computed: the engine is fake)."""
        pieces = [{"texte": text} for text in PASSAGES]
        with (
            mock.patch.object(embeddings, "active", lambda: True),
            mock.patch.object(embeddings, "model_name", lambda: MODEL),
            mock.patch.object(
                embeddings, "vectors", lambda texts, model=None, timeout=60, project="": [vector(1, 0, 0)] * len(texts)
            ),
        ):
            return embeddings.similarities("0000000a", pieces, "la prison")

    def test_m5_waits_and_says_what_it_reads(self):
        (m5,) = [m for m in schema_migrations.describe()["pending"] if m["name"] == "M-5"]
        self.assertEqual(m5["version"], 5)
        self.assertIn("embeddings", m5["reads"])

    def test_the_vectors_move_to_the_store_and_the_search_gives_the_same_scores(self):
        before = self.similarities()
        done = schema_migrations.run("page")
        self.assertIn("M-5", done["done"])
        self.assertEqual(self.query("SELECT count(*) FROM vectors WHERE source = 'conversation:0000000a'"), [(3,)])
        ((written,),) = self.query("SELECT report FROM migrations WHERE name = 'M-5'")
        report = json.loads(written)
        self.assertEqual((report["vectors"], report["vector_files"], report["vectors_skipped"]), (3, 1, 3))
        # read from the store: the 1.x files out of sight change nothing
        with mock.patch.object(embeddings, "_path", lambda ident: self.data / "nowhere" / (ident + ".json")):
            after = self.similarities()
        self.assertEqual(set(after), {0, 1, 2})
        for i in after:
            self.assertAlmostEqual(after[i], before[i], places=6)
        self.assertEqual(
            {p.name: p.read_bytes() for p in (self.data / "embeddings").iterdir()}, self.files, "1.x files kept"
        )

    def test_both_files_are_in_the_backup(self):
        done = schema_migrations.run("page")
        with zipfile.ZipFile(done["backup"]) as z:
            self.assertEqual(z.read("embeddings/0000000a.json"), self.files["0000000a.json"])

    def test_after_m5_new_vectors_go_to_the_store_not_the_files(self):
        schema_migrations.run("page")
        pieces = [{"texte": "Une phrase jamais vue."}]
        with (
            mock.patch.object(embeddings, "active", lambda: True),
            mock.patch.object(embeddings, "model_name", lambda: MODEL),
            mock.patch.object(
                embeddings, "vectors", lambda texts, model=None, timeout=60, project="": [vector(0, 0, 1)] * len(texts)
            ),
        ):
            embeddings.similarities("0000000c", pieces, "phrase")
        self.assertEqual(self.query("SELECT count(*) FROM vectors WHERE source = 'conversation:0000000c'"), [(1,)])
        self.assertFalse((self.data / "embeddings" / "0000000c.json").exists())
        embeddings.remove("0000000c")
        self.assertEqual(self.query("SELECT count(*) FROM vectors WHERE source = 'conversation:0000000c'"), [(0,)])

    def test_an_interrupted_m5_leaves_the_database_as_before(self):
        real = schema_migrations._APPLY["M-5"]

        def broken(connection):
            real(connection)
            raise RuntimeError("power cut")

        with mock.patch.dict(schema_migrations._APPLY, {"M-5": broken}), self.assertRaises(RuntimeError):
            schema_migrations.run("page")
        self.assertEqual(self.query("PRAGMA user_version"), [(4,)], "M-2 to M-4 are done, M-5 is not")
        tables = {name for (name,) in self.query("SELECT name FROM sqlite_master WHERE type = 'table'")}
        self.assertNotIn("vectors", tables)
        self.assertEqual(
            schema_migrations.run("page")["done"], ["M-5", "M-6", "M-7"], "and it runs again, M-6 and M-7 after it"
        )


if __name__ == "__main__":
    unittest.main()
