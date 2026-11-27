"""The page's bench buttons (« Tester mon PC », « Comparer ») measure the CHOSEN engine, not always Ollama: with llama.cpp or an OpenAI-compatible server, the measure goes through the bench adapter."""

import os
import tempfile
import unittest
from pathlib import Path

import context  # noqa: F401

_TEMP = Path(tempfile.mkdtemp(prefix="lutin-bancpage-"))
for key, value in {
    "LUTIN_RACINE": str(_TEMP / "projet"),
    "LUTIN_DONNEES": str(_TEMP / "donnees"),
    "LUTIN_MEMOIRE": str(_TEMP / "memoire"),
    "LUTIN_BENCH": str(_TEMP / "bench.json"),
    "LUTIN_SANS_DEMARRAGE": "1",
    "LUTIN_SANS_GARDE": "1",
    "OLLAMA_URL": "http://127.0.0.1:9",
}.items():
    os.environ.setdefault(key, value)
for d in ("projet", "donnees", "memoire"):
    (_TEMP / d).mkdir(exist_ok=True)

from lutin import core as A  # noqa: E402
from lutin import bench, agent  # noqa: E402


class FakeEngine:
    """An engine that is not Ollama: it answers in Ollama's format (translating is the job of its adapter)."""

    id = "fictif"
    nom = "Moteur fictif"

    def __init__(self):
        self.requests = []

    def modeles(self):
        return {"actif": True, "installes": ["m1"], "tailles": {"m1": 1}}

    def chat(self, corps, delai=60):
        self.requests.append(corps)
        return {
            "message": {"role": "assistant", "content": "texte"},
            "eval_count": 100,
            "eval_duration": 2 * 10**9,
            "load_duration": 10**9,
            "done": True,
        }


class PageBench(unittest.TestCase):
    def setUp(self):
        self.engine = FakeEngine()
        self.real = agent.local_engine
        A.local_engine = lambda r=None: self.engine
        agent.local_engine = lambda r=None: self.engine
        A.BENCH.update(en_cours="", etape="", erreur="", file=[])

    def tearDown(self):
        A.local_engine = self.real
        agent.local_engine = self.real

    def test_bench_client_is_the_adapter_for_another_engine(self):
        self.assertIsInstance(agent.bench_client(), bench.EngineAdapter)

    def test_quick_measure_goes_through_chosen_engine(self):
        A._measure_one("m1", True)
        self.assertEqual(A.BENCH["erreur"], "")
        self.assertTrue(self.engine.requests, "le moteur choisi a reçu la demande de mesure")
        measure = bench.read(A.bench_path())["m1"]
        self.assertEqual(measure["resultats"]["vitesse"]["tok_s"], 50.0)

    def test_series_asks_models_of_chosen_engine(self):
        with self.assertRaises(ValueError) as e:
            A.start_bench_series(["absent-de-ce-moteur"])
        self.assertIn("absent-de-ce-moteur", str(e.exception))
        self.assertEqual(A.start_bench_series(["m1"], True)["modeles"], ["m1"])


class WithOllama(unittest.TestCase):
    def test_ollama_is_still_queried_directly(self):
        self.assertNotIsInstance(agent.bench_client({"moteur": "ollama"}), bench.EngineAdapter)


if __name__ == "__main__":
    unittest.main()
