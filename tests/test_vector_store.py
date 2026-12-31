"""P-7, the notes searched by meaning too (ADR 0023, `TECH_WATCH.md`): their vectors in the store, fused with the words.

What is fixed here: with the meaning search on, « rappeler » finds a note that shares no word with the question (the
engine is fake: a small table of concepts stands for an embedding model); a project's note found by meaning stays in its
project; a note is turned into a vector once, not at every search; with the meaning search off, or before M-5, words
only, as in P-4.
"""

import unittest
from unittest import mock

import test_projects as P  # its temporary data folder with every migration done (imported as a module: its tests do not run here)

from lutin import embeddings, memory_core, memory_store, storage, vector_store  # noqa: E402

CONCEPTS = (
    ("viande", "végétarien", "manger", "mange"),
    ("tutoiement", "adresser", "tutoyer"),
    ("garage", "voiture", "clé"),
    ("site", "hugo", "publie"),
)


def fake_vectors(texts, model=None, timeout=60, project=""):
    """One dimension per concept, and one for the rest: two texts sharing a concept are close."""
    computed = []
    for text in texts:
        lowered = text.lower()
        values = [sum(lowered.count(word) for word in words) for words in CONCEPTS]
        computed.append(embeddings._normalize([*values, 0.2]))
    FAKE.append(len(texts))
    return computed


FAKE = []


class Meaning(P.Base):
    def setUp(self):
        super().setUp()
        FAKE.clear()
        for patch in (
            mock.patch.object(embeddings, "active", lambda: True),
            mock.patch.object(embeddings, "model_name", lambda: "fake-embed"),
            mock.patch.object(embeddings, "vectors", fake_vectors),
        ):
            patch.start()
            self.addCleanup(patch.stop)
        for note in ("L'utilisateur est végétarien.", "La clé du garage est chez la voisine.", "Le chat dort."):
            memory_store.add(note, author="user", source="test")

    def test_a_note_close_in_meaning_comes_up(self):
        found = [m["text"] for m in memory_core.recalled("Mange-t-il de la viande ?", "", 5)]
        self.assertIn("L'utilisateur est végétarien.", found)
        with mock.patch.object(embeddings, "active", lambda: False):
            found = [m["text"] for m in memory_core.recalled("Mange-t-il de la viande ?", "", 5)]
        self.assertNotIn("L'utilisateur est végétarien.", found, "words only: no shared word")

    def test_a_note_is_turned_into_a_vector_once(self):
        memory_core.recalled("viande", "", 5)
        self.assertEqual(FAKE, [1, 3], "the question, then the three notes")
        FAKE.clear()
        memory_core.recalled("garage", "", 5)
        self.assertEqual(FAKE, [1], "only the question: the notes' vectors are in the store")
        self.assertEqual(len(vector_store.load("memory", "fake-embed")), 3)

    def test_a_project_note_found_by_meaning_stays_in_its_project(self):
        self.add_site()
        memory_store.add("Hugo publie le site.", author="user", source="test", scope="project", project="site")
        self.assertIn("Hugo publie le site.", [m["text"] for m in memory_core.recalled("hugo", "site", 5)])
        self.assertNotIn("Hugo publie le site.", [m["text"] for m in memory_core.recalled("hugo", "principal", 5)])

    def test_before_m5_words_only(self):
        with mock.patch.object(vector_store, "ready", lambda: False):
            found = [m["text"] for m in memory_core.recalled("Mange-t-il de la viande ?", "", 5)]
        self.assertNotIn("L'utilisateur est végétarien.", found)
        self.assertEqual(FAKE, [], "no vector computed")
        self.assertEqual(storage.list_notes()[0]["texte"], "L'utilisateur est végétarien.")


if __name__ == "__main__":
    unittest.main()
