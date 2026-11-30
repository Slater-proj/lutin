"""Engine measures: any active engine is measured with its own model, the results are kept and ranked, and nothing is measured on a stopped engine."""

import os
import tempfile
import unittest
from pathlib import Path

import context  # noqa: F401

_TEMP = Path(tempfile.mkdtemp(prefix="lutin-mesures-"))
for key, value in {
    "LUTIN_RACINE": str(_TEMP / "projet"),
    "LUTIN_DONNEES": str(_TEMP / "donnees"),
    "LUTIN_MEMOIRE": str(_TEMP / "memoire"),
    "LUTIN_SANS_DEMARRAGE": "1",
}.items():
    os.environ.setdefault(key, value)
(_TEMP / "projet").mkdir(exist_ok=True)

from lutin import core as _m  # noqa: E402,F401  (imported first: otherwise import cycle)
from lutin import engine_metrics as MM  # noqa: E402


class Flux:
    def __init__(self, morceaux, jetons, vitesse):
        self.morceaux, self.jetons, self.vitesse = morceaux, jetons, vitesse

    def __enter__(self):
        evenements = [{"message": {"content": "mot"}} for _ in range(self.morceaux)]
        evenements.append(
            {"done": True, "eval_count": self.jetons, "eval_duration": int(self.jetons / self.vitesse * 1e9)}
        )  # the speed announced by the engine
        return iter(evenements)

    def __exit__(self, *a):
        return False


class FauxMoteur:
    def __init__(
        self,
        ident="openai",
        nom="Serveur compatible OpenAI",
        actif=True,
        installes=("petit", "grand"),
        serveur="",
        vitesse=100,
    ):
        self.id, self.name, self._actif, self._installes, self._serveur, self.vitesse = (
            ident,
            nom,
            actif,
            list(installes),
            serveur,
            vitesse,
        )

    def status(self):
        return {"actif": self._actif, "version": "1.2"}

    def models(self):
        return {"actif": self._actif, "installes": self._installes}

    def config(self):
        return {"serveur": self._serveur}

    def address(self):
        return "http://127.0.0.1:1234/v1"

    def chat_stream(self, body, timeout=300):
        return Flux(20, 100, self.vitesse)


class Measures(unittest.TestCase):
    def setUp(self):
        self.dossier = Path(tempfile.mkdtemp(prefix="lutin-mesures-t-"))
        MM.STATE.update(en_cours=False, erreur="")

    def test_chosen_openai_server_named_as_user_knows_it(self):
        self.assertEqual(
            MM.display_name(FauxMoteur(ident="colibri", nom="Colibri")), "Colibri"
        )  # each an engine of its own since ADR 0020
        self.assertEqual(MM.display_name(FauxMoteur(ident="lmstudio", nom="LM Studio")), "LM Studio")
        self.assertEqual(
            MM.display_name(FauxMoteur(serveur="lmstudio")).split(" (")[1],
            "http://127.0.0.1:1234/v1)",
            "an old « serveur » no longer renames the address engine",
        )
        self.assertIn("127.0.0.1:1234", MM.display_name(FauxMoteur()))
        self.assertEqual(MM.display_name(FauxMoteur(ident="ollama", nom="Ollama")), "Ollama")

    def test_a_measure_is_kept_and_ranked_fastest_first(self):
        lent, vite = (
            FauxMoteur(ident="colibri", nom="Colibri", vitesse=40),
            FauxMoteur(ident="ollama", nom="Ollama", vitesse=200),
        )
        MM.launch(self.dossier, lent, "grand", synchrone=True)
        MM.launch(self.dossier, vite, "petit", synchrone=True)
        c = MM.ranking(MM.load(self.dossier))
        self.assertEqual(
            [(m["nom"], m["modele"], m["rang"]) for m in c], [("Ollama", "petit", 1), ("Colibri", "grand", 2)]
        )
        self.assertGreater(c[0]["tok_s"], c[1]["tok_s"])
        self.assertEqual(MM.STATE["erreur"], "")

    def test_ranking_keeps_last_successful_measure_of_each_pair(self):
        mo = FauxMoteur(ident="ollama", nom="Ollama")
        MM.record(self.dossier, mo, "petit", {"ok": True, "tok_s": 10.0})
        MM.record(self.dossier, mo, "petit", {"ok": True, "tok_s": 30.0})
        MM.record(self.dossier, mo, "petit", {"ok": False, "erreurs": ["panne"]})
        c = MM.ranking(MM.load(self.dossier))
        self.assertEqual(
            [m["tok_s"] for m in c],
            [30.0],
            "une panne ne remplace pas la dernière mesure réussie, mais reste dans l'historique",
        )
        self.assertEqual(len(MM.load(self.dossier)), 3)

    def test_history_is_bounded(self):
        mo = FauxMoteur(ident="ollama", nom="Ollama")
        for i in range(MM.MAX + 15):
            MM.record(self.dossier, mo, "petit", {"ok": True, "tok_s": float(i + 1)})
        self.assertEqual(len(MM.load(self.dossier)), MM.MAX)

    def test_no_measure_on_stopped_engine_or_missing_model(self):
        with self.assertRaises(ValueError):
            MM.launch(self.dossier, FauxMoteur(actif=False), "petit", synchrone=True)
        with self.assertRaises(ValueError):
            MM.launch(self.dossier, FauxMoteur(), "inconnu", synchrone=True)
        self.assertEqual(MM.load(self.dossier), [], "rien n'est noté quand rien n'a été mesuré")

    def test_one_measure_at_a_time(self):
        MM.STATE["en_cours"] = True
        with self.assertRaises(ValueError):
            MM.launch(self.dossier, FauxMoteur(), "petit", synchrone=True)

    def test_engine_failure_is_a_result_not_a_trace(self):
        class Casse(FauxMoteur):
            def chat_stream(self, body, timeout=300):
                raise OSError("connexion refusée")

        MM.launch(self.dossier, Casse(), "petit", synchrone=True)
        last = MM.load(self.dossier)[-1]
        self.assertFalse(last["ok"])
        self.assertIn("connexion refusée", last["erreur"])
        self.assertIn("connexion", MM.STATE["erreur"])
        self.assertEqual(MM.ranking(MM.load(self.dossier)), [])

    def test_candidates_are_active_engines_with_a_model(self):
        engines_ = {
            "a": FauxMoteur(ident="ollama", nom="Ollama", installes=("m1", "m2")),
            "b": FauxMoteur(ident="llamacpp", nom="llama.cpp", actif=False),
            "c": FauxMoteur(serveur="lmstudio", installes=()),
        }
        c = MM.candidates(engines_, {"modele": "m2"})
        self.assertEqual(
            [(x["moteur"], x["modele"]) for x in c],
            [("ollama", "m2")],
            "arrêté ou sans modèle : non proposé ; le modèle choisi est préféré s'il existe",
        )


if __name__ == "__main__":
    unittest.main()
