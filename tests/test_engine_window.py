"""The window an engine really gives, against the one Lutin's settings ask for.

Ollama is sent `num_ctx` with every request, so its window is the setting. A llama-server, a LM Studio, a vLLM or a
TabbyAPI has its own: a llama-server is started with `-c`, LM Studio loads a model with its default 4,096 tokens, and
none of them reads `num_ctx`. Lutin fitted the conversation to 24,576 tokens and the server refused (or cut) what it
could not hold. Now the engine is asked, and the turn fits itself to what it answers. Hermetic: no server is reached.
"""

import os
import sys
import tempfile
import types
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

import context  # noqa: F401

_TEMP = Path(tempfile.mkdtemp(prefix="lutin-engine-window-"))
for key, value in {
    "LUTIN_RACINE": str(_TEMP / "project"),
    "LUTIN_DONNEES": str(_TEMP / "donnees"),
    "LUTIN_MEMOIRE": str(_TEMP / "memoire"),
    "LUTIN_SANS_DEMARRAGE": "1",
    "LUTIN_SANS_GARDE": "1",
}.items():
    os.environ[key] = value
for folder in ("project", "donnees", "memoire"):
    (_TEMP / folder).mkdir()

from lutin import core as _core  # noqa: E402, F401  (core first: agent is one of its parts)
from lutin import agent, engines, model_info, openai_engine  # noqa: E402

# `lutin.agent` re-exports a function named like its module (`turn`): take the module from sys.modules.
turn_module = sys.modules["lutin.agent.turn"]


class Server(openai_engine.OpenAIEngine):
    """An OpenAI-compatible engine whose answers are a table: {url suffix: JSON or an exception}."""

    id, name = "fake", "Fake"

    def __init__(self, answers):
        self.answers, self.asked = answers, []

    def address(self):
        return "http://127.0.0.1:8080/v1"

    def _listening(self):
        return True

    def _get_json(self, url, timeout=1.0):
        self.asked.append(url)
        for suffix, answer in self.answers.items():
            if url.endswith(suffix):
                if isinstance(answer, Exception):
                    raise answer
                return answer
        raise urllib.error.URLError("nothing there")


class Probes(unittest.TestCase):
    def test_llama_server_says_its_window_per_slot(self):
        server = Server({"/props": {"default_generation_settings": {"n_ctx": 8192}}})
        self.assertEqual(server.window_limit("m"), 8192)
        self.assertEqual(server.asked, ["http://127.0.0.1:8080/props"], "asked at the server's root, not under /v1")

    def test_lm_studio_says_the_context_a_loaded_model_was_given(self):
        models = {
            "data": [
                {"id": "autre", "state": "loaded", "loaded_context_length": 32768},
                {"id": "m", "state": "loaded", "loaded_context_length": 4096, "max_context_length": 131072},
            ]
        }
        self.assertEqual(Server({"/api/v0/models": models}).window_limit("m"), 4096)

    def test_lm_studio_says_nothing_of_a_model_it_has_not_loaded_yet(self):
        models = {"data": [{"id": "m", "state": "not-loaded", "max_context_length": 131072}]}
        self.assertIsNone(
            Server({"/api/v0/models": models}).window_limit("m"), "the model maximum is not what it will get"
        )

    def test_vllm_says_its_maximum_length(self):
        listing = {"data": [{"id": "m", "max_model_len": 16384}]}
        self.assertEqual(Server({"/v1/models": listing}).window_limit("m"), 16384)

    def test_tabbyapi_says_its_sequence_length(self):
        self.assertEqual(
            Server({"/v1/model": {"id": "m", "parameters": {"max_seq_len": 12288}}}).window_limit("m"), 12288
        )

    def test_a_server_that_says_nothing_gives_no_limit(self):
        self.assertIsNone(Server({}).window_limit("m"))
        for odd in ({}, {"default_generation_settings": {}}, {"default_generation_settings": {"n_ctx": "big"}}, []):
            self.assertIsNone(Server({"/props": odd}).window_limit("m"), repr(odd))

    def test_a_server_that_fails_gives_no_limit(self):
        self.assertIsNone(Server({"/props": urllib.error.URLError("down")}).window_limit("m"))
        self.assertIsNone(Server({"/props": ValueError("not json")}).window_limit("m"))

    def test_nobody_listening_costs_no_request(self):
        server = Server({"/props": {"default_generation_settings": {"n_ctx": 8192}}})
        server._listening = lambda: False
        self.assertIsNone(server.window_limit("m"))
        self.assertEqual(server.asked, [])

    def test_the_answer_is_kept_for_a_while(self):
        server = Server({"/props": {"default_generation_settings": {"n_ctx": 8192}}})
        server.window_limit("m")
        server.window_limit("m")
        self.assertEqual(len(server.asked), 1)
        with mock.patch.object(openai_engine.time, "monotonic", lambda: 10**9):
            server.window_limit("m")
        self.assertEqual(
            len(server.asked), 2, "and asked again once it is old: a server may be restarted with another window"
        )

    def test_ollama_and_the_base_engine_do_not_say(self):
        self.assertIsNone(engines.Engine().window_limit("m"))
        self.assertIsNone(agent.OllamaEngine().window_limit("m"))


class Turn(unittest.TestCase):
    """What a turn does with the answer."""

    def run_fit(self, limit, num_ctx=24576, conversation="w-1"):
        events = []
        engine = types.SimpleNamespace(window_limit=lambda model: limit)
        state = types.SimpleNamespace(
            r={"modele": "m", "num_ctx": num_ctx}, emit=events.append, conv={"id": conversation}
        )
        with mock.patch.object(agent, "current_engine", lambda r=None: engine):
            turn_module._fit_window(state)
        return state.r["num_ctx"], events

    def setUp(self):
        agent.TOLD["fenetre"].clear()

    def test_a_smaller_window_is_taken_and_said(self):
        num_ctx, events = self.run_fit(8192)
        self.assertEqual(num_ctx, 8192)
        self.assertEqual(len(events), 1)
        self.assertIn("8192", events[0]["texte"])
        self.assertIn("24576", events[0]["texte"])

    def test_it_is_said_once_per_conversation_while_it_does_not_change(self):
        self.run_fit(8192)
        self.assertEqual(self.run_fit(8192)[1], [])
        self.assertEqual(len(self.run_fit(4096)[1]), 1, "a new figure is said again")
        self.assertEqual(len(self.run_fit(8192, conversation="w-2")[1]), 1, "another conversation hears it")

    def test_a_larger_or_unknown_window_changes_nothing(self):
        for limit in (None, 0, 24576, 131072):
            self.assertEqual(self.run_fit(limit), (24576, []), repr(limit))

    def test_a_tiny_window_is_not_taken_below_a_floor(self):
        self.assertEqual(self.run_fit(300)[0], 1024)

    def test_an_engine_that_breaks_does_not_stop_the_turn(self):
        def broken(model):
            raise RuntimeError("boom")

        engine = types.SimpleNamespace(window_limit=broken)
        state = types.SimpleNamespace(r={"modele": "m", "num_ctx": 24576}, emit=lambda e: None, conv={"id": "w"})
        with mock.patch.object(agent, "current_engine", lambda r=None: engine):
            turn_module._fit_window(state)
        self.assertEqual(state.r["num_ctx"], 24576)

    def test_an_engine_without_the_method_changes_nothing(self):
        state = types.SimpleNamespace(r={"modele": "m", "num_ctx": 24576}, emit=lambda e: None, conv={"id": "w"})
        with mock.patch.object(agent, "current_engine", lambda r=None: types.SimpleNamespace()):
            turn_module._fit_window(state)
        self.assertEqual(state.r["num_ctx"], 24576)


class Trained(unittest.TestCase):
    """The window is also bounded by what the model was trained for (Ollama is sent `num_ctx` and honours any value, past
    the model's own length it only answers worse), and the gauge shows the window really used."""

    def setUp(self):
        agent.TOLD["fenetre"].clear()

    @staticmethod
    def ollama(limit=None):
        return types.SimpleNamespace(kind="ollama", window_limit=lambda model: limit)

    def fit(self, engine, infos, num_ctx=24576, conversation="t-1"):
        events = []
        state = types.SimpleNamespace(
            r={"modele": "m", "num_ctx": num_ctx}, emit=events.append, conv={"id": conversation}
        )
        with (
            mock.patch.object(agent, "current_engine", lambda r=None: engine),
            mock.patch.object(model_info, "already_known", lambda model, data: infos),
        ):
            turn_module._fit_window(state)
        return state.r["num_ctx"], events

    def test_a_model_trained_for_less_than_the_setting_takes_its_own_length(self):
        num_ctx, events = self.fit(self.ollama(), {"ctx_max": 8192})
        self.assertEqual(num_ctx, 8192)
        self.assertEqual(len(events), 1)
        self.assertIn("8192", events[0]["texte"])
        self.assertIn("24576", events[0]["texte"])
        self.assertIn("entraîn", events[0]["texte"], "it says the model is the reason, not the engine")

    def test_the_smaller_of_the_engine_and_the_model_wins(self):
        self.assertEqual(self.fit(self.ollama(4096), {"ctx_max": 8192})[0], 4096)
        self.assertEqual(self.fit(self.ollama(16384), {"ctx_max": 8192})[0], 8192)

    def test_a_model_trained_for_more_changes_nothing(self):
        self.assertEqual(self.fit(self.ollama(), {"ctx_max": 131072}), (24576, []))

    def test_an_unknown_length_changes_nothing(self):
        for infos in (None, {}, {"ctx_max": 0}, {"ctx_max": "big"}):
            self.assertEqual(self.fit(self.ollama(), infos), (24576, []), repr(infos))

    def test_the_length_read_for_an_ollama_model_is_not_applied_to_another_engine(self):
        """model_info reads Ollama's /api/show: another engine may have a model of the same name."""
        other = types.SimpleNamespace(kind="openai", window_limit=lambda model: None)
        self.assertEqual(self.fit(other, {"ctx_max": 8192}), (24576, []))

    def test_it_is_said_once_per_conversation(self):
        self.fit(self.ollama(), {"ctx_max": 8192})
        self.assertEqual(self.fit(self.ollama(), {"ctx_max": 8192})[1], [])

    def test_the_gauge_shows_the_window_really_used(self):
        conv = {"id": None, "messages": []}
        r = dict(_core.settings(), num_ctx=24576, modele="m")
        with (
            mock.patch.object(agent, "current_engine", lambda r=None: self.ollama(16384)),
            mock.patch.object(model_info, "already_known", lambda model, data: {"ctx_max": 8192}),
        ):
            self.assertEqual(agent.context_gauge(conv, r)["total"], 8192)
        with mock.patch.object(agent, "current_engine", lambda r=None: self.ollama(None)):
            self.assertEqual(agent.context_gauge(conv, r)["total"], 24576, "nothing known: the setting")

    def test_the_gauge_of_a_real_answer_keeps_the_window_that_answer_had(self):
        conv = {"id": None, "messages": [], "jetons": {"utilise": 1200, "total": 8192}}
        r = dict(_core.settings(), num_ctx=24576, modele="m")
        with mock.patch.object(agent, "current_engine", lambda r=None: self.ollama(None)):
            gauge = agent.context_gauge(conv, r)
        self.assertEqual((gauge["utilise"], gauge["total"], gauge["reel"]), (1200, 8192, True))


if __name__ == "__main__":
    unittest.main()
