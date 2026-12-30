"""Characterisation of `agent.model_call._call_model`: one request to the model with its retries.

The engine is a scripted fake (no network, no Ollama): each request pops the next script, which is a list of stream
events, or an exception raised when the stream opens or in the middle of it. The tests pin what the function does today
so that it can be cut into steps without changing its behaviour."""

import os
import tempfile
import threading
import unittest
import urllib.error
from io import BytesIO
from pathlib import Path
from unittest import mock

import context  # noqa: F401

_TEMP = Path(tempfile.mkdtemp(prefix="lutin-agent-model-call-"))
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

from lutin import core as _m  # noqa: E402  (core first: agent is one of its parts)
from lutin import agent, engine_capabilities, engines  # noqa: E402
from lutin.agent import engine as agent_engine  # noqa: E402
from lutin.agent import model_call, prompts  # noqa: E402
from lutin.engine_capabilities import EngineCapabilities  # noqa: E402
from lutin.hardware import Gpu  # noqa: E402

TOOL = {"type": "function", "function": {"name": "read", "description": "d", "parameters": {"type": "object"}}}
CALL = {"function": {"name": "read", "arguments": {"path": "a.txt"}}}


class Stream:
    """What `chat_flux` returns: a context manager over scripted events."""

    def __init__(self, script, on_event=None):
        self.script, self.on_event = script, on_event

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def __iter__(self):
        for event in self.script:
            if isinstance(event, BaseException):
                raise event
            if self.on_event:
                self.on_event(event)
            yield event


class Scripted(engines.Engine):
    """An engine answering from a list of scripts; it records every request body."""

    id, name = "fake", "Fake"

    def __init__(self, scripts, record=None, installed=(), loaded=None, on_event=None):
        self.scripts, self.bodies, self.loaded, self.on_event = list(scripts), [], loaded, on_event
        self.record, self.installed, self.started = record or engine_capabilities.CAUTIOUS, list(installed), 0

    def loop_capabilities(self):
        return self.record

    def models(self):
        return {"actif": True, "installes": self.installed, "tailles": {}}

    def in_memory(self, model):
        return self.loaded

    def start_on_demand(self):
        self.started += 1

    def chat_stream(self, body, timeout=900):
        self.bodies.append(body)
        script = self.scripts.pop(0)
        if isinstance(script, BaseException):
            raise script
        return Stream(script, self.on_event)


class Silence(unittest.TestCase):
    """How long an engine may stay silent: a very large model reads a long conversation before its first word."""

    def test_it_follows_the_weight_of_the_model(self):
        engine = Scripted([])
        with mock.patch.object(agent, "current_engine", lambda r=None: engine):
            for gb, seconds in ((0, 900), (5, 900), (43, 2580), (400, 7200)):
                engine.models = lambda gb=gb: {"tailles": {"m": gb * 10**9}}
                self.assertEqual(model_call._silence_allowed({"modele": "m"}), seconds)
            engine.models = mock.Mock(side_effect=OSError("off"))
            self.assertEqual(model_call._silence_allowed({"modele": "m"}), 900)
            engine.online = True
            self.assertEqual(model_call._silence_allowed({"modele": "m"}), 900, "an online model answers at once")


class InstantStop(threading.Event):
    """A Stop event whose wait returns at once (the crash pause is 3 s long), or reports a click."""

    def __init__(self, clicked=False):
        super().__init__()
        self.clicked, self.waited = clicked, 0

    def wait(self, timeout=None):
        self.waited += 1
        return self.clicked


def chunk(text="", **extra):
    return {"message": dict({"content": text}, **extra), "done": False}


def done(**extra):
    return dict({"message": {"content": ""}, "done": True, "done_reason": "stop"}, **extra)


def http_error(code, text):
    return urllib.error.HTTPError("http://x", code, "err", {}, BytesIO(text.encode("utf-8")))


class Base(unittest.TestCase):
    on_emit = None

    def setUp(self):
        agent_engine.CARD_WARNED.clear()
        prompts.TEMPLATE_WITHOUT_TOOLS.clear()
        self.addCleanup(prompts.TEMPLATE_WITHOUT_TOOLS.clear)
        self.addCleanup(agent_engine.CARD_WARNED.clear)

    def call(self, engine, stop=None, conv=None, r=None, ctx=None, with_tools=True, flat=False, caps=None, auto=False):
        """Run `_call_model` against the engine; returns (result, events, conv, r, ctx)."""
        events = []

        def emit(event):
            events.append(event)
            if self.on_emit:
                self.on_emit(event)

        conv = conv if conv is not None else {"id": "c-call", "messages": []}
        r = r if r is not None else {"modele": "small", "num_ctx": 4096}
        ctx = ctx if ctx is not None else {}
        body = {
            "model": "small",
            "messages": [{"role": "user", "content": "Hello"}],
            "stream": True,
            "options": {"temperature": 0.7},
            "think": True,
        }
        if with_tools:
            body["tools"] = [TOOL]
        with (
            mock.patch.object(agent, "current_engine", lambda r=None: engine),
            mock.patch.object(_m, "AUTO_START", auto),
        ):
            result = agent._call_model(
                conv, r, emit, ctx, stop or InstantStop(), body, body["messages"], [TOOL], caps, flat
            )
        return result, events, conv, r, ctx

    @staticmethod
    def kinds(events, kind):
        return [e.get("texte") for e in events if e.get("type") == kind]


class CutAnswers(Base):
    """The engine or the network stops in the middle, or the longest answer is reached."""

    CUT = staticmethod(engines.cut_answer)

    def test_the_text_is_kept_the_person_is_told_and_no_call_is_run(self):
        engine = Scripted([[chunk("Je lis le "), chunk("", tool_calls=[CALL]), self.CUT()]])
        result, events, _conv, _r, _ctx = self.call(engine)
        self.assertEqual(result[:3], (False, False, "Je lis le "), "not finished: the loop keeps the text and stops")
        self.assertEqual(len(engine.bodies), 1, "the page already shows this text: no second answer after it")
        (said,) = [e for e in events if e["type"] == "erreur"]
        self.assertIn("coupée avant la fin", said["texte"])
        self.assertEqual(said["category"], "transport")

    def test_with_nothing_written_it_is_asked_again(self):
        engine = Scripted([[chunk("", thinking="hmm"), self.CUT()], [chunk("Voilà."), done()]])
        result, events, *_ = self.call(engine)
        self.assertEqual(result[:3], (True, False, "Voilà."))
        self.assertIn("je relance", self.kinds(events, "info")[0])
        engine = Scripted([[self.CUT()], [self.CUT()], [self.CUT()]])
        result, events, *_ = self.call(engine)
        self.assertEqual((result[0], len(engine.bodies), len(self.kinds(events, "erreur"))), (False, 3, 1))

    def test_a_stream_of_ollama_or_of_a_machine_without_its_end_is_cut(self):
        from lutin.agent.ollama import _OllamaStream
        from lutin.machines import NodeStream

        piece = b'{"message": {"content": "a"}, "done": false}\n'
        for stream in (_OllamaStream, NodeStream):
            for last, cut in ((b"", True), (b'{"done": true}\n', False), (b'{"error": "x"}\n', False)):
                with self.subTest(stream=stream.__name__, last=last):
                    events = list(stream(BytesIO(piece + last)))
                    self.assertEqual(events[0]["message"]["content"], "a")
                    self.assertEqual(bool(events[-1].get("cut")), cut)

    def test_an_answer_that_reaches_its_longest_length_says_so(self):
        for settings, words in (({"num_predict": 512}, "longueur maximale"), ({}, "plus de place")):
            r = {"modele": "small", "num_ctx": 4096, **settings}
            result, events, *_ = self.call(Scripted([[chunk("Il était"), done(done_reason="length")]]), r=r)
            self.assertEqual(result[:3], (True, False, "Il était"))
            (said,) = self.kinds(events, "info")
            self.assertIn("« Continuer »", said)
            self.assertIn(words, said)
        _result, events, *_ = self.call(Scripted([[chunk("Fini."), done()]]))
        self.assertEqual(self.kinds(events, "info"), [])

    def test_a_call_cut_by_the_length_is_never_run_and_left_to_the_loop(self):
        engine = Scripted([[chunk("J'écris."), done(done_reason="length", cut_calls=True)]])
        result, events, _conv, _r, ctx = self.call(engine)
        self.assertEqual((result[:3], result[4], len(engine.bodies)), ((True, False, "J'écris."), [], 1))
        self.assertTrue(ctx[agent.model_call.CUT_CALL])
        self.assertEqual(self.kinds(events, "erreur"), [], "the loop asks for smaller parts first")
        said = []
        agent.model_call.report_cut_call({"modele": "small", "num_ctx": 4096, "num_predict": 512}, said.append)
        self.assertIn("n'a pas été lancée", said[0]["texte"])
        [offer] = said[0]["advice"]
        self.assertEqual((offer["setting"], offer["value"], offer["then"]), ("num_predict", 0, "continue"))


class Answers(Base):
    def test_a_plain_answer_is_streamed_and_returned(self):
        engine = Scripted([[chunk("Hel"), chunk("lo!"), done()]])
        result, events, conv, _r, _ctx = self.call(engine)
        self.assertEqual(result, (True, False, "Hello!", "", []))
        self.assertEqual(self.kinds(events, "texte"), ["Hel", "lo!"], "every piece is sent as it arrives")
        self.assertEqual(len(engine.bodies), 1)
        self.assertEqual(conv["messages"], [], "the caller stores the answer, not this function")

    def test_the_first_request_is_the_body_as_given(self):
        engine = Scripted([[chunk("ok"), done()]])
        self.call(engine)
        sent = engine.bodies[0]
        self.assertEqual(sent["options"], {"temperature": 0.7})
        self.assertIs(sent["think"], True)
        self.assertEqual(sent["tools"], [TOOL])
        self.assertEqual(sent["messages"], [{"role": "user", "content": "Hello"}])

    def test_the_engines_own_thinking_field_is_sent_apart(self):
        engine = Scripted([[chunk("", thinking="Let me see. "), chunk("Done."), done()]])
        result, events, *_ = self.call(engine)
        self.assertEqual(result, (True, False, "Done.", "Let me see. ", []))
        self.assertEqual(self.kinds(events, "pensee"), ["Let me see. "])

    def test_a_thinking_left_in_the_text_is_split_out(self):
        engine = Scripted([[chunk("<think>hmm</think>The answer."), done()]])
        result, events, *_ = self.call(engine)
        self.assertEqual((result[2], result[3]), ("The answer.", "hmm"))
        self.assertEqual("".join(self.kinds(events, "pensee")), "hmm")
        self.assertEqual("".join(self.kinds(events, "texte")), "The answer.")

    def test_tool_calls_are_collected_and_an_answer_without_text_is_not_empty(self):
        engine = Scripted([[{"message": {"content": "", "tool_calls": [CALL]}, "done": False}, done()]])
        result, events, *_ = self.call(engine)
        self.assertEqual(result, (True, False, "", "", [CALL]))
        self.assertFalse(self.kinds(events, "erreur"))
        self.assertEqual(len(engine.bodies), 1, "a tool call is an answer: no retry")

    def test_the_real_token_figures_are_stored_and_sent(self):
        engine = Scripted([[chunk("ok"), done(prompt_eval_count=100, eval_count=20)]])
        _result, events, conv, *_ = self.call(engine)
        self.assertEqual(conv["jetons"], {"utilise": 120, "total": 4096})
        figures = [e for e in events if e.get("type") == "jetons"]
        self.assertEqual(figures, [{"utilise": 120, "total": 4096, "type": "jetons", "reel": True}])

    def test_the_speed_is_stored_and_sent_when_the_answer_is_long_enough(self):
        stats = {"eval_count": 50, "eval_duration": 1_000_000_000, "total_duration": 2_000_000_000}
        engine = Scripted([[chunk("ok"), done(**stats)]])
        _result, events, conv, *_ = self.call(engine)
        self.assertEqual(conv["vitesse"]["ecriture"], 50.0)
        self.assertEqual(conv["vitesse"]["jetons"], 50)
        self.assertEqual([e["type"] for e in events if e.get("type") == "vitesse"], ["vitesse"])

    def test_a_short_answer_gives_no_speed(self):
        engine = Scripted([[chunk("ok"), done(eval_count=2, eval_duration=1_000_000)]])
        _result, events, conv, *_ = self.call(engine)
        self.assertNotIn("vitesse", conv)
        self.assertFalse([e for e in events if e.get("type") == "vitesse"])

    def test_images_are_not_sent_to_a_model_that_does_not_see(self):
        engine = Scripted([[chunk("ok"), done()]])
        with mock.patch("lutin.images.for_model", lambda messages, sees=True: [dict(m, sees=sees) for m in messages]):
            self.call(engine, caps={"tools"})
            self.call(Scripted([[chunk("ok"), done()]]), caps={"tools", "vision"})
            unknown = Scripted([[chunk("ok"), done()]])
            self.call(unknown, caps=None)
        self.assertIs(engine.bodies[0]["messages"][0]["sees"], False)
        self.assertIs(unknown.bodies[0]["messages"][0]["sees"], True, "capabilities unknown: we send the images")

    def test_a_model_that_does_not_fit_the_card_gets_one_warning(self):
        class Profile:
            gpus = (Gpu(nom="Card", fabricant="nvidia", vram_go=8),)

            def sans_gpu(self):
                return False

        engine = Scripted([[chunk("ok"), done()], [chunk("ok"), done()]], loaded={"taille": 100, "vram": 40})
        with mock.patch("lutin.model_fit.ready_profile", lambda: Profile()):
            _result, events, *_ = self.call(engine)
            _result, again, *_ = self.call(engine)
        warnings = [e["texte"] for e in events if e.get("type") == "info"]
        self.assertEqual(len(warnings), 1)
        self.assertIn("seulement 40 % du modèle tient sur la carte graphique", warnings[0])
        self.assertFalse([e for e in again if e.get("type") == "info"], "once per half hour and per model")
        # a model larger than the card: there is nothing to close, and nothing went wrong
        engine = Scripted([[chunk("ok"), done()]], loaded={"taille": 20 * 1024**3, "vram": 8 * 1024**3})
        with (
            mock.patch("lutin.model_fit.ready_profile", lambda: Profile()),
            mock.patch.object(model_call, "_warn_once", return_value=True),
        ):
            _result, events, *_ = self.call(engine)
        (told,) = [e["texte"] for e in events if e.get("type") == "info"]
        self.assertIn("C'est prévu", told)

    def test_the_guard_and_the_answer_do_not_warn_twice(self):
        """Seen in a real conversation: two notices in a row, both saying that half of the model is on the card."""
        from lutin import health

        item = {"id": "vram", "nom": "Carte", "niveau": "attention", "valeur": "40 %", "conseil": ""}
        settings = {"modele": "small", "num_ctx": 4096, "moteur": "ollama", "seuil_ram_go": 1}
        engine = Scripted([[chunk("ok"), done()]], loaded={"taille": 100, "vram": 40})
        told = []
        with (
            mock.patch.object(_m, "model_ps", lambda model: {"taille": 100, "vram": 40}),
            mock.patch.object(_m, "system_measures", dict),
            mock.patch.object(health, "assess_health", lambda *_a: {"items": [item]}),
            mock.patch.object(health, "_cache_reserve", lambda *_a: 0),
            mock.patch.dict(health.ALERTS_SEEN, clear=True),
            mock.patch("lutin.model_fit.ready_profile", lambda: mock.Mock(sans_gpu=lambda: False, gpus=[])),
        ):
            self.assertEqual(health._blockers(settings, told.append, "c"), [])
            _result, events, *_ = self.call(engine)
        self.assertEqual(len(told), 1)
        self.assertEqual(self.kinds(events, "info"), [])

    def test_a_model_fully_on_the_card_gets_no_warning(self):
        engine = Scripted([[chunk("ok"), done()]], loaded={"taille": 100, "vram": 100})
        _result, events, *_ = self.call(engine)
        self.assertFalse([e for e in events if e.get("type") == "info"])


class Stopped(Base):
    def test_a_stop_during_the_stream_keeps_the_text_written_and_raises(self):
        stop = InstantStop()
        engine = Scripted([[chunk("Par"), chunk("tial"), done()]])
        # Stop is clicked once the first piece reached the page; the next event finds it set.
        self.on_emit = lambda event: stop.set() if event.get("texte") == "Par" else None
        conv = {"id": "c-stop", "messages": []}
        with self.assertRaises(_m.TurnStopped):
            self.call(engine, stop=stop, conv=conv)
        self.assertEqual([(m["role"], m["content"]) for m in conv["messages"]], [("assistant", "Par")])
        self.assertIn("ts", conv["messages"][0])
        self.assertEqual(conv["messages"][0]["unfinished"], "stopped", "read again later, it says that it has no end")

    def test_a_stop_before_any_text_raises_and_stores_nothing(self):
        stop = InstantStop()
        stop.set()
        conv = {"id": "c-stop", "messages": []}
        with self.assertRaises(_m.TurnStopped):
            self.call(Scripted([[chunk("late"), done()]]), stop=stop, conv=conv)
        self.assertEqual(conv["messages"], [])

    def test_a_stop_during_the_pause_after_a_crash_raises(self):
        engine = Scripted([RuntimeError("llama-server terminated unexpectedly")] * 3)
        with self.assertRaises(_m.TurnStopped):
            self.call(engine, stop=InstantStop(clicked=True))
        self.assertEqual(len(engine.bodies), 1, "the stop cuts the retry")


class EmptyAnswers(Base):
    def test_an_empty_answer_is_retried_with_a_reminder_and_without_thinking(self):
        engine = Scripted([[chunk("", thinking="hum"), done()], [chunk("Now I answer."), done()]])
        result, events, *_ = self.call(engine)
        self.assertEqual(result[:3], (True, False, "Now I answer."))
        second = engine.bodies[1]
        self.assertEqual(second["messages"][-1], {"role": "user", "content": prompts.EMPTY_REMINDER})
        self.assertIs(second["think"], False)
        self.assertEqual(second["options"], {"temperature": 0.3})
        self.assertIn("tools", second, "the tools are kept for the second attempt")
        infos = self.kinds(events, "info")
        self.assertIn("Le modèle a réfléchi sans rien répondre : je relance (réflexion coupée pour cet essai).", infos)

    def test_an_empty_answer_without_thinking_says_nothing_was_written(self):
        engine = Scripted([[done()], [chunk("Fine."), done()]])
        _result, events, *_ = self.call(engine)
        self.assertEqual(self.kinds(events, "info"), ["Le modèle n'a rien écrit : je relance."])

    def test_the_third_attempt_after_two_empty_answers_has_no_tools(self):
        engine = Scripted([[done()], [done()], [chunk("Text only."), done()]])
        result, events, *_ = self.call(engine)
        self.assertEqual(result[:3], (True, False, "Text only."))
        self.assertIn("tools", engine.bodies[0])
        self.assertIn("tools", engine.bodies[1])
        self.assertNotIn("tools", engine.bodies[2])
        self.assertIn("Le modèle n'a rien écrit : je relance, sans outils cette fois.", self.kinds(events, "info"))
        self.assertFalse(self.kinds(events, "erreur"))

    def test_a_context_that_shrinks_at_every_new_attempt(self):
        long_history = [{"role": "user", "content": "q"}] + [
            {"role": "tool", "content": "x" * 3000, "tool_name": "read"} for _ in range(6)
        ]
        engine = Scripted([[done()], [done()], [chunk("ok"), done()]])
        events = []
        body = {"model": "small", "messages": long_history, "options": {"temperature": 0.7}, "think": True}
        with (
            mock.patch.object(agent, "current_engine", lambda r=None: engine),
            mock.patch.object(_m, "AUTO_START", False),
        ):
            agent._call_model(
                {"id": "c", "messages": []},
                {"modele": "small", "num_ctx": 4096},
                events.append,
                {},
                InstantStop(),
                body,
                long_history,
                [],
                None,
                False,
            )
        sizes = [sum(len(str(m.get("content", ""))) for m in b["messages"]) for b in engine.bodies]
        self.assertGreater(sizes[0], sizes[1], "the retry sends a trimmed history (plus the reminder)")
        self.assertGreaterEqual(sizes[1], sizes[2] - len(prompts.EMPTY_REMINDER) * 2)

    def test_an_answer_still_empty_after_three_attempts_says_it_is_not_the_conversation(self):
        engine = Scripted([[done()]] * 3)
        result, events, *_ = self.call(engine)
        self.assertEqual(len(engine.bodies), 3)
        errors = self.kinds(events, "erreur")
        self.assertEqual(len(errors), 1)
        self.assertIn("Le modèle n'a rien produit, même après trois essais", errors[0])
        self.assertIn("0 / 4096 jetons", errors[0])
        self.assertEqual(result[2:], ("", "", []))

    def test_an_answer_still_empty_with_a_full_window_blames_the_window(self):
        engine = Scripted([[done()]] * 3)
        conv = {"id": "c-full", "messages": [], "jetons": {"utilise": 3600, "total": 4096}}
        _result, events, *_ = self.call(engine, conv=conv)
        errors = self.kinds(events, "erreur")
        self.assertEqual(len(errors), 1)
        self.assertIn("la conversation dépasse sa fenêtre de contexte (4096 jetons)", errors[0])

    def test_an_answer_still_empty_after_three_attempts_is_not_a_finished_step(self):
        """The person got the error text; the loop must also keep the request and say how to resume, as it does for
        every other failure, instead of storing an empty assistant message and ending the step as a success."""
        engine = Scripted([[done()]] * 3)
        result, events, *_ = self.call(engine)
        self.assertEqual(result, (False, False, "", "", []))
        self.assertEqual(len(self.kinds(events, "erreur")), 1)

    def test_an_empty_answer_with_tool_calls_is_still_a_finished_step(self):
        engine = Scripted([[{"message": {"content": "", "tool_calls": [CALL]}, "done": True}]])
        result, *_ = self.call(engine)
        self.assertEqual(result, (True, False, "", "", [CALL]))


class Repetition(Base):
    SENTENCE = "Je dois vérifier le fichier de configuration puis relancer les tests. "

    def looping(self):
        return [chunk("", thinking=self.SENTENCE) for _ in range(60)] + [done()]

    def test_a_text_going_in_circles_is_cut_and_retried_without_thinking_and_with_a_penalty(self):
        engine = Scripted([self.looping(), [chunk("Fixed."), done()]])
        result, events, *_ = self.call(engine)
        self.assertEqual(result[:3], (True, False, "Fixed."))
        second = engine.bodies[1]
        self.assertEqual(second["messages"][-1], {"role": "user", "content": prompts.REPETITION_REMINDER})
        self.assertIs(second["think"], False)
        # never a lower temperature: the makers of these models say that it is what makes them repeat themselves
        self.assertEqual(second["options"], {"temperature": 0.7, "repeat_penalty": 1.15})
        self.assertIn(
            "Le modèle répète les mêmes phrases : je l'arrête et je relance sans réflexion, avec une pénalité de répétition.",
            self.kinds(events, "info"),
        )

    def test_a_text_that_goes_in_circles_every_time_ends_with_a_message(self):
        engine = Scripted([self.looping()] * 3)
        result, events, *_ = self.call(engine)
        self.assertEqual(len(engine.bodies), 3)
        self.assertTrue([i for i in self.kinds(events, "info") if i.startswith("Le modèle répète encore")])
        self.assertEqual(
            result[:2], (False, False), "only thinking was written: nothing to keep, same as an empty answer"
        )

    def test_an_answer_that_goes_in_circles_every_time_is_kept_as_it_is(self):
        looping = [chunk(self.SENTENCE) for _ in range(60)] + [done()]
        engine = Scripted([looping] * 3)
        result, events, *_ = self.call(engine)
        self.assertEqual(result[:2], (True, False))
        self.assertTrue(result[2].startswith(self.SENTENCE))
        self.assertTrue([i for i in self.kinds(events, "info") if i.startswith("Le modèle répète encore")])
        self.assertFalse(self.kinds(events, "erreur"))


class Failures(Base):
    def test_a_malformed_tool_call_is_retried_with_a_reminder(self):
        engine = Scripted([[{"error": "XML syntax error on line 3"}], [chunk("Fine."), done()]])
        result, events, *_ = self.call(engine)
        self.assertEqual(result[:3], (True, False, "Fine."))
        self.assertEqual(engine.bodies[1]["messages"][-1], {"role": "user", "content": prompts.CALL_REMINDER})
        self.assertTrue([i for i in self.kinds(events, "info") if i.startswith("Le modèle a mal écrit un appel")])

    def test_a_malformed_tool_call_every_time_ends_with_an_error_and_no_answer(self):
        engine = Scripted([[{"error": "XML syntax error"}]] * 3)
        result, events, *_ = self.call(engine)
        self.assertEqual(result[:2], (False, False))
        self.assertEqual(len(engine.bodies), 3)
        self.assertTrue([e for e in self.kinds(events, "erreur") if e.startswith("Le modèle écrit mal ses appels")])

    def test_a_context_error_is_retried_with_a_smaller_history(self):
        engine = Scripted([[{"error": "the context length was exceeded"}], [chunk("ok"), done()]])
        result, events, *_ = self.call(engine)
        self.assertEqual(result[:3], (True, False, "ok"))
        self.assertTrue([i for i in self.kinds(events, "info") if i.startswith("Ollama a perdu le début")])
        self.assertEqual(engine.bodies[1]["options"], {"temperature": 0.3})
        self.assertIs(engine.bodies[1]["think"], True, "thinking is kept for a context retry")

    def test_a_context_error_that_never_goes_away_is_reported_as_the_engines_answer(self):
        engine = Scripted([[{"error": "the context length was exceeded"}]] * 3)
        result, events, *_ = self.call(engine)
        self.assertEqual(result[:2], (False, False))
        self.assertEqual(self.kinds(events, "erreur"), ["Fake a répondu une erreur : the context length was exceeded"])

    def test_a_crash_waits_then_retries(self):
        stop = InstantStop()
        engine = Scripted([RuntimeError("llama-server terminated unexpectedly"), [chunk("ok"), done()]])
        result, events, *_ = self.call(engine, stop=stop)
        self.assertEqual(result[:3], (True, False, "ok"))
        self.assertEqual(stop.waited, 6, "six pauses of half a second, interruptible")
        self.assertTrue([i for i in self.kinds(events, "info") if i.startswith("Ollama a planté ou manque")])

    def test_a_crash_every_time_ends_with_the_crash_message(self):
        engine = Scripted([RuntimeError("llama-server terminated unexpectedly")] * 3)
        result, events, *_ = self.call(engine)
        self.assertEqual(result[:2], (False, False))
        self.assertTrue([e for e in self.kinds(events, "erreur") if e.startswith("Ollama plante encore")])

    def test_a_repetition_cut_by_the_engine_is_retried_then_explained(self):
        engine = Scripted([[{"error": "token repeat limit reached"}]] * 3)
        result, events, *_ = self.call(engine)
        self.assertEqual(len(engine.bodies), 3)
        self.assertIn(
            "Le modèle s'est mis à se répéter en boucle et Ollama a coupé la réponse. Je relance.",
            self.kinds(events, "info"),
        )
        self.assertTrue([e for e in self.kinds(events, "erreur") if e.startswith("Le modèle se répète en boucle")])
        self.assertEqual(result[:2], (False, False))

    def test_a_missing_model_says_to_look_at_the_models_tab(self):
        engine = Scripted([http_error(404, "model not found")])
        result, events, *_ = self.call(engine)
        self.assertEqual(result[:2], (False, False))
        self.assertEqual(
            self.kinds(events, "erreur"),
            ["Fake a répondu une erreur : model not found (le modèle est-il installé ? onglet Modèles)"],
        )
        self.assertEqual(len(engine.bodies), 1)

    def test_an_http_error_keeps_the_engines_text_and_code_is_not_retried_for_other_codes(self):
        engine = Scripted([http_error(503, "overloaded")])
        result, events, *_ = self.call(engine)
        self.assertEqual(self.kinds(events, "erreur"), ["Fake a répondu une erreur : overloaded"])
        self.assertEqual(len(engine.bodies), 1)
        self.assertEqual(result[:2], (False, False))

    def test_an_external_engine_that_is_down_is_named_in_the_message(self):
        engine = Scripted([urllib.error.URLError("refused")])
        result, events, *_ = self.call(engine)
        self.assertEqual(result[:2], (False, False))
        errors = self.kinds(events, "erreur")
        self.assertEqual(len(errors), 1)
        self.assertTrue(errors[0].startswith("Fake ne répond pas : "), errors)
        self.assertIn("Démarre-le", errors[0])

    def test_ollama_that_is_down_gets_its_own_message(self):
        class Down(Scripted):
            id = engines.OLLAMA

        engine = Down([urllib.error.URLError("refused")])
        _result, events, *_ = self.call(engine)
        errors = self.kinds(events, "erreur")
        self.assertEqual(len(errors), 1)
        self.assertTrue(errors[0].startswith("Ollama ne répond pas : "), errors)
        self.assertIn("Clique sur « Démarrer Ollama »", errors[0])

    def test_a_refused_connection_is_told_in_plain_words_not_as_a_python_error(self):
        """The first-start story of tests/test_web_app_scenarios.py: with the engine stopped the chat showed « <urlopen error [WinError 10061] ... > »."""

        class Down(Scripted):
            id = engines.OLLAMA

        engine = Down(
            [urllib.error.URLError(ConnectionRefusedError(10061, "No connection could be made"))] * 10
        )  # refused: tried again, then given up
        _result, events, *_ = self.call(engine)
        (error,) = self.kinds(events, "erreur")
        self.assertEqual(error, "Ollama ne répond pas : la connexion est refusée. Clique sur « Démarrer Ollama ».")
        self.assertNotIn("urlopen", error)

    def test_a_stopped_engine_that_cannot_start_ends_with_the_start_error(self):
        class Refusing(Scripted):
            def start_on_demand(self):
                raise ValueError("not installed")

        engine = Refusing([urllib.error.URLError("refused")], record=EngineCapabilities(starts_on_demand=True))
        result, events, _conv, _r, ctx = self.call(engine, auto=True)
        self.assertEqual(result[:2], (False, False))
        self.assertIn(
            "Ollama ne répond pas et je n'ai pas pu le démarrer : not installed", self.kinds(events, "erreur")
        )
        self.assertTrue(ctx["ollama_relance"], "tried once for this request")

    def test_a_started_engine_is_asked_again_once(self):
        engine = Scripted(
            [urllib.error.URLError("refused"), [chunk("up"), done()]], record=EngineCapabilities(starts_on_demand=True)
        )
        result, events, *_ = self.call(engine, auto=True)
        self.assertEqual(result[:3], (True, False, "up"))
        self.assertEqual(engine.started, 1)
        self.assertIn("Ollama ne répond pas : je le démarre (quelques secondes)...", self.kinds(events, "info"))

    def test_a_model_that_does_not_fit_the_card_is_not_retried(self):
        engine = Scripted([RuntimeError("cudaMalloc failed: out of memory")] * 3)
        result, events, *_ = self.call(engine)
        self.assertEqual(len(engine.bodies), 1)
        self.assertEqual(result[:2], (False, False))
        self.assertTrue(
            [e for e in self.kinds(events, "erreur") if "la mémoire de la carte graphique ne suffit pas" in e]
        )


class Templates(Base):
    def test_a_template_that_refuses_tools_is_remembered_and_the_retry_has_none(self):
        engine = Scripted([http_error(400, "Unable to generate parser for this template"), [chunk("Text."), done()]])
        result, events, _conv, r, _ctx = self.call(engine)
        self.assertEqual(result[:3], (True, False, "Text."))
        self.assertIn("tools", engine.bodies[0])
        self.assertNotIn("tools", engine.bodies[1])
        self.assertIn(r["modele"], prompts.TEMPLATE_WITHOUT_TOOLS)
        self.assertTrue([i for i in self.kinds(events, "info") if i.startswith("Le gabarit de conversation de")])

    def test_a_flattened_request_stays_flattened_and_a_template_error_is_then_an_ordinary_one(self):
        engine = Scripted([http_error(400, "chat template broke")])
        result, events, *_ = self.call(engine, flat=True)
        self.assertEqual(result[:2], (False, False))
        self.assertNotIn("tools", engine.bodies[0])
        self.assertEqual(self.kinds(events, "erreur"), ["Fake a répondu une erreur : chat template broke"])


class Fallback(Base):
    def models(self):
        return mock.patch.object(
            _m,
            "MODELS",
            [
                {"id": "small", "role": "rapide"},
                {"id": "quick:1b", "role": "rapide"},
                {"id": "light:1b", "role": "leger"},
            ],
        )

    def test_a_model_failing_on_tool_calls_is_replaced_at_the_last_attempt(self):
        engine = Scripted([[{"error": "XML syntax error"}]] * 3, installed=["small", "quick:1b", "light:1b"])
        with self.models():
            result, events, _conv, r, ctx = self.call(engine)
        self.assertEqual(result[:2], (False, True))
        self.assertEqual(r["modele"], "quick:1b")
        self.assertTrue(ctx["repli_fait"])
        self.assertIn(
            "Le modèle small échoue (appels d'outils mal formés). Je bascule sur quick:1b pour cette demande.",
            self.kinds(events, "info"),
        )
        self.assertEqual(len(engine.bodies), 3)

    def test_a_crashing_model_is_replaced_by_a_lighter_one(self):
        engine = Scripted([RuntimeError("llama-server terminated")] * 3, installed=["small", "quick:1b", "light:1b"])
        with self.models():
            result, _events, _conv, r, _ctx = self.call(engine)
        self.assertEqual((result[:2], r["modele"]), ((False, True), "light:1b"))

    def test_the_fallback_is_used_once_per_request(self):
        engine = Scripted([[{"error": "XML syntax error"}]] * 3, installed=["small", "quick:1b"])
        with self.models():
            result, events, *_ = self.call(engine, ctx={"repli_fait": True})
        self.assertEqual(result[:2], (False, False))
        self.assertTrue([e for e in self.kinds(events, "erreur") if e.startswith("Le modèle écrit mal ses appels")])

    def online(self, scripts):
        engine = Scripted(scripts, installed=["small", "quick:1b", "light:1b"])
        engine.online = True
        return engine

    def test_an_online_provider_never_gets_the_name_of_a_model_of_this_machine(self):
        for text in ("llama-server terminated", "XML syntax error", "context length exceeded"):
            engine = self.online([RuntimeError(text)])
            with self.models():
                result, events, _conv, r, _ctx = self.call(engine)
            self.assertEqual((result[:2], r["modele"], len(engine.bodies)), ((False, False), "small", 1), text)
            (said,) = self.kinds(events, "erreur")
            self.assertIn("Fake a répondu une erreur : " + text, said)
            self.assertIn("un modèle de cette machine", said)
            self.assertNotIn("Ollama", said)

    def test_what_an_online_provider_says_is_put_in_words(self):
        for code, body, expected in (
            (401, "{}", "Fake refuse ta clé"),
            (529, '{"error": {"message": "Overloaded"}}', "trop de demandes"),
            (400, '{"error": {"message": "max_tokens is too large"}}', "une erreur : max_tokens is too large"),
            (500, "oops", "une erreur : oops. Ta demande"),
        ):
            _result, events, *_ = self.call(self.online([http_error(code, body)]))
            self.assertIn(expected, self.kinds(events, "erreur")[0], code)

    def test_an_empty_online_answer_is_asked_once_more_only(self):
        engine = self.online([[done()], [done()]])
        _result, events, *_ = self.call(engine)
        self.assertEqual(len(engine.bodies), 2, "each request is billed")
        self.assertIn("même après une relance", self.kinds(events, "erreur")[0])

    def test_the_router_and_the_vision_model_leave_an_online_model_alone(self):
        engine = self.online([])
        r = {"modele": "far", "routage": True}
        with (
            mock.patch.object(agent, "current_engine", lambda *a: engine),
            mock.patch.object(agent, "routing_context", side_effect=AssertionError("not asked")),
        ):
            self.assertFalse(agent_engine.route_request(r, "write code", [], None, "c"))
            self.assertFalse(agent_engine.step_up(r, {}, None, "c", "empty"))
            self.assertIsNone(agent_engine.vision_model("far", r))
        self.assertEqual(r["modele"], "far")

    def test_no_installed_replacement_means_no_fallback(self):
        engine = Scripted([[{"error": "XML syntax error"}]] * 3, installed=["small"])
        with self.models():
            result, *_ = self.call(engine)
        self.assertEqual(result[:2], (False, False))


if __name__ == "__main__":
    unittest.main()
