"""A-4, the learning timeline and the skills archive (UI-003, ADR 0024).

What is fixed here: the timeline lists each decided proposal and each skill version, the newest first, and nothing that
still waits; the archive lists the archived skills; putting one back undoes its archive proposal when there is one, and
moves it back when there is none; an unknown name or a name taken already is refused and nothing moves.
"""

import os
import shutil
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import test_projects as P  # its temporary data folder with every migration done (imported as a module: its tests do not run here)

from lutin import app_context, curator, learning, proposals, scheduled_tasks, storage, store  # noqa: E402

A = P.A
OLD = time.time() - 200 * 86400


class Learning(P.Base):
    def setUp(self):
        super().setUp()
        # a work folder outside Lutin's data (the tools refuse that one)
        self.root = Path(tempfile.mkdtemp(prefix="lutin-learning-"))
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        context = app_context.turn_root(self.root)
        context.__enter__()
        self.addCleanup(context.__exit__, None, None, None)
        (self.root / "skills").mkdir()
        patch = mock.patch.object(scheduled_tasks, "read", list)
        patch.start()
        self.addCleanup(patch.stop)

    def old_skill(self, name):
        f = self.root / "skills" / name
        f.write_text("# " + name[:-3].title() + "\n", encoding="utf-8")
        os.utime(f, (OLD, OLD))
        return f

    def test_the_timeline_lists_what_was_decided_and_what_changed(self):
        waiting = proposals.propose("fact", {"scope": "user"}, {"text": "En attente"})
        refused = proposals.propose("preference", {"scope": "user"}, {"text": "Refusée"})
        proposals.refuse(refused["id"])
        accepted = proposals.propose("fact", {"scope": "user"}, {"text": "Acceptée"})
        proposals.accept(accepted["id"])
        storage.write_skill("steps.md", "# Steps\n")
        events = learning.timeline()
        texts = [event.get("text") for event in events if event["type"] == "proposal"]
        self.assertEqual(sorted(texts), ["Acceptée", "Refusée"], "what waits is not in the timeline")
        self.assertNotIn(waiting["id"], [event.get("id") for event in events])
        (version,) = [event for event in events if event["type"] == "skill_version"]
        self.assertEqual((version["skill"], version["version"], version["by"]), ("skills/steps.md", 1, "user"))
        with store.LOCK:  # distinct times: the refusal oldest, the skill's version newest
            store.connection().execute(
                "UPDATE proposals SET decided = '2026-01-01T00:00:00' WHERE id = ?", (refused["id"],)
            )
            store.connection().execute(
                "UPDATE proposals SET decided = '2026-01-02T00:00:00' WHERE id = ?", (accepted["id"],)
            )
            store.connection().execute("UPDATE skill_versions SET time = '2026-01-03T00:00:00'")
        order = [event.get("text") or event.get("skill") for event in learning.timeline()]
        self.assertEqual(order, ["skills/steps.md", "Acceptée", "Refusée"], "the newest first")
        self.assertEqual(len(learning.timeline(limit=2)), 2)

    def test_put_back_undoes_its_archive_proposal(self):
        self.old_skill("old.md")
        curator.run()
        (proposal,) = proposals.listing("proposed", kind=curator.KIND)
        proposals.accept(proposal["id"])
        self.assertEqual(learning.archived(), [{"name": "old.md", "title": "Old"}])
        learning.put_back("old.md")
        self.assertTrue((self.root / "skills" / "old.md").is_file())
        self.assertEqual(learning.archived(), [])
        self.assertEqual(proposals.get(proposal["id"])["status"], "undone", "both stay in step")

    def test_put_back_without_a_proposal_and_what_is_refused(self):
        archive = self.root / "skills" / curator.ARCHIVE
        archive.mkdir()
        (archive / "hand.md").write_text("# Hand\n", encoding="utf-8")
        with self.assertRaises(LookupError):
            learning.put_back("nowhere.md")
        (self.root / "skills" / "hand.md").write_text("# Another\n", encoding="utf-8")
        with self.assertRaises(ValueError):
            learning.put_back("hand.md")
        self.assertTrue((archive / "hand.md").is_file(), "a name taken: nothing moves")
        (self.root / "skills" / "hand.md").unlink()
        learning.put_back("hand.md")
        self.assertEqual((self.root / "skills" / "hand.md").read_text(encoding="utf-8"), "# Hand\n")


if __name__ == "__main__":
    unittest.main()
