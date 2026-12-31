"""Engine measures: any active engine is measured with its own model, the results are kept and ranked, and nothing is measured on a stopped engine."""

import os
import tempfile
import unittest
from unittest import mock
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
from lutin import engines, measured_speed  # noqa: E402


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

    def read_at(self, speed, cached=0, says=True):
        """An engine that reads `speed` tokens a second, and what was sent to it."""
        sent = []

        class Reads(FauxMoteur):
            def chat_stream(self, body, timeout=300):
                text = body["messages"][0]["content"]
                read = round(len(text.split()) * 1.25)
                sent.append((text, body["options"]["num_predict"]))
                stream = Flux(1, 100, 50)
                end = {"done": True, "eval_count": 100, "eval_duration": 2_000_000_000}
                if says:
                    end |= {"prompt_eval_count": read, "prompt_eval_duration": int((read - cached) / speed * 1e9)}
                    end |= {"prompt_cached_count": cached}
                stream.__class__ = type(
                    "Said", (Flux,), {"__enter__": lambda _: iter([{"message": {"content": "a"}}, end])}
                )
                return stream

        MM.launch(self.dossier, Reads(), "petit", synchrone=True)
        return MM.load(self.dossier)[-1], [text for text, asked in sent if asked == 4]

    def test_the_reading_of_a_long_text_is_timed(self):
        kept, texts = self.read_at(100)
        self.assertEqual(kept["lectures"], [{"jetons": 500, "tok_s": 100.0}, {"jetons": 3000, "tok_s": 100.0}])
        self.assertEqual(measured_speed.long_reading(kept), {"tokens": 3000, "seconds": 30.0})
        self.assertNotEqual(texts[0][:200], texts[1][:200], "a text read before would come from the engine's cache")

    def test_two_texts_differ_from_their_first_words_even_at_the_same_instant(self):
        with (
            mock.patch.object(MM.engine_bench.time, "time_ns", return_value=1),
            mock.patch.object(MM.engine_bench.time, "time", return_value=1.0),
        ):
            starts = {MM.engine_bench.random_words(400)[:200] for _ in range(20)}
        self.assertEqual(len(starts), 20)

    def test_what_comes_from_the_cache_is_not_counted_as_read(self):
        self.assertEqual(self.read_at(100, cached=40)[0]["lectures"][0], {"jetons": 460, "tok_s": 100.0})

    def test_a_long_text_is_not_tried_on_a_machine_that_would_take_minutes(self):
        kept, texts = self.read_at(20)
        self.assertEqual((len(texts), kept["lectures"]), (1, [{"jetons": 500, "tok_s": 20.0}]))

    def test_an_engine_that_says_nothing_of_what_it_read_has_no_reading(self):
        kept, _ = self.read_at(100, says=False)
        self.assertEqual((kept["ok"], kept["lectures"], measured_speed.long_reading(kept)), (True, [], None))
        for damaged in (None, "x", [None], [{"jetons": "a", "tok_s": 1}], [{"jetons": 5, "tok_s": 0}]):
            self.assertIsNone(measured_speed.long_reading({"lectures": damaged}))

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

    def test_an_engine_that_starts_at_the_first_request_is_measured_while_it_sleeps(self):
        """llama.cpp stops when nobody uses it and has no button to start it: « start it first » could not be obeyed."""

        class Asleep(FauxMoteur):
            def status(self):
                return {"actif": False, "installe": True, "a_la_demande": True, "version": "1.2"}

        MM.launch(self.dossier, Asleep(), "petit", synchrone=True)
        self.assertTrue(MM.load(self.dossier)[-1]["ok"])
        self.assertEqual([one["modele"] for one in MM.candidates({"a": Asleep()}, {})], ["petit"])

    def test_the_llama_cpp_of_lutin_is_ready_without_running(self):
        engine = engines.ENGINES["llamacpp"]
        for program, ready in ((None, False), ("llama-server", True)):
            with (
                mock.patch.object(engine, "is_external", lambda: False),
                mock.patch.object(engine, "server_installed", lambda program=program: program),
                mock.patch.object(engine, "server_ready", lambda program=program: program),
                mock.patch.object(engine, "version", lambda: ""),
            ):
                status = engine.status()
            self.assertEqual((status["actif"], engines.ready(status)), (False, ready))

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
