"""Secrets are never stored in memory, skills, recipes, traces or logs (V2 SECURITY-008, F-8).

Every place that keeps text written by the model, a tool or a page goes through the shared detector
(`secret_detector`): memory and skills and recipes refuse the text (a memory, a skill may name a secret, never hold
one), traces and logs keep the line without the secret. The fixtures are the detector's own table of typical key
shapes, built at run time from pieces (`test_secret_detector`): no real secret anywhere, none written whole here.
The environment of workers, MCP servers and containers is tested in `test_process_ownership.py`, `test_child_env.py`
and `test_docker_workspace.py`.
"""

import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import test_projects as P  # its temporary data folder with every migration done (imported as a module: its tests do not run here)
import test_secret_detector as SD  # the table of fake secrets (imported as a module: its tests do not run here)

from lutin import action_log, app_context, change_review, memory_store, observatory, recipes, storage, traces  # noqa: E402

A = P.A

# A few shapes for the slower paths; every shape for the memory and the logs.
SOME = [SD.SECRETS[i] for i in (0, 4, 11, 16, 21, 24, 28)]


class Memory(P.Base):
    def test_a_note_with_a_secret_is_refused_in_the_store(self):
        for kind, text, _secret in SD.SECRETS:
            with self.assertRaises(ValueError, msg=kind):
                memory_store.add("Le déploiement utilise " + text, author="user", source="page")
        self.assertEqual(
            memory_store.add("La clé du déploiement est le secret « deploy_key ».", author="user", source="page")[
                "kind"
            ],
            "fact",
        )

    def test_a_note_with_a_secret_is_refused_before_the_store_exists(self):
        """Before M-4 the notes are lines of MEMOIRE.md: the same refusal, the file is not written."""
        with mock.patch.object(storage, "_memory_in_store", return_value=False):
            for kind, text, _secret in SD.SECRETS:
                with self.assertRaises(A.ToolError, msg=kind):
                    storage.add_note("Le déploiement utilise " + text, author="model")
            self.assertEqual(storage.read_memory("MEMOIRE.md"), "", "nothing written")
            storage.add_note("Le secret s'appelle deploy_key (Réglages > Secrets).", author="model")
        self.assertIn("deploy_key", storage.read_memory("MEMOIRE.md"), "a secret named by its id is kept")


class Skills(P.Base):
    def setUp(self):
        super().setUp()
        # a work folder outside Lutin's data (the tools refuse that one)
        self.main = Path(tempfile.mkdtemp(prefix="lutin-secret-skills-"))
        self.addCleanup(shutil.rmtree, self.main, ignore_errors=True)
        context = app_context.turn_root(self.main)
        context.__enter__()
        self.addCleanup(context.__exit__, None, None, None)
        (self.main / "skills").mkdir()
        self.skill = self.main / "skills" / "deploy.md"
        self.skill.write_bytes("# Déployer\n\nÀ lire quand on déploie.\n".encode())
        self.before = self.skill.read_bytes()

    def ctx(self):
        self.asked = []
        return {
            "accord": lambda title, detail, diff, auto=False: (self.asked.append(title), True)[1],
            "essai": False,
            "auto_ecriture": True,
            "stop": None,
            "tour": {"id": "t", "conversation": "abcdef01", "fichiers": {}},
            "conv": {"id": "abcdef01"},
        }

    def test_the_model_cannot_write_a_secret_into_a_skill(self):
        for kind, text, _secret in SOME:
            ctx = self.ctx()
            for name, args in (
                ("ecrire", {"chemin": "skills/deploy.md", "contenu": "# Déployer\n\nClé : " + text}),
                ("ecrire", {"chemin": "skills/new.md", "contenu": "# Nouvelle\n\n" + text}),
                ("modifier", {"chemin": "skills/deploy.md", "ancien": "on déploie", "nouveau": text}),
                ("creer_document", {"chemin": "skills/doc.md", "contenu": "# Doc\n\n" + text}),
            ):
                with self.assertRaises(A.ToolError, msg=(kind, name)) as refused:
                    change_review.call_tool(name, args, ctx)
                self.assertIn("secret", str(refused.exception).lower())
            self.assertEqual(self.asked, [], "refused before anything is asked")
        self.assertEqual(self.skill.read_bytes(), self.before)
        self.assertEqual(sorted(p.name for p in (self.main / "skills").iterdir()), ["deploy.md"])

    def test_a_skill_may_name_a_secret_and_another_file_may_hold_one(self):
        ctx = self.ctx()
        change_review.call_tool(
            "modifier",
            {"chemin": "skills/deploy.md", "ancien": "on déploie", "nouveau": "on déploie avec le secret deploy_key"},
            ctx,
        )
        self.assertIn("deploy_key", self.skill.read_text(encoding="utf-8"))
        # the project's own files are the person's business (a `.env` they asked for): not a skill, not refused here
        change_review.call_tool("ecrire", {"chemin": "config.txt", "contenu": SOME[0][1]}, ctx)
        self.assertTrue((self.main / "config.txt").is_file())

    def test_the_page_cannot_store_a_secret_in_a_skill(self):
        for kind, text, _secret in SOME:
            with self.assertRaises(ValueError, msg=kind):
                storage.write_skill("deploy.md", "# Déployer\n\n" + text)
        self.assertEqual(self.skill.read_bytes(), self.before)


class Recipes(P.Base):
    def recipe(self, **more):
        base = {"name": "deploy", "title": "Déployer", "goal": "Déploie le site.", "instructions": "Lance le script."}
        base.update(more)
        return base

    def test_a_recipe_holding_a_secret_is_refused(self):
        for kind, text, _secret in SOME:
            for field in ("goal", "instructions", "criteria"):
                with self.assertRaises(recipes.RecipeError, msg=(kind, field)) as refused:
                    recipes.save(self.recipe(**{field: "Utilise " + text}))
                self.assertEqual(refused.exception.code, "secret")
            with self.assertRaises(recipes.RecipeError, msg=kind):
                recipes.save(
                    self.recipe(parameters=[{"name": "key", "type": "string", "default": text, "required": False}])
                )
        self.assertFalse(recipes.folder().is_dir() and any(recipes.folder().glob("*.json")), "nothing saved")
        self.assertEqual(recipes.save(self.recipe(instructions="Le secret deploy_key sert au script."))["version"], 1)


class Logs(P.Base):
    """The logs keep the line, never the secret in it."""

    def assert_clean(self, path, secret, kind):
        written = path.read_text(encoding="utf-8")
        self.assertTrue(written, kind)
        self.assertNotIn(secret, written, f"{kind} reached {path.name}")

    def test_lutin_log(self):
        for kind, text, secret in SD.SECRETS:
            A.log_event("échec de l'outil : " + text)
            self.assert_clean(A.DATA / "lutin.log", secret, kind)

    def test_the_action_log(self):
        for kind, text, secret in SD.SECRETS:
            action_log.record_action({"conv": {"id": "c"}}, "executer", {"commande": "curl -d '" + text + "'"}, "ok")
            self.assert_clean(action_log.log_path(), secret, kind)
        self.assertEqual(action_log.read_log(1)[0]["outil"], "executer", "the line itself is kept")

    def test_the_observatory(self):
        path = A.DATA / "observatoire.jsonl"
        for kind, text, secret in SD.SECRETS:
            observatory.record("erreur", "c", message=text)
            self.assertNotIn(secret[:16], path.read_text(encoding="utf-8"), kind)
            # the observatory cuts its texts at 160 characters: a key that straddles the cut leaves no piece either
            observatory.record("erreur", "c", message="erreur " * 21 + text)
            self.assertNotIn(secret[:8], path.read_text(encoding="utf-8"), kind)

    def test_trace_content(self):
        for kind, text, secret in SD.SECRETS:
            self.assertNotIn(secret, json.dumps(traces.content({"arguments": {"commande": text}})), kind)


if __name__ == "__main__":
    unittest.main()
