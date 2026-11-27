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

    def test_plurals_do_not_prevent_finding(self):
        self.assertEqual(recall.words("Mes chats et mon chat"), ["chat", "chat"])
        self.assertEqual(recall.words("fonctions"), ["fonction"])
        self.assertEqual(recall.words("access bonus mois"), ["access", "bonus", "mois"])


if __name__ == "__main__":
    unittest.main()
