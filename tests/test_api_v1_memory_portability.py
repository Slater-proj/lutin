"""`/api/v1/memory-export` and `/api/v1/memory-import` (MEMORY-018), on the real server of tests/test_api_v1.py.

Fixed here: the export is read with the session and carries its hash; the import is for the machine itself (CONFIGURATOR),
a dry run unless the request says otherwise, and brings back what was removed; an altered file, a bad field and a
paired device that may write are refused; before the data update M-4 every route says so (409).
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


class Portability(unittest.TestCase):
    def setUp(self):
        for memory in memory_store.listing("project", "demo"):
            memory_store.purge(memory["id"])
        self.note = memory_store.add(
            "Le site se publie avec Hugo", author="user", source="page", scope="project", project="demo"
        )

    def test_export_then_import_after_a_removal_brings_the_memory_back_identical(self):
        status, bundle = call("GET", "/api/v1/memory-export?project=demo")
        self.assertEqual((status, bundle["format"], len(bundle["memories"])), (200, "lutin-memory", 1))
        history = memory_store.history(self.note["id"])
        memory_store.purge(self.note["id"])
        status, dry = call("POST", "/api/v1/memory-import", {"bundle": bundle})
        self.assertEqual((status, dry["dry_run"], dry["would_import"], dry["imported"]), (200, True, 1, 0))
        self.assertIsNone(memory_store.get(self.note["id"]))
        status, done = call("POST", "/api/v1/memory-import", {"bundle": bundle, "dry_run": False})
        self.assertEqual((status, done["imported"]), (200, 1))
        self.assertEqual(memory_store.get(self.note["id"])["text"], "Le site se publie avec Hugo")
        self.assertEqual(memory_store.history(self.note["id"]), history)
        again = call("POST", "/api/v1/memory-import", {"bundle": bundle, "dry_run": False})[1]
        self.assertEqual((again["imported"], again["identical"]), (0, 1))

    def test_what_is_refused(self):
        bundle = call("GET", "/api/v1/memory-export?project=demo")[1]
        altered = dict(bundle, memories=[dict(bundle["memories"][0], text="other")])
        self.assertEqual(call("POST", "/api/v1/memory-import", {"bundle": altered, "dry_run": False})[0], 400)
        for body in ({}, {"bundle": bundle, "x": 1}, {"bundle": bundle, "dry_run": "no"}, {"bundle": "text"}):
            self.assertEqual(call("POST", "/api/v1/memory-import", body)[0], 400, body)
        self.assertEqual(call("GET", "/api/v1/memory-export?scope=team")[0], 400)
        self.assertEqual(memory_store.get(self.note["id"])["text"], "Le site se publie avec Hugo")

    def test_a_device_that_may_write_cannot_import_but_can_read_the_export(self):
        token = A.DEVICES.appairer(A.DEVICES.nouveau_pin(write=True), "Phone")
        phone = {"Cookie": f"{S.NAME_COOKIE}={token}", "X-Token": A.TOKEN, **V.ELSEWHERE}
        self.assertEqual(call("GET", "/api/v1/memory-export?project=demo", who=phone)[0], 200)
        self.assertEqual(call("POST", "/api/v1/memory-import", {"bundle": {}}, who=phone)[0], 403)

    def test_before_m4_every_route_says_the_update_waits(self):
        with mock.patch.object(storage, "_memory_in_store", lambda: False):
            for method, path, body in (
                ("GET", "/api/v1/memory-export", None),
                ("POST", "/api/v1/memory-import", {"bundle": {}}),
            ):
                status, answer = call(method, path, body)
                self.assertEqual((status, answer["error"]["code"]), (409, "memory_not_migrated"), path)


if __name__ == "__main__":
    unittest.main()
