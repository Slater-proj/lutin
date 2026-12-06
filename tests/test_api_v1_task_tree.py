"""`/api/v1/task-tree` (V2 RUNTIME-007, API-003): the task tree, read and changed from the interface, on the real server of
tests/test_api_v1.py.

What is fixed here: reading is `session`, every change is `configurator` (a device paired for writing reads and cannot
change); the body is read and checked; each refusal of the tree answers with its own code (404, 409 and the code of the
rule); the node, its dependencies, attempts, result and history come back as the table keeps them; before the data
migration the list is empty with a notice and nothing is written."""

import unittest
from unittest import mock

import test_api_v1 as V  # its temporary folders, its server and its callers (imported as a module: its tests do not run here)

from lutin import tasks  # noqa: E402


def setUpModule():
    V.setUpModule()


def call(method, path, body=None, who=None):
    return V.call(method, path, V.OWNER if who is None else who, body)


def make(**body):
    status, node = call("POST", "/api/v1/task-tree", body)
    assert status == 201, (status, node)
    return node


def clear():
    for kind in ("task", "goal"):
        tasks.save(kind, [])


class TaskTree(unittest.TestCase):
    def setUp(self):
        clear()
        self.addCleanup(clear)

    def test_a_node_is_created_read_changed_and_deleted_with_its_history(self):
        node = make(title="Release", goal="Ship it", criteria="Tests pass", budget={"attempts": 2})
        self.assertRegex(node["id"], r"^task-[0-9a-f]{8}$")
        self.assertEqual(
            (node["state"], node["budget"], node["attempts"], node["parent"], node["depends"]),
            ("pending", {"attempts": 2, "hours": 0}, 0, "", []),
        )
        status, listed = call("GET", "/api/v1/task-tree")
        self.assertEqual(status, 200)
        self.assertEqual(
            (listed["available"], [n["id"] for n in listed["nodes"]], listed["runnable"]),
            (True, [node["id"]], [node["id"]]),
        )
        status, changed = call(
            "PATCH", "/api/v1/task-tree/" + node["id"], {"title": "Release 2", "budget": {"hours": 4}}
        )
        self.assertEqual((status, changed["title"], changed["budget"]), (200, "Release 2", {"attempts": 3, "hours": 4}))
        self.assertEqual(changed["goal"], "Ship it", "what is not named stays")
        status, running = call("POST", "/api/v1/task-tree/%s/state" % node["id"], {"state": "running"})
        self.assertEqual((status, running["state"], running["attempts"]), (200, "running", 1))
        status, failed = call("POST", "/api/v1/task-tree/%s/fail" % node["id"], {"error": "boom"})
        self.assertEqual((status, failed["state"], failed["reason"]), (200, "retrying", "boom"))
        call("POST", "/api/v1/task-tree/%s/state" % node["id"], {"state": "running"})
        status, done = call(
            "POST", "/api/v1/task-tree/%s/state" % node["id"], {"state": "completed", "result": "shipped"}
        )
        self.assertEqual((status, done["state"], done["result"]), (200, "completed", "shipped"))
        status, read = call("GET", "/api/v1/task-tree/" + node["id"])
        self.assertEqual(status, 200)
        self.assertEqual(
            [(e["type"], e["detail"].get("event", "")) for e in read["history"] if e["type"] == "attempt"],
            [("attempt", "started"), ("attempt", "failed"), ("attempt", "started")],
        )
        self.assertEqual(tasks.find(node["id"])["result"], "shipped", "the same row as /api/v1/tasks reads")
        self.assertIn(node["id"], [t["id"] for t in call("GET", "/api/v1/tasks")[1]["tasks"]])
        status, removed = call("DELETE", "/api/v1/task-tree/" + node["id"])
        self.assertEqual((status, removed), (200, {"removed": [node["id"]]}))
        self.assertEqual(call("GET", "/api/v1/task-tree")[1]["nodes"], [])

    def test_dependencies_gate_the_start_and_the_refusals_have_their_own_codes(self):
        parent = make(title="Parent")
        first = make(title="First", parent=parent["id"])
        second = make(title="Second", parent=parent["id"], depends=[first["id"]])
        self.assertEqual((second["state"], second["waiting_for"]), ("waiting_dependency", [first["id"]]))
        status, refused = call("POST", "/api/v1/task-tree/%s/state" % second["id"], {"state": "running"})
        self.assertEqual((status, refused["error"]["code"]), (409, "dependency_not_met"))
        call("POST", "/api/v1/task-tree/%s/state" % first["id"], {"state": "running"})
        call("POST", "/api/v1/task-tree/%s/state" % first["id"], {"state": "completed"})
        status, freed = call("GET", "/api/v1/task-tree/" + second["id"])
        self.assertEqual((status, freed["state"], freed["waiting_for"]), (200, "pending", []))
        status, refused = call("POST", "/api/v1/task-tree/%s/state" % parent["id"], {"state": "running"})
        self.assertEqual(status, 200, "a parent may run while its children do")
        status, refused = call("POST", "/api/v1/task-tree/%s/state" % parent["id"], {"state": "completed"})
        self.assertEqual((status, refused["error"]["code"]), (409, "children_unfinished"))
        for path, body, code, expected in (
            ("/api/v1/task-tree/%s/state" % second["id"], {"state": "failed", "extra": 1}, "invalid_request", 400),
            ("/api/v1/task-tree/%s/state" % second["id"], {"reason": "x"}, "invalid_request", 400),
            ("/api/v1/task-tree/%s/state" % second["id"], {"state": "finished"}, "invalid_request", 400),
            ("/api/v1/task-tree/%s/state" % second["id"], {"state": "pending"}, "transition_refused", 409),
            ("/api/v1/task-tree/task-ffffffff/state", {"state": "paused"}, "not_found", 404),
        ):
            status, refused = call("POST", path, body)
            self.assertEqual((status, refused["error"]["code"]), (expected, code), (path, body))
        status, refused = call("PATCH", "/api/v1/task-tree/" + first["id"], {"depends": [second["id"]]})
        self.assertEqual((status, refused["error"]["code"]), (409, "conflict"), "a loop")
        status, refused = call("DELETE", "/api/v1/task-tree/" + first["id"])
        self.assertEqual((status, refused["error"]["code"]), (409, "conflict"), "second waits for it")

    def test_the_body_is_read_and_checked(self):
        for body in (
            {},
            {"title": "t", "unknown": 1},
            {"goal": "no title"},
            {"title": "t", "budget": {"attempts": 0}},
            {"title": "t", "depends": ["task-ffffffff"]},
            {"title": "t", "parent": "task-ffffffff"},
        ):
            status, refused = call("POST", "/api/v1/task-tree", body)
            self.assertIn((status, refused["error"]["code"]), ((400, "invalid_request"), (404, "not_found")), body)
        self.assertEqual(call("GET", "/api/v1/task-tree")[1]["nodes"], [], "nothing was created")
        node = make(title="N")
        self.assertEqual(call("PATCH", "/api/v1/task-tree/" + node["id"], {})[0], 400)
        self.assertEqual(call("PATCH", "/api/v1/task-tree/" + node["id"], {"state": "completed"})[0], 400)
        self.assertEqual(call("POST", "/api/v1/task-tree/%s/fail" % node["id"], {"nope": 1})[0], 400)
        self.assertEqual(call("POST", "/api/v1/task-tree/%s/fail" % node["id"], {})[0], 409, "it does not run")

    def test_a_device_without_the_configurator_right_only_reads(self):
        node = make(title="N")
        self.assertEqual(call("GET", "/api/v1/task-tree", who=V.DEVICE)[0], 200)
        self.assertEqual(call("GET", "/api/v1/task-tree/" + node["id"], who=V.DEVICE)[0], 200)
        for method, path, body in (
            ("POST", "/api/v1/task-tree", {"title": "x"}),
            ("PATCH", "/api/v1/task-tree/" + node["id"], {"title": "x"}),
            ("POST", "/api/v1/task-tree/%s/state" % node["id"], {"state": "paused"}),
            ("POST", "/api/v1/task-tree/%s/fail" % node["id"], {}),
            ("DELETE", "/api/v1/task-tree/" + node["id"], None),
        ):
            self.assertEqual(call(method, path, body, who=V.DEVICE)[0], 403, path)
        self.assertEqual(call("GET", "/api/v1/task-tree/" + node["id"])[1]["state"], "pending", "nothing changed")

    def test_before_the_data_migration_the_list_is_empty_with_a_notice_and_nothing_is_written(self):
        with mock.patch.object(tasks, "available", return_value=False):
            status, listed = call("GET", "/api/v1/task-tree")
            self.assertEqual((status, listed["available"], listed["nodes"], listed["runnable"]), (200, False, [], []))
            self.assertTrue(listed["notice"])
            status, refused = call("POST", "/api/v1/task-tree", {"title": "x"})
            self.assertEqual((status, refused["error"]["code"]), (409, "tasks_not_migrated"))
            status, refused = call("GET", "/api/v1/task-tree/task-00000000")
            self.assertEqual(status, 409)
        self.assertEqual(call("GET", "/api/v1/task-tree")[1]["nodes"], [])


if __name__ == "__main__":
    unittest.main()
