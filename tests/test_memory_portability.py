"""MEMORY-018, the memory of a project (or of the person) leaves and comes back: export, integrity, reconciliation, import.

Fixed here (Phase 3 exit: a project exported and imported back is identical): the export holds the memories of one scope
and project, the forgotten ones too, with each one's whole history (author, source, reason, time) and a hash of the whole;
imported on another machine, every memory and every version is identical, and the word search finds it; a bundle that
was altered, or that is not one, is refused before anything is read; the import is a dry run until the person says
otherwise; a memory already there and identical is left, a memory there that differs is reported as a conflict and never
overwritten (a version number is never lowered or replaced), the rest comes in; a text that holds a secret is never
exported and never imported; a memory without provenance is refused; nothing is sent anywhere: the bundle is what the
person carries.
"""

import hashlib
import json
import shutil
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

# first: it sets the import path, then starts the environment of the tests (temporary folders, offline)
from test_memory_store import KEY, Base

from lutin import core as A  # noqa: E402
from lutin import memory_portability, memory_store, schema_migrations, store  # noqa: E402


def table(name):
    cursor = store.connection().execute(f"SELECT * FROM {name} ORDER BY 1, 2")
    names = [column[0] for column in cursor.description]
    return [dict(zip(names, row, strict=True)) for row in cursor.fetchall()]


class Portability(Base):
    def setUp(self):
        super().setUp()
        self.site = memory_store.add(
            "Le site se publie avec Hugo", author="user", source="page", scope="project", project="site"
        )
        memory_store.change(self.site["id"], text="Le site se publie avec Hugo 0.140", author="user", source="page")
        self.theme = memory_store.add(
            "Le thème est sombre",
            author="model",
            source="0000000a",
            scope="project",
            project="site",
            kind="preference",
            confidence=0.6,
            valid_until="2027-06-30",
            owner="agent-1",
        )
        self.gone = memory_store.add(
            "Ancienne note du site", author="user", source="page", scope="project", project="site"
        )
        memory_store.forget(self.gone["id"], author="user", source="page", reason="obsolete")
        self.other = memory_store.add(
            "Le blog se publie avec Jekyll", author="user", source="page", scope="project", project="blog"
        )
        self.person = memory_store.add("Alice préfère le tutoiement", author="user", source="page")

    def another_machine(self):
        data = Path(tempfile.mkdtemp(prefix="lutin-machine2-"))
        self.addCleanup(shutil.rmtree, data, ignore_errors=True)
        (data / "memoire").mkdir()
        store.close()
        for patch in (mock.patch.object(A, "DATA", data), mock.patch.object(A, "MEMORY", data / "memoire")):
            patch.start()
            self.addCleanup(patch.stop)
        store.connection()
        self.assertTrue(schema_migrations.has("M-4"))
        return data

    def bundle(self):
        return memory_portability.export_bundle("project", "site")

    def test_the_export_holds_one_project_with_its_history_and_a_hash(self):
        bundle = self.bundle()
        self.assertEqual((bundle["format"], bundle["scope"], bundle["project"]), ("lutin-memory", "project", "site"))
        self.assertEqual({m["id"] for m in bundle["memories"]}, {self.site["id"], self.theme["id"], self.gone["id"]})
        self.assertEqual(len(bundle["versions"]), 5, "2 + 1 + 2 versions: the whole history goes")
        self.assertEqual({v["author"] for v in bundle["versions"] if v["memory"] == self.theme["id"]}, {"model"})
        self.assertEqual(len(bundle["sha256"]), 64)
        text = json.dumps(bundle)
        self.assertNotIn("Jekyll", text)
        self.assertNotIn("tutoiement", text)

    def test_a_project_exported_and_imported_on_another_machine_is_identical(self):
        bundle = json.loads(json.dumps(self.bundle()))  # what a file would hold
        wanted = [row for row in table("memories") if row["project"] == "site"]
        wanted_versions = [v for v in table("memory_versions") if v["memory"] in {m["id"] for m in wanted}]
        self.another_machine()
        self.assertEqual(table("memories"), [])
        report = memory_portability.import_bundle(bundle, dry_run=False)
        self.assertEqual((report["imported"], report["identical"], report["conflicts"]), (3, 0, []))
        self.assertEqual(table("memories"), wanted, "S: every column of every memory")
        self.assertEqual(table("memory_versions"), wanted_versions, "every version, as written")
        self.assertEqual(memory_portability.export_bundle("project", "site")["sha256"], bundle["sha256"])
        self.assertEqual([m["id"] for m in memory_store.search("Hugo")], [self.site["id"]], "the index follows")
        self.assertEqual(memory_store.get(self.gone["id"])["status"], "deleted")
        self.assertEqual(
            [v["reason"] for v in memory_store.history(self.gone["id"])], ["", "obsolete"], "the history is the same"
        )

    def test_the_memory_of_the_person_travels_too_and_the_notes_file_follows(self):
        bundle = memory_portability.export_bundle("user", "")
        self.assertEqual([m["id"] for m in bundle["memories"]], [self.person["id"]])
        self.another_machine()
        memory_portability.import_bundle(bundle, dry_run=False)
        self.assertIn("Alice préfère le tutoiement", self.file())

    def test_a_long_note_written_by_hand_comes_back_whole(self):
        """MEMOIRE.md keeps it whole: a bundle that held one was refused, so a backup did not give it back."""
        long = " ".join("mot%d" % n for n in range(300))
        memory_store.sync_from_text(self.file() + "- 2026-01-02 : " + long + "\n")
        bundle = memory_portability.export_bundle("user", "")
        self.another_machine()
        report = memory_portability.import_bundle(bundle, dry_run=False)
        self.assertEqual((report["imported"], report["refused"]), (2, []))
        self.assertIn(long, self.file())

    def test_a_dry_run_changes_nothing_and_says_what_would_happen(self):
        bundle = json.loads(json.dumps(self.bundle()))
        self.another_machine()
        report = memory_portability.import_bundle(bundle)
        self.assertTrue(report["dry_run"])
        self.assertEqual((report["imported"], report["would_import"]), (0, 3))
        self.assertEqual(table("memories"), [])
        self.assertEqual(table("memory_versions"), [])

    def test_importing_twice_changes_nothing_the_second_time(self):
        bundle = json.loads(json.dumps(self.bundle()))
        self.another_machine()
        memory_portability.import_bundle(bundle, dry_run=False)
        before = (table("memories"), table("memory_versions"))
        report = memory_portability.import_bundle(bundle, dry_run=False)
        self.assertEqual((report["imported"], report["identical"], report["conflicts"]), (0, 3, []))
        self.assertEqual(before, (table("memories"), table("memory_versions")))

    def test_a_conflict_is_reported_and_never_overwritten(self):
        bundle = json.loads(json.dumps(self.bundle()))
        # here the same memory moved on after the export, and another one was written on its own
        memory_store.change(self.site["id"], text="Le site se publie avec Hugo 0.150", author="user", source="page")
        memory_store.change(self.theme["id"], kind="decision", author="user", source="page")
        local = (table("memories"), table("memory_versions"))
        self.assertEqual(memory_store.get(self.gone["id"])["version"], 2)
        report = memory_portability.import_bundle(bundle, dry_run=False)
        self.assertEqual(
            {c["memory"]: c["reason"] for c in report["conflicts"]},
            {self.site["id"]: "local_newer", self.theme["id"]: "local_newer"},
        )
        self.assertEqual((report["imported"], report["identical"]), (0, 1))
        self.assertEqual(local, (table("memories"), table("memory_versions")), "nothing was replaced")
        self.assertEqual(memory_store.get(self.site["id"])["text"], "Le site se publie avec Hugo 0.150")

    def test_a_conflict_that_is_the_other_way_round_is_told_too(self):
        # the bundle comes from a machine where the memory moved on one version more
        bundle = json.loads(json.dumps(self.bundle()))
        last = next(v for v in bundle["versions"] if v["memory"] == self.site["id"] and v["version"] == 2)
        after = dict(last["after"], text="Le site se publie avec Hugo 0.150")
        bundle["versions"].append(dict(last, version=3, before=last["after"], after=after, reason="moved on"))
        for memory in bundle["memories"]:
            if memory["id"] == self.site["id"]:
                memory.update(version=3, text=after["text"])
        bundle["sha256"] = memory_portability.seal(bundle)
        report = memory_portability.import_bundle(bundle, dry_run=False)
        self.assertEqual({c["memory"]: c["reason"] for c in report["conflicts"]}, {self.site["id"]: "bundle_newer"})
        self.assertEqual(memory_store.get(self.site["id"])["text"], "Le site se publie avec Hugo 0.140")
        self.assertEqual(memory_store.get(self.site["id"])["version"], 2, "nothing was applied")

    def test_the_same_version_with_other_content_is_a_divergence(self):
        bundle = json.loads(json.dumps(self.bundle()))
        for memory in bundle["memories"]:
            if memory["id"] == self.theme["id"]:
                memory["importance"] = 4
        bundle["sha256"] = memory_portability.seal(bundle)
        report = memory_portability.import_bundle(bundle, dry_run=False)
        self.assertEqual([(c["memory"], c["reason"]) for c in report["conflicts"]], [(self.theme["id"], "diverged")])
        self.assertEqual(memory_store.get(self.theme["id"])["importance"], 0)

    def test_an_id_that_exists_makes_the_whole_import_fail_and_write_nothing(self):
        bundle = self.bundle()
        fresh = {"memories": [dict(bundle["memories"][0], id="0" * 16), dict(bundle["memories"][1])], "versions": []}
        before = (table("memories"), table("memory_versions"))
        with self.assertRaises(sqlite3.IntegrityError):
            memory_store.import_records(fresh["memories"], fresh["versions"])
        self.assertEqual(before, (table("memories"), table("memory_versions")), "all or nothing")

    def test_the_hour_of_the_export_is_not_part_of_the_hash(self):
        bundle = json.loads(json.dumps(self.bundle()))
        bundle["exported"] = "2020-01-01T00:00:00"
        self.assertEqual(memory_portability.import_bundle(bundle)["refused"], [])

    @staticmethod
    def sealed_the_old_way(bundle):
        """The hash of a bundle as Lutin wrote it before the numbers were made canonical (a copy of that formula)."""
        body = {key: value for key, value in bundle.items() if key not in ("sha256", "exported")}
        return hashlib.sha256(json.dumps(body, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()

    def test_the_hash_does_not_depend_on_how_a_number_is_written(self):
        bundle = json.loads(json.dumps(self.bundle()))
        self.assertIn('"confidence": 1.0', json.dumps(bundle), "the export holds numbers written with a decimal point")
        # what a pass through JavaScript does: 1.0 is written 1
        through_javascript = json.loads(json.dumps(bundle).replace('"confidence": 1.0', '"confidence": 1'))
        self.assertNotEqual(json.dumps(through_javascript), json.dumps(bundle), "the text did change")
        self.assertEqual(memory_portability.seal(through_javascript), bundle["sha256"])
        self.assertEqual(memory_portability.seal(bundle), bundle["sha256"])
        nested = dict(bundle, extra={"list": [1.0, {"deep": 2.0}]})
        flat = dict(bundle, extra={"list": [1, {"deep": 2}]})
        self.assertEqual(memory_portability.seal(nested), memory_portability.seal(flat), "numbers in lists and objects")

    def test_a_number_that_changes_still_changes_the_hash(self):
        bundle = json.loads(json.dumps(self.bundle()))
        before = memory_portability.seal(bundle)
        for value in (0.5, 2, 1.5, 0):
            changed = json.loads(json.dumps(bundle))
            changed["memories"][0]["confidence"] = value
            if changed["memories"][0]["confidence"] != bundle["memories"][0]["confidence"]:
                self.assertNotEqual(memory_portability.seal(changed), before, value)

    def test_a_bundle_saved_through_javascript_is_imported(self):
        bundle = json.loads(json.dumps(self.bundle()))
        text = json.dumps(bundle).replace('"confidence": 1.0', '"confidence": 1')
        self.assertNotIn('"confidence": 1.0', text)
        wanted = [row for row in table("memories") if row["project"] == "site"]
        self.another_machine()
        report = memory_portability.import_bundle(json.loads(text), dry_run=False)
        self.assertEqual((report["imported"], report["refused"], report["conflicts"]), (3, [], []))
        self.assertEqual(table("memories"), wanted, "every column of every memory, the numbers as they were")

    def test_a_bundle_sealed_the_old_way_is_still_accepted_and_one_altered_is_not(self):
        bundle = json.loads(json.dumps(self.bundle()))
        bundle["sha256"] = self.sealed_the_old_way(bundle)
        self.assertNotEqual(bundle["sha256"], memory_portability.seal(bundle), "the two ways differ on this bundle")
        self.assertEqual(memory_portability.import_bundle(bundle)["refused"], [])
        altered = json.loads(json.dumps(bundle))
        altered["memories"][0]["text"] = "something else"
        with self.assertRaises(ValueError):
            memory_portability.import_bundle(altered)

    def test_a_memory_of_another_project_in_the_bundle_is_refused(self):
        bundle = json.loads(json.dumps(self.bundle()))
        bundle["memories"].append(dict(next(m for m in table("memories") if m["id"] == self.other["id"])))
        bundle["versions"].extend(
            json.loads(json.dumps(memory_portability.export_bundle("project", "blog")["versions"]))
        )
        bundle["sha256"] = memory_portability.seal(bundle)
        self.another_machine()
        report = memory_portability.import_bundle(bundle, dry_run=False)
        self.assertEqual([(r["memory"], r["reason"]) for r in report["refused"]], [(self.other["id"], "scope")])
        self.assertNotIn(self.other["id"], [m["id"] for m in table("memories")])

    def test_a_bundle_that_was_altered_or_is_not_one_is_refused(self):
        bundle = json.loads(json.dumps(self.bundle()))
        altered = json.loads(json.dumps(bundle))
        altered["memories"][0]["text"] = "something else"
        for broken, why in (
            (altered, "hash"),
            ({}, "format"),
            (dict(bundle, format="other"), "format"),
            (dict(bundle, version=99), "version"),
            ([], "format"),
        ):
            with self.assertRaises(ValueError, msg=why):
                memory_portability.import_bundle(broken, dry_run=False)
        self.assertEqual(len(table("memories")), 5, "nothing changed")

    def test_a_text_with_a_secret_is_never_exported_and_never_imported(self):
        store.connection().execute(
            "UPDATE memories SET text = ? WHERE id = ?", ("le jeton est " + KEY, self.theme["id"])
        )
        bundle = self.bundle()
        self.assertNotIn(KEY, json.dumps(bundle))
        self.assertEqual(bundle["secrets_left_out"], 1)
        self.assertNotIn(self.theme["id"], {m["id"] for m in bundle["memories"]})
        self.assertNotIn(self.theme["id"], {v["memory"] for v in bundle["versions"]})
        # a bundle made by hand with a secret in it
        forged = json.loads(json.dumps(self.bundle()))
        forged["memories"][0]["text"] = "la clé est " + KEY
        forged["sha256"] = memory_portability.seal(forged)
        self.another_machine()
        report = memory_portability.import_bundle(forged, dry_run=False)
        self.assertEqual([r["reason"] for r in report["refused"]], ["secret"])
        self.assertNotIn(KEY, repr(table("memories")) + repr(table("memory_versions")))

    def test_a_memory_without_provenance_or_with_a_broken_history_is_refused(self):
        bundle = json.loads(json.dumps(self.bundle()))
        for version in bundle["versions"]:
            if version["memory"] == self.theme["id"] and version["version"] == 1:
                version["source"] = ""
        for version in bundle["versions"]:
            if version["memory"] == self.gone["id"] and version["version"] == 1:
                version["version"] = 5  # a history that does not reach the memory's version in order
        bundle["sha256"] = memory_portability.seal(bundle)
        self.another_machine()
        report = memory_portability.import_bundle(bundle, dry_run=False)
        self.assertEqual(
            {r["memory"]: r["reason"] for r in report["refused"]},
            {self.theme["id"]: "provenance", self.gone["id"]: "history"},
        )
        self.assertEqual(report["imported"], 1)
        self.assertEqual([m["id"] for m in table("memories")], [self.site["id"]])

    def test_the_same_note_written_twice_on_two_machines_is_flagged_not_merged(self):
        bundle = json.loads(json.dumps(self.bundle()))
        self.another_machine()
        mine = memory_store.add(
            "Le thème est sombre", author="user", source="page", scope="project", project="site", kind="preference"
        )
        report = memory_portability.import_bundle(bundle, dry_run=False)
        self.assertEqual(report["imported"], 3)
        self.assertEqual(report["same_text"], [{"memory": self.theme["id"], "local": mine["id"]}])
        self.assertEqual(len(table("memories")), 4, "both are kept: the memory doctor shows them")

    def test_the_bundle_carries_no_folder_and_no_other_data_of_the_project(self):
        text = json.dumps(self.bundle())
        for forbidden in (str(self.data), "folders", "secret_ids", "instructions"):
            self.assertNotIn(forbidden, text)

    def test_an_unknown_scope_is_refused(self):
        with self.assertRaises(ValueError):
            memory_portability.export_bundle("team", "")
        with self.assertRaises(ValueError):
            memory_portability.export_bundle("project", "")


if __name__ == "__main__":
    unittest.main()
