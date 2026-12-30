"""Freeing the memory held by the engines and starting or stopping Ollama (hermetic: no process, no network, no sleep).

Characterisation written before these functions left `core`: what is patched is read on `core` (`A.ollama_json`,
`A.ollama_state`, `A.OLLAMA`...), as the other test files do, so the move must keep reading it there.
"""

import os
import subprocess
import tempfile
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

import context  # noqa: F401

_TEMP = Path(tempfile.mkdtemp(prefix="lutin-memory-"))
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
from lutin import engine_memory, engine_metrics, engines, llamacpp_engine  # noqa: E402


class OllamaListens(unittest.TestCase):
    def test_a_remote_ollama_is_assumed_to_listen_without_connecting(self):
        with (
            mock.patch.object(A, "OLLAMA", "http://192.0.2.7:11434"),
            mock.patch("socket.create_connection", side_effect=AssertionError("no connection")),
        ):
            self.assertTrue(A._ollama_listens())

    def test_a_local_closed_port_is_seen_as_not_listening(self):
        with (
            mock.patch.object(A, "OLLAMA", "http://127.0.0.1:11434"),
            mock.patch("socket.create_connection", side_effect=OSError("refused")),
        ):
            self.assertFalse(A._ollama_listens())

    def test_a_local_open_port_listens(self):
        with mock.patch.object(A, "OLLAMA", "http://localhost:11434"), mock.patch("socket.create_connection"):
            self.assertTrue(A._ollama_listens())


class Idle(unittest.TestCase):
    """A model nobody asks anything leaves the memory (Lutin's own llama.cpp; Ollama does it by itself)."""

    def setUp(self):
        self.asked = []
        self.llama = mock.Mock()
        self.llama.stop_if_idle.side_effect = lambda minutes: self.asked.append(minutes) or True
        self.minutes = None
        for patch in (
            mock.patch.dict(engines.ENGINES, {"llamacpp": self.llama}),
            mock.patch.object(A, "settings", lambda: {"garde_min": self.minutes}),
        ):
            patch.start()
            self.addCleanup(patch.stop)

    def test_after_the_time_of_the_setting(self):
        self.assertTrue(engine_memory.unload_when_idle())
        self.minutes = 0
        engine_memory.unload_when_idle()
        self.minutes = 240
        engine_memory.unload_when_idle()
        self.assertEqual(self.asked, [engine_memory.KEPT_MINUTES, 0, 240])

    def test_never_during_an_answer_or_a_measure(self):
        for state, key in ((engine_metrics.STATE, "en_cours"), (A.BENCH, "en_cours")):
            with mock.patch.dict(state, {key: True}):
                self.assertFalse(engine_memory.unload_when_idle())
        with mock.patch.dict(A.ACTIVE_TURNS, {"c": object()}):
            self.assertFalse(engine_memory.unload_when_idle())
        self.assertEqual(self.asked, [])

    def test_an_image_being_made_gets_the_card_from_llama_cpp_too(self):
        process = mock.Mock()
        process.poll.return_value = None
        busy = {"actif": True, "en_cours": 1, "attente": 0}
        with (
            mock.patch.dict(llamacpp_engine.SERVER, {"proc": process}),
            mock.patch.object(A, "comfy_state", lambda: busy),
            mock.patch.object(A, "ollama_json", side_effect=OSError("not running")),
            mock.patch.object(A, "free_vram") as freed,
        ):
            self.assertTrue(A.watch_comfy_once())
            freed.assert_called_once()
            process.poll.return_value = 0
            self.assertFalse(A.watch_comfy_once())

    def test_no_engine_of_lutin(self):
        with mock.patch.dict(engines.ENGINES, clear=True):
            self.assertFalse(engine_memory.unload_when_idle())


class FreeVram(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch.object(engines, "MANAGED_SERVERS", ())
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_nothing_loaded_and_nothing_freed_says_the_vram_is_free(self):
        with (
            mock.patch.object(A, "_free_other_engines", lambda *a: []),
            mock.patch.object(A, "ollama_json", lambda *a: {"models": []}),
        ):
            reply = A.free_vram()
        self.assertEqual(reply, {"ok": True, "message": "Aucun modèle en mémoire, VRAM déjà libre."})

    def test_other_engines_freed_are_reported_when_ollama_holds_nothing(self):
        with (
            mock.patch.object(A, "_free_other_engines", lambda *a: ["llama.cpp"]),
            mock.patch.object(A, "ollama_json", side_effect=OSError("down")),
        ):
            reply = A.free_vram(tout=True)
        self.assertTrue(reply["ok"])
        self.assertIn("llama.cpp", reply["message"])

    def test_each_loaded_model_is_unloaded_with_a_zero_keep_alive(self):
        sent = []

        def fake_urlopen(request, timeout=None):
            sent.append((request.full_url, request.data))

        with (
            mock.patch.object(A, "OLLAMA", "http://127.0.0.1:11434"),
            mock.patch.object(A, "_free_other_engines", lambda *a: []),
            mock.patch.object(A, "ollama_json", lambda *a: {"models": [{"name": "qwen3:8b"}]}),
            mock.patch.object(urllib.request, "urlopen", fake_urlopen),
        ):
            reply = A.free_vram()
        self.assertIn("qwen3:8b", reply["message"])
        self.assertEqual(sent[0][0], "http://127.0.0.1:11434/api/generate")
        self.assertIn(b'"keep_alive": 0', sent[0][1])

    def test_the_arguments_reach_the_freeing_of_the_other_engines(self):
        seen = []
        with (
            mock.patch.object(A, "_free_other_engines", lambda *a: seen.append(a) or []),
            mock.patch.object(A, "ollama_json", lambda *a: {"models": []}),
        ):
            A.free_vram(tout=True, sauf="colibri")
        self.assertEqual(seen, [(True, "colibri")])


class KeptModels(unittest.TestCase):
    def setUp(self):
        # The managed servers are probed over HTTP: none here, so that no real local service is asked.
        patcher = mock.patch.object(engines, "MANAGED_SERVERS", ())
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_the_models_ollama_keeps_are_listed_when_it_listens(self):
        with (
            mock.patch.object(A, "_ollama_listens", lambda: True),
            mock.patch.object(A, "ollama_json", lambda *a: {"models": [{"name": "a:1"}, {"model": "b:2"}]}),
        ):
            self.assertEqual(A.kept_models()[:2], ["a:1", "b:2"])

    def test_ollama_is_not_asked_when_nobody_listens(self):
        with (
            mock.patch.object(A, "_ollama_listens", lambda: False),
            mock.patch.object(A, "ollama_json", side_effect=AssertionError("not asked")),
        ):
            self.assertIsInstance(A.kept_models(), list)

    def test_an_unreachable_ollama_leaves_the_list_without_error(self):
        with (
            mock.patch.object(A, "_ollama_listens", lambda: True),
            mock.patch.object(A, "ollama_json", side_effect=urllib.error.URLError("x")),
        ):
            self.assertNotIn("a:1", A.kept_models())


class StartStopRestart(unittest.TestCase):
    def setUp(self):
        self.addCleanup(mock.patch.stopall)
        mock.patch.object(time, "sleep", lambda s: None).start()
        mock.patch.dict(os.environ, {}, clear=False).start()
        os.environ.pop("LUTIN_DOCKER", None)

    def test_starting_without_ollama_installed_raises(self):
        with mock.patch.object(A, "ollama_path", lambda: None), self.assertRaises(ValueError):
            A.start_ollama()

    def test_starting_when_it_already_runs_starts_nothing(self):
        with (
            mock.patch.object(A, "ollama_path", lambda: "ollama"),
            mock.patch.object(A, "ollama_state", lambda: {"actif": True}),
            mock.patch.object(subprocess, "Popen", side_effect=AssertionError("no process")),
        ):
            self.assertEqual(A.start_ollama(), "Ollama tourne déjà.")

    def test_starting_launches_serve_then_waits_until_it_answers(self):
        states = iter([{"actif": False}, {"actif": False}, {"actif": True}])
        launched = []
        with (
            mock.patch.object(A, "ollama_path", lambda: "ollama"),
            mock.patch.object(A, "ollama_state", lambda: next(states)),
            mock.patch.object(subprocess, "Popen", lambda cmd, **kw: launched.append(cmd)),
        ):
            self.assertEqual(A.start_ollama(), "Ollama démarré.")
        self.assertEqual(launched, [["ollama", "serve"]])

    def test_starting_an_ollama_that_never_answers_raises(self):
        with (
            mock.patch.object(A, "ollama_path", lambda: "ollama"),
            mock.patch.object(A, "ollama_state", lambda: {"actif": False}),
            mock.patch.object(subprocess, "Popen", lambda cmd, **kw: None),
            self.assertRaises(ValueError),
        ):
            A.start_ollama()

    def test_stopping_kills_the_process_and_reports_whether_it_is_gone(self):
        calls = []
        with (
            mock.patch.object(A, "ollama_state", lambda: {"actif": False}),
            mock.patch.object(subprocess, "run", lambda cmd, **kw: calls.append(cmd)),
        ):
            self.assertTrue(A.stop_ollama())
        self.assertTrue(calls)
        with (
            mock.patch.object(A, "ollama_state", lambda: {"actif": True}),
            mock.patch.object(subprocess, "run", lambda cmd, **kw: None),
        ):
            self.assertFalse(A.stop_ollama())

    def test_restarting_is_refused_while_a_turn_runs_and_when_it_does_not_stop(self):
        with mock.patch.dict(A.ACTIVE_TURNS, {"abcd1234": object()}), self.assertRaises(ValueError):
            A.restart_ollama()
        with mock.patch.object(A, "stop_ollama", lambda: False), self.assertRaises(ValueError):
            A.restart_ollama()

    def test_restarting_stops_then_starts(self):
        order = []
        with (
            mock.patch.object(A, "stop_ollama", lambda: order.append("stop") or True),
            mock.patch.object(A, "start_ollama", lambda: order.append("start") or "ok"),
        ):
            self.assertEqual(A.restart_ollama(), "ok")
        self.assertEqual(order, ["stop", "start"])


if __name__ == "__main__":
    unittest.main()
