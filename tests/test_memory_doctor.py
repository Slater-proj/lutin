"""MEMORY-016, the memory doctor (scenario S4-5: defragmentation with backup and restore), on the real store.

Fixed here: the diagnosis counts the size, the duplicates, the contradictions, the broken references (a source or a project
that no longer exists), the notes never used, the notes whose validity ended, the memories without provenance and the
tokens read at every request; it writes nothing. A plan lists what could be forgotten (the copies of a duplicate, a note
whose validity ended), never a contradiction, never an important note, never what is not named. A dry run shows the diff
and changes nothing; the real run takes a backup first (and changes nothing when the backup cannot be written), forgets
by versions, so that the history stays; the rollback from the backup brings every memory back to its state, adds
versions and rewrites no history; a memory written after the backup is not touched; an important fact is never offered
only because it is old.
"""

import json
import unittest
from datetime import datetime, timedelta
from unittest import mock

# first: it sets the import path, then starts the environment of the tests (temporary folders, offline)
from test_memory_store import Base

from lutin import memory_doctor, memory_hygiene, memory_store, store  # noqa: E402


TODAY = datetime.now().strftime("%Y-%m-%d")
YESTERDAY = (datetime.now() - timedelta(days=1)).strftime("%Y-%m-%d")


class Doctor(Base):
    def setUp(self):
        super().setUp()
        self.a1 = memory_store.add(
            "Le serveur de test écoute sur le port 8080", author="user", source="page", created=YESTERDAY
        )
        self.a2 = memory_store.add(
            "Le serveur de test écoute sur le port 8080 !", author="model", source="tool", created=TODAY
        )
        self.d1 = memory_store.add("Alice habite à Lyon", author="user", source="page")
        self.d2 = memory_store.add("Alice habite à Nantes", author="user", source="page")
        self.keep = memory_store.add("Le déploiement se fait avec Ansible", author="user", source="page", importance=5)

    def states(self):
        return {
            row[0]: row[1:]
            for row in self.rows("SELECT id, text, status, scope, project, kind FROM memories ORDER BY id")
        }

    def test_the_diagnosis_reads_everything_and_writes_nothing(self):
        before = self.rows("SELECT * FROM memories ORDER BY id") + self.rows(
            "SELECT * FROM memory_versions ORDER BY 1,2"
        )
        report = memory_doctor.diagnose()
        self.assertEqual(report["size"]["active"], 5)
        self.assertEqual(report["size"]["forgotten"], 0)
        self.assertEqual(report["size"]["versions"], 5)
        self.assertEqual(report["size"]["by_scope"], {"user": 5})
        self.assertGreater(report["size"]["characters"], 100)
        self.assertEqual(len(report["duplicates"]), 1)
        self.assertEqual(len(report["contradictions"]), 1)
        self.assertEqual(report["always_loaded"]["notes_total"], 5)
        self.assertGreater(report["always_loaded"]["tokens"], 0)
        after = self.rows("SELECT * FROM memories ORDER BY id") + self.rows(
            "SELECT * FROM memory_versions ORDER BY 1,2"
        )
        self.assertEqual(before, after)

    def test_a_broken_reference_is_found(self):
        memory_store.add("Une note d'une conversation disparue", author="model", source="0000beef")
        memory_store.add("Une note d'une proposition inconnue", author="user", source="proposal:" + "0" * 16)
        memory_store.add("Une note d'un projet disparu", author="user", source="page", scope="project", project="gone")
        broken = memory_doctor.diagnose()["broken_references"]
        self.assertEqual(sorted(item["reason"] for item in broken), ["conversation", "project", "proposal"])

    def test_a_source_that_exists_is_not_broken(self):
        store.write({"id": "0000000a", "titre": "t", "date": "", "maj": "", "messages": []})
        note = memory_store.add("Une note d'une conversation qui existe", author="model", source="0000000a")
        ids = [item["memory"] for item in memory_doctor.diagnose()["broken_references"]]
        self.assertNotIn(note["id"], ids)

    def test_unused_needs_age_no_importance_and_no_recall(self):
        old = (datetime.now() - timedelta(days=memory_doctor.UNUSED_DAYS + 5)).isoformat(timespec="seconds")
        with mock.patch.object(memory_store, "_now", return_value=old):
            old_plain = memory_store.add("Une vieille note jamais relue", author="user", source="page")
            old_important = memory_store.add(
                "Une vieille décision importante", author="user", source="page", importance=4
            )
            old_recalled = memory_store.add("Une vieille note relue récemment", author="user", source="page")
        memory_store.touch([old_recalled["id"]])
        unused = [item["memory"] for item in memory_doctor.diagnose()["unused"]]
        self.assertEqual(unused, [old_plain["id"]])
        self.assertNotIn(old_important["id"], unused, "an important fact never fades only because it is old")

    def test_touch_records_the_last_use_without_a_version(self):
        memory_store.touch([self.a1["id"]])
        row = memory_store.get(self.a1["id"])
        self.assertEqual(row["last_used"], datetime.now().strftime("%Y-%m-%d"))
        self.assertEqual((row["version"], len(memory_store.history(self.a1["id"]))), (1, 1))

    def test_a_recall_records_the_last_use_of_the_notes_it_returns(self):
        from lutin import memory_core

        found = memory_core.recalled("Ansible déploiement", "", 3)
        self.assertEqual([m["id"] for m in found], [self.keep["id"]])
        self.assertEqual(memory_store.get(self.keep["id"])["last_used"], TODAY)
        self.assertEqual(memory_store.get(self.a1["id"])["last_used"], "", "a note not returned is not used")

    def test_a_validity_that_ended_is_stale_whatever_the_importance(self):
        past = (datetime.now() - timedelta(days=3)).strftime("%Y-%m-%d")
        future = (datetime.now() + timedelta(days=30)).strftime("%Y-%m-%d")
        ended = memory_store.add(
            "Le gel des livraisons dure jusqu'à lundi", author="user", source="page", valid_until=past
        )
        memory_store.add("La remise dure encore un mois", author="user", source="page", valid_until=future)
        stale = [item["memory"] for item in memory_doctor.diagnose()["stale"]]
        self.assertEqual(stale, [ended["id"]])

    def test_the_memories_without_provenance_are_listed(self):
        store.connection().execute("UPDATE memory_versions SET source = '' WHERE memory = ?", (self.d1["id"],))
        self.assertEqual(memory_doctor.diagnose()["without_provenance"], [self.d1["id"]])

    def test_the_plan_forgets_the_copies_of_a_duplicate_and_nothing_else(self):
        plan = memory_doctor.plan()
        self.assertEqual(
            [(op["action"], op["memory"], op["keep"]) for op in plan["operations"]],
            [("forget", self.a2["id"], self.a1["id"])],
        )
        self.assertEqual(plan["operations"][0]["why"], "duplicate")
        self.assertEqual(len(plan["review"]), 1, "the contradiction is left to the person")
        ids = {op["memory"] for op in plan["operations"]}
        self.assertFalse(ids & {self.d1["id"], self.d2["id"], self.keep["id"]})

    def test_an_expired_note_is_planned_unless_it_is_important(self):
        past = (datetime.now() - timedelta(days=3)).strftime("%Y-%m-%d")
        plain = memory_store.add("Livraison avant le gel", author="user", source="page", valid_until=past)
        kept = memory_store.add(
            "Décision valable jusqu'au gel", author="user", source="page", valid_until=past, importance=3
        )
        planned = {op["memory"]: op["why"] for op in memory_doctor.plan()["operations"]}
        self.assertEqual(planned[plain["id"]], "expired")
        self.assertNotIn(kept["id"], planned)
        report = memory_doctor.diagnose()
        self.assertIn(kept["id"], [item["memory"] for item in report["stale"]], "it is reported, the person decides")
        self.assertIn(kept["id"], [item.get("memory") for item in memory_doctor.plan(report)["review"]])

    def test_copies_of_another_kind_are_left_to_the_person(self):
        memory_store.add(
            "Les rapports sont écrits en français", author="user", source="page", kind="fact", created=YESTERDAY
        )
        memory_store.add(
            "Les rapports sont écrits en français !", author="user", source="page", kind="decision", created=TODAY
        )
        plan = memory_doctor.plan()
        self.assertEqual([op["memory"] for op in plan["operations"]], [self.a2["id"]], "only the copies of one kind")
        self.assertTrue([item for item in plan["review"] if item.get("type") == "duplicate"])

    def test_a_dry_run_shows_the_diff_and_changes_nothing(self):
        plan = memory_doctor.plan()
        before = self.rows("SELECT * FROM memories ORDER BY id") + self.rows(
            "SELECT * FROM memory_versions ORDER BY 1,2"
        )
        result = memory_doctor.apply([op["id"] for op in plan["operations"]], dry_run=True)
        self.assertTrue(result["dry_run"])
        self.assertIsNone(result["backup"])
        (item,) = result["diff"]
        self.assertEqual(
            (item["memory"], item["before"]["status"], item["after"]["status"]), (self.a2["id"], "active", "deleted")
        )
        self.assertEqual(item["before"]["text"], self.a2["text"])
        self.assertEqual(
            before,
            self.rows("SELECT * FROM memories ORDER BY id") + self.rows("SELECT * FROM memory_versions ORDER BY 1,2"),
        )
        self.assertEqual(memory_doctor.backups(), [], "a dry run writes no backup")

    def test_the_real_run_takes_a_backup_first_and_forgets_by_versions(self):
        plan = memory_doctor.plan()
        result = memory_doctor.apply([op["id"] for op in plan["operations"]], dry_run=False)
        self.assertFalse(result["dry_run"])
        self.assertEqual(result["applied"], [self.a2["id"]])
        (backup,) = memory_doctor.backups()
        self.assertEqual(backup["name"], result["backup"])
        self.assertEqual(memory_store.get(self.a2["id"])["status"], "deleted")
        history = memory_store.history(self.a2["id"])
        self.assertEqual([v["version"] for v in history], [1, 2])
        self.assertEqual(history[1]["source"], "doctor:" + result["backup"])
        self.assertEqual(memory_store.get(self.a1["id"])["status"], "active", "the note kept stays")
        self.assertEqual(memory_doctor.diagnose()["duplicates"], [])

    def test_the_backup_comes_before_any_change_and_a_failure_changes_nothing(self):
        plan = memory_doctor.plan()
        before = self.states()
        with (
            mock.patch.object(memory_doctor, "_write_backup", side_effect=OSError("disk full")),
            self.assertRaises(memory_doctor.BackupFailed),
        ):
            memory_doctor.apply([op["id"] for op in plan["operations"]], dry_run=False)
        self.assertEqual(before, self.states())
        self.assertEqual(memory_doctor.backups(), [])

    def test_the_rollback_brings_every_memory_back_and_rewrites_no_history(self):
        before = self.states()
        plan = memory_doctor.plan()
        applied = memory_doctor.apply([op["id"] for op in plan["operations"]], dry_run=False)
        self.assertNotEqual(before, self.states())
        late = memory_store.add("Une note écrite après la sauvegarde", author="user", source="page")
        versions_before = len(self.rows("SELECT * FROM memory_versions"))
        done = memory_doctor.rollback(applied["backup"])
        self.assertEqual(done["restored"], [self.a2["id"]])
        after = self.states()
        self.assertEqual(
            {k: v for k, v in after.items() if k != late["id"]}, before, "S4-5: restored to the state before"
        )
        self.assertEqual(memory_store.get(late["id"])["status"], "active", "what was written later is not touched")
        self.assertEqual(len(self.rows("SELECT * FROM memory_versions")), versions_before + 1)
        self.assertEqual([v["version"] for v in memory_store.history(self.a2["id"])], [1, 2, 3])
        self.assertEqual(
            memory_doctor.rollback(applied["backup"])["restored"], [], "a second rollback has nothing to do"
        )

    def test_the_rollback_also_brings_back_a_text_changed_after_the_backup(self):
        plan = memory_doctor.plan()
        applied = memory_doctor.apply([op["id"] for op in plan["operations"]], dry_run=False)
        memory_store.change(self.d1["id"], text="Alice habite à Paris", author="user", source="page")
        done = memory_doctor.rollback(applied["backup"])
        self.assertEqual(sorted(done["restored"]), sorted([self.a2["id"], self.d1["id"]]))
        self.assertEqual(memory_store.get(self.d1["id"])["text"], "Alice habite à Lyon")

    def test_the_backup_is_a_file_with_every_memory_and_a_hash(self):
        applied = memory_doctor.apply([op["id"] for op in memory_doctor.plan()["operations"]], dry_run=False)
        path = memory_doctor.backup_path(applied["backup"])
        data = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(len(data["memories"]), 5)
        self.assertEqual(len(data["versions"]), 5)
        self.assertTrue(data["sha256"])
        data["memories"][0]["text"] = "altered"
        path.write_bytes(json.dumps(data).encode("utf-8"))
        with self.assertRaises(memory_doctor.BackupFailed):
            memory_doctor.rollback(applied["backup"])

    def test_only_a_named_operation_is_applied(self):
        plan = memory_doctor.plan()
        self.assertEqual(memory_doctor.apply([], dry_run=False)["applied"], [])
        with self.assertRaises(ValueError):
            memory_doctor.apply(["not-in-the-plan"], dry_run=False)
        self.assertEqual(memory_store.get(self.a2["id"])["status"], "active")
        self.assertTrue(plan["operations"])

    def test_a_backup_name_cannot_leave_the_folder(self):
        for name in ("../lutin.db", "..\\x", "x/y.json", "memory-plain.txt"):
            with self.assertRaises(ValueError):
                memory_doctor.backup_path(name)

    def test_the_always_loaded_block_counts_what_the_model_reads(self):
        for n in range(80):
            memory_store.add(
                "note de remplissage numéro %03d sur un sujet particulier %d" % (n, n * 7), author="user", source="page"
            )
        small = memory_doctor.diagnose(num_ctx=2048)["always_loaded"]
        large = memory_doctor.diagnose(num_ctx=65536)["always_loaded"]
        self.assertLess(small["notes_shown"], small["notes_total"])
        self.assertLessEqual(small["characters"], small["budget_characters"])
        self.assertGreater(large["notes_shown"], small["notes_shown"])
        self.assertEqual(small["tokens"], -(-small["characters"] // 3))

    def test_the_hygiene_findings_are_the_ones_of_the_diagnosis(self):
        report = memory_doctor.diagnose()
        scan = memory_hygiene.scan()
        self.assertEqual(
            sorted(f["id"] for f in report["duplicates"] + report["contradictions"]), sorted(f["id"] for f in scan)
        )


if __name__ == "__main__":
    unittest.main()
