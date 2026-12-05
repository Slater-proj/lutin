"""`/api/v1/memory-doctor` (MEMORY-016, scenario S4-5), on the real server of tests/test_api_v1.py (level « network »).

Fixed here: the diagnosis and its plan are read with the session and change nothing; running the plan (even as a dry run)
and the rollback are for the machine itself (CONFIGURATOR), a paired device that may write is refused (403); a request
runs for real only when it says `"dry_run": false`; the real run answers the backup, the memories come back by the
rollback; an operation outside the plan, a bad field and a backup name that is not one of the doctor's are refused; before
the data update M-4 every route says so (409); a read-only device reads but changes nothing.
"""

import unittest
from unittest import mock

import test_api_v1 as V  # its temporary folders, its server and its callers (imported as a module: its tests do not run here)

from lutin import memory_store, storage  # noqa: E402
from lutin import security as S  # noqa: E402

A = V.A


def setUpModule():
    V.setUpModule()


def call(method, path, body=None, who=None):
    return V.call(method, path, V.OWNER if who is None else who, body)


class Doctor(unittest.TestCase):
    def setUp(self):
        for memory in memory_store.listing("user", ""):
            memory_store.purge(memory["id"])
        self.first = memory_store.add(
            "Le serveur de test écoute sur le port 8080", author="user", source="page", created="2026-11-01"
        )
        self.copy = memory_store.add(
            "Le serveur de test écoute sur le port 8080 !", author="model", source="tool", created="2026-11-02"
        )
        memory_store.add("Alice habite à Lyon", author="user", source="page")
        memory_store.add("Alice habite à Nantes", author="user", source="page")

    def test_the_diagnosis_and_its_plan_are_read_and_nothing_changes(self):
        before = [m["id"] for m in memory_store.listing("user", "")]
        status, answer = call("GET", "/api/v1/memory-doctor")
        self.assertEqual(status, 200)
        self.assertEqual(answer["diagnosis"]["counts"]["duplicates"], 1)
        self.assertEqual(answer["diagnosis"]["counts"]["contradictions"], 1)
        self.assertEqual([op["memory"] for op in answer["plan"]["operations"]], [self.copy["id"]])
        self.assertEqual(
            call("GET", "/api/v1/memory-doctor")[1]["backups"], answer["backups"], "a read writes no backup"
        )
        self.assertEqual(before, [m["id"] for m in memory_store.listing("user", "")])
        self.assertEqual(call("GET", "/api/v1/memory-doctor?num_ctx=2048")[0], 200)
        self.assertEqual(call("GET", "/api/v1/memory-doctor?num_ctx=big")[0], 400)

    def test_a_dry_run_is_the_default_and_a_real_run_leaves_a_backup_that_rolls_back(self):
        (operation,) = call("GET", "/api/v1/memory-doctor")[1]["plan"]["operations"]
        status, dry = call("POST", "/api/v1/memory-doctor/apply", {"operations": [operation["id"]]})
        self.assertEqual((status, dry["dry_run"], dry["applied"]), (200, True, []))
        self.assertEqual(dry["diff"][0]["after"]["status"], "deleted")
        self.assertEqual(memory_store.get(self.copy["id"])["status"], "active")
        status, real = call("POST", "/api/v1/memory-doctor/apply", {"operations": [operation["id"]], "dry_run": False})
        self.assertEqual((status, real["applied"]), (200, [self.copy["id"]]))
        self.assertEqual(memory_store.get(self.copy["id"])["status"], "deleted")
        self.assertEqual(call("GET", "/api/v1/memory-doctor")[1]["backups"][0]["name"], real["backup"])
        status, back = call("POST", "/api/v1/memory-doctor/rollback", {"backup": real["backup"]})
        self.assertEqual((status, back["restored"]), (200, [self.copy["id"]]))
        self.assertEqual(memory_store.get(self.copy["id"])["status"], "active")

    def test_what_is_refused(self):
        for body in (
            {},
            {"operations": "all"},
            {"operations": [1]},
            {"operations": [], "dry_run": "no"},
            {"operations": [], "x": 1},
        ):
            self.assertEqual(
                call("POST", "/api/v1/memory-doctor/apply", body)[1]["error"]["code"], "invalid_request", body
            )
        status, answer = call("POST", "/api/v1/memory-doctor/apply", {"operations": ["0" * 12], "dry_run": False})
        self.assertEqual((status, answer["error"]["code"]), (400, "invalid_request"))
        self.assertEqual(memory_store.get(self.copy["id"])["status"], "active")
        for body in ({}, {"backup": 3}, {"backup": "a", "x": 1}):
            self.assertEqual(call("POST", "/api/v1/memory-doctor/rollback", body)[0], 400, body)
        self.assertEqual(call("POST", "/api/v1/memory-doctor/rollback", {"backup": "memoire-x.json"})[0], 404)
        self.assertEqual(call("POST", "/api/v1/memory-doctor/rollback", {"backup": "../../lutin.db"})[0], 404)

    def test_a_device_that_may_write_cannot_run_the_plan(self):
        token = A.DEVICES.appairer(A.DEVICES.nouveau_pin(write=True), "Phone")
        phone = {"Cookie": f"{S.NAME_COOKIE}={token}", "X-Token": A.TOKEN, **V.ELSEWHERE}
        self.assertEqual(call("GET", "/api/v1/memory-doctor", who=phone)[0], 200)
        for path, body in (
            ("/api/v1/memory-doctor/apply", {"operations": [], "dry_run": False}),
            ("/api/v1/memory-doctor/rollback", {"backup": "x"}),
        ):
            self.assertEqual(call("POST", path, body, who=phone)[0], 403, path)

    def test_a_read_only_device_reads_but_changes_nothing(self):
        token = A.DEVICES.appairer(A.DEVICES.nouveau_pin(), "Reader")
        reader = {"Cookie": f"{S.NAME_COOKIE}={token}", "X-Token": A.TOKEN, **V.ELSEWHERE}
        self.assertEqual(call("GET", "/api/v1/memory-doctor", who=reader)[0], 200)
        status, answer = call("POST", "/api/v1/memory-doctor/apply", {"operations": []}, who=reader)
        self.assertEqual((status, answer["error"]["code"]), (403, "read_only_device"))

    def test_before_m4_every_route_says_the_update_waits(self):
        with mock.patch.object(storage, "_memory_in_store", lambda: False):
            for method, path, body in (
                ("GET", "/api/v1/memory-doctor", None),
                ("POST", "/api/v1/memory-doctor/apply", {"operations": []}),
                ("POST", "/api/v1/memory-doctor/rollback", {"backup": "x"}),
            ):
                status, answer = call(method, path, body)
                self.assertEqual((status, answer["error"]["code"]), (409, "memory_not_migrated"), path)


if __name__ == "__main__":
    unittest.main()
