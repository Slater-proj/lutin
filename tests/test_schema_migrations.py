"""The data migrations of V2 (lutin.schema_migrations, docs/v2/MIGRATION_AND_ROLLBACK.md), on databases built by 1.2.0.

What is fixed here: a new database gets M-2 at once; a database of 1.x waits for the person's agreement and keeps working
as 1.x meanwhile; the agreement saves a backup that opens before anything changes; a network share or a failed backup
refuses, and nothing moves; an interrupted migration leaves the database as it was; and the store of 1.2.0 (its own code,
tests/fixtures/lutin_v1_2_0/store.py) opens the migrated database, reads, writes and deletes, after which V2 still reads
everything. The data are always built by the code, never taken from a person's folder.
"""

import shutil
import sqlite3
import subprocess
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

import test_engine as T  # noqa: E402  # the fake engine and a server (imported as a module: its tests do not run here)

from lutin import core as A  # noqa: E402
from lutin import events, schema_migrations, store, traces  # noqa: E402

from lutin_v1_2_0 import core as old_core  # noqa: E402
from lutin_v1_2_0 import store as old_store  # noqa: E402


def conversation(ident, title, *texts):
    messages = [{"role": "user" if i % 2 == 0 else "assistant", "content": text} for i, text in enumerate(texts)]
    return {
        "id": ident,
        "titre": title,
        "date": "2026-11-01T10:00:00",
        "maj": "2026-11-01T10:00:00",
        "resume": "",
        "messages": messages,
    }


class Migrations(unittest.TestCase):
    def setUp(self):
        self.data = Path(tempfile.mkdtemp(prefix="lutin-migrations-"))
        self.addCleanup(shutil.rmtree, self.data, ignore_errors=True)
        for patch in (mock.patch.object(A, "DATA", self.data), mock.patch.object(old_core, "DATA", self.data)):
            patch.start()
            self.addCleanup(patch.stop)
        store.close()
        old_store.close()
        self.addCleanup(store.close)
        self.addCleanup(old_store.close)

    def build_with_1x(self, *conversations):
        """A data folder as 1.2.0 leaves it: its own store wrote it."""
        for c in conversations:
            old_store.write(c)
        old_store.close()
        self.assertEqual(self.user_version(), 1)

    def user_version(self):
        con = sqlite3.connect(str(self.data / "lutin.db"))
        try:
            return con.execute("PRAGMA user_version").fetchone()[0]
        finally:
            con.close()

    def tables(self):
        con = sqlite3.connect(str(self.data / "lutin.db"))
        try:
            return {name for (name,) in con.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        finally:
            con.close()

    def backups(self):
        return (
            sorted((self.data / "sauvegardes").glob("avant-v2-*.zip")) if (self.data / "sauvegardes").is_dir() else []
        )

    def envelope(self, conversation_id, seq, text="Bonjour"):
        return events.Envelope(
            id=f"{conversation_id}-{seq}",
            type="texte",
            version=1,
            time="2026-11-01T10:00:00.000",
            conversation=conversation_id,
            seq=seq,
            payload={"texte": text},
        )

    def test_a_new_database_gets_every_migration_at_once(self):
        store.connection()
        self.assertEqual(self.user_version(), schema_migrations.LATEST)
        self.assertIn("events", self.tables())
        described = schema_migrations.describe()
        self.assertEqual(described["pending"], [])
        self.assertEqual([d["name"] for d in described["done"]], ["M-2", "M-3", "M-4", "M-5", "M-6", "M-7"])
        self.assertEqual(described["done"][0]["report"]["source"], "new database")
        self.assertEqual(self.backups(), [], "a new database has nothing to save")

    def test_a_1x_database_waits_for_the_agreement_and_works_as_1x(self):
        self.build_with_1x(conversation("0000000a", "Rapport", "Bonjour", "Salut"))
        self.assertEqual(store.read("0000000a")["messages"][1]["content"], "Salut")
        self.assertEqual([m.name for m in schema_migrations.pending()], ["M-2", "M-3", "M-4", "M-5", "M-6", "M-7"])
        traces.record(self.envelope("0000000a", 1), {"traces": "contenu"})
        self.assertEqual(traces.flush(), 0, "no trace before M-2")
        self.assertEqual(traces.read("0000000a"), [])
        self.assertEqual((self.user_version(), "events" in self.tables()), (1, False), "nothing changed in silence")

    def test_the_agreement_saves_a_backup_that_opens_then_migrates_once(self):
        self.build_with_1x(conversation("0000000a", "Rapport", "Bonjour", "Salut"))
        done = schema_migrations.run("page")
        self.assertEqual((done["done"], done["version"]), (["M-2", "M-3", "M-4", "M-5", "M-6", "M-7"], 7))
        (archive,) = self.backups()
        self.assertEqual(done["backup"], str(archive))
        with zipfile.ZipFile(archive) as z:
            self.assertIn("conversations/0000000a.json", z.namelist())
            z.extract("lutin.db", self.data / "restored")
        saved = sqlite3.connect(str(self.data / "restored" / "lutin.db"))
        try:
            self.assertEqual(saved.execute("PRAGMA user_version").fetchone()[0], 1, "the backup is the state before")
            self.assertEqual(saved.execute("SELECT count(*) FROM messages").fetchone()[0], 2)
        finally:
            saved.close()
        self.assertEqual(self.user_version(), 7)
        (row,) = [d for d in schema_migrations.describe()["done"] if d["name"] == "M-2"]
        self.assertEqual((row["report"]["source"], row["report"]["backup"]), ("page", archive.name))
        self.assertEqual(store.read("0000000a")["messages"][0]["content"], "Bonjour", "the 1.x data are untouched")
        self.assertEqual(schema_migrations.run("page")["done"], [], "once")
        self.assertEqual(len(self.backups()), 1, "no second backup when nothing waits")

    def test_a_network_share_is_refused_and_nothing_moves(self):
        self.build_with_1x(conversation("0000000a", "Rapport", "Bonjour"))
        with (
            mock.patch.object(store, "on_network_share", return_value=True),
            self.assertRaises(schema_migrations.Refused),
        ):
            schema_migrations.run("page")
        self.assertEqual((self.user_version(), self.backups()), (1, []))

    def test_a_backup_that_fails_refuses_and_leaves_no_partial_zip(self):
        self.build_with_1x(conversation("0000000a", "Rapport", "Bonjour"))
        with (
            mock.patch.object(zipfile.ZipFile, "write", side_effect=OSError("disk full")),
            self.assertRaises(schema_migrations.Refused) as refused,
        ):
            schema_migrations.run("page")
        self.assertIn("disk full", str(refused.exception))
        self.assertEqual((self.user_version(), self.backups(), "events" in self.tables()), (1, [], False))

    def test_an_interrupted_migration_leaves_the_database_as_before_then_runs_again(self):
        self.build_with_1x(conversation("0000000a", "Rapport", "Bonjour"))

        def half(connection):
            schema_migrations._m2_events(connection)
            raise KeyboardInterrupt  # stopped after its table, before its version

        with mock.patch.dict(schema_migrations._APPLY, {"M-2": half}), self.assertRaises(KeyboardInterrupt):
            schema_migrations.run("page")
        self.assertEqual((self.user_version(), "events" in self.tables()), (1, False), "all or nothing")
        self.assertEqual(schema_migrations.run("page")["done"], ["M-2", "M-3", "M-4", "M-5", "M-6", "M-7"])
        self.assertEqual(self.user_version(), 7)

    def test_1x_reads_writes_and_deletes_in_the_migrated_database_then_v2_reads_it(self):
        self.build_with_1x(
            conversation("0000000a", "Rapport", "Bonjour", "Salut"), conversation("0000000b", "Notes", "x")
        )
        schema_migrations.run("cli")
        for seq in (1, 2):
            traces.record(self.envelope("0000000b", seq), {"traces": "metadonnees"})
        traces.flush()
        store.close()
        # the person goes back to 1.2.0
        self.assertEqual([c["id"] for c in old_store.listing()], ["0000000a", "0000000b"])
        self.assertEqual(old_store.read("0000000a")["messages"][1]["content"], "Salut")
        old_store.write(conversation("0000000c", "Écrite par 1.x", "Encore"))
        self.assertTrue(old_store.delete("0000000b"))
        self.assertEqual(old_store.search("Encore")[0]["id"], "0000000c")
        old_store.close()
        self.assertEqual(old_core.LOGGED, [], "1.2.0 said nothing was wrong")
        # and comes back to V2
        self.assertEqual(self.user_version(), 7, "1.x left the version alone")
        self.assertEqual(sorted(store.ids()), ["0000000a", "0000000c"])
        self.assertEqual(store.read("0000000c")["messages"][0]["content"], "Encore")
        self.assertEqual(len(traces.read("0000000b")), 2, "1.x does not know the events of the conversation it deleted")
        swept = traces.sweep({"traces_jours": 30}, now=__import__("datetime").datetime(2026, 11, 3))
        self.assertEqual((swept["orphans"], traces.read("0000000b")), (2, []), "the sweep takes them away")

    def test_the_fixture_is_the_store_of_the_v1_2_0_tag(self):
        try:
            tagged = subprocess.run(
                ["git", "-c", "safe.directory=*", "show", "v1.2.0:src/lutin/store.py"],
                cwd=FIXTURES,
                capture_output=True,
                timeout=30,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            self.skipTest("git is not available here")
        if tagged.returncode != 0:
            self.skipTest("the v1.2.0 tag is not in this clone (a shallow checkout)")
        self.assertEqual((FIXTURES / "lutin_v1_2_0" / "store.py").read_bytes(), tagged.stdout)


class Routes(unittest.TestCase):
    """GET and POST /api/v1/data-migrations, through the real server, on a data folder built by 1.2.0."""

    def setUp(self):
        self.data = Path(tempfile.mkdtemp(prefix="lutin-migrations-api-"))
        self.addCleanup(shutil.rmtree, self.data, ignore_errors=True)
        store.close()
        old_store.close()
        with mock.patch.object(old_core, "DATA", self.data):
            old_store.write(conversation("0000000a", "Rapport", "Bonjour"))
            old_store.close()
        patch = mock.patch.object(A, "DATA", self.data)
        patch.start()
        self.addCleanup(patch.stop)
        self.addCleanup(store.close)

    def test_the_page_reads_what_waits_then_agrees(self):
        described = T.appel("GET", "/data-migrations")
        self.assertEqual((described["version"], described["latest"]), (1, 7))
        self.assertEqual([m["name"] for m in described["pending"]], ["M-2", "M-3", "M-4", "M-5", "M-6", "M-7"])
        self.assertTrue(described["pending"][0]["adds"])
        with mock.patch.object(store, "on_network_share", return_value=True):
            refused = T.appel("POST", "/data-migrations", {}, attendu=409)
        self.assertEqual(refused["code"], "migration_refused")
        done = T.appel("POST", "/data-migrations", {})
        self.assertEqual((done["done"], done["version"]), (["M-2", "M-3", "M-4", "M-5", "M-6", "M-7"], 7))
        self.assertEqual(T.appel("GET", "/data-migrations")["pending"], [])

    def test_the_trace_route_says_it_waits_for_the_migration(self):
        trace = T.appel("GET", "/conversations/0000000a/trace")
        self.assertEqual((trace["stored"], trace["events"]), (False, []))
        self.assertTrue(trace["notice"])
        self.assertEqual(T.appel("GET", "/conversations/ffffffff/trace", attendu=404)["code"], "not_found")


if __name__ == "__main__":
    unittest.main()
