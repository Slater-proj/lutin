"""The routes `/team/{id}/refuse`, `stop`, `answer` and `retry` on the real test server: the right each one declares and what
each one does (`team.refuse_plan`, `team.stop`, `team.answer`, `team.retry`).

Fixed here: a caller without the right is refused BEFORE any effect (the run is unchanged, nothing is cancelled, no answer
reaches a mission), a refused plan cancels the run and opens nothing, an answer reaches only the missions that wait for
one, and every refusal says why (wrong phase, unknown run or worker, bad body). The loop that moves a run is not started.
"""

import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import test_api_v1_team as T  # its server, folders and plan (imported as a module: its tests do not run here)

from lutin import ephemeral, mission, task_tree, tasks, team  # noqa: E402

V = T.V


def setUpModule():
    T.setUpModule()


def call(method, path, body=None, who=None):
    return T.call(method, path, body, who)


class TeamRoutes(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp(prefix="lutin-coverage-team-")
        self.addCleanup(lambda: shutil.rmtree(self.folder, ignore_errors=True))
        Path(self.folder, "check_ok.py").write_bytes(b"import sys\nsys.exit(0)\n")
        self.project = call("POST", "/api/v1/projects", {"path": self.folder, "name": "Coverage team"})[1]["projects"][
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
        status, answer = call("PATCH", "/api/v1/settings/tool-safety", {"team_mode": True})
        self.assertEqual(status, 200, answer)
        self.addCleanup(lambda: call("PATCH", "/api/v1/settings/tool-safety", {"team_mode": False}))

    def clean_workspaces(self):
        for meta in ephemeral.listing():
            try:
                ephemeral.destroy(meta["id"])
            except ephemeral.EphemeralError:
                pass

    def start(self, approve=False):
        status, answer = call(
            "POST",
            "/api/v1/team",
            {"project": self.project, "goal": "Two files", "plan": T.PLAN, "checks": T.CHECKS},
        )
        self.assertEqual(status, 201, answer)
        if approve:
            self.assertEqual(call("POST", f"/api/v1/team/{answer['id']}/approve", {})[0], 200)
        return answer["id"]

    def events(self, ident, kind):
        return [e for e in tasks.events(ident) if e["type"] == kind]

    def error(self, response):
        status, answer = response
        return status, answer["error"]["code"]

    # --- refuse
    def test_refuse_is_the_configurators_a_device_is_refused_before_any_effect(self):
        ident = self.start()
        self.assertEqual(
            self.error(call("POST", f"/api/v1/team/{ident}/refuse", {}, who=V.DEVICE)), (403, "configurator")
        )
        node = team.view(ident)
        self.assertEqual((node["phase"], node["state"]), ("waiting_plan", "waiting_approval"), "nothing moved")
        self.assertEqual(self.events(ident, "plan_refused"), [])

    def test_a_refused_plan_cancels_the_run_and_opens_nothing(self):
        ident = self.start()
        status, answer = call("POST", f"/api/v1/team/{ident}/refuse", {})
        self.assertEqual(status, 200, answer)
        self.assertEqual(answer["state"], "cancelled")
        self.assertEqual(len(self.events(ident, "plan_refused")), 1)
        self.assertEqual(ephemeral.listing(), [], "no workspace was opened for a plan nobody approved")
        self.assertEqual(mission.read(), [])
        self.assertEqual(call("GET", f"/api/v1/team/{ident}")[1]["state"], "cancelled")

    def test_a_plan_cannot_be_refused_once_it_is_approved(self):
        ident = self.start(approve=True)
        self.assertEqual(self.error(call("POST", f"/api/v1/team/{ident}/refuse", {})), (409, "wrong_phase"))
        self.assertEqual(team.view(ident)["state"], "running", "the refusal changed nothing")
        self.assertEqual(self.events(ident, "plan_refused"), [])

    def test_a_plan_refused_twice_is_refused_the_second_time_and_stays_cancelled(self):
        ident = self.start()
        self.assertEqual(call("POST", f"/api/v1/team/{ident}/refuse", {})[0], 200)
        self.assertEqual(self.error(call("POST", f"/api/v1/team/{ident}/refuse", {})), (409, "transition_refused"))
        self.assertEqual(team.view(ident)["state"], "cancelled")

    # BUG: a second refusal answers 409 but still writes a second `plan_refused` event first (team.py refuse_plan notes
    # before it cancels, and a refused plan keeps phase `waiting_plan`).
    @unittest.expectedFailure
    def test_a_plan_refused_twice_is_noted_once(self):
        ident = self.start()
        call("POST", f"/api/v1/team/{ident}/refuse", {})
        call("POST", f"/api/v1/team/{ident}/refuse", {})
        self.assertEqual(len(self.events(ident, "plan_refused")), 1)

    # BUG: approving a plan that was refused answers 409 `transition_refused`, but only after it opened the integration
    # workspace and created the worker nodes: the cancelled run keeps an open workspace and pending workers
    # (team.py approve_plan checks only `phase == waiting_plan`, and refuse_plan leaves that phase).
    @unittest.expectedFailure
    def test_approving_a_refused_plan_opens_nothing(self):
        ident = self.start()
        call("POST", f"/api/v1/team/{ident}/refuse", {})
        status, _ = call("POST", f"/api/v1/team/{ident}/approve", {})
        self.assertEqual(status, 409)
        self.assertEqual(ephemeral.listing(), [], "no workspace for a plan that was refused")
        self.assertEqual([n for n in task_tree.read() if n["state"] == "pending"], [], "no worker node either")

    def test_refuse_says_why_for_an_unknown_run_and_a_body_it_does_not_take(self):
        self.assertEqual(self.error(call("POST", "/api/v1/team/team-ffffffff/refuse", {})), (404, "not_found"))
        ident = self.start()
        self.assertEqual(
            self.error(call("POST", f"/api/v1/team/{ident}/refuse", {"why": "x"})), (400, "invalid_request")
        )
        self.assertEqual(team.view(ident)["phase"], "waiting_plan", "a bad request cancels nothing")

    # --- stop
    def test_stop_is_a_session_right_a_device_may_stop_and_the_run_is_cancelled(self):
        ident = self.start(approve=True)
        status, answer = call("POST", f"/api/v1/team/{ident}/stop", {}, who=V.DEVICE)
        self.assertEqual(status, 200, answer)
        self.assertEqual(answer["state"], "cancelled")
        self.assertEqual(len(self.events(ident, "stopped")), 1)
        self.assertTrue(ephemeral.listing(), "the workspaces stay until `discard`")

    def test_stop_of_a_finished_run_and_of_an_unknown_run_is_refused(self):
        ident = self.start(approve=True)
        call("POST", f"/api/v1/team/{ident}/stop", {})
        self.assertEqual(self.error(call("POST", f"/api/v1/team/{ident}/stop", {})), (409, "wrong_phase"))
        self.assertEqual(self.error(call("POST", "/api/v1/team/team-ffffffff/stop", {})), (404, "not_found"))
        self.assertEqual(self.error(call("POST", f"/api/v1/team/{ident}/stop", {"x": 1})), (400, "invalid_request"))

    # --- answer
    def block_on_a_question(self, ident, mission_id="m-question"):
        """The run waits on the question of worker `a`, as the loop leaves it when a mission is blocked."""
        node = team._find(ident)
        workers = {key: dict(info) for key, info in node["workers"].items()}
        workers["a"]["mission"] = mission_id
        team._patch(node, workers=workers)
        team._state(team._find(ident), "blocked", "Which one?")

    def test_answer_is_a_session_right_and_reaches_only_the_missions_that_wait(self):
        ident = self.start(approve=True)
        self.block_on_a_question(ident)
        waiting = {"id": "m-question", "etat": "bloquee"}
        with (
            mock.patch.object(mission, "find", lambda mission_id: waiting if mission_id == "m-question" else None),
            mock.patch.object(mission, "action") as action,
        ):
            status, answer = call(
                "POST", f"/api/v1/team/{ident}/answer", {"text": "  the   second\none "}, who=V.DEVICE
            )
        self.assertEqual(status, 200, answer)
        self.assertEqual(answer["state"], "running", "the team runs again")
        action.assert_called_once_with("repondre", {"id": "m-question", "texte": "the second one"})

    def test_an_answer_is_not_sent_to_a_mission_that_does_not_wait_for_one(self):
        ident = self.start(approve=True)
        self.block_on_a_question(ident)
        with (
            mock.patch.object(mission, "find", lambda mission_id: {"id": mission_id, "etat": "en_cours"}),
            mock.patch.object(mission, "action") as action,
        ):
            self.assertEqual(call("POST", f"/api/v1/team/{ident}/answer", {"text": "yes"})[0], 200)
        action.assert_not_called()

    def test_an_answer_is_cut_to_two_thousand_characters(self):
        ident = self.start(approve=True)
        self.block_on_a_question(ident)
        with (
            mock.patch.object(mission, "find", lambda mission_id: {"id": mission_id, "etat": "pause"}),
            mock.patch.object(mission, "action") as action,
        ):
            call("POST", f"/api/v1/team/{ident}/answer", {"text": "x" * 5000})
        self.assertEqual(len(action.call_args[0][1]["texte"]), 2000)

    def test_an_answer_without_a_question_or_without_text_changes_nothing(self):
        ident = self.start(approve=True)
        with mock.patch.object(mission, "action") as action:
            # no worker waits: the run is working
            self.assertEqual(
                self.error(call("POST", f"/api/v1/team/{ident}/answer", {"text": "yes"})), (409, "wrong_phase")
            )
            self.block_on_a_question(ident)
            for body in ({"text": ""}, {"text": "   "}):
                self.assertEqual(
                    self.error(call("POST", f"/api/v1/team/{ident}/answer", body)), (409, "wrong_phase"), body
                )
            self.assertEqual(self.error(call("POST", f"/api/v1/team/{ident}/answer", {})), (400, "invalid_request"))
            self.assertEqual(
                self.error(call("POST", f"/api/v1/team/{ident}/answer", {"text": "x", "more": 1})),
                (400, "invalid_request"),
            )
            self.assertEqual(
                self.error(call("POST", "/api/v1/team/team-ffffffff/answer", {"text": "x"})), (404, "not_found")
            )
        action.assert_not_called()
        self.assertEqual(team.view(ident)["state"], "blocked", "still waiting for a real answer")

    # --- retry
    def test_retry_is_the_configurators_a_device_is_refused_before_any_effect(self):
        ident = self.start(approve=True)
        info = team._find(ident)["workers"]["a"]
        before = task_tree.find(info["node"])
        self.assertEqual(
            self.error(call("POST", f"/api/v1/team/{ident}/retry", {"worker": "a", "hint": "try"}, who=V.DEVICE)),
            (403, "configurator"),
        )
        self.assertEqual(task_tree.find(info["node"]), before)
        self.assertEqual(self.events(ident, "worker_retry"), [])

    def test_retry_gives_a_failed_worker_new_attempts_and_the_hint_and_the_team_runs_again(self):
        ident = self.start(approve=True)
        info = team._find(ident)["workers"]["a"]
        for _ in range(team.MAX_ATTEMPTS):  # the attempts it had are spent: the worker has failed for good
            task_tree.start(info["node"])
            task_tree.fail(info["node"], "broken")
        self.assertEqual(task_tree.find(info["node"])["state"], "failed")
        team._state(team._find(ident), "blocked", "a worker failed")
        attempts = task_tree.find(info["node"]).get("attempts") or 0
        status, answer = call("POST", f"/api/v1/team/{ident}/retry", {"worker": "a", "hint": "  use   the\nold one "})
        self.assertEqual(status, 200, answer)
        self.assertEqual(answer["state"], "running")
        again = team._find(ident)["workers"]["a"]
        self.assertEqual(again["hint"], "use the old one")
        self.assertEqual(again["mission"], "")
        self.assertEqual(task_tree.find(info["node"])["state"], "pending")
        self.assertGreaterEqual(task_tree.find(info["node"])["budget"]["attempts"], attempts + team.MAX_ATTEMPTS)
        self.assertEqual(len(self.events(ident, "worker_retry")), 1)

    def test_retry_says_why_for_an_unknown_worker_run_or_body(self):
        ident = self.start(approve=True)
        self.assertEqual(self.error(call("POST", f"/api/v1/team/{ident}/retry", {"worker": "zz"})), (404, "not_found"))
        self.assertEqual(self.error(call("POST", f"/api/v1/team/{ident}/retry", {})), (400, "invalid_request"))
        self.assertEqual(
            self.error(call("POST", f"/api/v1/team/{ident}/retry", {"worker": "a", "x": 1})), (400, "invalid_request")
        )
        self.assertEqual(
            self.error(call("POST", "/api/v1/team/team-ffffffff/retry", {"worker": "a"})), (404, "not_found")
        )
        self.assertEqual(self.events(ident, "worker_retry"), [])

    def test_every_route_answers_404_when_the_mode_is_off(self):
        ident = self.start()
        call("PATCH", "/api/v1/settings/tool-safety", {"team_mode": False})
        for name, body in (("refuse", {}), ("stop", {}), ("answer", {"text": "x"}), ("retry", {"worker": "a"})):
            self.assertEqual(
                self.error(call("POST", f"/api/v1/team/{ident}/{name}", body)), (404, "team_mode_off"), name
            )


if __name__ == "__main__":
    unittest.main()
