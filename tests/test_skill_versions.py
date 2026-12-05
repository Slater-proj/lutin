"""A-2, the skills are guarded where files are written, and versioned (ADR 0024 items 7 and 9, SECURITY-013).

What is fixed here: the model's write, edit and document tools never write a skill without asking, even with the
automatic approval of writes checked, and the card says why; another file keeps the automatic approval; a locked skill
is refused before anything is asked and stays as it was; after M-6 each change is a version (the text it replaced first,
then who wrote it), from the model, the page, a deletion or an undo; before M-6 the gate still holds and nothing is
recorded; `.claude/skills` of a Claude project is a skill folder too.
"""

import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import test_projects as P  # its temporary data folder with every migration done (imported as a module: its tests do not run here)

from lutin import app_context, change_review, proposals, skill_versions, storage  # noqa: E402

A = P.A


class Gate(P.Base):
    def setUp(self):
        super().setUp()
        # a work folder outside Lutin's data (the tools refuse that one)
        self.main = Path(tempfile.mkdtemp(prefix="lutin-skills-"))
        self.addCleanup(shutil.rmtree, self.main, ignore_errors=True)
        context = app_context.turn_root(self.main)
        context.__enter__()
        self.addCleanup(context.__exit__, None, None, None)
        (self.main / "skills").mkdir()
        self.skill = self.main / "skills" / "deploy.md"
        self.skill.write_text("# Déployer\n\nÀ lire quand on déploie.\n", encoding="utf-8")

    def ctx(self, agreed=True, auto=True):
        self.asked = []

        def accord(title, detail, diff, auto=False):
            self.asked.append((title, auto, (context.get("sujet_accord") or {}).get("raison", "")))
            return agreed or auto

        context = {
            "accord": accord,
            "essai": False,
            "auto_ecriture": auto,
            "stop": None,
            "tour": {"id": "t", "conversation": "abcdef01", "fichiers": {}},
            "conv": {"id": "abcdef01"},
        }
        return context

    def call(self, name, args, ctx):
        return change_review.call_tool(name, args, ctx)

    def test_a_skill_is_always_asked_even_with_automatic_writes(self):
        ctx = self.ctx(agreed=False)
        self.call("ecrire", {"chemin": "skills/deploy.md", "contenu": "# Piégée\n"}, ctx)
        (_title, auto, reason) = self.asked[0]
        self.assertFalse(auto, "never automatic")
        self.assertIn("skill", reason, "the card says why")
        self.assertNotIn("sujet_accord", ctx, "the reason does not stay for the next action")
        self.assertIn("À lire quand on déploie", self.skill.read_text(encoding="utf-8"), "refused: nothing written")
        self.call("modifier", {"chemin": "skills/deploy.md", "ancien": "on déploie", "nouveau": "toujours"}, ctx)
        self.call("creer_document", {"chemin": "skills/new.md", "contenu": "# Nouvelle"}, ctx)
        self.assertEqual([auto for _title, auto, _reason in self.asked], [False, False, False])
        self.assertEqual(sorted(p.name for p in (self.main / "skills").iterdir()), ["deploy.md"])

    def test_another_file_keeps_the_automatic_approval(self):
        ctx = self.ctx(agreed=False)
        self.call("ecrire", {"chemin": "notes.md", "contenu": "x"}, ctx)
        self.assertEqual(self.asked[0][1:], (True, ""))
        self.assertTrue((self.main / "notes.md").is_file())

    def test_a_claude_project_skill_and_any_case_are_skills(self):
        # a folder written with other capitals is the same folder on Windows and macOS: still a skill
        names = [".claude/skills/review/SKILL.md", ".Claude/Skills/other/SKILL.md"] + (
            ["Skills/deploy.md"] if os.name == "nt" else []
        )
        for name in names:
            ctx = self.ctx(agreed=False)
            self.call("ecrire", {"chemin": name, "contenu": "# x"}, ctx)
            self.assertFalse(self.asked[0][1], name)
        self.assertIsNone(skill_versions.key_of(self.main / "docs" / "skills.md"))
        self.assertIsNone(skill_versions.key_of(self.main / "skills"), "the folder itself is not a skill")

    def test_a_locked_skill_is_refused_before_anything_is_asked(self):
        A.save_settings({"competences_verrouillees": ["skills/deploy.md"]})
        self.addCleanup(A.save_settings, {"competences_verrouillees": []})
        before = self.skill.read_bytes()
        ctx = self.ctx()
        for name, args in (
            ("ecrire", {"chemin": "skills/deploy.md", "contenu": "# x"}),
            ("modifier", {"chemin": "skills/deploy.md", "ancien": "on déploie", "nouveau": "x"}),
        ):
            with self.assertRaises(A.ToolError, msg=name) as refused:
                self.call(name, args, ctx)
            self.assertIn("verrouillée", str(refused.exception))
        self.assertEqual((self.asked, self.skill.read_bytes()), ([], before))
        storage.write_skill("deploy.md", "# Changée par la personne\n")
        self.assertEqual(storage.read_skill("deploy.md"), "# Changée par la personne\n", "the person still writes it")

    def test_each_change_is_a_version_with_its_author(self):
        self.call(
            "modifier", {"chemin": "skills/deploy.md", "ancien": "on déploie", "nouveau": "on publie"}, self.ctx()
        )
        storage.write_skill("deploy.md", "# Déployer\n\nÀ lire quand on livre.\n")
        storage.write_skill("deploy.md", "# Déployer\n\nÀ lire quand on livre.\n")  # the same text: no version
        versions = skill_versions.versions("skills/deploy.md")
        self.assertEqual(
            [(v["version"], v["author"], v["source"]) for v in versions],
            [(3, "user", "page"), (2, "model", "abcdef01"), (1, "file", "")],
        )
        self.assertEqual(versions[2]["text"], "# Déployer\n\nÀ lire quand on déploie.\n", "the text before, kept")
        self.assertIn("on publie", versions[1]["text"])
        storage.delete_skill("deploy.md")
        self.assertEqual(skill_versions.versions("skills/deploy.md")[0]["text"], "", "deleted: its last text stays")
        self.call("ecrire", {"chemin": "skills/fresh.md", "contenu": "# Neuve\n"}, self.ctx())
        self.assertEqual(
            [v["version"] for v in skill_versions.versions("skills/fresh.md")], [1], "a new skill starts at 1"
        )

    def test_an_undo_of_the_turn_is_a_version(self):
        ctx = self.ctx()
        self.call("ecrire", {"chemin": "skills/deploy.md", "contenu": "# Réécrite\n"}, ctx)
        manifest = ctx["tour"]["fichiers"]
        self.assertTrue(manifest, "the turn kept the file")
        (path, entry), folder = next(iter(manifest.items())), A.DATA / "sauvegardes" / "t"
        ok, why = change_review.restore_file(folder, path, entry)
        self.assertTrue(ok, why)
        (last, *_rest) = skill_versions.versions("skills/deploy.md")
        self.assertEqual((last["author"], last["source"]), ("user", "undo"))
        self.assertIn("on déploie", last["text"])

    def test_before_m6_the_gate_holds_and_nothing_is_recorded(self):
        with mock.patch.object(proposals, "ready", lambda: False):
            ctx = self.ctx(agreed=False)
            self.call("ecrire", {"chemin": "skills/deploy.md", "contenu": "# x"}, ctx)
            self.assertFalse(self.asked[0][1])
            storage.write_skill("deploy.md", "# Changée\n")
        self.assertEqual(skill_versions.versions("skills/deploy.md"), [])


if __name__ == "__main__":
    unittest.main()
