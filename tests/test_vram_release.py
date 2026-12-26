"""The "Free the VRAM" button frees what is really loaded: llama.cpp and, on request, the server managed by Lutin, not only
Ollama's models (it answered "no model in memory" with 22 GB loaded)."""

import os
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

import context  # noqa: F401

_TEMP = Path(tempfile.mkdtemp(prefix="lutin-lib-"))
for key, value in {
    "LUTIN_RACINE": str(_TEMP / "projet"),
    "LUTIN_DONNEES": str(_TEMP / "donnees"),
    "LUTIN_MEMOIRE": str(_TEMP / "memoire"),
    "LUTIN_SANS_DEMARRAGE": "1",
}.items():
    os.environ.setdefault(key, value)
(_TEMP / "projet").mkdir(exist_ok=True)

from lutin import core as _m  # noqa: E402
from lutin import llamacpp_engine as llamacpp  # noqa: E402
from lutin import engines  # noqa: E402


class FakeProcess:
    def __init__(self, alive=True):
        self.alive = alive

    def poll(self):
        return None if self.alive else 0


class Release(unittest.TestCase):
    def setUp(self):
        self.stops = []
        self.llama = engines.ENGINES["llamacpp"]
        self.before = llamacpp.SERVER.get("proc")
        self.addCleanup(lambda: llamacpp.SERVER.update(proc=self.before))
        self.patch1 = mock.patch.object(type(self.llama), "stop", lambda s: self.stops.append("llama.cpp"))
        self.patch1.start()
        self.addCleanup(self.patch1.stop)

    def without_ollama(self):
        return mock.patch.object(_m, "ollama_json", side_effect=urllib.error.URLError("refusé"))

    def test_a_loaded_llamacpp_model_is_freed_even_without_ollama(self):
        llamacpp.SERVER["proc"] = FakeProcess(True)
        with self.without_ollama():
            r = _m.free_vram()
        self.assertEqual(self.stops, ["llama.cpp"])
        self.assertIn("llama.cpp", r["message"])
        self.assertNotIn("Aucun modèle", r["message"])

    def test_nothing_loaded_says_so_without_lying(self):
        llamacpp.SERVER["proc"] = None
        with self.without_ollama():
            r = _m.free_vram()
        self.assertEqual(self.stops, [])
        self.assertIn("déjà libre", r["message"])
        llamacpp.SERVER["proc"] = FakeProcess(False)  # a server already stopped
        with self.without_ollama():
            _m.free_vram()
        self.assertEqual(self.stops, [])

    def test_the_managed_server_is_stopped_only_on_the_button_request(self):
        llamacpp.SERVER["proc"] = None
        # ExLlamaV3, LM Studio, Colibri: each an engine of its own (ADR 0020); the button asks each one, only the one that runs stops (here, ExLlamaV3)
        with (
            mock.patch.object(
                llamacpp.ManagedServerEngine, "stop_managed", lambda s: self.stops.append(s.id) or s.id == "exllamav3"
            ),
            self.without_ollama(),
        ):
            _m.free_vram()  # guard rails, handover to ComfyUI: the managed server does not restart by itself, it is not cut secretly
            self.assertEqual(self.stops, [])
            r = _m.free_vram(tout=True)  # the "Free the VRAM" button
        self.assertEqual(self.stops, ["exllamav3", "lmstudio", "colibri"])
        self.assertIn("ExLlamaV3", r["message"])
        self.assertIn("Mémoire libérée", r["message"])

    def test_the_chosen_engine_keeps_its_server_when_the_others_make_way(self):
        """Before loading a model of ExLlamaV3, the guard frees what the other engines hold; ExLlamaV3's own server is the one the
        request needs, it is never stopped."""
        llamacpp.SERVER["proc"] = FakeProcess(True)
        with (
            mock.patch.object(llamacpp.ManagedServerEngine, "stop_managed", lambda s: self.stops.append(s.id) or True),
            self.without_ollama(),
        ):
            r = _m.free_vram(tout=True, sauf="exllamav3")
        self.assertEqual(self.stops, ["llama.cpp", "lmstudio", "colibri"])
        self.assertNotIn("ExLlamaV3", r["message"])

    def test_what_the_engines_keep_in_memory(self):
        llamacpp.SERVER["proc"] = FakeProcess(True)
        active = {"exllamav3", "colibri"}
        with (
            mock.patch.object(_m, "_ollama_listens", return_value=True),
            mock.patch.object(_m, "ollama_json", return_value={"models": [{"name": "qwen3:8b"}]}),
            mock.patch.object(llamacpp.OpenAIEngine, "is_active", lambda s: s.id in active),
        ):
            self.assertEqual(_m.kept_models(sauf="exllamav3"), ["qwen3:8b", "llama.cpp", "Colibri"])
        llamacpp.SERVER["proc"] = None
        with (
            mock.patch.object(_m, "_ollama_listens", return_value=False),
            mock.patch.object(_m, "ollama_json", side_effect=AssertionError("Ollama is not asked when nobody listens")),
            mock.patch.object(llamacpp.OpenAIEngine, "is_active", lambda s: False),
        ):
            self.assertEqual(_m.kept_models(), [])

    def test_ollama_and_llamacpp_together(self):
        llamacpp.SERVER["proc"] = FakeProcess(True)
        sent = []
        with (
            mock.patch.object(_m, "ollama_json", return_value={"models": [{"name": "qwen3:8b"}]}),
            mock.patch.object(_m.urllib.request, "urlopen", lambda req, timeout=0: sent.append(req.full_url)),
        ):
            r = _m.free_vram()
        self.assertEqual(self.stops, ["llama.cpp"])
        self.assertEqual(len(sent), 1)
        self.assertIn("qwen3:8b", r["message"])
        self.assertIn("llama.cpp", r["message"])


class AlreadyLoaded(unittest.TestCase):
    def test_an_already_loaded_model_does_not_claim_its_place_a_second_time(self):
        """With llama.cpp (which does not say the loaded size), the guard asked for the model's size ON TOP of the one already in
        memory: "Not enough memory" for a model that was running."""
        from lutin import health

        self.assertEqual(health.model_size("x", {"taille": 0, "vram": 0}), 0)
        self.assertEqual(health.model_size("x", {"taille": 5 * 10**9}), 5 * 10**9)


if __name__ == "__main__":
    unittest.main()
