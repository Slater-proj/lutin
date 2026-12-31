"""The trust of each model (roadmap E.11, ADR 0059): what its name says, what the person chose, the routes, and the tools that
ask because of it. The approval itself is tested with the turns (test_agent_turn.py) and the connectors (test_mcp.py)."""

import unittest
from unittest import mock

import context  # noqa: F401

from lutin import api_v1, model_trust
from lutin import core as _m
from lutin.api_v1.routing import ApiError, Request
from lutin.tools import commands


class Trust(unittest.TestCase):
    def setUp(self):
        _m.DATA.mkdir(parents=True, exist_ok=True)
        self.addCleanup(lambda: (_m.DATA / model_trust.FILE).unlink(missing_ok=True))

    def test_the_name_decides_until_the_person_does(self):
        for name in ("huihui_ai/qwen3-abliterated:4b", "Llama-Uncensored-GGUF", "x/gpt-oss-20b-heretic", "dolphin3:8b"):
            self.assertIs(model_trust.trusted(name), False, name)
        for name in ("qwen3:8b", "gpt-oss:20b", "", None):
            self.assertIs(model_trust.trusted(name), True, name)
        model_trust.put("dolphin3:8b", True)
        model_trust.put("qwen3:8b", False)
        self.assertEqual((model_trust.trusted("dolphin3:8b"), model_trust.trusted("qwen3:8b")), (True, False))

    def test_a_damaged_file_trusts_nobody_until_the_next_choice(self):
        for damaged in ('{"dolphin3:8b": "yes"}', "[", "[]"):
            (_m.DATA / model_trust.FILE).write_text(damaged, encoding="utf-8")
            for name in ("dolphin3:8b", "qwen3:8b"):
                self.assertIs(model_trust.trusted(name), False, (damaged, name))
        model_trust.put("dolphin3:8b", False)
        self.assertIs(model_trust.trusted("qwen3:8b"), True)

    def test_the_routes(self):
        self.assertEqual(api_v1.models_trust(Request(None, query={})), {"models": {}})
        with mock.patch.object(_m, "log_event") as logged:
            answer = api_v1.set_model_trust(Request(None, body={"model": "dolphin3:8b", "trusted": True}))
        self.assertEqual(answer, {"models": {"dolphin3:8b": True}})
        self.assertIn("dolphin3:8b", logged.call_args.args[0], "the change is in the journal")
        for body in ({}, {"model": "a"}, {"model": "", "trusted": True}, {"model": "a", "trusted": 1}):
            with self.assertRaises(ApiError) as caught:
                api_v1.set_model_trust(Request(None, body=body))
            self.assertEqual(caught.exception.status, 400, body)

    def test_a_reading_command_asks_too(self):
        asked = []

        def refuse(title, detail, diff, auto=False):
            asked.append(detail)
            return False

        ctx = {"accord": refuse, "auto_commandes": True}
        with mock.patch.object(commands, "_run_decided", return_value="ran") as ran:
            commands.run_tool("git status", {**ctx, "model_trusted": lambda: True})
            self.assertEqual((asked, ran.call_count), ([], 1), "a trusted model reads without asking, as before")
            commands.run_tool("git status", {**ctx, "model_trusted": lambda: False})
            self.assertEqual((asked, ran.call_count), (["git status"], 1), "refused: nothing ran")


if __name__ == "__main__":
    unittest.main()
