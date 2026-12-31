"""The window an engine really gives, against the one Lutin's settings ask for.

Ollama is sent `num_ctx` with every request, so its window is the setting. A llama-server, a LM Studio, a vLLM or a
TabbyAPI has its own: a llama-server is started with `-c`, LM Studio loads a model with its default 4,096 tokens, and
none of them reads `num_ctx`. Lutin fitted the conversation to 24,576 tokens and the server refused (or cut) what it
could not hold. Now the engine is asked, and the turn fits itself to what it answers. Hermetic: no server is reached.
"""

import contextlib
import json
import os
import sys
import tempfile
import threading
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

    def __init__(self, answers, url="http://127.0.0.1:8080/v1"):
        self.answers, self.asked, self.url = answers, [], url

    def address(self):
        return self.url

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


CATALOGUE = [
    {"id": "qwen3:8b", "role": "polyvalent", "go": 5.2, "capacites": ["outils", "reflexion"]},
    {"id": "qwen3-coder:30b", "role": "code", "go": 18.0, "capacites": ["outils"]},
]
INSTALLED = ["qwen3:8b", "qwen3-coder:30b"]
ASK = "écris une fonction python"  # the router sends this request to the coder model


class Routed(unittest.TestCase):
    """A model the router (or the vision fallback) picks has its own length: the request is fitted to it, not to the
    window of the model the turn started with."""

    def setUp(self):
        agent.TOLD["fenetre"].clear()
        self.events, self.bodies = [], []

    @staticmethod
    def ollama():
        """An Ollama stub: the models can use tools, and "seeing" can also see."""
        return types.SimpleNamespace(
            kind="ollama",
            window_limit=lambda model: None,
            model_capabilities=lambda model: ["tools", "vision"] if model == "seeing" else ["tools"],
            in_memory=lambda model: {},
        )

    def run_loop(self, trained, start="qwen3:8b", history=0, images=False, vision=None, cut="", **settings):
        """Run the agent loop with a scripted model, whose answer stops at `cut` when given; `trained`: model -> tokens it was trained for."""
        from lutin.agent import loop

        r = dict(_core.settings(), modele=start, num_ctx=24576, routage=True, reflexion=False, tours_max=4)
        r.update(settings)
        messages = []
        for i in range(history):
            messages += [
                {"role": "user", "content": "question %d " % i + "mot " * 60},
                {"role": "assistant", "content": "réponse %d " % i + "mot " * 60},
            ]
        last = {"role": "user", "content": ASK}
        if images:
            last["images"] = ["a.png"]
        conv = {"id": "routed-1", "messages": [*messages, last]}
        ctx = {"conv": conv}
        engine = self.ollama()

        def call_model(conv, r, emit, ctx, stop, body, msgs, tools, caps, flat):
            self.bodies.append((r["modele"], r["num_ctx"], body))
            if cut:
                return False, False, cut, "", []
            conv["messages"].append({"role": "assistant", "content": "Done."})
            return True, False, "Done.", "", []

        # The turn first fits the window of the model it starts with (`_run_turn`), then runs the loop.
        state = types.SimpleNamespace(r=r, emit=self.events.append, conv=conv)
        with (
            mock.patch.object(agent, "current_engine", lambda r=None: engine),
            mock.patch.object(model_info, "already_known", lambda model, data: {"ctx_max": trained.get(model)}),
            mock.patch.object(agent, "routing_context", lambda: (INSTALLED, set(), [])),
            mock.patch.object(_core, "MODELS", CATALOGUE),
            mock.patch.object(loop, "_call_model", call_model),
            mock.patch.object(loop, "vision_model", lambda model, r: vision),
        ):
            turn_module._fit_window(state)
            loop.agent_loop(conv, r, self.events.append, ctx, threading.Event())
        self.r, self.ctx, self.conv = r, ctx, conv
        return r

    def notices(self):
        return [e["texte"] for e in self.events if e.get("type") == "info"]

    def test_an_answer_cut_before_its_end_is_kept_as_such_and_the_model_reads_only_its_text(self):
        self.run_loop({"qwen3-coder:30b": 32768}, cut="def add(")
        last = self.conv["messages"][-1]
        self.assertEqual((last["content"], last["unfinished"]), ("def add(", "cut"))
        sent = agent.adjust_context([dict(m) for m in self.conv["messages"]], 8192)
        self.assertNotIn("unfinished", sent[-1])

    def test_a_model_trained_for_less_takes_its_own_length_in_the_request(self):
        r = self.run_loop({"qwen3:8b": 131072, "qwen3-coder:30b": 8192})
        self.assertEqual(r["modele"], "qwen3-coder:30b", "the router picked the coder model")
        model, num_ctx, body = self.bodies[0]
        self.assertEqual((model, num_ctx), ("qwen3-coder:30b", 8192))
        self.assertEqual(body["options"]["num_ctx"], 8192, "the request carries the window of the model it goes to")
        self.assertEqual(body["model"], "qwen3-coder:30b")

    def test_it_is_said_once_with_the_notice_of_the_start_of_the_turn(self):
        self.run_loop({"qwen3:8b": 131072, "qwen3-coder:30b": 8192})
        said = [text for text in self.notices() if "entraîn" in text]
        self.assertEqual(len(said), 1)
        self.assertIn("8192", said[0])
        self.assertIn("24576", said[0], "the figure the setting asks for, not the first model's window")

    def test_the_window_the_turn_started_with_is_not_kept_for_a_bigger_model(self):
        """The first model was trained for 4,096 tokens: the routed one is not held to it."""
        r = self.run_loop({"qwen3:8b": 4096, "qwen3-coder:30b": 131072})
        self.assertEqual(self.bodies[0][1], 24576)
        self.assertEqual(r["num_ctx"], 24576)

    def test_the_same_model_changes_nothing_more(self):
        self.run_loop({"qwen3:8b": 8192, "qwen3-coder:30b": 8192})
        self.assertEqual(self.bodies[0][1], 8192)
        self.assertEqual(len([text for text in self.notices() if "entraîn" in text]), 1, "said once for both")

    def test_the_messages_of_the_step_fit_the_smaller_window(self):
        from lutin.agent import context as agent_context

        self.run_loop({"qwen3:8b": 131072, "qwen3-coder:30b": 4096}, history=40)
        body = self.bodies[0][2]
        # The long history fitted 24,576 tokens: it must not be sent whole to a model that holds 4,096.
        weight = agent_context.estimate(body["messages"]) + len(json.dumps(body.get("tools", []))) // 3
        self.assertLessEqual(weight, int(4096 * agent_context.MAX_SHARE))
        self.assertIn(ASK, body["messages"][-1]["content"], "the question is kept")

    def test_the_tool_results_ceiling_follows_the_window(self):
        from lutin import prompt_layout

        self.run_loop({"qwen3:8b": 131072, "qwen3-coder:30b": 8192})
        self.assertEqual(self.ctx["plafond_resultat"], prompt_layout.result_budget(8192, _core.READ_MAX + 2000))
        self.assertEqual(self.ctx["plafond_lecture"], self.ctx["plafond_resultat"] - 200)

    def test_the_page_is_told_the_window_of_the_model_that_answers(self):
        self.run_loop({"qwen3:8b": 131072, "qwen3-coder:30b": 8192})
        contexts = [e for e in self.events if e.get("type") == "contexte"]
        self.assertEqual([(e["modele"], e["num_ctx"]) for e in contexts], [("qwen3-coder:30b", 8192)])

    def test_the_vision_fallback_is_fitted_too(self):
        self.run_loop({"qwen3:8b": 131072, "seeing": 8192}, images=True, vision="seeing", routage=False)
        self.assertEqual(self.bodies[0][:2], ("seeing", 8192))
        self.assertEqual(self.bodies[0][2]["options"]["num_ctx"], 8192)


class Recovery(unittest.TestCase):
    """A model the turn moves to in the middle of a step (a recovery with a bigger model, a fallback) is fitted the same
    way."""

    def setUp(self):
        agent.TOLD["fenetre"].clear()

    @staticmethod
    def engine(trained):
        return (
            mock.patch.object(agent, "current_engine", lambda r=None: types.SimpleNamespace(kind="ollama")),
            mock.patch.object(model_info, "already_known", lambda model, data: {"ctx_max": trained.get(model)}),
            mock.patch.object(agent, "routing_context", lambda: (INSTALLED, set(), [])),
            mock.patch.object(_core, "MODELS", CATALOGUE),
        )

    def test_the_bigger_model_of_a_recovery_gets_its_own_window(self):
        r = {"modele": "qwen3:8b", "machine": "", "routage": True, "num_ctx": 24576}
        body = {"model": "qwen3:8b", "options": {"num_ctx": 24576}}
        events = []
        with contextlib.ExitStack() as stack:
            for patch in self.engine({"qwen3-coder:30b": 8192}):
                stack.enter_context(patch)
            self.assertTrue(agent.step_up(r, body, events.append, "c1", "le modèle n'a rien écrit"))
        self.assertEqual((r["modele"], body["model"]), ("qwen3-coder:30b", "qwen3-coder:30b"))
        self.assertEqual((r["num_ctx"], body["options"]["num_ctx"]), (8192, 8192))
        self.assertEqual(len([e for e in events if "entraîn" in e.get("texte", "")]), 1)

    def test_a_recovery_that_does_not_happen_changes_no_window(self):
        r = {"modele": "qwen3:8b", "machine": "", "routage": False, "num_ctx": 24576}
        body = {"model": "qwen3:8b", "options": {"num_ctx": 24576}}
        self.assertFalse(agent.step_up(r, body, lambda e: None, "c1", "x"))
        self.assertEqual((r["num_ctx"], body["options"]["num_ctx"]), (24576, 24576))

    def test_the_tool_results_ceiling_follows_a_recovery(self):
        from lutin import prompt_layout
        from lutin.agent import model_call

        r = {"modele": "qwen3:8b", "machine": "", "routage": True, "num_ctx": 24576}
        ctx = {"plafond_resultat": 99999}
        call = types.SimpleNamespace(
            r=r, body={"model": "qwen3:8b", "options": {}}, emit=lambda e: None, conv={"id": "c1"}, ctx=ctx
        )
        with contextlib.ExitStack() as stack:
            for patch in self.engine({"qwen3-coder:30b": 8192}):
                stack.enter_context(patch)
            model_call._step_up(call, "x")
        self.assertEqual(ctx["plafond_resultat"], prompt_layout.result_budget(8192, _core.READ_MAX + 2000))

    def test_a_fallback_model_gets_its_own_window(self):
        from lutin.agent import model_call

        r = {"modele": "qwen3:8b", "machine": "", "num_ctx": 24576}
        call = types.SimpleNamespace(r=r, body={}, emit=lambda e: None, conv={"id": "c1"}, ctx={})
        with contextlib.ExitStack() as stack:
            for patch in self.engine({"qwen3-coder:30b": 8192}):
                stack.enter_context(patch)
            stack.enter_context(mock.patch.object(model_call, "fallback_model", lambda model, kind: "qwen3-coder:30b"))
            self.assertTrue(model_call._fall_back(call, "outil"))
        self.assertEqual((r["modele"], r["num_ctx"]), ("qwen3-coder:30b", 8192))


class ReflectionThatCannotBeTurnedOff(unittest.TestCase):
    """llama-server gives the template of its model: one that thinks whatever it is asked gets room for it."""

    THINKS = "{%- if add_generation_prompt %}{{- '<|im_start|>assistant\\n<think>\\n' }}{%- endif %}{{ c.split('</think>')[-1] }}"
    OBEYS = "{%- if enable_thinking is false %}{{- '<think>\\n\\n</think>' }}{%- endif %}"
    OBEYS_TOO = "{%- if thinking %}{{- '<think>' }}{%- else %}{{- '</think>' }}{%- endif %}"
    CHANNELS = "{{- '<|start|>assistant<|channel|>analysis' + message.thinking }}{{- reasoning_effort }}"

    def sent(self, template, think=False, tokens=60, model="a/b c", url="http://127.0.0.1:8080/v1"):
        path = "/props?model=" + "a%2Fb%20c"
        server = Server({path: {"chat_template": template}} if template is not None else {}, url)
        bodies = []
        server._json = lambda _path, body, _timeout: bodies.append(body) or {}
        body = {"model": model, "messages": [], "think": think, "options": {"num_predict": tokens}}
        for _ in range(2):
            server.chat(body)
        self.assertEqual(body["options"], {"num_predict": tokens}, "the request given is left as it is")
        self.assertEqual(bodies[0], bodies[1])
        self.asked = server.asked
        return bodies[0]

    def test_room_is_added_for_a_model_that_always_thinks(self):
        body = self.sent(self.THINKS)
        self.assertEqual(body["max_tokens"], 60 + model_info.THINKING_ROOM)
        self.assertEqual(body["chat_template_kwargs"], {"enable_thinking": False})
        self.assertEqual(len(self.asked), 1, "the template is kept a moment")

    def test_a_model_with_levels_is_asked_to_think_little(self):
        body = self.sent(self.CHANNELS)
        self.assertEqual(body["max_tokens"], 60 + model_info.THINKING_ROOM)
        self.assertEqual(body["chat_template_kwargs"]["reasoning_effort"], "low")

    def test_how_long_to_think_goes_to_a_model_that_reads_it(self):
        """`/props` says it: `reasoning_effort` in the template, and the levels it refuses (a request with one gets a 400)."""
        for template, refused, expected in (
            (self.CHANNELS, [], "high"),
            (self.CHANNELS, ["high"], None),
            (self.THINKS, [], None),
        ):
            props = {"chat_template": template, "chat_template_caps": {"reasoning_effort_rejected": refused}}
            server, bodies = Server({"/props?model=m": props}, "http://127.0.0.1:8080/v1"), []
            server._json = lambda _path, body, _timeout, bodies=bodies: bodies.append(body) or {}
            server.chat({"model": "m", "messages": [], "think": True, "effort": "high", "options": {"num_predict": 60}})
            self.assertEqual(bodies[0].get("reasoning_effort"), expected)
            self.assertNotIn("effort", bodies[0])
            self.assertEqual(bodies[0]["max_tokens"], 60)

    def test_the_others_are_asked_as_before(self):
        for template in (self.OBEYS, self.OBEYS_TOO, "{{ messages }}", "", 3, None):
            body = self.sent(template)
            self.assertEqual(body["max_tokens"], 60, repr(template))
            self.assertEqual(body["chat_template_kwargs"], {"enable_thinking": False})
        self.assertEqual(self.sent(self.THINKS, tokens=0).get("max_tokens"), None, "no limit stays no limit")

    def test_a_reflection_wanted_changes_no_length_and_a_distant_server_is_asked_nothing(self):
        self.assertEqual(self.sent(self.THINKS, think=True)["max_tokens"], 60)
        # its template is read once: some think only when asked for « high » (Mistral Small 4)
        self.assertLessEqual(len(self.asked), 1)
        self.asked.clear()
        self.assertEqual(self.sent(self.THINKS, url="https://example.test/v1")["max_tokens"], 60)
        self.assertEqual(self.asked, [])


if __name__ == "__main__":
    unittest.main()
