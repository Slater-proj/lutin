"""MEMORY-006: duplicates and contradictions among the memories, found by rules, never merged.

Fixed here: on fixed fixtures (`fixtures/memory_hygiene.json`, French and English notes) the exact and near duplicates are
found and the notes that only look alike are not; a contradiction (a negation, a number or a value that differs for the same
subject) is raised and is never reported as a duplicate; two scopes or two projects are never compared with each other; a
finding is the same from one run to the next and names a note to keep (the most important, then the oldest); reading the
store finds the same and writes nothing (no version, no change of the text or of the export); an important note is never
the one proposed for removal; the work stays fast on thousands of notes.
"""

import json
import random
import time
import unittest
from pathlib import Path

# first: it sets the import path, then starts the environment of the tests (temporary folders, offline)
from test_memory_store import Base

from lutin import memory_hygiene, memory_store  # noqa: E402

FIXTURES = json.loads((Path(__file__).parent / "fixtures" / "memory_hygiene.json").read_text(encoding="utf-8"))


def memories(extra=None):
    out = []
    for n, note in enumerate(FIXTURES["notes"]):
        memory = dict(note, scope="user", project="", importance=0, created="2026-01-%02d" % (n + 1), status="active")
        memory.update((extra or {}).get(note["id"], {}))
        out.append(memory)
    return out


def pairs(findings, kind):
    return {tuple(sorted(f["memories"])) for f in findings if f["type"] == kind}


class Detection(unittest.TestCase):
    def setUp(self):
        self.found = memory_hygiene.findings(memories())

    def test_the_duplicates_of_the_fixtures_are_found(self):
        self.assertEqual(pairs(self.found, "duplicate"), {tuple(sorted(p)) for p in FIXTURES["duplicates"]})

    def test_exact_and_near_are_told_apart(self):
        exact = {
            tuple(sorted(f["memories"])) for f in self.found if f["type"] == "duplicate" and f["reason"] == "exact"
        }
        self.assertEqual(exact, {tuple(sorted(p)) for p in FIXTURES["exact"]})

    def test_notes_that_only_look_alike_are_not_duplicates(self):
        found = pairs(self.found, "duplicate")
        for pair in FIXTURES["never_duplicates"]:
            self.assertNotIn(tuple(sorted(pair)), found, pair)

    def test_the_contradictions_of_the_fixtures_are_raised(self):
        self.assertEqual(pairs(self.found, "contradiction"), {tuple(sorted(p)) for p in FIXTURES["contradictions"]})

    def test_a_contradiction_says_why(self):
        why = {tuple(sorted(f["memories"])): f["reason"] for f in self.found if f["type"] == "contradiction"}
        self.assertEqual(why[("d1", "d2")], "negation")
        self.assertEqual(why[("f1", "f2")], "negation")
        self.assertEqual(why[("g1", "g2")], "number")
        self.assertEqual(why[("i2", "i3")], "number")
        self.assertEqual(why[("e1", "e2")], "value")

    def test_a_duplicate_is_never_a_contradiction_and_the_reverse(self):
        found = pairs(self.found, "contradiction")
        for pair in FIXTURES["never_contradictions"]:
            self.assertNotIn(tuple(sorted(pair)), found, pair)
        self.assertFalse(pairs(self.found, "duplicate") & found)

    def test_a_contradiction_proposes_no_merge(self):
        for finding in self.found:
            if finding["type"] == "contradiction":
                self.assertNotIn("keep", finding)
                self.assertEqual(finding["action"], "review")

    def test_a_duplicate_keeps_the_most_important_then_the_oldest(self):
        found = memory_hygiene.findings(memories({"a2": {"importance": 3}}))
        (finding,) = [f for f in found if f["type"] == "duplicate" and "a1" in f["memories"]]
        self.assertEqual((finding["keep"], finding["memories"]), ("a2", ["a2", "a1"]))
        (other,) = [f for f in self.found if f["type"] == "duplicate" and "a1" in f["memories"]]
        self.assertEqual(other["keep"], "a1", "without importance the oldest stays")

    def test_at_the_same_age_the_more_certain_note_stays(self):
        """Two copies written in the same second: the person's note (confidence 1) stays, not the model's (0.8 at most),
        whatever their random ids say."""
        for weaker, stronger in (("a1", "a2"), ("a2", "a1")):
            found = memory_hygiene.findings(
                memories(
                    {"a1": {"created": "2026-01-01"}, "a2": {"created": "2026-01-01"}, weaker: {"confidence": 0.8}}
                )
            )
            (finding,) = [f for f in found if f["type"] == "duplicate" and "a1" in f["memories"]]
            self.assertEqual(finding["keep"], stronger, weaker)

    def test_the_same_input_gives_the_same_findings_with_the_same_ids(self):
        again = memory_hygiene.findings(list(reversed(memories())))
        self.assertEqual(sorted(f["id"] for f in again), sorted(f["id"] for f in self.found))
        self.assertEqual(len({f["id"] for f in self.found}), len(self.found))

    def test_scopes_and_projects_are_not_compared_with_each_other(self):
        mixed = memories({"a2": {"scope": "project", "project": "site"}, "d2": {"project": "site"}})
        found = memory_hygiene.findings(mixed)
        self.assertNotIn(("a1", "a2"), pairs(found, "duplicate"))
        self.assertNotIn(("d1", "d2"), pairs(found, "contradiction"))

    def test_the_forgotten_are_left_out(self):
        found = memory_hygiene.findings(memories({"a2": {"status": "deleted"}, "e2": {"status": "deleted"}}))
        self.assertNotIn(("a1", "a2"), pairs(found, "duplicate"))
        self.assertNotIn(("e1", "e2"), pairs(found, "contradiction"))

    def test_three_copies_make_one_finding(self):
        copies = [
            {
                "id": n,
                "text": "Le serveur de test écoute sur le port 8080",
                "scope": "user",
                "project": "",
                "importance": 0,
            }
            for n in ("x1", "x2", "x3")
        ]
        for n, copy in enumerate(copies):
            copy["created"] = "2026-02-0%d" % (n + 1)
            copy["status"] = "active"
        (finding,) = memory_hygiene.findings(copies)
        self.assertEqual((finding["memories"], finding["keep"]), (["x1", "x2", "x3"], "x1"))

    def test_the_limits_are_written(self):
        self.assertIn("Limits", memory_hygiene.__doc__)

    def test_thousands_of_notes_stay_fast(self):
        draw = random.Random(5)
        vocabulary = ["mot%d" % n for n in range(3000)]
        filler = [
            {
                "id": "n%d" % n,
                "text": "note %s" % " ".join(draw.sample(vocabulary, 8)),
                "scope": "user",
                "project": "",
                "importance": 0,
                "created": "2026-03-01",
                "status": "active",
            }
            for n in range(5000)
        ]
        start = time.monotonic()
        found = memory_hygiene.findings(filler + memories())
        self.assertLess(time.monotonic() - start, 5)
        self.assertEqual(pairs(found, "duplicate"), {tuple(sorted(p)) for p in FIXTURES["duplicates"]})


class FromTheStore(Base):
    def test_reading_the_store_finds_the_same_and_writes_nothing(self):
        for note in FIXTURES["notes"]:
            memory_store.add(note["text"], author="user", source="test")
        before = self.rows("SELECT * FROM memories ORDER BY id") + self.rows(
            "SELECT * FROM memory_versions ORDER BY 1,2"
        )
        exported = self.file()
        found = memory_hygiene.scan()
        kinds = {f["type"] for f in found}
        self.assertEqual(kinds, {"duplicate", "contradiction"})
        self.assertEqual(len([f for f in found if f["type"] == "contradiction"]), len(FIXTURES["contradictions"]))
        after = self.rows("SELECT * FROM memories ORDER BY id") + self.rows(
            "SELECT * FROM memory_versions ORDER BY 1,2"
        )
        self.assertEqual(before, after, "a finding is a proposal: nothing is merged, nothing is written")
        self.assertEqual(self.file(), exported)

    def test_the_contradicting_notes_both_stay_active_with_their_history(self):
        first = memory_store.add("Alice habite à Lyon", author="user", source="page")
        second = memory_store.add("Alice habite à Nantes", author="user", source="page")
        (finding,) = [f for f in memory_hygiene.scan() if f["type"] == "contradiction"]
        self.assertEqual(sorted(finding["memories"]), sorted([first["id"], second["id"]]))
        self.assertEqual(len(memory_store.listing()), 2)
        self.assertEqual(finding["details"][0]["source"], "page", "the sources are named in the finding")
        self.assertIn("contredisent", finding["summary"])


if __name__ == "__main__":
    unittest.main()
