"""`/api/v1/recipes` (V2 E-3, ADR 0025 points 5 and 5b), on the real server of tests/test_api_v1.py.

What is fixed here: a recipe is saved (201, then 200 with the next version), listed, read back as it is shared
(without any approval) and deleted; an invalid one is refused with its code; a task started from a recipe whose check
needs an approval answers 409 with the command to read and starts nothing, then starts with `approve_checks`; the
mission names its recipe; a refused check answers 409; a device without the configurator right reads but neither
saves nor starts.
"""

import json
import os
import shutil
import sys
import tempfile
import unittest
import unittest.mock

import test_api_v1 as V  # its temporary folders, its server and its callers (imported as a module: its tests do not run here)

from lutin import security as S  # noqa: E402
from lutin import approval_rules, ready_recipes, recipes  # noqa: E402

A = V.A
CHECK = f'"{sys.executable}" -c "print(1)"'


def setUpModule():
    V.setUpModule()


def call(method, path, body=None, who=None):
    return V.call(method, path, V.OWNER if who is None else who, body)


def recipe(**more):
    return {
        "name": "release-notes",
        "title": "Notes de version",
        "goal": "Écris les notes de la version {{version}}.",
        "parameters": [{"name": "version", "type": "string"}],
        "checks": [{"name": "build", "command": CHECK + " {{version}}", "timeout": 30}],
        **more,
    }


class Recipes(unittest.TestCase):
    def setUp(self):
        shutil.rmtree(recipes.folder(), ignore_errors=True)
        for task in call("GET", "/api/v1/scheduled-tasks")[1]["tasks"]:
            call("DELETE", "/api/v1/scheduled-tasks/" + task["id"])
        folder = tempfile.mkdtemp(prefix="lutin-recipe-folder-")
        self.addCleanup(lambda: shutil.rmtree(folder, ignore_errors=True))
        self.project = call("POST", "/api/v1/projects", {"path": folder, "name": "Recipe folder"})[1]["projects"][-1][
            "id"
        ]
        self.addCleanup(lambda: call("DELETE", "/api/v1/projects/" + self.project))
        self.addCleanup(
            lambda: [
                call("DELETE", "/api/v1/missions/" + entry["id"])
                for entry in call("GET", "/api/v1/missions")[1]["missions"]
            ]
        )

    def test_save_list_read_and_delete(self):
        status, saved = call("POST", "/api/v1/recipes", recipe())
        self.assertEqual((status, saved["version"]), (201, 1), saved)
        status, saved = call("POST", "/api/v1/recipes", recipe(title="Notes"))
        self.assertEqual((status, saved["version"]), (200, 2))
        status, listed = call("GET", "/api/v1/recipes")
        self.assertEqual(
            (status, [(r["name"], r["title"]) for r in listed["recipes"]]), (200, [("release-notes", "Notes")])
        )
        status, shared = call("GET", "/api/v1/recipes/release-notes")
        self.assertEqual((status, shared["format"], shared["checks"][0]["command"]), (200, 1, CHECK + " {{version}}"))
        self.assertNotIn("approved", str(shared))
        self.assertEqual(call("GET", "/api/v1/recipes/nope")[0], 404)
        self.assertEqual(call("DELETE", "/api/v1/recipes/release-notes")[1], {"recipes": []})
        self.assertEqual(call("DELETE", "/api/v1/recipes/release-notes")[0], 404)

    def test_the_ready_recipes_are_offered_until_they_are_added(self):
        """3.0 C.7: whole recipes, written nowhere; one added as it is offered starts from its form and leaves the offer."""
        offered = call("GET", "/api/v1/recipes")[1]["ready"]
        self.assertGreaterEqual(len(offered), 5)
        self.assertFalse(recipes.folder().is_dir() and list(recipes.folder().glob("*.json")), "nothing is written")
        chosen = next(r for r in offered if r["name"] == "explain-project")
        self.assertEqual(chosen["parameters"][0]["default"], "VISITE.md")
        self.assertNotIn("executer", chosen["tools"], "it reads, and writes its report")
        status, saved = call("POST", "/api/v1/recipes", chosen)
        self.assertEqual((status, saved["version"]), (201, 1), saved)
        listed = call("GET", "/api/v1/recipes")[1]
        self.assertEqual([r["name"] for r in listed["recipes"]], ["explain-project"])
        self.assertNotIn("explain-project", [r["name"] for r in listed["ready"]])
        self.assertEqual(call("DELETE", "/api/v1/recipes/explain-project")[0], 200)
        self.assertEqual(len(call("GET", "/api/v1/recipes")[1]["ready"]), len(offered))

    def test_every_ready_recipe_can_be_saved_and_filled(self):
        """Each one passes the checks of a recipe in both languages, and takes a value for each of its parameters."""
        for language in ("fr", "en"):
            with self.subTest(language), unittest.mock.patch.dict(os.environ, {"LUTIN_LANGUE": language}):
                for one in ready_recipes.offered(set()):
                    values = {p["name"]: p.get("default", "src/app.py") for p in one["parameters"]}
                    filled = recipes.fill(one, values)
                    self.assertNotIn("{{", json.dumps(filled, ensure_ascii=False), one["name"])
                    self.assertLessEqual(len(one["goal"]), 300, "shown whole in the list")

    def test_an_invalid_recipe_is_refused_with_its_code(self):
        for body, code in (
            ({"name": "x"}, "invalid_recipe"),
            (recipe(goal="{{nope}}"), "invalid_recipe"),
            (recipe(goal="a" + chr(0x200B)), "hidden_characters"),
            (recipe(checks=[{"name": "c", "command": "rm -rf /"}]), "check_refused"),
        ):
            status, answer = call("POST", "/api/v1/recipes", body)
            self.assertEqual((status >= 400, answer["error"]["code"]), (True, code), body)
        self.assertEqual(call("GET", "/api/v1/recipes")[1]["recipes"], [])

    def test_a_task_waits_for_the_approval_of_its_checks_then_starts(self):
        call("POST", "/api/v1/recipes", recipe())
        path = "/api/v1/recipes/release-notes/tasks"
        status, answer = call("POST", path, {"project": self.project, "values": {"version": "2.0"}})
        self.assertEqual((status, answer["error"]["code"]), (409, "checks_need_approval"))
        self.assertEqual([c["command"] for c in answer["error"]["checks"]], [CHECK + " 2.0"])
        self.assertEqual(call("GET", "/api/v1/missions")[1]["missions"], [], "nothing started")
        status, started = call(
            "POST", path, {"project": self.project, "values": {"version": "2.0"}, "approve_checks": True}
        )
        self.assertEqual(status, 201, started)
        self.assertEqual(
            (
                started["name"],
                started["recipe"]["name"],
                started["recipe"]["version"],
                started["recipe"]["max_attempts"],
            ),
            ("Notes de version", "release-notes", 1, 3),
        )
        self.assertIn("2.0", started["brief"])
        self.assertEqual([c["name"] for c in started["recipe"]["checks"]], ["build"])
        listed = call("GET", "/api/v1/missions")[1]["missions"]
        self.assertEqual([m["recipe"]["name"] for m in listed], ["release-notes"])

    def test_what_a_task_refuses(self):
        call("POST", "/api/v1/recipes", recipe())
        path = "/api/v1/recipes/release-notes/tasks"
        for body in (
            {"project": self.project, "values": {"version": "a b"}, "approve_checks": True},  # a value with a space
            {"project": self.project, "values": {}, "approve_checks": True},  # the value is missing
            {"project": self.project, "approve_checks": "yes"},
            {"project": self.project, "hours": 0},
            {"project": self.project, "other": 1},
        ):
            status, answer = call("POST", path, body)
            self.assertEqual(status, 400, (body, answer))
        self.assertEqual(call("POST", "/api/v1/recipes/nope/tasks", {"project": self.project})[0], 404)
        deny = [{"id": "d", "effect": "deny", "command": CHECK + " 2"}]
        real = approval_rules.user_rules
        approval_rules.user_rules = lambda: deny
        try:
            status, answer = call(
                "POST", path, {"project": self.project, "values": {"version": "2"}, "approve_checks": True}
            )
        finally:
            approval_rules.user_rules = real
        self.assertEqual((status, answer["error"]["code"]), (409, "check_refused"))

    def test_a_recipe_with_a_step_is_listed_with_it_and_a_loop_is_refused(self):
        call("POST", "/api/v1/recipes", {"name": "inner", "goal": "Inner."})
        status, saved = call("POST", "/api/v1/recipes", recipe(steps=[{"recipe": "inner", "values": {}}]))
        self.assertEqual((status, saved["steps"]), (201, [{"recipe": "inner", "values": {}}]))
        listed = {item["name"]: item for item in call("GET", "/api/v1/recipes")[1]["recipes"]}
        self.assertEqual(listed["release-notes"]["steps"], [{"recipe": "inner", "values": {}}])
        status, answer = call(
            "POST",
            "/api/v1/recipes",
            {"name": "inner", "goal": "Inner.", "steps": [{"recipe": "release-notes", "values": {"version": "1"}}]},
        )
        self.assertEqual((status, answer["error"]["code"]), (400, "recipe_cycle"))

    def test_a_scheduled_task_runs_a_recipe_and_its_checks_are_approved_at_creation(self):
        call("POST", "/api/v1/recipes", recipe())
        body = {
            "name": "Notes",
            "request": "",
            "time": "02:00",
            "days": [0],
            "project": self.project,
            "recipe": {"name": "release-notes", "values": {"version": "2.0"}, "autonomous": True},
        }
        status, answer = call("POST", "/api/v1/scheduled-tasks", body)
        self.assertEqual((status, answer["error"]["code"]), (409, "checks_need_approval"))
        self.assertEqual([c["command"] for c in answer["error"]["checks"]], [CHECK + " 2.0"])
        self.assertEqual(call("GET", "/api/v1/scheduled-tasks")[1], {"tasks": []}, "nothing stored")
        body["recipe"]["approve_checks"] = True
        status, task = call("POST", "/api/v1/scheduled-tasks", body)
        self.addCleanup(lambda: call("DELETE", "/api/v1/scheduled-tasks/" + task["id"]))
        self.assertEqual(status, 201)
        self.assertEqual(
            (task["recipe"]["name"], task["recipe"]["values"], task["recipe"]["autonomous"], task["recipe"]["checks"]),
            (
                "release-notes",
                {"version": "2.0"},
                True,
                [{"name": "build", "command": CHECK + " 2.0", "approved": True}],
            ),
        )
        self.assertEqual(task["mission"], "")
        status, moved = call(
            "PATCH",
            "/api/v1/scheduled-tasks/" + task["id"],
            {"trigger": "interval", "interval_minutes": 120, "missed": "once"},
        )
        self.assertEqual(
            (status, moved["trigger"], moved["interval_minutes"], moved["missed"]), (200, "interval", 120, "once")
        )
        self.assertEqual(moved["recipe"], task["recipe"], "editing the timing keeps the recipe and its approved checks")
        status, removed = call(
            "PATCH", "/api/v1/scheduled-tasks/" + task["id"], {"recipe": None, "request": "Plain request"}
        )
        self.assertEqual((status, removed["recipe"]), (200, None))

    def test_a_scheduled_recipe_that_is_refused_says_why(self):
        call("POST", "/api/v1/recipes", recipe())
        base = {"name": "Notes", "request": "", "time": "02:00", "days": [0], "project": self.project}
        for recipe_arg, status, code in (
            ({"name": "nope", "values": {}}, 404, "not_found"),
            ({"name": "release-notes", "values": {}}, 400, "invalid_value"),
        ):
            answer = call("POST", "/api/v1/scheduled-tasks", dict(base, recipe=recipe_arg))
            self.assertEqual((answer[0], answer[1]["error"]["code"]), (status, code))
        with unittest.mock.patch.object(
            approval_rules, "user_rules", lambda: [{"id": "d", "effect": "deny", "command": CHECK + " 1"}]
        ):
            answer = call(
                "POST",
                "/api/v1/scheduled-tasks",
                dict(
                    base,
                    recipe={
                        "name": "release-notes",
                        "values": {"version": "1"},
                        "autonomous": True,
                        "approve_checks": True,
                    },
                ),
            )
        self.assertEqual((answer[0], answer[1]["error"]["code"]), (409, "check_refused"))
        self.assertEqual(call("POST", "/api/v1/scheduled-tasks", dict(base, recipe="x"))[0], 400)
        self.assertEqual(call("GET", "/api/v1/scheduled-tasks")[1], {"tasks": []})

    def test_a_device_without_the_configurator_right_reads_only(self):
        call("POST", "/api/v1/recipes", recipe())
        token = A.DEVICES.appairer(A.DEVICES.nouveau_pin(write=True), "Phone")
        phone = {"Cookie": f"{S.NAME_COOKIE}={token}", "X-Token": A.TOKEN, **V.ELSEWHERE}
        self.assertEqual(call("GET", "/api/v1/recipes", who=phone)[0], 200)
        self.assertEqual(call("POST", "/api/v1/recipes", recipe(title="x"), who=phone)[0], 403)
        self.assertEqual(call("DELETE", "/api/v1/recipes/release-notes", who=phone)[0], 403)
        status, _answer = call(
            "POST", "/api/v1/recipes/release-notes/tasks", {"project": self.project, "approve_checks": True}, who=phone
        )
        self.assertEqual(status, 403)


if __name__ == "__main__":
    unittest.main()
