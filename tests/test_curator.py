"""A-3, the curator proposes to archive the skills nobody uses (ADR 0024 items 4 and 6, LEARNING-007).

What is fixed here: the model's reads of a skill are counted; a skill neither read nor changed for the delay gets one
archive proposal, the others none; a locked skill, a skill a scheduled task names and a skill with a proposal waiting
are skipped with their reason; a dry run changes nothing; accepting moves the file out of the list the model sees,
undoing brings it back, a skill locked meanwhile is not archived; an archive is never automatic; the daily look is off
by default, runs once a day when on, and never during a turn.
"""

import json
import os
import shutil
import tempfile
import time
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

import test_projects as P  # its temporary data folder with every migration done (imported as a module: its tests do not run here)

from lutin import app_context, change_review, curator, proposals, scheduled_tasks, storage  # noqa: E402

A = P.A
OLD = time.time() - 200 * 86400  # 200 days ago


class Curator(P.Base):
    def setUp(self):
        super().setUp()
        # a work folder outside Lutin's data (the tools refuse that one)
        self.root = Path(tempfile.mkdtemp(prefix="lutin-curator-"))
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        context = app_context.turn_root(self.root)
        context.__enter__()
        self.addCleanup(context.__exit__, None, None, None)
        (self.root / "skills").mkdir()
        for name in ("old.md", "read.md", "fresh.md"):
            (self.root / "skills" / name).write_text("# " + name[:-3].title() + "\n", encoding="utf-8")
        for name in ("old.md", "read.md"):
            os.utime(self.root / "skills" / name, (OLD, OLD))
        patch = mock.patch.object(scheduled_tasks, "read", list)
        patch.start()
        self.addCleanup(patch.stop)
        self.addCleanup(A.save_settings, {"curateur": False, "competences_verrouillees": []})

    def ctx(self):
        return {
            "accord": lambda *a, **k: True,
            "essai": False,
            "auto_ecriture": False,
            "stop": None,
            "tour": {"id": "t", "conversation": "abcdef01", "fichiers": {}},
            "conv": {"id": "abcdef01"},
        }

    def found(self, result):
        return sorted(item["skill"] for item in result["found"])

    def test_an_unused_skill_gets_one_archive_proposal(self):
        change_review.call_tool("lire", {"chemin": "skills/read.md"}, self.ctx())
        change_review.call_tool("lire_plusieurs", {"fichiers": ["skills/read.md"]}, self.ctx())
        usage = json.loads((A.DATA / "skill_usage.json").read_text(encoding="utf-8"))["skills"]
        self.assertEqual(usage["skills/read.md"]["count"], 2, "every read of the model is counted")
        result = curator.run()
        self.assertEqual(self.found(result), ["skills/old.md"], "read recently, or changed recently: kept")
        (proposal,) = proposals.listing("proposed")
        self.assertEqual(
            (proposal["kind"], proposal["target"], proposal["job"]),
            ("skill_archive", {"skill": "skills/old.md"}, "curator"),
        )
        self.assertIn("old.md", proposal["change"]["text"])
        self.assertEqual(curator.run()["found"], [], "a proposal waits already: not proposed twice")

    def test_what_is_never_proposed(self):
        A.save_settings({"competences_verrouillees": ["skills/old.md"]})
        (self.root / "skills" / "planned.md").write_text("# Planned\n", encoding="utf-8")
        os.utime(self.root / "skills" / "planned.md", (OLD, OLD))
        with mock.patch.object(
            scheduled_tasks, "read", lambda: [{"id": "x", "prompt": "Applique skills/planned.md au rapport"}]
        ):
            result = curator.run(dry_run=True)
        reasons = {item["skill"]: item["reason"] for item in result["skipped"]}
        self.assertEqual((reasons["skills/old.md"], reasons["skills/planned.md"]), ("locked", "scheduled"))
        self.assertEqual(self.found(result), ["skills/read.md"])

    def test_a_dry_run_changes_nothing(self):
        before = sorted(p.name for p in (self.root / "skills").iterdir())
        result = curator.run(dry_run=True)
        self.assertEqual((self.found(result), result["proposals"]), (["skills/old.md", "skills/read.md"], []))
        self.assertEqual(proposals.listing("proposed"), [])
        self.assertEqual(sorted(p.name for p in (self.root / "skills").iterdir()), before)

    def test_accept_archives_and_undo_brings_it_back(self):
        curator.run()
        old = next(p for p in proposals.listing("proposed") if p["target"]["skill"] == "skills/old.md")
        proposals.accept(old["id"])
        self.assertFalse((self.root / "skills" / "old.md").exists())
        self.assertTrue((self.root / "skills" / "archive" / "old.md").is_file())
        self.assertNotIn("old.md", [name for name, _title in storage.list_skills()], "out of the model's list")
        proposals.undo(old["id"])
        self.assertTrue((self.root / "skills" / "old.md").is_file())
        self.assertFalse((self.root / "skills" / "archive" / "old.md").exists())
        with self.assertRaises(ValueError):
            proposals.accept(old["id"], text="Archiver autre chose")  # decided already, and nothing to edit anyway

    def test_a_skill_locked_meanwhile_is_not_archived(self):
        curator.run()
        read = next(p for p in proposals.listing("proposed") if p["target"]["skill"] == "skills/read.md")
        A.save_settings({"competences_verrouillees": ["skills/read.md"]})
        with self.assertRaises(ValueError):
            proposals.accept(read["id"])
        self.assertTrue((self.root / "skills" / "read.md").is_file())
        self.assertEqual(proposals.get(read["id"])["status"], "proposed")

    def test_an_archive_is_never_automatic(self):
        A.save_settings({"apprentissage_auto": ["fact", "preference", "decision", "lesson", "skill_archive"]})
        self.addCleanup(A.save_settings, {"apprentissage_auto": []})
        curator.run()
        self.assertEqual(len(proposals.listing("proposed")), 2)
        self.assertTrue((self.root / "skills" / "old.md").is_file())
        with mock.patch.object(A, "settings", lambda: {"apprentissage_auto": ["skill_archive"]}):
            self.assertFalse(proposals.automatic("skill_archive"), "even a settings file that says so")

    def test_the_daily_look(self):
        now = datetime.now()
        self.assertIsNone(curator.daily(now), "off by default")
        A.save_settings({"curateur": True})
        with mock.patch.object(A, "ACTIVE_TURNS", {"c": 1}):
            self.assertIsNone(curator.daily(now), "never during a turn")
        self.assertEqual(len(curator.daily(now)["proposals"]), 2)
        self.assertIsNone(curator.daily(now + timedelta(hours=23)), "once a day")
        self.assertIsNotNone(curator.daily(now + timedelta(hours=25)))


if __name__ == "__main__":
    unittest.main()
