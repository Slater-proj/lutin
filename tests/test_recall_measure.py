import sys
import unittest
from pathlib import Path

import context  # noqa: F401

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import measure_recall  # noqa: E402
from lutin import recall  # noqa: E402


class RecallQuality(unittest.TestCase):
    def test_word_search_finds_the_rephrasings(self):
        """24 rephrased questions (plurals, accents, conjugations, English): a regression of the search shows up here. Out of
        reach of words alone: a pure synonym ("backups" for "sauvegardes"), which the search by meaning covers."""
        r = measure_recall.mesurer()
        self.assertGreaterEqual(r["rappel_1"], 0.92, r["ratees"])
        self.assertGreaterEqual(r["rappel_3"], 0.92, r["ratees"])
        self.assertGreaterEqual(r["mrr"], 0.92, r["ratees"])

    def test_the_questions_without_a_word_are_out_of_reach_of_the_words(self):
        r = measure_recall.mesurer(questions=measure_recall.WITHOUT_A_WORD)
        self.assertLessEqual(r["rappel_1"], 0.2, "else they say nothing of the search by meaning")

    def test_the_measure_of_the_meaning_compares_the_three_searches(self):
        """A stand-in for the model: it knows the subject of every text, except those of two questions."""
        subjects = [*measure_recall.CORPUS, "elsewhere"]
        known = dict(measure_recall.QUESTIONS + measure_recall.WITHOUT_A_WORD[2:])

        def subject(text):
            for name, passage in measure_recall.CORPUS.items():
                if text.split("\n")[-1] in passage:
                    return name
            return known.get(text, "elsewhere")

        def vectors(texts):
            return [[float(name == subject(text)) for name in subjects] for text in texts]

        r = measure_recall.measure_meaning(vectors)
        self.assertEqual(r["rephrased"]["meaning"], {"first": 1.0, "top3": 1.0})
        self.assertAlmostEqual(r["no_word"]["meaning"]["first"], 10 / 12)
        self.assertGreater(r["no_word"]["merged"]["first"], r["no_word"]["words"]["first"])
        self.assertEqual((len(r["right"]), r["wrong"], r["intruders"]), (36, [0.0] * 6, 0))

    def test_plurals_do_not_prevent_finding(self):
        self.assertEqual(recall.words("Mes chats et mon chat"), ["chat", "chat"])
        self.assertEqual(recall.words("fonctions"), ["fonction"])
        self.assertEqual(recall.words("access bonus mois"), ["access", "bonus", "mois"])


if __name__ == "__main__":
    unittest.main()
