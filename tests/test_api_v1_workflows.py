"""`/api/v1/workflows`: workflows on the real server of tests/test_api_v1.py (RUNTIME-019). What is fixed here: reading is the
session's, writing a workflow and passing or refusing a checkpoint are the configurator's (a paired device may look, not
decide); a refused description says why with a 400 and writes nothing; a checkpoint of another workflow is not found."""

import unittest

import test_api_v1 as V  # its temporary folders, its server and its callers (imported as a module: its tests do not run here)

from lutin import task_tree, tasks, workflows  # noqa: E402

SPEC = {
    "title": "Release",
    "steps": [
        {"id": "build", "title": "Build"},
        {"id": "gate", "title": "Gate", "checkpoint": True},
        {"id": "ship", "title": "Ship"},
    ],
}


def setUpModule():
    V.setUpModule()


def call(method, path, body=None, who=None):
    return V.call(method, path, V.OWNER if who is None else who, body)


class Workflows(unittest.TestCase):
    def setUp(self):
        for kind in (*task_tree.NODE_KINDS, "mission"):
            tasks.save(kind, [])
        self.addCleanup(lambda: [tasks.save(kind, []) for kind in (*task_tree.NODE_KINDS, "mission")])

    def test_a_workflow_is_written_followed_and_its_checkpoint_passed_through_the_routes(self):
        status, flow = call("POST", "/api/v1/workflows", SPEC)
        self.assertEqual((status, flow["state"], len(flow["steps"])), (201, "pending", 3))
        build = next(s for s in flow["steps"] if s["step"] == "build")
        gate = next(s for s in flow["steps"] if s["step"] == "gate")
        self.assertEqual(call("GET", "/api/v1/workflows")[1]["workflows"][0]["id"], flow["id"])
        task_tree.start(build["id"])
        task_tree.complete(build["id"], "built")
        shown = call("GET", f"/api/v1/workflows/{flow['id']}")[1]
        self.assertEqual(shown["state"], "pending", "reading changes nothing: the checkpoint is not reached yet")
        workflows.advance()
        shown = call("GET", f"/api/v1/workflows/{flow['id']}")[1]
        self.assertEqual(shown["state"], "waiting_checkpoint")
        status, answer = call("POST", f"/api/v1/workflows/{flow['id']}/steps/{gate['id']}/approve", {})
        self.assertEqual((status, answer["progress"]["done"]), (200, 2))
        status, answer = call("POST", f"/api/v1/workflows/{flow['id']}/steps/{gate['id']}/approve", {})
        self.assertEqual((status, answer["error"]["code"]), (409, "not_ready"))

    def test_a_refused_description_says_why_and_writes_nothing(self):
        before = len(task_tree.read())
        status, answer = call("POST", "/api/v1/workflows", {"title": "x", "steps": [{"id": "a", "after": ["b"]}]})
        self.assertEqual((status, answer["error"]["code"]), (400, "invalid_workflow"))
        status, answer = call("POST", "/api/v1/workflows", {"title": "x", "steps": [{"id": "a"}], "extra": 1})
        self.assertEqual((status, answer["error"]["code"]), (400, "invalid_request"))
        self.assertEqual(len(task_tree.read()), before)
        self.assertEqual(call("GET", "/api/v1/workflows/task-00000000")[0], 404)

    def test_a_checkpoint_of_another_workflow_is_not_found_and_a_refusal_blocks_what_follows(self):
        first = call("POST", "/api/v1/workflows", SPEC)[1]
        second = call("POST", "/api/v1/workflows", SPEC)[1]
        for flow in (first, second):
            build = next(s for s in flow["steps"] if s["step"] == "build")
            task_tree.start(build["id"])
            task_tree.complete(build["id"], "built")
        workflows.advance()
        gate = next(s for s in call("GET", f"/api/v1/workflows/{first['id']}")[1]["steps"] if s["step"] == "gate")
        status, answer = call("POST", f"/api/v1/workflows/{second['id']}/steps/{gate['id']}/refuse", {})
        self.assertEqual((status, answer["error"]["code"]), (404, "not_found"))
        status, answer = call("POST", f"/api/v1/workflows/{first['id']}/steps/{gate['id']}/refuse", {"reason": "no"})
        self.assertEqual((status, answer["state"]), (200, "blocked"))

    def test_reading_is_the_sessions_and_the_decisions_are_the_configurators(self):
        flow = call("POST", "/api/v1/workflows", SPEC)[1]
        device = V.DEVICE
        self.assertEqual(call("GET", "/api/v1/workflows", who=device)[0], 200)
        self.assertEqual(call("GET", f"/api/v1/workflows/{flow['id']}", who=device)[0], 200)
        for path, body in (
            ("/api/v1/workflows", SPEC),
            (f"/api/v1/workflows/{flow['id']}/steps/x/approve", {}),
            (f"/api/v1/workflows/{flow['id']}/steps/x/refuse", {}),
        ):
            status, answer = call("POST", path, body, who=device)
            self.assertEqual((status, answer["error"]["code"]), (403, "configurator"), path)
        self.assertEqual(len(call("GET", "/api/v1/workflows")[1]["workflows"]), 1, "nothing was written by the device")


if __name__ == "__main__":
    unittest.main()
