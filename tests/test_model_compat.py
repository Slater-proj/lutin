"""Models compatible with the chosen engine: the list never offers a model the engine cannot run; roles specific to each engine;
the bench independent of Ollama."""

import unittest

import context  # noqa: F401
from lutin import core as _m  # noqa: F401  (before the others: otherwise a circular import)
from lutin import bench, model_compat, engines


class FakeEngine:
    def __init__(self, ident, nom, grid, kind="ollama"):
        self.id, self.nom, self._grid, self._kind = ident, nom, grid, kind

    def grille(self):
        return self._grid

    def telechargeable(self):
        return {"genre": self._kind, "possible": True, "raison": ""}


TOUT = dict.fromkeys(("outils", "reflexion", "vision"), ("natif", ""))
CATALOGUE = {
    "modeles": [
        {
            "id": "a:8b",
            "nom": "A",
            "go": 5.0,
            "kv_mo_1k": 100,
            "capacites": ["outils"],
            "notes": {"polyvalent": 8, "rapide": 5, "creatif": 5, "code": 5},
            "ctx_max": 32768,
            "params_b": 8,
            "actifs_b": 8,
        },
        {
            "id": "v:7b",
            "nom": "V",
            "go": 5.0,
            "kv_mo_1k": 100,
            "capacites": ["outils", "vision"],
            "notes": {"polyvalent": 9, "rapide": 5, "creatif": 5, "code": 5},
            "ctx_max": 32768,
            "params_b": 7,
            "actifs_b": 7,
        },
    ]
}


class Compatibility(unittest.TestCase):
    def test_ollama_accepts_the_whole_catalogue(self):
        engine = FakeEngine("ollama", "Ollama", TOUT)
        for m in CATALOGUE["modeles"]:
            self.assertTrue(model_compat.evaluate(m, engine)["compatible"])

    def test_an_unsupported_capability_excludes_the_model_with_the_reason(self):
        grid = dict(TOUT, vision=("non", "pas d'images ici"))
        engine = FakeEngine("x", "Moteur X", grid)
        r = model_compat.evaluate(CATALOGUE["modeles"][1], engine)
        self.assertFalse(r["compatible"])
        self.assertIn("vision", r["raisons"][0])
        self.assertIn("pas d'images ici", r["raisons"][0])
        self.assertTrue(model_compat.evaluate(CATALOGUE["modeles"][0], engine)["compatible"])

    def test_an_untested_capability_is_a_warning_not_a_refusal(self):
        engine = FakeEngine("x", "Moteur X", dict(TOUT, vision=("non_teste", "")))
        r = model_compat.evaluate(CATALOGUE["modeles"][1], engine)
        self.assertTrue(r["compatible"])
        self.assertTrue(r["avertissements"])

    def test_an_external_server_only_offers_its_own_models(self):
        engine = FakeEngine("openai", "Serveur", TOUT, kind="aucun")
        self.assertFalse(model_compat.evaluate(CATALOGUE["modeles"][0], engine)["compatible"])
        self.assertTrue(model_compat.evaluate(CATALOGUE["modeles"][0], engine, installes=["a:8b"])["compatible"])

    def test_quantisation_and_memory(self):
        self.assertEqual(model_compat.quantization("qwen3:8b-q8_0"), "Q8_0")
        self.assertEqual(model_compat.quantization("qwen3:8b-q4_K_M"), "Q4_K_M")
        self.assertEqual(model_compat.quantization("qwen3:8b"), "par défaut")
        r = model_compat.evaluate(CATALOGUE["modeles"][0], FakeEngine("ollama", "Ollama", TOUT))
        self.assertEqual(r["format"], "GGUF")
        self.assertGreater(r["memoire_go"], 5.0)

    def test_the_filtered_catalogue_keeps_only_the_compatible(self):
        engine = FakeEngine("x", "Moteur X", dict(TOUT, vision=("non", "")))
        f = model_compat.filter_models(CATALOGUE, engine)
        self.assertEqual([m["id"] for m in f["modeles"]], ["a:8b"])

    def test_the_real_engines_have_a_usable_grid(self):
        """The shipped catalogue, filtered by each real engine, keeps at least one model with tools (otherwise Lutin would have nothing to offer)."""
        for ident in ("ollama", "llamacpp"):
            engine = engines.ENGINES[ident]
            f = model_compat.filter_models(_m._CATALOGUE, engine)
            self.assertTrue(any("outils" in m["capacites"] for m in f["modeles"]), ident)


class Installation(unittest.TestCase):
    def test_an_incompatible_model_is_never_installed(self):
        from unittest import mock
        from lutin import agent

        vision = next(m for m in _m._CATALOGUE["modeles"] if "vision" in m["capacites"])
        engine = FakeEngine("ollama", "Moteur X", dict(TOUT, vision=("non", "pas d'images")))
        with (
            mock.patch.object(agent, "current_engine", lambda *a, **k: engine),
            mock.patch.object(agent, "engine_state", lambda: {"installes": []}),
            self.assertRaises(ValueError) as e,
        ):
            agent.install_model(vision["id"])
        self.assertIn("vision", str(e.exception))
        self.assertNotIn(vision["id"], agent.PULLS, "aucun téléchargement n'a commencé")


class IndependentBench(unittest.TestCase):
    def test_the_bench_talks_to_the_chosen_engine(self):
        class Engine:
            id = "llamacpp"

            def __init__(self):
                self.calls = []

            def chat(self, corps, delai=60):
                self.calls.append(corps)
                return {
                    "message": {"content": "Bonjour"},
                    "eval_count": 100,
                    "eval_duration": 2_000_000_000,
                    "prompt_eval_count": 30,
                    "prompt_eval_duration": 1_000_000_000,
                }

        engine = Engine()
        bench_run = bench.Bench(bench.EngineAdapter(engine), "m", 4096)
        v = bench_run.vitesse()
        self.assertEqual(v["tok_s"], 50.0)
        self.assertEqual(engine.calls[0]["model"], "m")

    def test_an_engine_failure_becomes_a_bench_error(self):
        class Failure:
            def chat(self, corps, delai=60):
                raise ValueError("le serveur ne répond pas")

        with self.assertRaises(bench.OllamaError):
            bench.Bench(bench.EngineAdapter(Failure()), "m").vitesse()


if __name__ == "__main__":
    unittest.main()
