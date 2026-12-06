"""`/api/v1/proposals`, what Lutin learned and waits for a validation (A-1, ADR 0024), on the real server of
tests/test_api_v1.py (level « network »).

What is fixed here: the person lists what waits, accepts (edited first if wanted), refuses and undoes, and the memory
follows; a decided proposal answers 409; an edit holding a secret is refused (400) and decides nothing; an unknown
state or field is refused; before the data update M-6 every route says so (409); a read-only device reads but decides
nothing.
"""

import os
import random
import string
import time
import unittest
from pathlib import Path
from unittest import mock

import test_api_v1 as V  # its temporary folders, its server and its callers (imported as a module: its tests do not run here)

from lutin import security as S  # noqa: E402
from lutin import memory_store, proposals, skill_draft, store  # noqa: E402

A = V.A
# shaped like a key, drawn when the test runs: no key-like text in the repository (gitleaks reads it)
KEY = "".join(("gh", "p_", "".join(random.Random(12).choice(string.ascii_letters + string.digits) for _ in range(36))))


def setUpModule():
    V.setUpModule()


def call(method, path, body=None, who=None):
    return V.call(method, path, V.OWNER if who is None else who, body)


def texts():
    return [m["text"] for m in memory_store.listing("user", "")]


class Proposals(unittest.TestCase):
    def setUp(self):
        with store.LOCK:
            store.connection().execute("DELETE FROM proposals")
        for memory in memory_store.listing("user", ""):
            memory_store.purge(memory["id"])

    def test_list_accept_refuse_undo(self):
        first = proposals.propose(
            "fact", {"scope": "user"}, {"text": "Les tests lents sont à part"}, evidence={"conversation": "0000000a"}
        )
        second = proposals.propose("preference", {"scope": "user"}, {"text": "Réponses courtes"})
        status, listed = call("GET", "/api/v1/proposals")
        self.assertEqual((status, listed["waiting"], listed["automatic"]), (200, 2, []))
        self.assertEqual({p["id"] for p in listed["proposals"]}, {first["id"], second["id"]})
        (shown,) = [p for p in listed["proposals"] if p["id"] == first["id"]]
        self.assertEqual(
            (shown["text"], shown["kind"], shown["evidence"]),
            ("Les tests lents sont à part", "fact", {"conversation": "0000000a"}),
        )
        status, accepted = call(
            "POST", f"/api/v1/proposals/{first['id']}/accept", {"text": "Les tests lents tournent à part"}
        )
        self.assertEqual((status, accepted["status"], accepted["decided_by"]), (200, "validated", "user"))
        self.assertEqual(texts(), ["Les tests lents tournent à part"], "accepted as edited")
        self.assertEqual(memory_store.get(accepted["memory_id"])["text"], "Les tests lents tournent à part")
        status, refused = call("POST", f"/api/v1/proposals/{second['id']}/refuse", {})
        self.assertEqual((status, refused["status"]), (200, "refused"))
        self.assertEqual(call("GET", "/api/v1/proposals")[1]["waiting"], 0)
        self.assertEqual(
            [p["id"] for p in call("GET", "/api/v1/proposals?status=refused")[1]["proposals"]], [second["id"]]
        )
        status, undone = call("POST", f"/api/v1/proposals/{first['id']}/undo", {})
        self.assertEqual((status, undone["status"]), (200, "undone"))
        self.assertEqual(texts(), [], "undone: the memory is forgotten")

    def test_what_is_refused(self):
        waiting = proposals.propose("fact", {"scope": "user"}, {"text": "Le jeton"})
        status, answer = call("POST", f"/api/v1/proposals/{waiting['id']}/accept", {"text": "Le jeton est " + KEY})
        self.assertEqual((status, answer["error"]["code"]), (400, "invalid_request"))
        self.assertNotIn(KEY, str(answer))
        self.assertEqual(proposals.get(waiting["id"])["status"], "proposed", "a refused edit decides nothing")
        for body in ({"text": "  "}, {"text": 3}, {"other": 1}):
            status, answer = call("POST", f"/api/v1/proposals/{waiting['id']}/accept", body)
            self.assertEqual((status, answer["error"]["code"]), (400, "invalid_request"), body)
        status, answer = call("POST", f"/api/v1/proposals/{waiting['id']}/refuse", {"text": "x"})
        self.assertEqual((status, answer["error"]["code"]), (400, "invalid_request"))
        self.assertEqual(call("GET", "/api/v1/proposals?status=maybe")[0], 400)
        call("POST", f"/api/v1/proposals/{waiting['id']}/refuse", {})
        for action in ("accept", "refuse", "undo"):
            status, answer = call("POST", f"/api/v1/proposals/{waiting['id']}/{action}", {})
            self.assertEqual((status, answer["error"]["code"]), (409, "conflict"), action)
        for ident in ("0123456789abcdef", "nowhere"):
            status, answer = call("POST", f"/api/v1/proposals/{ident}/accept", {})
            self.assertEqual((status, answer["error"]["code"]), (404, "not_found"), ident)
        self.assertEqual(texts(), [])

    def test_the_automatic_kinds_are_listed(self):
        A.save_settings({"apprentissage_auto": ["fact", "lesson"]})
        self.addCleanup(A.save_settings, {"apprentissage_auto": []})
        self.assertEqual(call("GET", "/api/v1/proposals")[1]["automatic"], ["fact", "lesson"])

    def test_before_m6_every_route_says_the_update_waits(self):
        with mock.patch.object(proposals, "ready", lambda: False):
            for method, path in (
                ("GET", "/api/v1/proposals"),
                ("POST", "/api/v1/proposals/0123456789abcdef/accept"),
                ("POST", "/api/v1/proposals/0123456789abcdef/undo"),
            ):
                status, answer = call(method, path, None if method == "GET" else {})
                self.assertEqual((status, answer["error"]["code"]), (409, "proposals_not_migrated"), path)

    def test_a_read_only_device_reads_but_decides_nothing(self):
        waiting = proposals.propose("fact", {"scope": "user"}, {"text": "Une note"})
        token = A.DEVICES.appairer(A.DEVICES.nouveau_pin(), "Reader")
        reader = {"Cookie": f"{S.NAME_COOKIE}={token}", "X-Token": A.TOKEN, **V.ELSEWHERE}
        self.assertEqual(call("GET", "/api/v1/proposals", who=reader)[0], 200)
        status, answer = call("POST", f"/api/v1/proposals/{waiting['id']}/accept", {}, who=reader)
        self.assertEqual((status, answer["error"]["code"]), (403, "read_only_device"))
        self.assertEqual(proposals.get(waiting["id"])["status"], "proposed")


class Curator(unittest.TestCase):
    """V2 A-3: the curator's archive proposals go through the same routes, kept apart by `kind`."""

    def setUp(self):
        with store.LOCK:
            store.connection().execute("DELETE FROM proposals")
        self.folder = Path(A.ROOT) / "skills"
        self.folder.mkdir(exist_ok=True)
        self.skill = self.folder / "unused.md"
        self.skill.write_text("# Unused\n", encoding="utf-8")
        old = time.time() - 200 * 86400
        os.utime(self.skill, (old, old))
        self.addCleanup(lambda: [f.unlink() for f in self.folder.rglob("unused.md")])

    def test_a_dry_run_then_an_archive_accepted_and_undone(self):
        status, answer = call("POST", "/api/v1/curator/run", {"dry_run": True})
        self.assertEqual(
            (status, [f["skill"] for f in answer["found"]], answer["proposals"]), (200, ["skills/unused.md"], [])
        )
        self.assertEqual(
            call("GET", "/api/v1/proposals?kind=skill_archive")[1]["proposals"], [], "a dry run proposes nothing"
        )
        (ident,) = call("POST", "/api/v1/curator/run", {})[1]["proposals"]
        listed = call("GET", "/api/v1/proposals?kind=skill_archive")[1]
        self.assertEqual(([p["id"] for p in listed["proposals"]], listed["waiting"]), ([ident], 1))
        self.assertEqual(
            call("GET", "/api/v1/proposals?kind=fact,preference,decision,lesson")[1]["waiting"],
            0,
            "not in the memory centre",
        )
        status, answer = call("POST", f"/api/v1/proposals/{ident}/accept", {"text": "autre chose"})
        self.assertEqual((status, answer["error"]["code"]), (400, "invalid_request"), "an archive is not edited")
        self.assertEqual(call("POST", f"/api/v1/proposals/{ident}/accept", {})[0], 200)
        self.assertTrue((self.folder / "archive" / "unused.md").is_file())
        self.assertEqual(call("POST", f"/api/v1/proposals/{ident}/undo", {})[0], 200)
        self.assertTrue(self.skill.is_file())

    def test_what_is_refused(self):
        self.assertEqual(call("GET", "/api/v1/proposals?kind=setting")[0], 400)
        self.assertEqual(call("POST", "/api/v1/curator/run", {"dry_run": "yes"})[0], 400)
        token = A.DEVICES.appairer(A.DEVICES.nouveau_pin(write=True), "Phone")
        phone = {"Cookie": f"{S.NAME_COOKIE}={token}", "X-Token": A.TOKEN, **V.ELSEWHERE}
        self.assertEqual(call("POST", "/api/v1/curator/run", {}, who=phone)[0], 403, "the machine itself")


class Learning(unittest.TestCase):
    """V2 A-4: the learning timeline and the archive of the skills."""

    def setUp(self):
        with store.LOCK:
            store.connection().execute("DELETE FROM proposals")
        self.archive = Path(A.ROOT) / "skills" / "archive"
        self.archive.mkdir(parents=True, exist_ok=True)
        (self.archive / "kept.md").write_bytes(b"# Kept\n")
        self.addCleanup(lambda: [f.unlink() for f in (Path(A.ROOT) / "skills").rglob("kept.md")])

    def test_the_timeline(self):
        refused = proposals.propose("fact", {"scope": "user"}, {"text": "Refusée par la personne"})
        proposals.refuse(refused["id"])
        proposals.propose("fact", {"scope": "user"}, {"text": "En attente"})
        status, answer = call("GET", "/api/v1/learning/timeline")
        texts = [e.get("text") for e in answer["events"] if e["type"] == "proposal"]
        self.assertEqual((status, texts), (200, ["Refusée par la personne"]))
        for limit in ("0", "501", "x"):
            self.assertEqual(call("GET", "/api/v1/learning/timeline?limit=" + limit)[0], 400, limit)
        with mock.patch.object(proposals, "ready", lambda: False):
            self.assertEqual(call("GET", "/api/v1/learning/timeline")[1]["error"]["code"], "proposals_not_migrated")

    def test_the_archive_lists_and_puts_back(self):
        self.assertEqual(call("GET", "/api/v1/skill-archive")[1], {"skills": [{"name": "kept.md", "title": "Kept"}]})
        self.assertEqual(call("POST", "/api/v1/skill-archive/nowhere.md/restore", {})[0], 404)
        (Path(A.ROOT) / "skills" / "kept.md").write_bytes(b"# Other\n")
        status, answer = call("POST", "/api/v1/skill-archive/kept.md/restore", {})
        self.assertEqual((status, answer["error"]["code"]), (409, "conflict"), "a name taken: nothing moves")
        (Path(A.ROOT) / "skills" / "kept.md").unlink()
        token = A.DEVICES.appairer(A.DEVICES.nouveau_pin(write=True), "Phone")
        phone = {"Cookie": f"{S.NAME_COOKIE}={token}", "X-Token": A.TOKEN, **V.ELSEWHERE}
        self.assertEqual(call("POST", "/api/v1/skill-archive/kept.md/restore", {}, who=phone)[0], 403)
        self.assertEqual(call("POST", "/api/v1/skill-archive/kept.md/restore", {}), (200, {"skills": []}))
        self.assertEqual((Path(A.ROOT) / "skills" / "kept.md").read_bytes(), b"# Kept\n")


DRAFT = """# Check the site

## When to use
When the pages changed.

## Requirements
- `git` is installed

## Procedure
```bash
git status --short
```

## Pitfalls
Do not publish a dirty tree.

## Security
Nothing leaves the machine.

## Verification
```bash
git log -1
```

## Examples
Run it after each edit.
"""


class Learn(unittest.TestCase):
    """`POST /learn`: a skill drafted from a document, as a proposal; nothing is written until it is accepted."""

    def setUp(self):
        with store.LOCK:
            store.connection().execute("DELETE FROM proposals")
        docs = Path(A.ROOT) / "docs"
        docs.mkdir(exist_ok=True)
        (docs / "learn-me.md").write_bytes(b"How we check the site: look at git status.\n")
        self.addCleanup(lambda: [f.unlink() for f in docs.glob("learn-me.md")])
        self.addCleanup(lambda: [f.unlink() for f in (Path(A.ROOT) / "skills").glob("check-the-site.md")])
        which = mock.patch.object(
            skill_draft.shutil, "which", lambda name, *a, **k: "/bin/git" if name == "git" else None
        )
        which.start()
        self.addCleanup(which.stop)

    def model(self, answer):
        def turn(conv, request, emit, settings=None, stop=None, replace=None, identity="", read_only=False, **options):
            conv["messages"] += [{"role": "user", "content": request}, {"role": "assistant", "content": answer}]
            A.conv_write(conv)

        return mock.patch.object(A, "turn", turn)

    def test_a_draft_becomes_a_proposal_that_the_person_reads_and_accepts(self):
        with self.model(DRAFT):
            status, found = call("POST", "/api/v1/learn", {"path": "docs/learn-me.md"})
        self.assertEqual(
            (status, found["kind"], found["status"], found["job"]), (201, "skill_new", "proposed", "learn")
        )
        self.assertIn("## Examples", found["draft"], "the draft is shown before it is accepted")
        self.assertFalse((Path(A.ROOT) / "skills" / "check-the-site.md").exists())
        listed = call("GET", "/api/v1/proposals?kind=skill_new")[1]
        self.assertEqual(listed["waiting"], 1)
        status, accepted = call("POST", f"/api/v1/proposals/{found['id']}/accept", {})
        self.assertEqual((status, accepted["status"]), (200, "validated"))
        self.assertIn("check-the-site.md", [item["name"] for item in call("GET", "/api/v1/skills")[1]["skills"]])
        status, undone = call("POST", f"/api/v1/proposals/{found['id']}/undo", {})
        self.assertEqual((status, undone["status"]), (200, "undone"))
        self.assertFalse((Path(A.ROOT) / "skills" / "check-the-site.md").exists())

    def test_a_draft_that_names_a_command_that_does_not_exist_is_refused(self):
        with self.model(DRAFT.replace("git log -1", "lutin-frobnicate --all")):
            status, answer = call("POST", "/api/v1/learn", {"path": "docs/learn-me.md"})
        self.assertEqual((status, answer["error"]["code"]), (400, "missing_commands"))
        self.assertEqual([item["command"] for item in answer["error"]["commands"]], ["lutin-frobnicate"])
        self.assertEqual(call("GET", "/api/v1/proposals?kind=skill_new")[1]["waiting"], 0)

    def test_what_the_request_may_hold(self):
        for body, code in (
            ({}, "no_source"),
            ({"path": "docs/learn-me.md", "text": "x"}, "no_source"),
            ({"path": "../outside.md"}, "bad_source"),
            ({"text": "steps", "name": "bad name"}, "invalid_name"),
        ):
            with self.model(DRAFT):
                status, answer = call("POST", "/api/v1/learn", body)
            self.assertEqual((status, answer["error"]["code"]), (400, code), body)
        for body in ({"other": "x"}, {"path": 5}, {"text": ["x"]}):
            self.assertEqual(call("POST", "/api/v1/learn", body)[1]["error"]["code"], "invalid_request", body)

    def test_before_the_data_update_and_for_a_device_without_the_right(self):
        with mock.patch.object(proposals, "ready", lambda: False):
            self.assertEqual(
                call("POST", "/api/v1/learn", {"text": "steps"})[1]["error"]["code"], "proposals_not_migrated"
            )
        token = A.DEVICES.appairer(A.DEVICES.nouveau_pin(write=True), "Phone")
        phone = {"Cookie": f"{S.NAME_COOKIE}={token}", "X-Token": A.TOKEN, **V.ELSEWHERE}
        self.assertEqual(call("POST", "/api/v1/learn", {"text": "steps"}, who=phone)[0], 403)


class MergeDuplicates(unittest.TestCase):
    """LEARNING-007: the curator's merge proposals go through the same routes, kept apart by `kind`."""

    def setUp(self):
        with store.LOCK:
            store.connection().execute("DELETE FROM proposals")
        self.folder = Path(A.ROOT) / "skills"
        self.folder.mkdir(exist_ok=True)
        self.keep, self.other = self.folder / "twin.md", self.folder / "twin-v2.md"
        body = "# Twin\n\n" + "\n\n".join(
            f"Step {n}: do the part {n} of the job, then check part {n}." for n in range(9)
        )
        self.keep.write_text(body, encoding="utf-8")
        self.other.write_text(body + "\n\nPitfall: never skip the last check.\n", encoding="utf-8")
        old = time.time() - 200 * 86400
        os.utime(self.other, (old, old))
        self.addCleanup(lambda: [f.unlink() for f in self.folder.rglob("twin*.md")])

    def test_a_dry_run_lists_the_pair_then_the_merge_is_accepted_and_undone(self):
        status, answer = call("POST", "/api/v1/curator/run", {"dry_run": True})
        (pair,) = answer["duplicates"]
        self.assertEqual(
            (status, pair["keep"], pair["other"], pair["reasons"], answer["proposals"], answer["refused"]),
            (200, "skills/twin.md", "skills/twin-v2.md", ["name", "text"], [], []),
        )
        self.assertNotIn("_keep", pair, "what the server read from the disk is not in the answer")
        (ident,) = call("POST", "/api/v1/curator/run", {})[1]["proposals"]
        listed = call("GET", "/api/v1/proposals?kind=skill_merge")[1]
        (found,) = listed["proposals"]
        self.assertEqual((found["id"], found["kind"], listed["waiting"]), (ident, "skill_merge", 1))
        self.assertIn("never skip the last check", found["draft"], "the person reads the merged text")
        self.assertEqual(call("GET", "/api/v1/proposals?kind=fact")[1]["waiting"], 0)
        self.assertEqual(call("POST", f"/api/v1/proposals/{ident}/accept", {})[0], 200)
        self.assertIn("never skip the last check", self.keep.read_text(encoding="utf-8"))
        self.assertTrue((self.folder / "archive" / "twin-v2.md").is_file())
        self.assertEqual(call("POST", f"/api/v1/proposals/{ident}/undo", {})[0], 200)
        self.assertNotIn("never skip the last check", self.keep.read_text(encoding="utf-8"))
        self.assertTrue(self.other.is_file())

    def test_a_skill_changed_since_the_proposal_answers_a_conflict_and_nothing_moves(self):
        (ident,) = call("POST", "/api/v1/curator/run", {})[1]["proposals"]
        self.other.write_text("# Twin\n\nChanged.\n", encoding="utf-8")
        status, answer = call("POST", f"/api/v1/proposals/{ident}/accept", {})
        self.assertEqual((status, answer["error"]["code"]), (409, "conflict"))
        self.assertTrue(self.keep.is_file() and self.other.is_file())
        self.assertFalse((self.folder / "archive" / "twin-v2.md").exists())

    def test_the_text_edited_before_accepting_and_a_key_in_it(self):
        (ident,) = call("POST", "/api/v1/curator/run", {})[1]["proposals"]
        status, answer = call("POST", f"/api/v1/proposals/{ident}/accept", {"text": "key " + KEY})
        self.assertEqual((status, answer["error"]["code"]), (400, "invalid_request"))
        self.assertTrue(self.other.is_file())
        self.assertEqual(call("POST", f"/api/v1/proposals/{ident}/accept", {"text": "# Twin\n\nMine.\n"})[0], 200)
        self.assertEqual(self.keep.read_text(encoding="utf-8").strip(), "# Twin\n\nMine.")


if __name__ == "__main__":
    unittest.main()
