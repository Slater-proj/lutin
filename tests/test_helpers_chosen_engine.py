"""The short model calls outside a conversation go to the engine chosen in the settings, never to Ollama by default.

The tone of a message (auto-replies), the flow an add-on proposes and a draft for X each asked Ollama's /api/chat
directly: with llama.cpp, an OpenAI-compatible server or a machine chosen, they failed or loaded a model in an Ollama
the person no longer uses.
"""

import unittest
from unittest import mock

import context  # noqa: F401

from lutin import addons  # noqa: E402
from lutin import addons_x  # noqa: E402
from lutin import agent  # noqa: E402
from lutin import auto_reply  # noqa: E402


class Engine:
    def __init__(self, answer):
        self.answer, self.asked = answer, []

    def chat(self, body, timeout=60):
        self.asked.append(body)
        return {"message": {"role": "assistant", "content": self.answer}}


class ChosenEngine(unittest.TestCase):
    def ask(self, answer, call):
        engine = Engine(answer)
        with (
            mock.patch.object(agent, "current_engine", lambda r=None: engine),
            mock.patch.object(agent, "ollama_json", side_effect=AssertionError("Ollama was asked")),
        ):
            result = call()
        self.assertEqual(len(engine.asked), 1)
        self.assertFalse(engine.asked[0]["stream"])
        return result, engine.asked[0]

    def test_the_tone_of_a_message(self):
        tone, body = self.ask("Amical.", lambda: auto_reply.judge_tone("Merci beaucoup !"))
        self.assertEqual(tone, "amical")
        self.assertEqual(body["messages"][1]["content"], "Merci beaucoup !")

    def test_the_flow_an_addon_proposes(self):
        answer, body = self.ask('{"flux": {"a": 1}, "explication": "x"}', lambda: addons._ask_json("Change le flux."))
        self.assertEqual(answer, {"flux": {"a": 1}, "explication": "x"})
        self.assertEqual(body["format"], "json")

    def test_a_draft_for_x(self):
        text, body = self.ask("« Un premier message. »", lambda: addons_x.drafting("le lancement"))
        self.assertEqual(text, "Un premier message.")
        self.assertEqual(body["messages"][1]["content"], "le lancement")


if __name__ == "__main__":
    unittest.main()
