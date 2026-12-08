"""Sub-recipes (LEARNING-011): a recipe step that runs another recipe, with a depth limit and a cycle check.

What is fixed here: a step names a recipe and the values of its parameters (a value can be a placeholder of the outer
recipe); a recipe that names itself, or closes a loop through the recipes already saved, is refused at save; a chain
deeper than the limit, a fan-out wider than the limit and too many checks are refused at save and, for files edited by
hand, when the task is created. The sub-recipe's texts and checks join the outer recipe's brief and checks, so the
checks go through the same approval as any other, at the creation of the task; the outer recipe's tool list governs
(a sub-recipe never widens it). Nothing here starts a process."""

import json
from itertools import pairwise
import os
import tempfile
import unittest
from pathlib import Path

import context  # noqa: F401

_TEMP = Path(tempfile.mkdtemp(prefix="lutin-steps-"))
for key, value in {
    "LUTIN_RACINE": str(_TEMP / "projet"),
    "LUTIN_DONNEES": str(_TEMP / "donnees"),
    "LUTIN_MEMOIRE": str(_TEMP / "memoire"),
    "LUTIN_SANS_DEMARRAGE": "1",
    "LUTIN_SANS_GARDE": "1",
}.items():
    os.environ.setdefault(key, value)
(_TEMP / "projet").mkdir(exist_ok=True)

from lutin import core as _m  # noqa: E402
from lutin import mission  # noqa: E402
from lutin import recipes  # noqa: E402
from lutin import tasks  # noqa: E402


def recipe(name, **more):
    base = {"name": name, "goal": f"Goal of {name}."}
    base.update(more)
    return base


def step(name, **values):
    return {"recipe": name, "values": values}


def write_by_hand(data):
    """A recipe file as a person could edit it, past every check of `save`."""
    folder = recipes.folder()
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{data['name']}.json").write_bytes(json.dumps(data).encode("utf-8"))


class Base(unittest.TestCase):
    def setUp(self):
        base = recipes.folder()
        for path in sorted(base.rglob("*"), reverse=True) if base.is_dir() else []:
            path.unlink() if path.is_file() else path.rmdir()


class Shape(Base):
    def test_a_recipe_without_steps_has_an_empty_list(self):
        self.assertEqual(recipes.normalise(recipe("small"))["steps"], [])

    def test_a_step_is_checked(self):
        r = recipes.normalise(
            recipe(
                "outer",
                parameters=[{"name": "module", "type": "string"}],
                steps=[step("inner", module="{{module}}", level=3, fast=True, ratio=1.5, label="a {{module}} b")],
            )
        )
        self.assertEqual(r["steps"][0]["recipe"], "inner")
        self.assertEqual(r["steps"][0]["values"]["level"], 3)

    def test_what_a_step_cannot_hold(self):
        hidden = "a" + chr(0x202E)
        for bad, code in (
            ([{"recipe": "Bad Name"}], "invalid_recipe"),
            ([{"values": {}}], "invalid_recipe"),
            ([{"recipe": "inner", "other": 1}], "invalid_recipe"),
            (["inner"], "invalid_recipe"),
            ([{"recipe": "inner", "values": ["a"]}], "invalid_recipe"),
            ([{"recipe": "inner", "values": {"Bad": 1}}], "invalid_recipe"),
            ([{"recipe": "inner", "values": {"a": [1]}}], "invalid_recipe"),
            ([{"recipe": "inner", "values": {"a": hidden}}], "hidden_characters"),
            ([{"recipe": "inner", "values": {"a": "{{nope}}"}}], "invalid_recipe"),
            ([step("inner")] * (recipes.MAX_STEPS + 1), "invalid_recipe"),
            ([step("outer")], "recipe_cycle"),
            ("inner", "invalid_recipe"),
        ):
            with self.subTest(bad=bad), self.assertRaises(recipes.RecipeError) as caught:
                recipes.normalise(recipe("outer", steps=bad))
            self.assertEqual(caught.exception.code, code, bad)


class Saving(Base):
    def test_a_recipe_that_closes_a_loop_through_saved_recipes_is_refused(self):
        recipes.save(recipe("a", steps=[step("b")]))  # b is not saved yet: allowed
        with self.assertRaises(recipes.RecipeError) as caught:
            recipes.save(recipe("b", steps=[step("a")]))
        self.assertEqual(caught.exception.code, "recipe_cycle")
        recipes.save(recipe("b"))
        with self.assertRaises(recipes.RecipeError) as caught:
            recipes.save(recipe("b", steps=[step("a")]))
        self.assertEqual(caught.exception.code, "recipe_cycle", "now that a really holds b")
        self.assertEqual(recipes.load("b")["steps"], [], "the refused text was not saved")

    def test_a_longer_loop_is_found_too(self):
        recipes.save(recipe("c"))
        recipes.save(recipe("b", steps=[step("c")]))
        recipes.save(recipe("a", steps=[step("b")]))
        with self.assertRaises(recipes.RecipeError) as caught:
            recipes.save(recipe("c", steps=[step("a")]))
        self.assertEqual(caught.exception.code, "recipe_cycle")

    def test_the_depth_is_bounded(self):
        names = ["r%d" % i for i in range(recipes.MAX_DEPTH + 2)]  # r0 is the deepest
        recipes.save(recipe(names[0]))
        for lower, upper in pairwise(names):
            if names.index(upper) <= recipes.MAX_DEPTH:
                recipes.save(recipe(upper, steps=[step(lower)]))
        # the top of a chain of exactly MAX_DEPTH levels was saved; one more level is refused
        with self.assertRaises(recipes.RecipeError) as caught:
            recipes.save(recipe(names[-1], steps=[step(names[-2])]))
        self.assertEqual(caught.exception.code, "too_deep")

    def test_a_step_on_a_recipe_that_does_not_exist_yet_is_saved_and_refused_when_used(self):
        recipes.save(recipe("outer", steps=[step("later")]))
        with self.assertRaises(recipes.RecipeError) as caught:
            recipes.fill(recipes.load("outer"), {})
        self.assertEqual(caught.exception.code, "not_found")
        self.assertIn("later", caught.exception.message)


class Expansion(Base):
    def setUp(self):
        super().setUp()
        recipes.save(
            recipe(
                "inner",
                title="Inner work",
                instructions="Work on {{module}} at level {{level}}.",
                criteria="Inner is fine.",
                skills=["tests"],
                tools=["lire"],
                parameters=[
                    {"name": "module", "type": "string"},
                    {"name": "level", "type": "integer", "required": False, "default": 2},
                ],
                checks=[{"name": "unit", "command": "python -m unittest {{module}}"}],
            )
        )

    def outer(self, **more):
        data = recipe(
            "outer",
            parameters=[{"name": "module", "type": "string"}],
            steps=[step("inner", module="{{module}}")],
            checks=[{"name": "final", "command": "echo done"}],
            skills=["review"],
        )
        data.update(more)
        return recipes.save(data)

    def test_the_sub_recipe_is_filled_with_the_outer_values_and_its_own_defaults(self):
        filled = recipes.fill(self.outer(), {"module": "store"})
        (sub,) = filled["steps"]
        self.assertEqual(
            (sub["recipe"], sub["title"], sub["values"], sub["instructions"], sub["criteria"]),
            ("inner", "Inner work", {"module": "store", "level": 2}, "Work on store at level 2.", "Inner is fine."),
        )

    def test_a_value_is_typed_by_the_sub_recipe_and_a_whole_placeholder_keeps_the_outer_type(self):
        recipes.save(
            recipe(
                "outer2",
                parameters=[{"name": "n", "type": "integer"}, {"name": "m", "type": "string"}],
                steps=[step("inner", module="pkg-{{m}}", level="{{n}}")],
            )
        )
        (sub,) = recipes.fill(recipes.load("outer2"), {"n": 5, "m": "core"})["steps"]
        self.assertEqual(sub["values"], {"module": "pkg-core", "level": 5})
        with self.assertRaises(recipes.RecipeError) as caught:
            recipes.fill(recipes.load("outer2"), {"n": 5, "m": "x"} | {"n": "nine"})
        self.assertEqual(caught.exception.code, "invalid_value")

    def test_the_checks_of_the_sub_recipe_come_first_and_are_named_after_it(self):
        filled = recipes.fill(self.outer(), {"module": "store"})
        commands = [c["command"] for c in filled["checks"]]
        self.assertEqual(commands, ["python -m unittest store", "echo done"])
        self.assertIn("inner", filled["checks"][0]["name"])
        self.assertIn("unit", filled["checks"][0]["name"])
        self.assertEqual(filled["checks"][1]["name"], "final")

    def test_a_value_placed_in_a_check_of_the_sub_recipe_cannot_add_a_command(self):
        with self.assertRaises(recipes.RecipeError) as caught:
            recipes.fill(self.outer(), {"module": "store & del x"})
        self.assertEqual(caught.exception.code, "invalid_value")

    def test_a_missing_or_unknown_value_for_the_sub_recipe_is_refused(self):
        recipes.save(recipe("lacking", steps=[step("inner")]))
        with self.assertRaises(recipes.RecipeError) as caught:
            recipes.fill(recipes.load("lacking"), {})
        self.assertEqual(caught.exception.code, "invalid_value")
        recipes.save(recipe("extra", steps=[step("inner", module="a", colour="red")]))
        with self.assertRaises(recipes.RecipeError) as caught:
            recipes.fill(recipes.load("extra"), {})
        self.assertEqual(caught.exception.code, "invalid_value")

    def test_the_skills_join_and_the_outer_tools_govern(self):
        filled = recipes.fill(self.outer(tools=["lire", "chercher"]), {"module": "store"})
        self.assertEqual(filled["skills"], ["review", "tests"])
        self.assertEqual(filled["tools"], ["lire", "chercher"], "the sub-recipe's own list is not added")
        free = recipes.fill(self.outer(tools=[]), {"module": "store"})
        self.assertEqual(free["tools"], [], "an outer recipe with every tool is not restricted by the inner one")

    def test_the_brief_names_each_step_with_its_texts(self):
        r = self.outer()
        filled = recipes.fill(r, {"module": "store"})
        text = recipes.brief(r, filled, filled["checks"])
        for part in (
            "Goal of outer.",
            "Inner work",
            "Goal of inner.",
            "Work on store at level 2.",
            "Inner is fine.",
            "tests",
        ):
            self.assertIn(part, text)
        self.assertLess(text.index("Goal of outer."), text.index("Goal of inner."))

    def test_the_same_recipe_twice_with_other_values_gets_distinct_check_names(self):
        recipes.save(recipe("twice", steps=[step("inner", module="a"), step("inner", module="b")]))
        names = [c["name"] for c in recipes.fill(recipes.load("twice"), {})["checks"]]
        self.assertEqual(len(set(names)), 2)

    def test_a_file_edited_by_hand_into_a_loop_is_refused_when_used(self):
        write_by_hand(recipes.normalise(recipe("p")) | {"steps": [step("q")]})
        write_by_hand(recipes.normalise(recipe("q")) | {"steps": [step("p")]})
        with self.assertRaises(recipes.RecipeError) as caught:
            recipes.fill(recipes.load("p"), {})
        self.assertEqual(caught.exception.code, "recipe_cycle")

    def test_a_chain_edited_by_hand_beyond_the_limit_is_refused_when_used(self):
        count = recipes.MAX_DEPTH + 2
        for i in range(count):
            data = recipes.normalise(recipe("d%d" % i))
            if i + 1 < count:
                data["steps"] = [step("d%d" % (i + 1))]
            write_by_hand(data)
        with self.assertRaises(recipes.RecipeError) as caught:
            recipes.fill(recipes.load("d0"), {})
        self.assertEqual(caught.exception.code, "too_deep")

    def test_a_fan_out_beyond_the_limit_is_refused(self):
        recipes.save(recipe("leaf"))
        for i in range(recipes.MAX_STEPS):
            recipes.save(recipe("mid%d" % i, steps=[step("leaf")] * recipes.MAX_STEPS))
        recipes.save(recipe("wide", steps=[step("mid%d" % i) for i in range(recipes.MAX_STEPS)]))
        with self.assertRaises(recipes.RecipeError) as caught:
            recipes.fill(recipes.load("wide"), {})
        self.assertEqual(caught.exception.code, "too_many")

    def test_too_many_checks_in_all_are_refused(self):
        checks = [{"name": "c%d" % i, "command": "echo %d" % i} for i in range(recipes.MAX_CHECKS)]
        recipes.save(recipe("heavy", checks=checks))
        recipes.save(recipe("two", steps=[step("heavy"), step("heavy")], checks=checks))
        with self.assertRaises(recipes.RecipeError) as caught:
            recipes.fill(recipes.load("two"), {})
        self.assertEqual(caught.exception.code, "too_many")


class Starting(Base):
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
        super().setUp()
        for m in mission.read():
            mission.action("supprimer", {"id": m["id"]})
        recipes.save(recipe("inner", checks=[{"name": "unit", "command": "python inner_check.py"}]))
        recipes.save(
            recipe("outer", steps=[step("inner")], checks=[{"name": "final", "command": "python final_check.py"}])
        )

    def test_the_checks_of_the_sub_recipe_are_shown_for_the_approval_with_the_others(self):
        with self.assertRaises(recipes.RecipeError) as caught:
            recipes.start("outer", {}, "principal")
        self.assertEqual(caught.exception.code, "checks_need_approval")
        self.assertEqual(
            [c["command"] for c in caught.exception.checks], ["python inner_check.py", "python final_check.py"]
        )
        self.assertEqual(mission.read(), [], "nothing started before the approval")

    def test_the_mission_keeps_the_recipe_and_its_steps_and_all_the_checks(self):
        m = recipes.start("outer", {}, "principal", approve=True)
        self.assertEqual(
            m["recette"],
            {"name": "outer", "version": 1, "steps": [{"name": "inner", "version": 1}]},
        )
        self.assertEqual([c["command"] for c in m["controles"]], ["python inner_check.py", "python final_check.py"])
        self.assertTrue(all(c["approved"] for c in m["controles"]))
        self.assertIn("Goal of inner.", m["cahier"])
        (shown,) = [e["detail"] for e in tasks.events(tasks.task_id("mission", m["id"])) if e["type"] == "recipe"]
        self.assertEqual(shown["steps"], [{"name": "inner", "version": 1}])

    def test_the_mission_offers_the_outer_tools_only(self):
        recipes.save(recipe("narrow", tools=["lire"], steps=[step("inner")]))
        recipes.save(recipe("greedy", tools=["ecrire", "modifier"]))
        recipes.save(recipe("outer2", tools=["lire"], steps=[step("greedy")]))
        self.assertEqual(recipes.start("outer2", {}, "principal")["outils"], ["lire"])

    def test_a_recipe_without_steps_keeps_the_mission_as_before(self):
        recipes.save(recipe("plain"))
        m = recipes.start("plain", {}, "principal")
        self.assertEqual(m["recette"], {"name": "plain", "version": 1})


if __name__ == "__main__":
    unittest.main()
