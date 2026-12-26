"""`/api/v1/skills` and `/api/v1/memory`: the sheets of your own and the two notes the model always has, on the real server of tests/test_api_v1.py (temporary folders)."""

import unittest
from unittest import mock

import test_api_v1 as V  # its temporary folders, its server and its callers (imported as a module: its tests do not run here)

from lutin import core as _m  # noqa: E402
from lutin import proposals  # noqa: E402
from lutin import security as S  # noqa: E402


def setUpModule():
    V.setUpModule()


def call(method, path, body=None, who=None):
    return V.call(method, path, V.OWNER if who is None else who, body)


class Skills(unittest.TestCase):
    def setUp(self):
        self.addCleanup(
            lambda: [
                call("DELETE", "/api/v1/skills/" + entry["name"])
                for entry in call("GET", "/api/v1/skills")[1]["skills"]
            ]
        )

    def test_a_skill_is_added_listed_read_changed_and_deleted(self):
        status, answer = call(
            "POST",
            "/api/v1/skills",
            {"name": "my notes.md", "text": "# My notes\nÀ lire quand je parle de cuisine.\nSalt first."},
        )
        self.assertEqual((status, answer["name"]), (201, "my notes.md"))
        listed = call("GET", "/api/v1/skills")[1]["skills"]
        self.assertEqual(
            listed,
            [
                {
                    "name": "my notes.md",
                    "title": "My notes",
                    "read_when": "je parle de cuisine",
                    "locked": False,
                    "hidden": 0,
                }
            ],
        )
        hidden = "Salt" + chr(0x200B) + " first" + chr(0xE0069)
        call("PATCH", "/api/v1/skills/my%20notes.md", {"text": "# My notes" + chr(10) + hidden})
        self.assertEqual(call("GET", "/api/v1/skills")[1]["skills"][0]["hidden"], 2, "the page says so (E-4)")
        call(
            "PATCH",
            "/api/v1/skills/my%20notes.md",
            {"text": "# My notes" + chr(10) + "À lire quand je parle de cuisine." + chr(10) + "Salt first."},
        )
        self.assertEqual(
            call("GET", "/api/v1/skills/my%20notes.md")[1]["text"],
            "# My notes\nÀ lire quand je parle de cuisine.\nSalt first.",
        )
        status, answer = call("PATCH", "/api/v1/skills/my%20notes.md", {"text": "# Renamed\nPepper."})
        self.assertEqual((status, answer["text"]), (200, "# Renamed\nPepper."))
        self.assertEqual(call("GET", "/api/v1/skills")[1]["skills"][0]["title"], "Renamed")
        self.assertEqual(call("DELETE", "/api/v1/skills/my%20notes.md")[1], {"skills": []})

    def test_refused_requests_say_why(self):
        call("POST", "/api/v1/skills", {"name": "one.md", "text": "# One"})
        status, answer = call("POST", "/api/v1/skills", {"name": "one.md", "text": "# Again"})
        self.assertEqual((status, answer["error"]["code"]), (409, "exists"))
        self.assertEqual(call("POST", "/api/v1/skills", {"name": "../escape.md", "text": "x"})[0], 400)
        self.assertEqual(
            call("POST", "/api/v1/skills", {"name": "two", "text": "x"})[0], 400, "a skill name ends with .md"
        )
        self.assertEqual(call("POST", "/api/v1/skills", {"name": "two.md", "text": "x" * 60001})[0], 400)
        self.assertEqual(call("POST", "/api/v1/skills", {"name": "two.md"})[1]["error"]["code"], "invalid_request")
        self.assertEqual(call("GET", "/api/v1/skills/nope.md")[0], 404)
        self.assertEqual(call("PATCH", "/api/v1/skills/nope.md", {"text": "x"})[0], 404)
        self.assertEqual(call("DELETE", "/api/v1/skills/nope.md")[0], 404)
        self.assertEqual(call("PATCH", "/api/v1/skills/one.md", {"colour": 1})[1]["error"]["code"], "invalid_request")

    def test_a_paired_device_may_read_but_not_write(self):
        call("POST", "/api/v1/skills", {"name": "one.md", "text": "# One"})
        self.assertEqual(call("GET", "/api/v1/skills", who=V.DEVICE)[0], 200)
        self.assertEqual(call("GET", "/api/v1/skills/one.md", who=V.DEVICE)[0], 200)
        for method, path, body in (
            ("POST", "/api/v1/skills", {"name": "two.md", "text": "x"}),
            ("PATCH", "/api/v1/skills/one.md", {"text": "x"}),
            ("DELETE", "/api/v1/skills/one.md", None),
            ("PATCH", "/api/v1/memory", {"memory": "x"}),
        ):
            self.assertEqual(call(method, path, body, who=V.DEVICE)[1]["error"]["code"], "configurator", path)


class Versions(unittest.TestCase):
    """V2 A-2: every change of a skill is a version, one can be put back, and a skill can be locked against the model."""

    def setUp(self):
        call("POST", "/api/v1/skills", {"name": "steps.md", "text": "# Steps\nOne."})
        self.addCleanup(lambda: _m.save_settings({"competences_verrouillees": []}))
        self.addCleanup(lambda: (_m.ROOT / "skills" / "steps.md").unlink(missing_ok=True))

    def test_versions_restore_and_a_deleted_skill_comes_back(self):
        call("PATCH", "/api/v1/skills/steps.md", {"text": "# Steps\nTwo."})
        status, answer = call("GET", "/api/v1/skills/steps.md/versions")
        self.assertEqual((status, answer["locked"]), (200, False))
        self.assertEqual(
            [(v["version"], v["author"], v["text"]) for v in answer["versions"]][:2],
            [(2, "user", "# Steps\nTwo."), (1, "user", "# Steps\nOne.")],
        )
        status, restored = call("POST", "/api/v1/skills/steps.md/restore", {"version": 1})
        self.assertEqual((status, restored["text"]), (200, "# Steps\nOne."))
        self.assertEqual(call("GET", "/api/v1/skills/steps.md/versions")[1]["versions"][0]["source"], "version 1")
        call("DELETE", "/api/v1/skills/steps.md")
        self.assertEqual(call("GET", "/api/v1/skills/steps.md/versions")[1]["versions"][0]["text"], "", "deleted")
        gone = call("GET", "/api/v1/deleted-skills")[1]["skills"]  # other tests delete skills of their own
        self.assertEqual(
            [s["version"] for s in gone if s["name"] == "steps.md"], [3], "offered back, with its last text"
        )
        with mock.patch.object(proposals, "ready", lambda: False):
            self.assertEqual(call("GET", "/api/v1/deleted-skills"), (200, {"skills": []}))
        status, answer = call("POST", "/api/v1/skills/steps.md/restore", {"version": 4})
        self.assertEqual((status, answer["error"]["code"]), (400, "invalid_request"), "the deletion has no text")
        self.assertEqual(call("POST", "/api/v1/skills/steps.md/restore", {"version": 2})[0], 200)
        self.assertEqual(call("GET", "/api/v1/skills/steps.md")[1]["text"], "# Steps\nTwo.", "it came back")
        gone = call("GET", "/api/v1/deleted-skills")[1]["skills"]
        self.assertNotIn("steps.md", [s["name"] for s in gone], "no longer offered")

    def test_lock_and_unlock(self):
        status, answer = call("POST", "/api/v1/skills/steps.md/lock", {"locked": True})
        self.assertEqual((status, answer), (200, {"name": "steps.md", "locked": True}))
        self.assertTrue(call("GET", "/api/v1/skills")[1]["skills"][0]["locked"])
        self.assertIn("skills/steps.md", _m.settings()["competences_verrouillees"])
        self.assertFalse(call("POST", "/api/v1/skills/steps.md/lock", {"locked": False})[1]["locked"])
        self.assertEqual(_m.settings()["competences_verrouillees"], [])

    def test_what_is_refused(self):
        for path, body in (
            ("/api/v1/skills/steps.md/lock", {"locked": "yes"}),
            ("/api/v1/skills/steps.md/restore", {"version": "1"}),
            ("/api/v1/skills/steps.md/restore", {"version": True}),
            ("/api/v1/skills/steps.md/restore", {"other": 1}),
        ):
            status, answer = call("POST", path, body)
            self.assertEqual((status, answer["error"]["code"]), (400, "invalid_request"), body)
        self.assertEqual(call("POST", "/api/v1/skills/steps.md/restore", {"version": 99})[0], 404)
        self.assertEqual(call("GET", "/api/v1/skills/..%2Fx.md/versions")[0], 404)
        with mock.patch.object(proposals, "ready", lambda: False):
            status, answer = call("GET", "/api/v1/skills/steps.md/versions")
            self.assertEqual((status, answer["error"]["code"]), (409, "skill_versions_not_migrated"))

    def test_a_paired_device_reads_the_versions_but_neither_restores_nor_locks(self):
        token = V.A.DEVICES.appairer(V.A.DEVICES.nouveau_pin(write=True), "Phone")
        phone = {"Cookie": f"{S.NAME_COOKIE}={token}", "X-Token": V.A.TOKEN, **V.ELSEWHERE}
        self.assertEqual(call("GET", "/api/v1/skills/steps.md/versions", who=phone)[0], 200)
        self.assertEqual(call("POST", "/api/v1/skills/steps.md/restore", {"version": 1}, who=phone)[0], 403)
        self.assertEqual(call("POST", "/api/v1/skills/steps.md/lock", {"locked": True}, who=phone)[0], 403)


class Memory(unittest.TestCase):
    def setUp(self):
        before = {key: _m.read_memory(name) for key, name in (("context", "CONTEXTE.md"), ("memory", "MEMOIRE.md"))}
        self.addCleanup(lambda: call("PATCH", "/api/v1/memory", before))

    def test_the_two_notes_are_read_and_replaced_one_at_a_time(self):
        self.assertEqual(sorted(call("GET", "/api/v1/memory")[1]), ["context", "memory"])
        status, answer = call("PATCH", "/api/v1/memory", {"context": "I write games."})
        self.assertEqual((status, answer["context"]), (200, "I write games."))
        memory_before = answer["memory"]
        answer = call("PATCH", "/api/v1/memory", {"memory": "Likes tea."})[1]
        self.assertEqual((answer["context"], answer["memory"]), ("I write games.", "Likes tea."))
        self.assertNotEqual(memory_before, answer["memory"])

    def test_a_note_changed_since_it_was_read_is_never_overwritten(self):
        read = call("GET", "/api/v1/memory")[1]
        call("PATCH", "/api/v1/memory", {"memory": "Likes tea."})  # added elsewhere: the memory centre, another tab
        status, answer = call("PATCH", "/api/v1/memory", {"memory": "Likes coffee.", "base": read})
        self.assertEqual((status, answer["error"]["code"]), (409, "stale"))
        self.assertEqual(call("GET", "/api/v1/memory")[1]["memory"], "Likes tea.", "nothing written")
        status, answer = call("PATCH", "/api/v1/memory", {"context": "I write games.", "base": read})
        self.assertEqual((status, answer["context"]), (200, "I write games."), "the other note did not change")
        fresh = call("GET", "/api/v1/memory")[1]
        status, answer = call("PATCH", "/api/v1/memory", {"memory": "Likes coffee.", "base": fresh})
        self.assertEqual((status, answer["memory"]), (200, "Likes coffee."))

    def test_a_note_added_while_the_person_writes_is_kept_with_their_text(self):
        call("PATCH", "/api/v1/memory", {"memory": "# Mine\n"})
        # a text without its notes section forgets nothing: the notes of this test go with the section emptied
        self.addCleanup(lambda: call("PATCH", "/api/v1/memory", {"memory": "# Mine\n\n" + heading + "\n"}))
        _m.add_note("the first note", author="user", source="test")
        read = call("GET", "/api/v1/memory")[1]
        heading = next(line for line in read["memory"].split("\n") if line.startswith("## "))
        first = next(line for line in read["memory"].split("\n") if line.endswith("the first note"))
        _m.add_note("added by the model meanwhile", author="user", source="test")
        mine = (
            read["memory"].replace("# Mine", "# Mine, read again").replace(first + "\n", "")
            + "- 2026-12-01 : by hand\n"
        )
        status, answer = call("PATCH", "/api/v1/memory", {"memory": mine, "base": read})
        self.assertEqual(status, 200, answer)
        for kept in ("# Mine, read again", "added by the model meanwhile", "- 2026-12-01 : by hand"):
            self.assertIn(kept, answer["memory"])
        self.assertNotIn("the first note", answer["memory"], "what they took away is gone")
        # the same words changed on both sides: only the person can choose
        call("PATCH", "/api/v1/memory", {"memory": answer["memory"].replace("read again", "elsewhere")})
        status, refused = call(
            "PATCH", "/api/v1/memory", {"memory": answer["memory"].replace("read again", "here"), "base": answer}
        )
        self.assertEqual((status, refused["error"]["code"]), (409, "stale"))

    def test_refused_requests_say_why(self):
        for body in (
            {},
            {"colour": "x"},
            {"context": 3},
            {"context": "x" * 60001},
            {"memory": "x", "base": "y"},
            {"base": {}},
        ):
            status, answer = call("PATCH", "/api/v1/memory", body)
            self.assertEqual(status, 400, body)
            self.assertTrue(answer["error"]["message"])


if __name__ == "__main__":
    unittest.main()
