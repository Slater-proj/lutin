"""`/api/v1/learning/trajectories` (LEARNING-015): the export of a conversation for evaluations, through the real server.

What is fixed here: no export without the explicit `consent` flag, only the machine itself exports and deletes (a paired
device reads the list and nothing else), the answer says what was removed and where the file is, the file is anonymised,
an unknown conversation is a 404, the deletion of one file and of all of them leaves anything else of the folder alone.
"""

import json
import unittest
import unittest.mock
from pathlib import Path

import test_api_v1 as V  # its temporary folders, its server and its callers (imported as a module: its tests do not run here)

from lutin import security as S  # noqa: E402
from lutin import trajectory, turn_secrets  # noqa: E402

A = V.A
GH = "ghp_" + "Ab3x" * 9  # the shape of a GitHub key, never a real one


def setUpModule():
    V.setUpModule()


def call(method, path, body=None, who=None):
    return V.call(method, path, V.OWNER if who is None else who, body)


class Trajectories(unittest.TestCase):
    def setUp(self):
        trajectory.folder().mkdir(parents=True, exist_ok=True)
        for leftover in trajectory.folder().glob("*"):
            leftover.unlink()
        self.addCleanup(lambda: [f.unlink() for f in trajectory.folder().glob("*") if f.is_file()])
        conv = A.conv_new()
        conv["messages"] = [
            {"role": "user", "content": f"Look at {A.DATA}\\x.txt and mail jane.doe@example.org"},
            {"role": "assistant", "content": f"Found the key {GH} there."},
        ]
        # saved as before 2.2, when a secret was not masked on writing (ADR 0037): the export must still take it out
        with unittest.mock.patch.object(turn_secrets, "mask", lambda value: value):
            A.conv_write(conv)
        self.ident = conv["id"]

    def test_nothing_is_exported_without_the_consent(self):
        for body in (
            {"conversation": self.ident},
            {"conversation": self.ident, "consent": False},
            {"conversation": self.ident, "consent": "true"},
            {"conversation": self.ident, "consent": 1},
        ):
            status, answer = call("POST", "/api/v1/learning/trajectories", body)
            self.assertEqual((status, answer["error"]["code"]), (400, "consent_required"), body)
        self.assertEqual(list(trajectory.folder().glob("*")), [])
        self.assertEqual(call("GET", "/api/v1/learning/trajectories")[1]["trajectories"], [])

    def test_deleting_the_conversation_deletes_its_exports(self):
        status, done = call("POST", "/api/v1/learning/trajectories", {"conversation": self.ident, "consent": True})
        self.assertEqual(status, 201)
        other = A.conv_new()
        A.conv_write(other)
        self.addCleanup(lambda: A.conv_delete(other["id"]))
        kept = call("POST", "/api/v1/learning/trajectories", {"conversation": other["id"], "consent": True})[1]
        status, answer = call("DELETE", f"/api/v1/conversations/{self.ident}")
        self.assertEqual((status, answer), (200, {"deleted": True}))
        listed = call("GET", "/api/v1/learning/trajectories")[1]["trajectories"]
        self.assertEqual(
            [item["name"] for item in listed], [kept["file"]], "only the export of the deleted conversation"
        )
        self.assertNotIn(done["file"], [item["name"] for item in listed])

    def test_an_export_then_the_list_then_the_deletion(self):
        status, done = call("POST", "/api/v1/learning/trajectories", {"conversation": self.ident, "consent": True})
        self.assertEqual(status, 201)
        self.assertEqual((done["turns"], done["messages"]), (1, 2))
        self.assertGreaterEqual(set(done["removed"]), {"secrets", "emails", "paths"})
        raw = (trajectory.folder() / done["file"]).read_bytes().decode("utf-8")
        self.assertNotIn(GH, raw)
        self.assertNotIn("jane.doe", raw)
        self.assertNotIn(str(A.DATA), raw)
        self.assertEqual(json.loads(raw)["kind"], "trajectory")
        listed = call("GET", "/api/v1/learning/trajectories")[1]
        self.assertEqual([item["name"] for item in listed["trajectories"]], [done["file"]])
        self.assertEqual(Path(listed["folder"]), trajectory.folder())
        (trajectory.folder() / "notes.txt").write_bytes(b"mine")
        self.addCleanup(lambda: (trajectory.folder() / "notes.txt").unlink(missing_ok=True))
        status, answer = call("DELETE", f"/api/v1/learning/trajectories/{done['file']}")
        self.assertEqual((status, answer["trajectories"]), (200, []))
        self.assertEqual(call("DELETE", f"/api/v1/learning/trajectories/{done['file']}")[0], 404)
        self.assertEqual(call("DELETE", "/api/v1/learning/trajectories/notes.txt")[0], 404, "not one of ours")
        self.assertTrue((trajectory.folder() / "notes.txt").is_file())

    def test_everything_is_deleted_at_once(self):
        for _ in range(2):
            call("POST", "/api/v1/learning/trajectories", {"conversation": self.ident, "consent": True})
        self.assertEqual(call("DELETE", "/api/v1/learning/trajectories"), (200, {"deleted": 2}))
        self.assertEqual(call("GET", "/api/v1/learning/trajectories")[1]["trajectories"], [])

    def test_what_is_refused(self):
        status, answer = call("POST", "/api/v1/learning/trajectories", {"conversation": "deadbeef", "consent": True})
        self.assertEqual((status, answer["error"]["code"]), (404, "not_found"))
        for body in (
            {},
            {"conversation": 5, "consent": True},
            {"conversation": self.ident, "consent": True, "other": 1},
        ):
            self.assertEqual(
                call("POST", "/api/v1/learning/trajectories", body)[1]["error"]["code"], "invalid_request", body
            )

    def test_a_conversation_that_cannot_be_exported_safely_answers_a_conflict_and_writes_nothing(self):
        with unittest.mock.patch.object(trajectory, "MAX_BYTES", 50):
            status, answer = call(
                "POST", "/api/v1/learning/trajectories", {"conversation": self.ident, "consent": True}
            )
        self.assertEqual((status, answer["error"]["code"]), (409, "too_big"))
        self.assertEqual(list(trajectory.folder().glob("*")), [])

    def test_a_paired_device_reads_the_list_and_nothing_else(self):
        token = A.DEVICES.appairer(A.DEVICES.nouveau_pin(write=True), "Phone")
        phone = {"Cookie": f"{S.NAME_COOKIE}={token}", "X-Token": A.TOKEN, **V.ELSEWHERE}
        done = call("POST", "/api/v1/learning/trajectories", {"conversation": self.ident, "consent": True})[1]
        self.assertEqual(call("GET", "/api/v1/learning/trajectories", who=phone)[0], 200)
        self.assertEqual(
            call("POST", "/api/v1/learning/trajectories", {"conversation": self.ident, "consent": True}, who=phone)[0],
            403,
        )
        self.assertEqual(call("DELETE", f"/api/v1/learning/trajectories/{done['file']}", who=phone)[0], 403)
        self.assertEqual(call("DELETE", "/api/v1/learning/trajectories", who=phone)[0], 403)
        self.assertEqual(len(trajectory.listing()), 1)


if __name__ == "__main__":
    unittest.main()
