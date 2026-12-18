"""`/api/v1/memories`, the memory centre (P-3, ADR 0023), on the real server of tests/test_api_v1.py (level « network »).

What is fixed here: the person browses, searches, adds, changes, forgets and restores, and each step is a version with
its author; a secret is refused; a real deletion needs an explicit confirmation and leaves nothing; before the data
update M-4 every route says so (409); a read-only device reads but changes nothing.
"""

import random
import string
import unittest
from unittest import mock

import test_api_v1 as V  # its temporary folders, its server and its callers (imported as a module: its tests do not run here)

from lutin import security as S  # noqa: E402
from lutin import memory_store, storage  # noqa: E402

A = V.A
# shaped like a key, drawn when the test runs: no key-like text in the repository (gitleaks reads it)
KEY = "".join(("gh", "p_", "".join(random.Random(11).choice(string.ascii_letters + string.digits) for _ in range(36))))


def setUpModule():
    V.setUpModule()


def call(method, path, body=None, who=None):
    return V.call(method, path, V.OWNER if who is None else who, body)


class Memories(unittest.TestCase):
    def test_add_change_forget_restore_with_the_history(self):
        status, added = call("POST", "/api/v1/memories", {"text": "Le client préfère le PDF", "kind": "preference"})
        self.assertEqual((status, added["kind"], added["version"], added["status"]), (201, "preference", 1, "active"))
        ident = added["id"]
        status, changed = call("PATCH", "/api/v1/memories/" + ident, {"text": "Le client préfère le PDF A4"})
        self.assertEqual((status, changed["version"], changed["kind"]), (200, 2, "preference"))
        status, forgotten = call("DELETE", "/api/v1/memories/" + ident)
        self.assertEqual((status, forgotten["status"]), (200, "deleted"))
        listed = call("GET", "/api/v1/memories")[1]["memories"]
        self.assertNotIn(ident, [m["id"] for m in listed])
        self.assertIn(ident, [m["id"] for m in call("GET", "/api/v1/memories?status=deleted")[1]["memories"]])
        status, restored = call("POST", f"/api/v1/memories/{ident}/restore", {"version": 2})
        self.assertEqual(
            (status, restored["text"], restored["status"], restored["version"]),
            (200, "Le client préfère le PDF A4", "active", 4),
        )
        status, read = call("GET", "/api/v1/memories/" + ident)
        self.assertEqual(status, 200)
        self.assertEqual([v["version"] for v in read["history"]], [1, 2, 3, 4])
        self.assertEqual({v["author"] for v in read["history"]}, {"user"})
        self.assertEqual(read["history"][0]["source"], "page")
        self.assertIsNone(read["history"][0]["before"])
        self.assertEqual(read["history"][1]["before"]["text"], "Le client préfère le PDF")
        self.assertIn(
            "Le client préfère le PDF A4", [n["texte"] for n in storage.list_notes()], "the notes of 1.x see it"
        )

    def test_the_search_finds_by_words_without_accents(self):
        call("POST", "/api/v1/memories", {"text": "Le déploiement passe par Ansible"})
        found = call("GET", "/api/v1/memories?q=deploiement")[1]["memories"]
        self.assertEqual([m["text"] for m in found], ["Le déploiement passe par Ansible"])

    def test_the_search_of_the_forgotten_notes_finds_only_them(self):
        kept = call("POST", "/api/v1/memories", {"text": "Le serveur zq7 garde les sauvegardes"})[1]
        gone = call("POST", "/api/v1/memories", {"text": "Le serveur zq7 est éteint le dimanche"})[1]
        call("DELETE", "/api/v1/memories/" + gone["id"])
        active = call("GET", "/api/v1/memories?scope=all&q=zq7")[1]["memories"]
        self.assertEqual([m["id"] for m in active], [kept["id"]])
        forgotten = call("GET", "/api/v1/memories?scope=all&status=deleted&q=zq7")[1]["memories"]
        self.assertEqual([(m["id"], m["status"]) for m in forgotten], [(gone["id"], "deleted")])

    def test_scope_all_lists_the_notes_of_every_project_with_the_person_notes(self):
        """A note the model keeps while a project is open belongs to that project: the memory centre lists them all (it used to show only the
        notes of the person, so a project note could be neither read, corrected nor forgotten from the page: story 07 of tests/test_web_app_scenarios.py)."""
        mine = call("POST", "/api/v1/memories", {"text": "Note de la personne zq1"})[1]
        theirs = call(
            "POST", "/api/v1/memories", {"text": "Note du projet zq1", "scope": "project", "project": "C:/travail/a"}
        )[1]
        self.addCleanup(
            lambda: [call("POST", "/api/v1/memories/%s/purge" % m["id"], {"confirm": True}) for m in (mine, theirs)]
        )
        default = [m["id"] for m in call("GET", "/api/v1/memories")[1]["memories"]]
        self.assertIn(mine["id"], default)
        self.assertNotIn(theirs["id"], default, "the default is still the notes of the person")
        everything = call("GET", "/api/v1/memories?scope=all")[1]["memories"]
        self.assertTrue({mine["id"], theirs["id"]} <= {m["id"] for m in everything})
        shown = next(m for m in everything if m["id"] == theirs["id"])
        self.assertEqual((shown["scope"], shown["project"]), ("project", "C:/travail/a"))
        found = call("GET", "/api/v1/memories?scope=all&q=zq1")[1]["memories"]
        self.assertEqual({m["id"] for m in found}, {mine["id"], theirs["id"]})
        call("DELETE", "/api/v1/memories/" + theirs["id"])
        self.assertIn(
            theirs["id"], [m["id"] for m in call("GET", "/api/v1/memories?scope=all&status=deleted")[1]["memories"]]
        )

    def test_what_is_refused_and_what_is_unknown(self):
        for body in (
            {},
            {"text": 3},
            {"text": "x", "author": "model"},
            {"text": "la clé " + KEY},
            {"text": "x", "kind": "mood"},
        ):
            status, answer = call("POST", "/api/v1/memories", body)
            self.assertEqual((status, answer["error"]["code"]), (400, "invalid_request"), body)
        self.assertNotIn(KEY, repr(memory_store.listing()))
        for path in ("/api/v1/memories/0123456789abcdef", "/api/v1/memories/..%2Fx"):
            self.assertEqual(call("GET", path)[1]["error"]["code"], "not_found", path)
        ident = call("POST", "/api/v1/memories", {"text": "une de plus"})[1]["id"]
        for body in ({"version": "1"}, {"version": True}, {}):
            self.assertEqual(call("POST", f"/api/v1/memories/{ident}/restore", body)[0], 400, body)
        self.assertEqual(call("POST", f"/api/v1/memories/{ident}/restore", {"version": 9})[0], 404)
        self.assertEqual(call("GET", "/api/v1/memories?scope=team")[0], 400)

    def test_a_real_deletion_needs_its_confirmation_and_leaves_nothing(self):
        ident = call("POST", "/api/v1/memories", {"text": "à effacer pour de vrai"})[1]["id"]
        # a paired device writes notes but does not erase one with its history: the configurator right
        status, answer = call("POST", f"/api/v1/memories/{ident}/purge", {"confirm": True}, who=V.DEVICE)
        self.assertEqual((status, answer["error"]["code"]), (403, "configurator"))
        self.assertIsNotNone(memory_store.get(ident), "the refused device erased nothing")
        for body in ({}, {"confirm": "yes"}, {"confirm": False}):
            status, answer = call("POST", f"/api/v1/memories/{ident}/purge", body)
            self.assertEqual((status, answer["error"]["code"]), (400, "confirmation_needed"), body)
        self.assertIsNotNone(memory_store.get(ident), "nothing happened without the confirmation")
        self.assertEqual(call("POST", f"/api/v1/memories/{ident}/purge", {"confirm": True}), (200, {"purged": ident}))
        self.assertIsNone(memory_store.get(ident))
        self.assertEqual(memory_store.history(ident), [])
        self.assertEqual(call("GET", "/api/v1/memories/" + ident)[0], 404)

    def test_before_m4_every_route_says_the_update_waits(self):
        with mock.patch.object(storage, "_memory_in_store", lambda: False):
            for method, path, body in (
                ("GET", "/api/v1/memories", None),
                ("POST", "/api/v1/memories", {"text": "x"}),
                ("GET", "/api/v1/memories/0123456789abcdef", None),
            ):
                status, answer = call(method, path, body)
                self.assertEqual((status, answer["error"]["code"]), (409, "memory_not_migrated"), path)

    def test_a_read_only_device_reads_the_memory_but_changes_nothing(self):
        token = A.DEVICES.appairer(A.DEVICES.nouveau_pin(), "Reader")
        reader = {"Cookie": f"{S.NAME_COOKIE}={token}", "X-Token": A.TOKEN, **V.ELSEWHERE}
        self.assertEqual(call("GET", "/api/v1/memories", who=reader)[0], 200)
        status, answer = call("POST", "/api/v1/memories", {"text": "x"}, who=reader)
        self.assertEqual((status, answer["error"]["code"]), (403, "read_only_device"))


if __name__ == "__main__":
    unittest.main()
