"""GET and POST /api/v1/engines/llamacpp/tuning (lutin.llamacpp_tuning, 2.1) on a real server, the one of
tests/test_engine.py, where llama.cpp is not installed: the state reads as idle, wrong bodies and a search that cannot run
are refused with the reason before anything starts. The search itself is tested in tests/test_llamacpp_tuning.py, in its
own process (the server's threads here would also start engines)."""

import unittest

import test_api_v1_turns as U  # its caller of the v1 API (imported as a module: its tests do not run here)

from lutin import llamacpp_tuning as tuning  # noqa: E402


class Routes(unittest.TestCase):
    """GET and POST /api/v1/engines/llamacpp/tuning on a real server (the one of tests/test_engine.py, no llama.cpp)."""

    @classmethod
    def setUpClass(cls):
        cls.api = staticmethod(U.api)
        tuning.STATE.update(tuning._blank())

    def test_the_state_when_nothing_ran(self):
        status, body = self.api("GET", "/api/v1/engines/llamacpp/tuning")
        self.assertEqual(status, 200)
        self.assertEqual(
            body, {"state": "idle", "model": "", "layers": 0, "current": 0, "trials": [], "best": None, "advice": ""}
        )

    def test_wrong_bodies_and_a_search_that_cannot_run_are_refused_with_the_reason(self):
        for wrong in ({}, {"model": ""}, {"model": 3}, {"model": "m", "stop": True}, {"stop": False}):
            status, body = self.api("POST", "/api/v1/engines/llamacpp/tuning", wrong)
            self.assertEqual((status, body["error"]["code"]), (400, "invalid_request"), wrong)
        status, body = self.api("POST", "/api/v1/engines/llamacpp/tuning", {"model": "moe"})
        self.assertEqual((status, body["error"]["code"]), (400, "invalid_request"))
        self.assertIn("llama.cpp", body["error"]["message"], "no llama.cpp here: said, nothing started")
        self.assertEqual(self.api("GET", "/api/v1/engines/llamacpp/tuning")[1]["state"], "idle")

    def test_stop_when_nothing_runs_changes_nothing(self):
        status, body = self.api("POST", "/api/v1/engines/llamacpp/tuning", {"stop": True})
        self.assertEqual((status, body["state"]), (200, "idle"))


if __name__ == "__main__":
    unittest.main()
