"""`/api/v1/goals` (V2 RUNTIME-014, API-003): persistent goals, read and steered from the interface, on the real server of
tests/test_api_v1.py. No model runs here (the cycles and the judge are in tests/test_goals.py).

What is fixed here: reading is `session`, every change is `configurator`; the body is read and checked (criteria are
required); a goal is also a row of the task tree and of the one task list; the person's actions move it through the table
(409 `transition_refused` when the state does not allow it); a goal that was accepted by the person says so; before the
data migration the list is empty with a notice and nothing is written."""

import shutil
import sys
import tempfile
import unittest
from unittest import mock

import test_api_v1 as V  # its temporary folders, its server and its callers (imported as a module: its tests do not run here)

from lutin import tasks  # noqa: E402

PYTHON = f'"{sys.executable}"'


def setUpModule():
    V.setUpModule()


def call(method, path, body=None, who=None):
    return V.call(method, path, V.OWNER if who is None else who, body)


def clear():
    for kind in ("task", "goal"):
        tasks.save(kind, [])


class Goals(unittest.TestCase):
    def setUp(self):
        clear()
        self.addCleanup(clear)
        folder = tempfile.mkdtemp(prefix="lutin-goal-folder-")
        self.addCleanup(lambda: shutil.rmtree(folder, ignore_errors=True))
        self.project = call("POST", "/api/v1/projects", {"path": folder, "name": "Goal folder"})[1]["projects"][-1][
            "id"
        ]
        self.addCleanup(lambda: call("DELETE", "/api/v1/projects/" + self.project))

    def make(self, **body):
        data = {"title": "Notes", "goal": "Read the notes", "criteria": ["It was read"], "project": self.project}
        data.update(body)
        status, goal = call("POST", "/api/v1/goals", data)
        self.assertEqual(status, 201, goal)
        return goal

    def test_a_goal_is_created_listed_read_changed_and_deleted(self):
        goal = self.make(hours=2, cycles=5, criteria=["First", "Second"])
        self.assertRegex(goal["id"], r"^goal-[0-9a-f]{8}$")
        self.assertEqual(
            (goal["state"], goal["criteria"], goal["budget"], goal["autonomous"], goal["cycles"], goal["verdict"]),
            ("pending", ["First", "Second"], {"hours": 2, "cycles": 5}, False, 0, ""),
        )
        status, listed = call("GET", "/api/v1/goals")
        self.assertEqual((status, listed["available"], [g["id"] for g in listed["goals"]]), (200, True, [goal["id"]]))
        status, read = call("GET", "/api/v1/goals/" + goal["id"])
        self.assertEqual(status, 200)
        self.assertEqual([e["type"] for e in read["history"]], ["created"])
        self.assertIn(
            goal["id"], [n["id"] for n in call("GET", "/api/v1/task-tree")[1]["nodes"]], "a goal is a task of the tree"
        )
        self.assertIn(
            goal["id"], [t["id"] for t in call("GET", "/api/v1/tasks")[1]["tasks"]], "and a row of the one list"
        )
        status, changed = call(
            "PATCH",
            "/api/v1/goals/" + goal["id"],
            {"title": "Notes 2", "criteria": ["Only one"], "budget": {"cycles": 9}},
        )
        self.assertEqual(
            (status, changed["title"], changed["criteria"], changed["budget"]["cycles"]),
            (200, "Notes 2", ["Only one"], 9),
        )
        self.assertEqual(changed["budget"]["hours"], 2, "what is not named stays")
        status, removed = call("DELETE", "/api/v1/goals/" + goal["id"])
        self.assertEqual((status, removed), (200, {"removed": [goal["id"]]}))
        self.assertEqual(call("GET", "/api/v1/goals")[1]["goals"], [])

    def test_the_checks_are_decided_and_approved_when_the_goal_is_created(self):
        """RUNTIME-015: 409 `checks_need_approval` lists the commands to read; `approve_checks` is the person's approval;
        a hardline command is refused whatever is said; a goal that is refused is not created."""
        command = PYTHON + ' -c "print(1)"'
        checks = [{"name": "prints", "command": command, "timeout": 30}]
        full = {"title": "T", "goal": "G", "criteria": ["C"], "project": self.project}
        status, asked = call("POST", "/api/v1/goals", dict(full, checks=checks))
        self.assertEqual((status, asked["error"]["code"]), (409, "checks_need_approval"))
        self.assertEqual([c["command"] for c in asked["error"]["checks"]], [command])
        status, refused = call(
            "POST", "/api/v1/goals", dict(full, checks=[{"name": "wipe", "command": "rm -rf /"}], approve_checks=True)
        )
        self.assertEqual((status, refused["error"]["code"]), (409, "check_refused"))
        status, invalid = call("POST", "/api/v1/goals", dict(full, checks=[{"name": "x"}]))
        self.assertEqual((status, invalid["error"]["code"]), (400, "invalid_recipe"))
        self.assertEqual(call("GET", "/api/v1/goals")[1]["goals"], [], "nothing was created")
        goal = self.make(checks=checks, approve_checks=True)
        self.assertEqual(goal["checks"], [{"name": "prints", "command": command, "timeout": 30, "approved": True}])
        self.assertEqual(call("GET", "/api/v1/goals/" + goal["id"])[1]["checks"], goal["checks"])
        self.assertEqual(self.make(title="Plain")["checks"], [])
        status, noted = call("PATCH", "/api/v1/goals/" + goal["id"], {"checks": []})
        self.assertEqual((status, noted["error"]["code"]), (400, "invalid_request"), "checks are fixed at creation")

    def test_the_criteria_are_required_and_the_body_is_checked(self):
        folder = self.project
        full = {"title": "T", "goal": "G", "criteria": ["C"], "project": folder}
        for change in (
            {"criteria": []},
            {"criteria": "text"},
            {"criteria": [3]},
            {"hours": 0},
            {"cycles": 0},
            {"goal": ""},
            {"project": "no-such-folder"},
            {"parent": "task-ffffffff"},
        ):
            status, refused = call("POST", "/api/v1/goals", dict(full, **change))
            self.assertIn((status, refused["error"]["code"]), ((400, "invalid_request"), (404, "not_found")), change)
        for body in ({}, {**full, "unknown": 1}):
            status, refused = call("POST", "/api/v1/goals", body)
            self.assertEqual((status, refused["error"]["code"]), (400, "invalid_request"))
        self.assertEqual(call("GET", "/api/v1/goals")[1]["goals"], [], "nothing was created")
        goal = self.make()
        for method, path, body in (
            ("PATCH", "/api/v1/goals/" + goal["id"], {}),
            ("PATCH", "/api/v1/goals/" + goal["id"], {"state": "completed"}),
            ("PATCH", "/api/v1/goals/" + goal["id"], {"criteria": []}),
            ("PATCH", "/api/v1/goals/" + goal["id"], {"budget": {"minutes": 1}}),
            ("POST", "/api/v1/goals/%s/action" % goal["id"], {}),
            ("POST", "/api/v1/goals/%s/action" % goal["id"], {"action": "finish"}),
            ("POST", "/api/v1/goals/%s/action" % goal["id"], {"action": "pause", "extra": 1}),
        ):
            status, refused = call(method, path, body)
            self.assertEqual((status, refused["error"]["code"]), (400, "invalid_request"), (path, body))
        for method in ("GET", "PATCH", "DELETE"):
            status, refused = call(method, "/api/v1/goals/goal-ffffffff", {"title": "x"} if method == "PATCH" else None)
            self.assertEqual((status, refused["error"]["code"]), (404, "not_found"), method)

    def test_the_person_steers_the_goal_and_the_table_decides_what_is_allowed(self):
        goal = self.make()
        path = "/api/v1/goals/%s/action" % goal["id"]
        status, paused = call("POST", path, {"action": "pause"})
        self.assertEqual((status, paused["state"]), (200, "paused"))
        status, refused = call("POST", path, {"action": "pause"})
        self.assertEqual((status, refused["error"]["code"]), (409, "transition_refused"))
        status, resumed = call("POST", path, {"action": "continue", "note": "Mind the title", "add_cycles": 5})
        self.assertEqual(
            (status, resumed["state"], resumed["message"], resumed["budget"]["cycles"]),
            (200, "pending", "Mind the title", 35),
        )
        status, said = call("POST", path, {"action": "message", "text": "Also the footer"})
        self.assertEqual((status, said["message"]), (200, "Also the footer"))
        status, accepted = call("POST", path, {"action": "accept", "note": "Fine by me"})
        self.assertEqual(
            (status, accepted["state"], accepted["verdict"], accepted["result"]),
            (200, "completed", "ACCEPTED", "Fine by me"),
        )
        status, read = call("GET", "/api/v1/goals/" + goal["id"])
        self.assertEqual([e["type"] for e in read["history"] if e["type"] == "accepted"], ["accepted"])
        other = self.make(title="Other")
        status, cancelled = call("POST", "/api/v1/goals/%s/action" % other["id"], {"action": "cancel"})
        self.assertEqual((status, cancelled["state"]), (200, "cancelled"))
        status, refused = call("POST", "/api/v1/goals/%s/action" % other["id"], {"action": "resume"})
        self.assertEqual((status, refused["error"]["code"]), (409, "transition_refused"), "cancelled is final")

    def test_a_sub_goal_is_a_child_of_its_goal(self):
        parent = self.make(title="Parent")
        child = self.make(title="Child", parent=parent["id"])
        self.assertEqual(child["parent"], parent["id"])
        self.assertEqual(call("GET", "/api/v1/goals/" + parent["id"])[1]["children"], [child["id"]])
        status, refused = call("DELETE", "/api/v1/goals/" + parent["id"])
        self.assertEqual((status, refused), (200, {"removed": sorted([parent["id"], child["id"]])}))

    def test_a_device_without_the_configurator_right_only_reads(self):
        goal = self.make()
        self.assertEqual(call("GET", "/api/v1/goals", who=V.DEVICE)[0], 200)
        self.assertEqual(call("GET", "/api/v1/goals/" + goal["id"], who=V.DEVICE)[0], 200)
        for method, path, body in (
            ("POST", "/api/v1/goals", {"title": "x"}),
            ("PATCH", "/api/v1/goals/" + goal["id"], {"title": "x"}),
            ("POST", "/api/v1/goals/%s/action" % goal["id"], {"action": "pause"}),
            ("DELETE", "/api/v1/goals/" + goal["id"], None),
        ):
            self.assertEqual(call(method, path, body, who=V.DEVICE)[0], 403, path)
        self.assertEqual(call("GET", "/api/v1/goals/" + goal["id"])[1]["state"], "pending", "nothing changed")

    def test_before_the_data_migration_the_list_is_empty_with_a_notice_and_nothing_is_written(self):
        folder = self.project
        with mock.patch.object(tasks, "available", return_value=False):
            status, listed = call("GET", "/api/v1/goals")
            self.assertEqual((status, listed["available"], listed["goals"]), (200, False, []))
            self.assertTrue(listed["notice"])
            status, refused = call(
                "POST", "/api/v1/goals", {"title": "x", "goal": "g", "criteria": ["c"], "project": folder}
            )
            self.assertEqual((status, refused["error"]["code"]), (409, "tasks_not_migrated"))
            self.assertEqual(call("GET", "/api/v1/goals/goal-00000000")[0], 404)
        self.assertEqual(call("GET", "/api/v1/goals")[1]["goals"], [])


if __name__ == "__main__":
    unittest.main()
