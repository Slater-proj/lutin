"""An engine operation (install…) does not vanish without a word: its result, success or error, stays readable in the top bar."""

import os
import tempfile
import unittest
from pathlib import Path

import context  # noqa: F401

_TEMP = Path(tempfile.mkdtemp(prefix="lutin-fins-"))
for key, value in {
    "LUTIN_RACINE": str(_TEMP / "projet"),
    "LUTIN_DONNEES": str(_TEMP / "donnees"),
    "LUTIN_MEMOIRE": str(_TEMP / "memoire"),
    "LUTIN_SANS_DEMARRAGE": "1",
    "LUTIN_SANS_GARDE": "1",
}.items():
    os.environ.setdefault(key, value)

# Imported before the others: the other order is an import cycle, and this one registers the engines.
from lutin import core as _m  # noqa: E402,F401
from lutin import engines  # noqa: E402


class Ends(unittest.TestCase):
    def setUp(self):
        engines.TASKS.clear()
        self.engine = engines.ENGINES["ollama"]

    def test_successful_install_leaves_its_last_message(self):
        def do(action, progress):
            progress("Recherche de la dernière version…", 0, 0)
            progress("Installé : Colibri 2.1.0.", 1, 1)

        engines.launch_task(self.engine, "installer", executer=do, synchrone=True)
        ends = engines.recent_ends()
        self.assertEqual([(f["statut"], f["texte"]) for f in ends], [("termine", "Installé : Colibri 2.1.0.")])
        self.assertEqual(
            engines.recent_ends(maintenant=ends[0]["fin"] + engines.END_RESULT_S + 1),
            [],
            "un résultat réussi s'efface après quelques secondes",
        )

    def test_an_error_stays_shown_a_long_time(self):
        def do(action, progress):
            raise ValueError("GitHub ne répond pas")

        engines.launch_task(self.engine, "installer", executer=do, synchrone=True)
        ends = engines.recent_ends()
        self.assertEqual([(f["statut"], f["texte"]) for f in ends], [("erreur", "GitHub ne répond pas")])
        self.assertEqual(len(engines.recent_ends(maintenant=ends[0]["fin"] + engines.END_RESULT_S + 1)), 1)
        self.assertEqual(engines.recent_ends(maintenant=ends[0]["fin"] + engines.END_ERROR_S + 1), [])

    def test_operation_without_message_shows_nothing(self):
        engines.launch_task(self.engine, "demarrer", executer=lambda a, p: None, synchrone=True)
        self.assertEqual(engines.recent_ends(), [])


if __name__ == "__main__":
    unittest.main()
