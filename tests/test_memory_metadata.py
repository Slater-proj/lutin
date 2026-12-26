"""MEMORY-005: the metadata of a memory is validated against a schema at the write path, a memory without provenance is
refused, and what a model or an agent generated is never stored as exact.

Fixed here: the schema accepts the metadata of the table and refuses an unknown scope, kind or status, a confidence
outside 0..1, an importance that is not a whole number in range, a validity that is not a date; a new memory without
a source is refused with a clear error and nothing is written (the text, the versions, the index and the export stay
as they were); what a model or an agent says about its own memory (a confidence, an importance) is capped, and a
person's value is kept; the memories already written without a source are reported, never changed; the schema needs no
migration (every column already exists).
"""

import unittest

# first: it sets the import path, then starts the environment of the tests (temporary folders, offline)
from test_memory_store import Base

from lutin import memory_metadata, memory_store, schema_migrations, store  # noqa: E402


class Schema(unittest.TestCase):
    def test_the_schema_lists_every_field_of_the_table_that_is_metadata(self):
        self.assertEqual(
            set(memory_metadata.SCHEMA),
            {"scope", "kind", "status", "project", "confidence", "importance", "valid_until", "last_used", "owner"},
        )

    def test_a_valid_metadata_gives_no_problem(self):
        fields = {"scope": "user", "kind": "fact", "status": "active", "confidence": 0.5, "importance": 3}
        fields.update(valid_until="2027-03-01", last_used="2026-12-05T10:00:00", owner="agent-1", project="")
        self.assertEqual(memory_metadata.problems(fields), [])

    def test_each_wrong_value_is_named(self):
        bad = {
            "scope": "everyone",
            "kind": "rumour",
            "status": "archived",
            "confidence": 1.5,
            "importance": -1,
            "valid_until": "next week",
            "last_used": "yesterday",
            "owner": 12,
            "project": None,
        }
        found = memory_metadata.problems(bad)
        self.assertEqual({name for name, _ in found}, set(bad))
        self.assertEqual(memory_metadata.problems({"confidence": True})[0][0], "confidence", "a boolean is no number")
        self.assertEqual(memory_metadata.problems({"importance": 2.5})[0][0], "importance")

    def test_an_unknown_field_is_refused(self):
        self.assertEqual(memory_metadata.problems({"colour": "red"})[0][0], "colour")


class Provenance(unittest.TestCase):
    def test_provenance_needs_a_known_author_and_a_source(self):
        memory_metadata.require_provenance("user", "page")
        for author, source in (("user", ""), ("user", "   "), ("model", None), ("robot", "page")):
            with self.assertRaises(ValueError):
                memory_metadata.require_provenance(author, source)

    def test_the_error_says_what_is_missing(self):
        with self.assertRaises(ValueError) as caught:
            memory_metadata.require_provenance("model", "")
        self.assertIn("provenance", str(caught.exception).lower())


class WritePath(Base):
    def test_a_memory_without_a_source_is_refused_and_nothing_is_written(self):
        before = self.rows("SELECT count(*) FROM memories") + self.rows("SELECT count(*) FROM memory_versions")
        with self.assertRaises(ValueError):
            memory_store.add("Le client paie à 45 jours", author="user")
        with self.assertRaises(ValueError):
            memory_store.add("Le client paie à 45 jours", author="model", source="  ")
        after = self.rows("SELECT count(*) FROM memories") + self.rows("SELECT count(*) FROM memory_versions")
        self.assertEqual(before, after)
        self.assertEqual(self.file().count("45 jours"), 0, "not in the export either")

    def test_the_note_tool_still_works_in_a_conversation_without_an_id(self):
        """The model's « memoriser » gives its conversation as the source; a turn without one (a command-line run, a
        conversation not saved yet) still gets a provenance rather than a refusal."""
        from lutin import change_review

        count = "SELECT (SELECT count(*) FROM memories) + (SELECT count(*) FROM proposals)"
        before = self.rows(count)[0][0]
        change_review._call_tool("memoriser", {"note": "Le client paie à 60 jours"}, {"conv": {}})
        self.assertEqual(self.rows(count)[0][0], before + 1, "the note was kept, as a proposal or a memory")
        # before M-6 there are no proposals: the note goes straight into the store, and needs a source of its own
        from unittest import mock

        from lutin import proposals

        with mock.patch.object(proposals, "ready", return_value=False):
            change_review._call_tool("memoriser", {"note": "Le fournisseur livre le mardi"}, {"conv": {}})
        self.assertEqual(self.rows(count)[0][0], before + 2)

    def test_a_refusal_comes_before_the_duplicate_check(self):
        memory_store.add("Le client paie à 45 jours", author="user", source="page")
        with self.assertRaises(ValueError):
            memory_store.add("le client paie à 45 jours", author="user")

    def test_the_provenance_is_in_the_first_version(self):
        memory = memory_store.add("Le client paie à 45 jours", author="model", source="0000000a")
        (first,) = memory_store.history(memory["id"])
        self.assertEqual((first["author"], first["source"]), ("model", "0000000a"))
        self.assertEqual(memory_metadata.provenance_of(memory["id"]), {"author": "model", "source": "0000000a"})

    def test_a_wrong_metadata_is_refused_at_the_write_path(self):
        for extra in ({"confidence": 2.0}, {"importance": -4}, {"valid_until": "someday"}):
            with self.assertRaises(ValueError):
                memory_store.add("note " + str(extra), author="user", source="page", **extra)
        self.assertEqual(memory_store.listing(), [])

    def test_a_person_value_is_kept_exact(self):
        memory = memory_store.add(
            "Toujours répondre en français",
            author="user",
            source="page",
            confidence=0.9,
            importance=5,
            valid_until="2027-01-31",
            owner="agent-1",
        )
        self.assertEqual(
            (memory["confidence"], memory["importance"], memory["valid_until"], memory["owner"]),
            (0.9, 5, "2027-01-31", "agent-1"),
        )
        plain = memory_store.add("Une autre note", author="user", source="page")
        self.assertEqual((plain["confidence"], plain["importance"]), (1.0, 0))

    def test_what_a_model_or_an_agent_generates_is_never_exact(self):
        for author in ("model", "agent"):
            plain = memory_store.add("note %s sans valeur" % author, author=author, source="x")
            self.assertLess(plain["confidence"], 1.0, author)
            claimed = memory_store.add(
                "note %s qui se dit sûre" % author, author=author, source="x", confidence=1.0, importance=9
            )
            self.assertLessEqual(claimed["confidence"], memory_metadata.GENERATED_CONFIDENCE, author)
            self.assertEqual(claimed["importance"], 0, "a model never ranks its own note above the person's")
        modest = memory_store.add("note modeste", author="model", source="x", confidence=0.3)
        self.assertEqual(modest["confidence"], 0.3, "a lower confidence is kept")

    def test_an_import_from_the_notes_file_has_its_provenance(self):
        # the migration path writes through `insert`: the same rule
        with self.assertRaises(ValueError):
            memory_store.insert(
                store.connection(),
                {"scope": "user", "project": "", "kind": "fact", "text": "x", "status": "active", "importance": 0},
                "import",
                "",
                "",
                "2026-12-05T10:00:00",
            )


class Existing(Base):
    def test_the_rows_written_without_a_source_are_reported_and_not_touched(self):
        connection = store.connection()
        memory_store.insert(
            connection,
            {
                "scope": "user",
                "project": "",
                "kind": "fact",
                "text": "ancienne note sans source",
                "status": "active",
                "importance": 0,
                "created": "2026-01-01",
                "updated": "2026-01-01",
            },
            "user",
            "legacy",
            "",
            "2026-01-01T00:00:00",
        )
        connection.execute("UPDATE memory_versions SET source = ''")  # as an early test build wrote it
        fine = memory_store.add("note avec source", author="user", source="page")
        before = self.rows("SELECT * FROM memories ORDER BY id") + self.rows(
            "SELECT * FROM memory_versions ORDER BY 1,2"
        )
        report = memory_metadata.without_provenance()
        self.assertEqual([m["text"] for m in report], ["ancienne note sans source"])
        self.assertNotIn(fine["id"], [m["id"] for m in report])
        after = self.rows("SELECT * FROM memories ORDER BY id") + self.rows(
            "SELECT * FROM memory_versions ORDER BY 1,2"
        )
        self.assertEqual(before, after, "reporting writes nothing")

    def test_the_schema_needs_no_migration(self):
        columns = {row[1] for row in self.rows("PRAGMA table_info(memories)")}
        self.assertTrue(set(memory_metadata.SCHEMA) <= columns)
        self.assertEqual(schema_migrations.version(), schema_migrations.LATEST)


if __name__ == "__main__":
    unittest.main()
