"""`/api/v1/jobs` (V2 X-3, API-003): the followed jobs of the model, read and cancelled from the interface, on the real
server of tests/test_api_v1.py.

What is fixed here: the list and the state of a job (with the end of its output) are `session`; cancelling is
`configurator` and stops the job's own process tree; an unknown or malformed id is a 404 with a code, never another
status; a device without the configurator right reads but cannot cancel."""

import sys
import unittest

import test_api_v1 as V  # its temporary folders, its server and its callers (imported as a module: its tests do not run here)

from lutin import followed_jobs  # noqa: E402


def setUpModule():
    V.setUpModule()


def call(method, path, body=None, who=None):
    return V.call(method, path, V.OWNER if who is None else who, body)


def slow_command(seconds=60):
    code = f"import time; [(print('line', i, flush=True), time.sleep(0.1)) for i in range({seconds * 10})]"
    return [sys.executable, "-c", code]


def wait_until(condition, timeout=20):
    import time

    end = time.time() + timeout
    while time.time() < end:
        if condition():
            return True
        time.sleep(0.1)
    return False


class Jobs(unittest.TestCase):
    def setUp(self):
        self.addCleanup(followed_jobs.stop_all)

    def start(self, command=None, conversation="c1"):
        return followed_jobs.start(command or slow_command(), False, None, conversation=conversation)

    def test_list_and_state_with_the_end_of_the_output(self):
        job = self.start()
        self.assertTrue(wait_until(lambda: "line 2" in followed_jobs.tail(job["id"])))
        status, listed = call("GET", "/api/v1/jobs")
        self.assertEqual(status, 200)
        mine = [j for j in listed["jobs"] if j["id"] == job["id"]]
        self.assertEqual(len(mine), 1)
        for field in ("id", "command", "conversation", "running", "seconds", "started", "reason"):
            self.assertIn(field, mine[0], field)
        self.assertTrue(mine[0]["running"])
        status, state = call("GET", f"/api/v1/jobs/{job['id']}")
        self.assertEqual(status, 200, state)
        self.assertEqual((state["id"], state["running"]), (job["id"], True))
        self.assertIn("line 2", state["output"])

    def test_a_finished_job_says_its_exit_code(self):
        job = self.start([sys.executable, "-c", "print('done'); raise SystemExit(3)"])
        self.assertTrue(wait_until(lambda: followed_jobs.status(job["id"])["ended"] is not None))
        state = call("GET", f"/api/v1/jobs/{job['id']}")[1]
        self.assertEqual((state["running"], state["exit"]), (False, 3))
        self.assertIn("done", state["output"])

    def test_cancel_stops_the_job(self):
        job = self.start()
        self.assertTrue(wait_until(lambda: "line 1" in followed_jobs.tail(job["id"])))
        status, state = call("POST", f"/api/v1/jobs/{job['id']}/cancel", {})
        self.assertEqual(status, 200, state)
        self.assertEqual((state["running"], state["reason"]), (False, "cancelled"))
        self.assertFalse(followed_jobs.status(job["id"])["running"])
        again = call("POST", f"/api/v1/jobs/{job['id']}/cancel", {})
        self.assertEqual((again[0], again[1]["reason"]), (200, "cancelled"), "cancelling twice is harmless")

    def test_unknown_and_malformed_ids_are_404_with_a_code(self):
        for ident in ("j-0000000000", "nope", "j-..%2F..%2Fx", "j-" + "a" * 40):
            for method, suffix in (("GET", ""), ("POST", "/cancel")):
                status, answer = call(method, f"/api/v1/jobs/{ident}{suffix}", {} if method == "POST" else None)
                self.assertEqual((status, answer["error"]["code"]), (404, "job_not_found"), (method, ident))

    def test_a_cancel_body_that_is_not_an_object_is_refused_after_being_read(self):
        job = self.start()
        status, answer = V.call("POST", f"/api/v1/jobs/{job['id']}/cancel", V.OWNER, raw=b"[1]")
        self.assertEqual((status, answer["error"]["code"]), (400, "invalid_json"))
        self.assertTrue(followed_jobs.status(job["id"])["running"])

    def test_a_device_without_the_configurator_right_only_reads(self):
        job = self.start()
        self.assertEqual(call("GET", "/api/v1/jobs", who=V.DEVICE)[0], 200)
        self.assertEqual(call("GET", f"/api/v1/jobs/{job['id']}", who=V.DEVICE)[0], 200)
        self.assertEqual(call("POST", f"/api/v1/jobs/{job['id']}/cancel", {}, who=V.DEVICE)[0], 403)
        self.assertTrue(followed_jobs.status(job["id"])["running"])
        self.assertEqual(call("GET", "/api/v1/jobs", who={})[0], 401)


if __name__ == "__main__":
    unittest.main()
