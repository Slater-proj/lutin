"""The assistant of Lutin (lutin.lutin_guide): the settings it knows, what it offers when a turn meets a limit, what the tool of
the model may and may not do, and what stays with the conversation."""

import json
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

import test_engine as T  # the fake engine, its folders and a server (imported as a module: its tests do not run here)

from lutin import agent, lutin_guide
from lutin import core as _m
from lutin.agent import loop, model_call
from lutin.api_v1 import configuration

TOOLS = Path(__file__).resolve().parent.parent / "tools"


class TheGuide(unittest.TestCase):
    def test_it_is_the_one_of_the_page(self):
        done = subprocess.run(
            [sys.executable, "-X", "utf8", str(TOOLS / "settings_guide.py")],
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    def test_every_setting_it_names_exists_and_is_explained(self):
        known = configuration._settings(_m.settings())
        for name, entry in lutin_guide.settings().items():
            with self.subTest(name):
                self.assertIn(name, known)
                self.assertTrue(entry["place"].startswith("#/"))
                for language in ("fr", "en"):
                    self.assertTrue(all(entry[language]), language)

    def test_words_of_a_person_find_the_setting(self):
        for words, name in (
            ("fenêtre de contexte", "num_ctx"),
            ("Fenetre de CONTEXTE", "num_ctx"),
            ("taille du contexte", "num_ctx"),
            ("adapter la taille du contexte", "num_ctx_auto"),
            ("context window", "num_ctx"),
            ("garder le modèle en mémoire", "keep_alive_min"),
        ):
            self.assertIn(name, [found for found, _points in lutin_guide.search(words)], words)
        self.assertEqual(lutin_guide.search("zzzz"), [])

    def test_a_request_about_lutin_is_seen(self):
        for text in ("Comment régler Lutin ?", "augmente la fenêtre de contexte", "unload the model please"):
            self.assertTrue(lutin_guide.about_lutin(text), text)
        for text in ("Écris un jeu de flipper", "", None):
            self.assertFalse(lutin_guide.about_lutin(text), text)


class WhatAModelIsToldOfLutin(unittest.TestCase):
    def test_a_question_about_the_memory_comes_with_the_real_setting(self):
        said = lutin_guide.facts("non mais tu dois pas te decharger via lutin au bout d'un moment ?")
        self.assertIn("keep_alive_min", said)
        self.assertIn("#/machines/health", said)

    def test_another_request_brings_nothing(self):
        self.assertEqual(lutin_guide.facts("Écris un jeu de flipper"), "")


class TheTool(unittest.TestCase):
    def setUp(self):
        self.shown = []

    def ask(self, **args):
        return lutin_guide.answer(args, {"emit": self.shown.append}, _m.ToolError)

    def test_a_question_gets_the_settings_and_the_screens(self):
        said = self.ask(question="fenêtre de contexte")
        self.assertIn("num_ctx", said)
        self.assertIn("#/journal/budget", self.ask(question="budget dollars"))
        self.assertEqual(self.shown, [])

    def test_an_offer_is_shown_and_nothing_changes(self):
        before = _m.settings()
        said = self.ask(reglage="repeat_penalty", valeur="1,2", pourquoi="Il se répète.")
        self.assertIn("Rien n'est changé", said)
        [offer] = self.shown[0]["advice"]
        self.assertEqual((offer["setting"], offer["value"], offer["why"]), ("repeat_penalty", 1.2, "Il se répète."))
        self.assertEqual(_m.settings(), before)

    def test_what_protects_the_person_is_never_offered(self):
        for name in configuration.TOOL_SAFETY:
            if name in lutin_guide.settings():
                with self.subTest(name):
                    self.assertIn("ne peux pas proposer", self.ask(reglage=name, valeur=True))
        self.assertEqual(self.shown, [])

    def test_a_wrong_value_is_refused_with_what_is_expected(self):
        for name, value in (("num_ctx", 12), ("num_ctx", "beaucoup"), ("num_ctx", True), ("unknown", 1)):
            with self.subTest(name=name, value=value), self.assertRaises(_m.ToolError):
                self.ask(reglage=name, valeur=value)
        self.assertEqual(self.shown, [])

    def test_a_conversation_has_it_only_once_it_spoke_of_lutin(self):
        def given(text):
            T.RECUES.clear()
            conversation = T.appel("POST", "/conversations", {}, attendu=201)["id"]
            self.addCleanup(_m.conv_delete, conversation)
            T.chat(text, conversation, reponses=[[{"content": "ok"}]])
            tools = next(body for body in T.RECUES if body.get("stream")).get("tools") or []
            return lutin_guide.TOOL in [tool["function"]["name"] for tool in tools]

        self.assertFalse(given("Écris un poème"))
        self.assertTrue(given("Quels réglages de Lutin changer pour aller plus vite ?"))


class WhatIsOffered(unittest.TestCase):
    def test_a_longer_answer(self):
        [limit] = lutin_guide.longer({"num_predict": 1000, "num_ctx": 8192}, False, "continue")
        self.assertEqual((limit["setting"], limit["value"], limit["scope"]), ("num_predict", 0, "conversation"))
        [online] = lutin_guide.longer({"num_predict": 0}, True, "continue")
        self.assertEqual((online["setting"], online["value"]), ("num_predict", 32768))
        self.assertEqual(lutin_guide.longer({"num_predict": 32768}, True, "continue"), [])

    def window(self, trained=0, plan=None, **r):
        r = {"num_ctx": 16384, "num_predict": 0, "modele": "m", **r}
        with (
            mock.patch.object(agent.context, "trained_window", lambda _r: trained),
            mock.patch("lutin.fit_assistant.plan_of_installed", lambda *_: plan),
            mock.patch.object(agent, "current_engine", lambda _r=None: None),
        ):
            return [(one["setting"], one["value"]) for one in lutin_guide.longer(r, False, "continue")]

    def test_a_larger_window_only_when_the_model_and_the_machine_can(self):
        self.assertEqual(self.window(), [("num_ctx", 24576)])
        self.assertEqual(self.window(trained=16384), [])
        self.assertEqual(self.window(plan={"context": 16384}), [])
        self.assertEqual(self.window(num_ctx=8192, _num_ctx_asked=16384), [], "the machine already gives less")
        self.assertEqual(self.window(num_ctx=131072), [])

    def test_a_lighter_start_and_fewer_repeats(self):
        self.assertEqual(lutin_guide.lighter({"num_ctx": 32768}, "continue")[0]["value"], 24576)
        self.assertEqual(lutin_guide.lighter({"num_ctx": 8192}, "continue"), [])
        with mock.patch.object(lutin_guide, "_now", lambda _name: 1.0):
            self.assertEqual(lutin_guide.calmer("continue")[0]["value"], 1.1)
        with mock.patch.object(lutin_guide, "_now", lambda _name: 1.2):
            self.assertEqual(lutin_guide.calmer("continue"), [])


class WhatStays(unittest.TestCase):
    """A problem is still there when the person comes back to the conversation."""

    def setUp(self):
        self.id = T.appel("POST", "/conversations", {}, attendu=201)["id"]
        self.addCleanup(_m.conv_delete, self.id)

    def messages(self):
        return T.appel("GET", "/conversations/" + self.id)["messages"]

    def turn(self, *steps, text="Raconte la mer"):
        """A turn whose steps are these: a text, or None for an action cut at the longest answer."""
        steps, asked = list(steps), []

        def fake(_conv, _r, emit, ctx, _stop, _body, messages, *_):
            asked.append(json.dumps(messages, ensure_ascii=False))
            step = steps.pop(0)
            if step is None:
                ctx[model_call.CUT_CALL] = True
            else:
                emit({"type": "texte", "texte": step})
            return True, False, step or "", "", []

        with mock.patch.object(loop, "_call_model", fake):
            events = T.chat(text, self.id)
        return events, asked

    def test_an_action_too_long_is_asked_again_in_smaller_parts(self):
        events, asked = self.turn(None, "La mer est bleue.")
        self.assertEqual(len(asked), 2)
        self.assertNotEqual(asked[0], asked[1], "it is told what to do")
        self.assertEqual([e for e in events if e["type"] == "erreur"], [])
        self.assertEqual(self.messages()[-1]["content"], "La mer est bleue.")

    def test_when_it_stays_too_long_the_message_stays_with_what_to_do(self):
        events, asked = self.turn(*[None] * 5)
        self.assertEqual(len(asked), loop.CUT_CALLS_AT_MOST + 1, "it ends")
        self.assertEqual(len([e for e in events if e["type"] == "erreur"]), 1)
        [said] = self.messages()[-1][lutin_guide.SAID]
        self.assertEqual(said["kind"], "error")
        self.assertIn("trop longue", said["text"])
        self.turn("Fini.", text="Continue")
        self.assertNotIn(lutin_guide.SAID, self.messages()[-1])

    def test_what_is_said_never_reaches_the_model(self):
        self.turn(*[None] * 5)
        T.RECUES.clear()
        T.chat("Continue", self.id, reponses=[[{"content": "ok"}]])
        sent = next(body for body in T.RECUES if body.get("stream"))
        self.assertNotIn(lutin_guide.SAID, json.dumps(sent["messages"]))


if __name__ == "__main__":
    unittest.main()
