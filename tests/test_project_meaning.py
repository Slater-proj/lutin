"""The files of a project found by their meaning, and the sources `rappeler` gives to cite (3.0, F.2).

What is fixed here: with the meaning search on, a passage that shares no word with the question is found, beside those the
words find; off, nothing is computed and the answers are those of before; a text is turned into a vector once, a text that
left the project loses its vector; the vectors wait while an answer is being written; an engine that does not answer
leaves the words alone; each passage of a project's file or of a conversation carries the mark to cite it by, which
`lire_source` opens.

Hermetic: the folders of tests/test_project_index.py and a stand-in for the embedding model (one direction per family of
words)."""

import array
import threading
import unittest
from unittest import mock

import test_project_index as P  # the folders and the store (imported as a module: its tests do not run here)

from lutin import embeddings, project_index, project_meaning, recall, source_reading, store, vector_store  # noqa: E402

A = P.A
FAMILIES = (("pump", "water", "moves"), ("invoice", "paid", "money"), ("night", "dark", "sleep"))
PUMP = "The impeller turns and the water rises to the tank through the second pipe of the garden.\n"
INVOICE = "Every invoice carries a number and a date, and is archived for ten years.\n"


def vector(text):
    """One direction per family of words; a text of no family points elsewhere."""
    lowered = text.lower()
    values = [float(any(word in lowered for word in family)) for family in FAMILIES]
    length = sum(value * value for value in values) ** 0.5
    return array.array("f", [value / length for value in values] + [0.0] if length else [0.0, 0.0, 0.0, 1.0])


class Base(P.Base):
    def setUp(self):
        super().setUp()
        self.asked = []
        self.on = True

        def vectors(texts, model=None, timeout=60, project=""):
            self.asked.append((project, list(texts)))
            return [vector(text) for text in texts]

        for patch in (
            mock.patch.object(embeddings, "active", lambda: self.on),
            mock.patch.object(embeddings, "vectors", vectors),
            mock.patch.dict(embeddings.FAILURE, {"jusqua": 0.0}),
        ):
            patch.start()
            self.addCleanup(patch.stop)
        self.addCleanup(project_meaning.MATRICES.clear)
        self.addCleanup(self.stop_vectors)

    def stop_vectors(self):
        for thread in project_meaning._close():
            thread.join(5)
        project_meaning.RUNS.clear()

    def indexed(self):
        self.write("notes/garden.md", PUMP)
        self.write("notes/office.md", INVOICE)
        self.refresh()

    def names(self, query):
        return [path for path, _first, _last in self.found(query)]


class Meaning(Base):
    def test_a_passage_without_a_common_word_is_found(self):
        self.indexed()
        self.assertEqual(self.names("which pump do I use"), [], "the words alone find nothing")
        self.assertEqual(project_meaning.fill("principal"), {"total": 2, "missing": 0})
        self.assertEqual(self.names("which pump do I use"), ["notes/garden.md"])

    def test_words_and_meaning_are_merged(self):
        self.indexed()
        project_meaning.fill("principal")
        self.assertEqual(sorted(self.names("pump archived")), ["notes/garden.md", "notes/office.md"])

    def test_off_nothing_is_computed(self):
        self.on = False
        self.indexed()
        project_meaning.start("principal")
        self.assertEqual(project_meaning.fill("principal"), {"total": 0, "missing": 0})
        self.assertEqual((self.names("which pump do I use"), self.asked, project_meaning.RUNS), ([], [], {}))

    def test_a_text_is_computed_once_and_goes_with_its_project(self):
        self.indexed()
        project_meaning.fill("principal")
        project_meaning.fill("principal")
        self.assertEqual([(project, len(texts)) for project, texts in self.asked], [("principal", 2)])
        self.write("notes/garden.md", "At night the lamp of the dark shed stays lit until the morning comes back.\n")
        self.refresh()
        self.assertEqual(self.names("which pump do I use"), [], "the old text is gone at once")
        project_meaning.fill("principal")
        self.assertEqual(self.names("when do I sleep"), ["notes/garden.md"])
        source, model = project_meaning.source_of("principal"), embeddings.model_name()
        self.assertEqual(len(vector_store.keys(source, model)), 2, "the vector of the old text left")
        project_index.clear("principal")
        self.assertEqual(vector_store.keys(source, model), set())

    def test_the_vectors_wait_while_an_answer_is_written(self):
        self.indexed()
        stop = threading.Event()
        with mock.patch.dict(A.ACTIVE_TURNS, {"0000000c": {}}), mock.patch.object(project_meaning, "PAUSE_S", 0.01):
            left = project_meaning.fill("principal", stop, budget_s=0.05)
        self.assertEqual((left["missing"], self.asked), (2, []))

    def test_an_engine_that_does_not_answer_leaves_the_words(self):
        self.indexed()
        project_meaning.fill("principal")

        def silent(*_args, **_kwargs):
            raise OSError("no answer")

        with mock.patch.object(embeddings, "vectors", silent):
            self.assertEqual(self.names("pump archived"), ["notes/office.md"])
            self.assertFalse(project_meaning.ready(), "and it is left alone for a minute")

    def test_an_indexing_run_starts_the_vectors(self):
        self.write("notes/garden.md", PUMP)
        self.assertTrue(project_index.ensure_fresh("principal", self.main, 10)["complete"])
        project_meaning.RUNS["principal"]["thread"].join(10)
        self.assertEqual(self.names("which pump do I use"), ["notes/garden.md"])


class Citations(Base):
    def conversation(self, messages=()):
        store.write({"id": "0000000c", "titre": "x", "maj": "", "travail": "principal", "messages": list(messages)})
        return "0000000c"

    def test_a_passage_of_a_file_carries_its_lines(self):
        self.on = False
        self.write("notes/garden.md", PUMP)
        self.write("my notes.md", INVOICE)
        out = recall.recall_tool("impeller pipe", 5, self.conversation())
        self.assertIn("[file:notes/garden.md:1-1]", out)
        self.assertIn("entre crochets", out, "the model is told to cite")
        self.assertNotIn("file:my notes", recall.recall_tool("invoice number", 5, "0000000c"), "no mark with a space")

    def test_the_mark_opens_with_lire_source(self):
        self.assertEqual(source_reading.parse("file:src/a.py:12-40"), (source_reading.FILE, "src/a.py", None))
        self.assertEqual(source_reading.parse("file:src/a.py"), (source_reading.FILE, "src/a.py", None))
        self.assertEqual(source_reading.parse("conv:0000000c"), (source_reading.CONVERSATION, "0000000c", None))

    def test_a_passage_of_a_conversation_carries_its_id(self):
        said = {
            "role": "user",
            "content": "The greenhouse thermostat stays on nineteen degrees during the whole winter.",
        }
        ident = self.conversation([said, {"role": "assistant", "content": "Noted, nineteen degrees all winter long."}])
        self.assertIn(f"[conv:{ident}]", recall.recall_tool("greenhouse thermostat", 5, ident))


if __name__ == "__main__":
    unittest.main()
