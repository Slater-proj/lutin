"""`/api/v1/heartbeats` (V2 RUNTIME-021, API-003): periodic checks of an existing conversation, set from the interface, on the
real server of tests/test_api_v1.py. No model runs here (the ticks are in tests/test_heartbeats.py).

What is fixed here: reading is `session`, every change is `configurator`; a heartbeat is created OFF and says so (no next tick);
the body is read and checked; a conversation has at most one; enabling arms the next tick and disabling clears it; a heartbeat
is a row of the one task list and not of goals or of the task tree's own nodes; before the data migration the list is empty with
a notice and nothing is written."""

import unittest
from unittest import mock

import test_api_v1 as V  # its temporary folders, its server and its callers (imported as a module: its tests do not run here)

from lutin import tasks  # noqa: E402


def setUpModule():
    V.setUpModule()


def call(method, path, body=None, who=None):
    return V.call(method, path, V.OWNER if who is None else who, body)


def clear():
    tasks.save("heartbeat", [])


class Heartbeats(unittest.TestCase):
    def setUp(self):
        clear()
        self.addCleanup(clear)

    def conversation(self):
        status, created = call("POST", "/api/v1/conversations", body={})
        self.assertEqual(status, 201)
        self.addCleanup(lambda: call("DELETE", "/api/v1/conversations/" + created["id"]))
        return created["id"]

    def make(self, conv=None, **body):
        data = {"conversation": conv or self.conversation()}
        data.update(body)
        status, beat = call("POST", "/api/v1/heartbeats", data)
        self.assertEqual(status, 201, beat)
        return beat

    def test_a_heartbeat_is_created_off_listed_read_changed_and_deleted(self):
        conv = self.conversation()
        beat = self.make(conv)
        self.assertRegex(beat["id"], r"^heartbeat-[0-9a-f]{8}$")
        self.assertEqual(
            (
                beat["enabled"],
                beat["state"],
                beat["next_tick"],
                beat["every_minutes"],
                beat["idle_minutes"],
                beat["runs"],
            ),
            (False, "paused", "", 30, 10, 0),
            "off by default",
        )
        self.assertEqual((beat["conversation"], beat["last_outcome"], beat["history"]), (conv, "", []))
        status, listed = call("GET", "/api/v1/heartbeats")
        self.assertEqual(
            (status, listed["available"], [h["id"] for h in listed["heartbeats"]]), (200, True, [beat["id"]])
        )
        status, read = call("GET", "/api/v1/heartbeats/" + beat["id"])
        self.assertEqual((status, [e["type"] for e in read["events"]]), (200, ["created"]))
        self.assertIn(beat["id"], [t["id"] for t in call("GET", "/api/v1/tasks")[1]["tasks"]], "a row of the one list")
        self.assertEqual(call("GET", "/api/v1/goals")[1]["goals"], [], "and not a goal")
        status, on = call("PATCH", "/api/v1/heartbeats/" + beat["id"], {"enabled": True, "every_minutes": 15})
        self.assertEqual((status, on["enabled"], on["state"], on["every_minutes"]), (200, True, "pending", 15))
        self.assertTrue(on["next_tick"], "enabling arms the next tick")
        self.assertEqual(on["idle_minutes"], 10, "what is not named stays")
        status, off = call(
            "PATCH", "/api/v1/heartbeats/" + beat["id"], {"enabled": False, "checklist": "Look at the disk."}
        )
        self.assertEqual(
            (status, off["state"], off["next_tick"], off["checklist"]), (200, "paused", "", "Look at the disk.")
        )
        status, removed = call("DELETE", "/api/v1/heartbeats/" + beat["id"])
        self.assertEqual((status, removed), (200, {"removed": beat["id"]}))
        self.assertEqual(call("GET", "/api/v1/heartbeats")[1]["heartbeats"], [])
        self.assertEqual(call("GET", "/api/v1/conversations/" + conv)[0], 200, "the conversation is untouched")

    def test_created_enabled_when_the_person_says_so(self):
        beat = self.make(enabled=True, every_minutes=60, idle_minutes=5, checklist="One thing.")
        self.assertEqual(
            (beat["enabled"], beat["state"], beat["every_minutes"], beat["idle_minutes"], beat["checklist"]),
            (True, "pending", 60, 5, "One thing."),
        )
        self.assertTrue(beat["next_tick"])

    def test_the_body_is_checked_and_a_conversation_has_at_most_one(self):
        conv = self.conversation()
        for body in (
            {},
            {"conversation": conv, "unknown": 1},
            {"conversation": conv, "every_minutes": 1},
            {"conversation": conv, "every_minutes": "30"},
            {"conversation": conv, "idle_minutes": 0},
            {"conversation": conv, "checklist": ""},
            {"conversation": conv, "enabled": "yes"},
            {"conversation": conv, "enabled": 1},
        ):
            status, refused = call("POST", "/api/v1/heartbeats", body)
            self.assertEqual((status, refused["error"]["code"]), (400, "invalid_request"), body)
        for unknown in ("ffffffff", 5):
            status, refused = call("POST", "/api/v1/heartbeats", {"conversation": unknown})
            self.assertEqual((status, refused["error"]["code"]), (404, "not_found"), unknown)
        self.assertEqual(call("GET", "/api/v1/heartbeats")[1]["heartbeats"], [], "nothing was created")
        beat = self.make(conv)
        status, refused = call("POST", "/api/v1/heartbeats", {"conversation": conv})
        self.assertEqual((status, refused["error"]["code"]), (409, "conflict"))
        path = "/api/v1/heartbeats/" + beat["id"]
        for body in ({}, {"conversation": conv}, {"enabled": 1}, {"every_minutes": 5000}, {"idle_minutes": True}):
            status, refused = call("PATCH", path, body)
            self.assertEqual((status, refused["error"]["code"]), (400, "invalid_request"), body)
        for method in ("GET", "PATCH", "DELETE"):
            status, refused = call(
                method, "/api/v1/heartbeats/heartbeat-ffffffff", {"enabled": True} if method == "PATCH" else None
            )
            self.assertEqual((status, refused["error"]["code"]), (404, "not_found"), method)
        self.assertFalse(call("GET", path)[1]["enabled"], "nothing changed")

    def test_a_device_without_the_configurator_right_only_reads(self):
        beat = self.make()
        self.assertEqual(call("GET", "/api/v1/heartbeats", who=V.DEVICE)[0], 200)
        self.assertEqual(call("GET", "/api/v1/heartbeats/" + beat["id"], who=V.DEVICE)[0], 200)
        for method, path, body in (
            ("POST", "/api/v1/heartbeats", {"conversation": beat["conversation"]}),
            ("PATCH", "/api/v1/heartbeats/" + beat["id"], {"enabled": True}),
            ("DELETE", "/api/v1/heartbeats/" + beat["id"], None),
        ):
            self.assertEqual(call(method, path, body, who=V.DEVICE)[0], 403, path)
        self.assertFalse(call("GET", "/api/v1/heartbeats/" + beat["id"])[1]["enabled"], "nothing changed")

    def test_before_the_data_migration_the_list_is_empty_with_a_notice_and_nothing_is_written(self):
        conv = self.conversation()
        with mock.patch.object(tasks, "available", return_value=False):
            status, listed = call("GET", "/api/v1/heartbeats")
            self.assertEqual((status, listed["available"], listed["heartbeats"]), (200, False, []))
            self.assertTrue(listed["notice"])
            status, refused = call("POST", "/api/v1/heartbeats", {"conversation": conv})
            self.assertEqual((status, refused["error"]["code"]), (409, "tasks_not_migrated"))
            self.assertEqual(call("GET", "/api/v1/heartbeats/heartbeat-00000000")[0], 404)
        self.assertEqual(call("GET", "/api/v1/heartbeats")[1]["heartbeats"], [])


if __name__ == "__main__":
    unittest.main()
