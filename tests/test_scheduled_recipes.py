"""Recipes for scheduled tasks (LEARNING-011): a scheduled task names a recipe and its parameters.

What is fixed here: the checks of the recipe are decided when the task is created (a refused one refuses the task, one
that needs an approval is shown and approved there); the approval belongs to the TASK, as the exact commands, and never
to the recipe file; a run starts the recipe's mission with only those commands approved, so a recipe changed since, or
a rule added since, stops the run instead of running something nobody read; the run is read-only unless the person
asked for an autonomous mission when creating the task (by default the mission is a dry run); a run is noted like any
other (conversation, history, notification, retries) and does not overlap the mission of the run before."""

import json
import os
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

import context  # noqa: F401

_TEMP = Path(tempfile.mkdtemp(prefix="lutin-schedrecipes-"))
for key, value in {
    "LUTIN_RACINE": str(_TEMP / "projet"),
    "LUTIN_DONNEES": str(_TEMP / "donnees"),
    "LUTIN_MEMOIRE": str(_TEMP / "memoire"),
    "LUTIN_SANS_DEMARRAGE": "1",
    "LUTIN_SANS_GARDE": "1",
}.items():
    os.environ.setdefault(key, value)
(_TEMP / "projet").mkdir(exist_ok=True)

from lutin import approval_rules  # noqa: E402
from lutin import core as _m  # noqa: E402
from lutin import mission, notifications, recipes  # noqa: E402
from lutin import scheduled_tasks as tasks  # noqa: E402

MONDAY = datetime(2026, 11, 9, 8, 30)
CHECK = "python check.py"


def recipe(**more):
    base = {
        "name": "nightly",
        "title": "Nightly check",
        "goal": "Check the module {{module}}.",
        "parameters": [
            {"name": "module", "type": "string"},
            {"name": "level", "type": "integer", "required": False, "default": 2},
        ],
        "checks": [{"name": "tests", "command": CHECK + " {{module}}"}],
    }
    base.update(more)
    return base


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = _TEMP / "travail"
        cls.folder.mkdir(exist_ok=True)
        cls.real_config = _m.read_config
        _m.read_config = lambda: {"emplacements": {"travail": str(cls.folder)}}

    @classmethod
    def tearDownClass(cls):
        _m.read_config = cls.real_config

    def setUp(self):
        tasks._write([])
        tasks.RUNNING.clear()
        self.now = MONDAY
        self.sent = []
        for patch in (
            mock.patch.object(tasks, "_now", lambda: self.now),
            mock.patch.object(notifications, "find", lambda ident: {"id": ident} if ident == "c1" else None),
            mock.patch.object(
                notifications, "send", lambda channel, title, text: self.sent.append((channel, title, text))
            ),
            mock.patch.object(_m, "turn", mock.Mock(side_effect=AssertionError("a recipe run asks no model turn"))),
        ):
            patch.start()
            self.addCleanup(patch.stop)
        for m in mission.read():
            mission.action("supprimer", {"id": m["id"]})
        base = recipes.folder()
        for path in sorted(base.rglob("*"), reverse=True) if base.is_dir() else []:
            path.unlink() if path.is_file() else path.rmdir()
        recipes.save(recipe())

    def add(self, **more):
        fields = {
            "nom": "Nightly",
            "prompt": "",
            "heure": "02:00",
            "jours": [0],
            "travail": "principal",
            "recipe": {"name": "nightly", "values": {"module": "store"}, "autonomous": True, "approve_checks": True},
        }
        fields.update(more)
        return tasks.add(**fields)

    def stored(self, ident):
        return next(t for t in tasks.read() if t["id"] == ident)

    def due_run(self, ident):
        tasks.modify(ident, cree=(MONDAY - timedelta(days=3)).isoformat())
        return tasks.run_first_due(MONDAY)


class Creation(Base):
    def test_a_check_that_needs_an_approval_is_shown_and_refuses_the_task_until_approved(self):
        with self.assertRaises(recipes.RecipeError) as caught:
            self.add(recipe={"name": "nightly", "values": {"module": "store"}, "autonomous": True})
        self.assertEqual(caught.exception.code, "checks_need_approval")
        self.assertEqual([c["command"] for c in caught.exception.checks], [CHECK + " store"])
        self.assertEqual(tasks.read(), [], "nothing stored")
        t = self.add()
        self.assertEqual(
            t["recette"],
            {
                "name": "nightly",
                "version": 1,
                "valeurs": {"module": "store", "level": 2},
                "autonome": True,
                "approuvees": [CHECK + " store"],
                "controles": [{"name": "tests", "command": CHECK + " store", "approved": True}],
            },
        )

    def test_a_dry_run_task_needs_no_approval_because_nothing_runs(self):
        t = self.add(recipe={"name": "nightly", "values": {"module": "store"}})
        self.assertEqual(
            (t["recette"]["autonome"], t["recette"]["approuvees"], t["recette"]["controles"]), (False, [], [])
        )

    def test_a_check_a_rule_allows_needs_no_approval_and_a_refused_one_refuses_the_task(self):
        allow = [{"id": "a", "effect": "allow", "command": "python *"}]
        with mock.patch.object(approval_rules, "user_rules", lambda: allow):
            t = self.add(recipe={"name": "nightly", "values": {"module": "store"}, "autonomous": True})
        self.assertEqual(t["recette"]["approuvees"], [], "a rule lets it run: nothing was approved")
        deny = [{"id": "d", "effect": "deny", "command": "python *"}]
        with (
            mock.patch.object(approval_rules, "user_rules", lambda: deny),
            self.assertRaises(recipes.RecipeError) as caught,
        ):
            self.add(
                recipe={"name": "nightly", "values": {"module": "store"}, "autonomous": True, "approve_checks": True}
            )
        self.assertEqual(caught.exception.code, "check_refused")

    def test_what_is_wrong_with_the_recipe_the_values_or_the_folder_is_said(self):
        for recipe_arg, folder, code in (
            ({"name": "nope", "values": {}}, "principal", "not_found"),
            ({"name": "nightly", "values": {}}, "principal", "invalid_value"),
            ({"name": "nightly", "values": {"module": "a", "x": 1}}, "principal", "invalid_value"),
            ({"name": "nightly", "values": {"module": "a b"}, "autonomous": True, "approve_checks": True}, "principal", "invalid_value"),
            ({"name": "nightly", "values": {"module": "a"}}, "", "invalid_value"),
            ({"name": "nightly", "values": {"module": "a"}}, "nowhere", "invalid_value"),
        ):  # fmt: skip
            with self.subTest(recipe=recipe_arg, folder=folder), self.assertRaises(recipes.RecipeError) as caught:
                self.add(recipe=recipe_arg, travail=folder)
            self.assertEqual(caught.exception.code, code)
        for bad in ({"values": {}}, {"name": "nightly", "approved": ["x"]}, "nightly", {"name": 5}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.add(recipe=bad)
        self.assertEqual(tasks.read(), [])

    def test_the_approval_is_in_the_task_and_never_in_the_recipe_file(self):
        self.add()
        self.assertNotIn("approved", (recipes.folder() / "nightly.json").read_bytes().decode("utf-8"))
        self.assertNotIn("approuv", (recipes.folder() / "nightly.json").read_bytes().decode("utf-8"))

    def test_the_request_is_optional_for_a_recipe_task_only(self):
        self.assertTrue(self.add()["prompt"], "a default text names the recipe")
        with self.assertRaises(ValueError):
            tasks.add("Plain", "", "08:00", [0])

    def test_a_recipe_with_sub_recipes_approves_the_checks_of_all_of_them(self):
        recipes.save({"name": "inner", "goal": "Inner.", "checks": [{"name": "unit", "command": "python inner.py"}]})
        recipes.save(recipe(steps=[{"recipe": "inner"}]))
        with self.assertRaises(recipes.RecipeError) as caught:
            self.add(recipe={"name": "nightly", "values": {"module": "store"}, "autonomous": True})
        self.assertEqual([c["command"] for c in caught.exception.checks], ["python inner.py", CHECK + " store"])
        t = self.add()
        self.assertEqual(t["recette"]["approuvees"], ["python inner.py", CHECK + " store"])


class Running(Base):
    def test_a_run_starts_the_mission_with_the_approved_checks_and_notes_it(self):
        t = self.add(notifier="c1")
        self.assertEqual(self.due_run(t["id"]), t["id"])
        (m,) = mission.read()
        self.assertEqual(
            (m["recette"], m["autonome"], m["dossier"]), ({"name": "nightly", "version": 1}, True, str(self.folder))
        )
        self.assertEqual([(c["command"], c["approved"]) for c in m["controles"]], [(CHECK + " store", True)])
        self.assertIn("Check the module store.", m["cahier"])
        task = self.stored(t["id"])
        self.assertEqual(
            (task["derniere_etat"], task["derniere_mission"], task["historique"][0]["etat"]), ("ok", m["id"], "ok")
        )
        conv = _m.conv_read(task["derniere_conv"])
        self.assertIn(m["nom"], conv["messages"][-1]["content"])
        self.assertEqual(self.sent[-1][0], "c1")

    def test_by_default_the_mission_is_a_dry_run(self):
        t = self.add(recipe={"name": "nightly", "values": {"module": "store"}})
        self.due_run(t["id"])
        (m,) = mission.read()
        self.assertEqual((m["autonome"], m["controles"]), (False, []))

    def test_a_recipe_whose_checks_changed_since_the_approval_stops_the_run(self):
        t = self.add()
        recipes.save(recipe(checks=[{"name": "tests", "command": "python other.py {{module}}"}]))
        self.due_run(t["id"])
        task = self.stored(t["id"])
        self.assertEqual(mission.read(), [], "no mission: nobody approved this command")
        self.assertEqual(task["derniere_etat"], "erreur")
        self.assertIn("approuve", task["derniere_erreur"].lower())

    def test_a_recipe_changed_in_its_text_only_runs_and_says_its_new_version(self):
        t = self.add()
        recipes.save(recipe(goal="Better check of {{module}}."))
        self.due_run(t["id"])
        (m,) = mission.read()
        self.assertIn("Better check of store.", m["cahier"])
        self.assertIn("2", _m.conv_read(self.stored(t["id"])["derniere_conv"])["messages"][-1]["content"])

    def test_a_rule_added_since_stops_the_run(self):
        t = self.add()
        deny = [{"id": "d", "effect": "deny", "command": "python *"}]
        with mock.patch.object(approval_rules, "user_rules", lambda: deny):
            self.due_run(t["id"])
        self.assertEqual((mission.read(), self.stored(t["id"])["derniere_etat"]), ([], "erreur"))

    def test_a_deleted_recipe_is_an_error_not_a_silence(self):
        t = self.add()
        recipes.delete("nightly")
        self.due_run(t["id"])
        self.assertEqual(self.stored(t["id"])["derniere_etat"], "erreur")
        self.assertTrue(self.stored(t["id"])["derniere_erreur"])

    def test_a_run_does_not_overlap_the_unfinished_mission_of_the_run_before(self):
        t = self.add(cron_text="0 * * * *", trigger="cron", heure="", jours=[])
        tasks.modify(t["id"], cree=(MONDAY - timedelta(hours=5)).isoformat())
        self.assertEqual(tasks.run_first_due(MONDAY), t["id"])
        self.now = MONDAY + timedelta(hours=1)
        self.assertEqual(tasks.run_first_due(self.now), t["id"])
        self.assertEqual(len(mission.read()), 1, "the first mission is still going on")
        self.assertEqual(self.stored(t["id"])["derniere_etat"], "erreur")
        mission.modify(mission.read()[0]["id"], etat="terminee")
        self.now = MONDAY + timedelta(hours=2)
        self.assertEqual(tasks.run_first_due(self.now), t["id"])
        self.assertEqual((len(mission.read()), self.stored(t["id"])["derniere_etat"]), (2, "ok"))

    def test_a_failed_start_is_retried_like_any_other_failed_run(self):
        t = self.add(retries=1)
        recipes.delete("nightly")
        self.due_run(t["id"])
        self.assertEqual(self.stored(t["id"])["derniere_etat"], "nouvel_essai")
        recipes.save(recipe())
        self.now = datetime.fromisoformat(self.stored(t["id"])["essai_a"]) + timedelta(seconds=1)
        self.assertEqual(tasks.run_first_due(self.now), t["id"])
        self.assertEqual((self.stored(t["id"])["derniere_etat"], len(mission.read())), ("ok", 1))

    def test_a_recipe_run_is_never_a_model_turn_and_the_machine_being_busy_does_not_stop_it(self):
        t = self.add()
        tasks.modify(t["id"], cree=(MONDAY - timedelta(days=3)).isoformat())
        busy = mock.patch.dict(_m.ACTIVE_TURNS, {"other": mock.Mock()})
        with busy:
            self.assertIsNone(tasks.run_first_due(MONDAY), "the loop still waits for a free machine")
        self.assertEqual(tasks.run_first_due(MONDAY), t["id"])


class Changing(Base):
    def test_the_recipe_is_changed_removed_and_kept(self):
        t = self.add()
        again = tasks.change(t["id"], "Renamed", "", "02:00", [0], "principal", "", "")
        self.assertEqual((again["nom"], again["recette"]["name"]), ("Renamed", "nightly"), "kept when not given")
        changed = tasks.change(
            t["id"], "Renamed", "", "02:00", [0], "principal", "", "",
            recipe={"name": "nightly", "values": {"module": "other"}, "autonomous": True, "approve_checks": True},
        )  # fmt: skip
        self.assertEqual(changed["recette"]["approuvees"], [CHECK + " other"])
        removed = tasks.change(t["id"], "Renamed", "Do it.", "02:00", [0], "principal", "", "", recipe=None)
        self.assertNotIn("recette", removed)

    def test_a_new_folder_needs_the_recipe_again_because_the_approval_was_for_the_old_one(self):
        t = self.add()
        other = _TEMP / "autre"
        other.mkdir(exist_ok=True)
        config = {
            "emplacements": {
                "travail": str(self.folder),
                "travaux": [{"id": "autre", "nom": "Autre", "chemin": str(other)}],
            }
        }
        with mock.patch.object(_m, "read_config", lambda: config):
            with self.assertRaises(ValueError):
                tasks.change(t["id"], "Nightly", "", "02:00", [0], "autre", "", "")
            moved = tasks.change(
                t["id"], "Nightly", "", "02:00", [0], "autre", "", "",
                recipe={"name": "nightly", "values": {"module": "store"}, "autonomous": True, "approve_checks": True},
            )  # fmt: skip
        self.assertEqual(moved["travail"], "autre")

    def test_the_task_file_is_valid_json_with_the_approval_inside_the_task(self):
        self.add()
        data = json.loads(tasks.path().read_bytes().decode("utf-8"))
        self.assertEqual(data[0]["recette"]["approuvees"], [CHECK + " store"])


class Skills(Base):
    def test_the_curator_does_not_archive_a_skill_a_scheduled_recipe_reads(self):
        from lutin import curator

        recipes.save(recipe(skills=["nightly-skill"]))
        self.add()
        self.assertIn("nightly-skill", curator.skills_named_by_tasks())


if __name__ == "__main__":
    unittest.main()
