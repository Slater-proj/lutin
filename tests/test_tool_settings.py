"""Tool settings (Settings > Tools): safe bounds, "no agreement" commands strictly validated, cut tools, limits applied without a restart."""

import os
import tempfile
import unittest
from pathlib import Path

import context  # noqa: F401

_TEMP = Path(tempfile.mkdtemp(prefix="lutin-outils-"))
for key, value in {
    "LUTIN_RACINE": str(_TEMP / "projet"),
    "LUTIN_DONNEES": str(_TEMP / "donnees"),
    "LUTIN_MEMOIRE": str(_TEMP / "memoire"),
    "LUTIN_SANS_DEMARRAGE": "1",
    "LUTIN_SANS_GARDE": "1",
}.items():
    os.environ.setdefault(key, value)
for d in ("projet", "donnees", "memoire"):
    (_TEMP / d).mkdir(exist_ok=True)

from lutin import core as A  # noqa: E402
from lutin import tool_settings as tool_settings  # noqa: E402

DEFAULTS = {
    "outils_desactives": [],
    "outil_delai_commande_s": 240,
    "outil_sortie_max": 9000,
    "outil_lecture_max": 7000,
    "outil_chercher_delai_s": 25,
    "commandes_sans_accord": [],
    "dossiers_ignores_en_plus": [],
}


class Tools(unittest.TestCase):
    def tearDown(self):
        A.save_settings(DEFAULTS)

    def test_defaults_are_those_of_before(self):
        r = A.settings()
        self.assertEqual({k: r[k] for k in DEFAULTS}, DEFAULTS)
        self.assertEqual((A.COMMAND_TIMEOUT_S, A.OUTPUT_MAX, A.READ_MAX, A.SEARCH_TIMEOUT), (240, 9000, 7000, 25))

    def test_absurd_values_come_back_within_bounds(self):
        r = tool_settings.clean(
            {
                "outil_delai_commande_s": 99999,
                "outil_sortie_max": -5,
                "outil_lecture_max": "abc",
                "outil_chercher_delai_s": 0,
                "outils_desactives": ["executer", "memoriser", "suivi", "n_importe_quoi"],
                "commandes_sans_accord": ["rm -rf x", "pytest -q", "git status && del x"],
                "dossiers_ignores_en_plus": ["data", "../x", "a/b"],
            }
        )
        self.assertEqual(
            (r["outil_delai_commande_s"], r["outil_sortie_max"], r["outil_lecture_max"], r["outil_chercher_delai_s"]),
            (3600, 2000, 7000, 5),
        )
        self.assertEqual(r["outils_desactives"], ["executer"], "la mémoire et la fiche de suivi ne se coupent pas ici")
        self.assertEqual(r["commandes_sans_accord"], ["pytest -q"])
        self.assertEqual(r["dossiers_ignores_en_plus"], ["data"])

    def test_a_dangerous_command_is_refused_with_an_explanation(self):
        for bad in (
            "rm -rf x",
            "del *.txt",
            "curl http://exemple.org",
            "git status && del x",
            "cat /etc/passwd",
            r"type C:\secret.txt",
            'python -c "x"',
            "pip install x",
            "bash -c x",
            "git status | more",
            "echo $(id)",
            "pytest ../x",
        ):
            with self.assertRaises(ValueError, msg=bad):
                A.save_settings({"commandes_sans_accord": [bad]})
        with self.assertRaises(ValueError):
            A.save_settings({"outils_desactives": ["suivi"]})
        with self.assertRaises(ValueError):
            A.save_settings({"dossiers_ignores_en_plus": ["a/b"]})

    def test_a_safe_command_passes_without_agreement_only_bare_or_with_simple_arguments(self):
        A.save_settings({"commandes_sans_accord": ["pytest -q", "git fetch"]})
        A.settings()
        self.assertTrue(A.safe_read_command("git fetch"))
        self.assertTrue(A.safe_read_command("git fetch origin"))
        self.assertTrue(A.safe_read_command("pytest -q tests"))
        self.assertFalse(A.safe_read_command("pytest -q && del x"))
        self.assertFalse(A.safe_read_command("git fetch ../autre"))
        self.assertFalse(A.safe_read_command("pytestx"))
        self.assertTrue(A.safe_read_command("git status"), "les lectures d'origine restent")

    def test_limits_are_applied_and_ignored_folders_added(self):
        A.save_settings(
            {
                "outil_delai_commande_s": 600,
                "outil_sortie_max": 20000,
                "outil_lecture_max": 15000,
                "outil_chercher_delai_s": 60,
                "dossiers_ignores_en_plus": ["archives"],
            }
        )
        A.settings()
        self.assertEqual((A.COMMAND_TIMEOUT_S, A.OUTPUT_MAX, A.READ_MAX, A.SEARCH_TIMEOUT), (600, 20000, 15000, 60))
        self.assertIn("archives", A.IGNORED_FOLDERS)
        self.assertIn("node_modules", A.IGNORED_FOLDERS)
        A.save_settings({"dossiers_ignores_en_plus": []})
        A.settings()
        self.assertNotIn("archives", A.IGNORED_FOLDERS)

    def test_a_cut_tool_is_no_longer_offered_to_the_model(self):
        from lutin import agent

        names = lambda r: {t["function"]["name"] for t in agent.mode_tools(r)}  # noqa: E731
        base = dict(A.settings(), mode="polyvalent")
        self.assertIn("executer", names(base))
        A.save_settings({"outils_desactives": ["executer", "web_lire"]})
        cut = dict(A.settings(), mode="polyvalent")
        self.assertNotIn("executer", names(cut))
        self.assertNotIn("web_lire", names(cut))
        self.assertIn("lire", names(cut))


if __name__ == "__main__":
    unittest.main()
