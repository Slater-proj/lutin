"""`/api/v1/team`: team mode on the real server of tests/test_api_v1.py (ADR 0028). The loop that moves a run is not started in
tests: the plan is given with the request and `team.step` is called by the test. What is fixed here: the switch is off by
default and every route then answers 404 `team_mode_off`; each route declares its right; the plan is approved only through its
route, with the person's right; the refusals say why."""

import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import test_api_v1 as V  # its temporary folders, its server and its callers (imported as a module: its tests do not run here)

from lutin import core as _m  # noqa: E402
from lutin import ephemeral, mission, task_tree, tasks, team  # noqa: E402

CHECKS = [{"name": "ok", "command": "python -B check_ok.py", "timeout": 60}]


def setUpModule():
    V.setUpModule()


def call(method, path, body=None, who=None):
    return V.call(method, path, V.OWNER if who is None else who, body)


def worker(ident, path):
    return {
        "id": ident,
        "title": "Worker " + ident,
        "brief": "Write " + path,
        "write_set": [path],
        "read_first": [],
        "depends_on": [],
        "checks": ["ok"],
    }


PLAN = {"goal": "Two files", "workers": [worker("a", "one"), worker("b", "two")], "checks": CHECKS, "commands": []}


class Team(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp(prefix="lutin-team-folder-")
        self.addCleanup(lambda: shutil.rmtree(self.folder, ignore_errors=True))
        Path(self.folder, "check_ok.py").write_bytes(b"import sys\nsys.exit(0)\n")
        self.project = call("POST", "/api/v1/projects", {"path": self.folder, "name": "Team folder"})[1]["projects"][
            -1
        ]["id"]
        self.addCleanup(lambda: call("DELETE", "/api/v1/projects/" + self.project))
        for kind in (*task_tree.NODE_KINDS, "mission"):
            tasks.save(kind, [])
        self.addCleanup(lambda: [tasks.save(kind, []) for kind in (*task_tree.NODE_KINDS, "mission")])
        self.addCleanup(self.clean_workspaces)
        patch = mock.patch.object(team, "ensure_loop", lambda: None)
        patch.start()
        self.addCleanup(patch.stop)

    def clean_workspaces(self):
        for meta in ephemeral.listing():
            try:
                ephemeral.destroy(meta["id"])
            except ephemeral.EphemeralError:
                pass

    def switch(self, on):
        status, answer = call("PATCH", "/api/v1/settings/tool-safety", {"team_mode": on})
        self.assertEqual(status, 200, answer)
        self.addCleanup(lambda: call("PATCH", "/api/v1/settings/tool-safety", {"team_mode": False}))

    def start(self, **more):
        status, answer = call(
            "POST",
            "/api/v1/team",
            dict({"project": self.project, "goal": "Two files", "plan": PLAN, "checks": CHECKS}, **more),
        )
        self.assertEqual(status, 201, answer)
        return answer

    def test_off_by_default_every_route_says_so(self):
        self.assertFalse(_m.settings().get("mode_equipe"), "off by default")
        for method, path, body in (
            ("GET", "/api/v1/team", None),
            ("POST", "/api/v1/team", {"project": self.project, "goal": "x"}),
            ("GET", "/api/v1/team/team-00000000", None),
            ("POST", "/api/v1/team/team-00000000/approve", {}),
            ("POST", "/api/v1/team/team-00000000/merge", {}),
            ("POST", "/api/v1/team/team-00000000/stop", {}),
        ):
            status, answer = call(method, path, body)
            self.assertEqual((status, answer["error"]["code"]), (404, "team_mode_off"), path)

    def test_the_switch_is_the_configurators_and_a_device_is_refused(self):
        status, answer = call("PATCH", "/api/v1/settings/tool-safety", {"team_mode": True}, who=V.DEVICE)
        self.assertEqual((status, answer["error"]["code"]), (403, "configurator"))
        self.assertFalse(_m.settings().get("mode_equipe"))

    def test_a_run_is_started_approved_and_stopped_through_its_routes(self):
        self.switch(True)
        started = self.start()
        self.assertEqual((started["phase"], started["state"]), ("waiting_plan", "waiting_approval"))
        self.assertEqual(
            [c["verdict"] for c in started["plan_card"]], ["approve"], "the card says what the rules say of each check"
        )
        ident = started["id"]
        self.assertEqual([t["id"] for t in call("GET", "/api/v1/team")[1]["teams"]], [ident])
        approved = call("POST", f"/api/v1/team/{ident}/approve", {})[1]
        self.assertEqual((approved["phase"], len(approved["workers"])), ("working", 2))
        self.assertEqual(len(approved["plan_hash"]), 64)
        status, answer = call("POST", f"/api/v1/team/{ident}/approve", {})
        self.assertEqual((status, answer["error"]["code"]), (409, "wrong_phase"))
        stopped = call("POST", f"/api/v1/team/{ident}/stop", {})[1]
        self.assertEqual(stopped["state"], "cancelled")
        self.assertEqual(call("POST", f"/api/v1/team/{ident}/discard", {})[0], 200)
        self.assertEqual(ephemeral.listing(), [])

    def test_turning_the_switch_off_pauses_a_running_team_and_turning_it_on_goes_on(self):
        self.switch(True)
        ident = self.start()["id"]
        call("POST", f"/api/v1/team/{ident}/approve", {})
        self.assertEqual(task_tree.find(ident)["state"], "running")
        status, answer = call("PATCH", "/api/v1/settings/tool-safety", {"team_mode": False})
        self.assertEqual(status, 200, answer)
        node = task_tree.find(ident)
        self.assertEqual(node["state"], "paused", "the loop is idle while the switch is off: say so")
        self.assertIn("désactivé", node["reason"])
        self.assertFalse(team.step(), "nothing moves while it is off")
        self.assertEqual(call("PATCH", "/api/v1/settings/tool-safety", {"team_mode": True})[0], 200)
        self.assertEqual(task_tree.find(ident)["state"], "running", "turned on again, it goes on (recover)")
        self.assertEqual(call("GET", f"/api/v1/team/{ident}")[1]["state"], "running")
        self.assertEqual(
            [e["type"] for e in tasks.events(ident) if e["type"] in ("switched_off", "recovered")],
            ["switched_off", "recovered"],
        )

    def test_each_route_declares_its_right_and_a_device_may_follow_and_steer_but_not_approve_or_merge(self):
        self.switch(True)
        ident = self.start()["id"]
        device = V.DEVICE
        self.assertEqual(call("GET", "/api/v1/team", who=device)[0], 200)
        self.assertEqual(call("GET", f"/api/v1/team/{ident}", who=device)[0], 200)
        for path in ("approve", "refuse", "retry", "drop", "limits", "merge", "discard"):
            status, answer = call("POST", f"/api/v1/team/{ident}/{path}", {"worker": "a"}, who=device)
            self.assertEqual((status, answer["error"]["code"]), (403, "configurator"), path)
        self.assertEqual(
            call("POST", "/api/v1/team", {"project": self.project, "goal": "x"}, who=device)[1]["error"]["code"],
            "configurator",
        )
        self.assertEqual(call("POST", f"/api/v1/team/{ident}/stop", {}, who=device)[0], 200)

    def test_refusals_say_why(self):
        self.switch(True)
        cases = (
            ({"project": "nowhere", "goal": "x", "checks": CHECKS}, 400, "unknown_project"),
            (
                {"project": self.project, "goal": "x", "plan": {"goal": "x", "workers": []}, "checks": CHECKS},
                400,
                "invalid_plan",
            ),
            ({"project": self.project, "goal": "x", "hours": 1000, "checks": CHECKS}, 400, "invalid_request"),
            ({"project": self.project, "goal": "x", "unknown": 1}, 400, "invalid_request"),
        )
        for body, expected, code in cases:
            status, answer = call("POST", "/api/v1/team", body)
            self.assertEqual((status, answer["error"]["code"]), (expected, code), body)
            self.assertTrue(answer["error"]["message"])
        self.start()
        status, answer = call(
            "POST", "/api/v1/team", {"project": self.project, "goal": "x", "plan": PLAN, "checks": CHECKS}
        )
        self.assertEqual((status, answer["error"]["code"]), (409, "team_running"))
        self.assertEqual(call("GET", "/api/v1/team/team-ffffffff")[1]["error"]["code"], "not_found")

    def test_a_plan_with_a_refused_check_is_refused_and_nothing_is_opened(self):
        self.switch(True)
        ident = self.start()["id"]
        bad = dict(PLAN, commands=["rm -rf /"])
        status, answer = call("POST", f"/api/v1/team/{ident}/approve", {"plan": bad})
        self.assertEqual(status, 400, answer)
        self.assertIn(answer["error"]["code"], ("invalid_plan", "plan_refused"))
        self.assertEqual(ephemeral.listing(), [])
        self.assertEqual(call("GET", f"/api/v1/team/{ident}")[1]["phase"], "waiting_plan")
        self.assertEqual(mission.read(), [])


if __name__ == "__main__":
    unittest.main()
