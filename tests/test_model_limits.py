"""How far a model really follows, and whether thinking helps it (`lutin.model_limits`, 3.0 E.10), with a fake engine that
forgets past a length and thinks well or badly on demand: the lengths tried and where they stop, the window kept, the
conversation that follows it, a measure ignored, ended or refused, and the size of what every request carries.
Hermetic: no engine is reached."""

import json
import re
import unittest
from unittest import mock

import context  # noqa: F401

from lutin import core as _core  # noqa: F401  (core first: agent is one of its parts)
from lutin import agent, engine_metrics, model_limits
from lutin.agent import prompts, tool_calls


class Engine:
    """Gives the codes back while the text is short enough; answers the problems as `right` says."""

    id, name, kind = "fake", "Fake", ""

    def __init__(self, forgets_at=10**9, right=lambda think, index: True, window=10**9):
        self.forgets_at, self.right, self.window = forgets_at, right, window
        self.sizes, self.asked = [], []

    def status(self):
        return {"actif": True, "version": "1"}

    def models(self):
        return {"installes": ["m"]}

    def chat_stream(self, body, _timeout):
        text = body["messages"][0]["content"]
        self.asked.append(body)
        codes = re.findall(r"coffre (\w+) est (\d+)", text)
        if codes:
            tokens = int(len(text.split()) / model_limits.WORDS_PER_TOKEN)
            self.sizes.append(tokens)
            kept = codes if tokens < self.forgets_at else codes[1:]
            answer, read = "\n".join(code for _colour, code in kept), min(tokens, self.window)
        else:
            index = next(i for i, (question, _a) in enumerate(model_limits.PROBLEMS) if text.startswith(question))
            answer = model_limits.PROBLEMS[index][1] if self.right(body["think"], index) else "je ne sais pas"
            answer, read = "Voyons.\n**Réponse : " + answer.upper() + "**", 40
        yield {"message": {"content": answer}}
        yield {"done": True, "prompt_eval_count": read}


class Asleep(Engine):
    """llama.cpp while nobody uses it: its first request starts it."""

    def status(self):
        return {"actif": False, "a_la_demande": True, "version": "1"}


class Case(unittest.TestCase):
    def setUp(self):
        _core.DATA.mkdir(parents=True, exist_ok=True)
        self.addCleanup((_core.DATA / model_limits.FILE).unlink, missing_ok=True)
        self.addCleanup(engine_metrics.STATE.update, en_cours=False, erreur="")

    def measure(self, engine, window=32768, thinks=False):
        with mock.patch.object(model_limits.gate, "chat_stream", _direct):
            model_limits.launch(engine, "m", window, thinks, synchronous=True)
        return model_limits.of_model("fake", "m")


class _direct:
    def __init__(self, engine, body, timeout, _origin):
        self.events = engine.chat_stream(body, timeout)

    def __enter__(self):
        return self.events

    def __exit__(self, *failure):
        return False


class Lengths(Case):
    def test_the_last_length_that_is_held_gives_the_window(self):
        engine = Engine(forgets_at=14000)
        entry = self.measure(engine)
        self.assertEqual([one["trouves"] for one in entry["essais"]], [3, 3, 2])
        self.assertEqual(len(engine.sizes), 4, "a miss is asked once more with another text, then nothing longer")
        held = entry["essais"][1]["jetons"]
        window = model_limits.window_of("fake", "m")
        self.assertGreater(window, held, "the text held fits in the part a request may take")
        self.assertLessEqual(window * agent.context.REQUEST_SHARE, held)
        self.assertIn("puis il oublie", model_limits.advice(entry)[0])

    def test_an_engine_that_starts_at_the_first_request_does_not_have_to_run_first(self):
        self.assertIsNotNone(self.measure(Asleep())["essais"])
        stopped = Engine()
        stopped.status = lambda: {"actif": False, "version": "1"}
        with self.assertRaises(ValueError):
            self.measure(stopped)

    def test_a_length_that_was_not_tried_is_not_a_limit(self):
        entry = self.measure(Engine(), window=12000)
        self.assertEqual(len(entry["essais"]), 2, "4,096 and 8,192: the next one would not fit")
        self.assertIsNone(model_limits.window_of("fake", "m"))
        self.assertIn("la plus grande longueur essayée", model_limits.advice(entry)[0])

    def test_a_model_lost_from_the_start_is_not_squeezed_further(self):
        entry = self.measure(Engine(forgets_at=0))
        self.assertIsNone(entry["fenetre"])
        self.assertIn("un autre modèle", model_limits.advice(entry)[0])

    def test_a_text_the_engine_cuts_says_nothing_of_the_model(self):
        entry = self.measure(Engine(window=7000))
        self.assertEqual([one["trouves"] for one in entry["essais"]], [3, 3])
        self.assertIsNone(entry["fenetre"])

    def test_an_answer_still_thinking_says_nothing_of_the_memory(self):
        engine = Engine()
        real = engine.chat_stream

        def thinks(body, timeout):
            if len(engine.sizes) == 1:  # the second text: every token went in thinking
                yield {"message": {"content": "<think>Let me look"}}
                yield {"done": True, "prompt_eval_count": 8000, "done_reason": "length"}
                return
            yield from real(body, timeout)

        engine.chat_stream = thinks
        entry = self.measure(engine)
        self.assertEqual([one["trouves"] for one in entry["essais"]], [3])
        self.assertIsNone(entry["fenetre"], "no conversation is cut for it")

    def test_a_slow_reading_does_not_start_a_text_of_several_minutes(self):
        with mock.patch.object(model_limits, "READ_MAX_S", 0):
            self.assertEqual(len(self.measure(Engine())["essais"]), 1)


class Thinking(Case):
    def test_thinking_that_helps_and_thinking_that_does_not(self):
        for right, expected, word in (
            (lambda think, index: think or index < 4, "on", "Réfléchir l'aide"),
            (lambda think, index: index < 5, "off", "ne l'aide pas"),
            (lambda think, index: index < (5 if think else 4), "", "Trop peu d'écart"),
        ):
            with self.subTest(expected):
                entry = self.measure(Engine(right=right), window=6000, thinks=True)
                self.assertEqual(entry["reflexion"]["questions"], len(model_limits.PROBLEMS))
                self.assertEqual(model_limits.verdict(entry["reflexion"]), expected)
                self.assertIn(word, model_limits.advice(entry)[-1])

    def test_too_few_questions_conclude_nothing(self):
        with mock.patch.object(model_limits, "THINK_BUDGET_S", -1):
            entry = self.measure(Engine(), window=6000, thinks=True)
        self.assertEqual(model_limits.verdict(entry["reflexion"]), "")

    def test_only_the_last_line_counts_and_a_longer_number_is_not_the_answer(self):
        self.assertTrue(model_limits._right("D'abord 12.\nRéponse : 43.", "43"))
        self.assertTrue(model_limits._right("66,00 euros", "66"))
        for wrong in ("43\nRéponse : 44", "143", "43,5", "430", ""):
            self.assertFalse(model_limits._right(wrong, "43"), wrong)

    def test_the_expected_answers_are_right(self):
        total = 0
        for i in range(1, 11):
            total = total + i * i if i % 2 else total - i
        self.assertEqual(
            [answer for _question, answer in model_limits.PROBLEMS],
            [
                "%d:%02d" % divmod(8 * 60 + 47 + 2 * 60 + 38, 60),
                str(sum(1 for n in range(1, 101) if n % 3 == 0 or n % 7 == 0)),
                "%g" % (80 * 0.75 * 1.1),
                str(7**5 % 13),
                str((4 * 12 - 6) * 2 // 3),
                str((31 - 17) + 30 + 5),
                str(total),
                "bob",
            ],
        )


class Kept(Case):
    def test_the_conversation_is_kept_to_the_measured_length_and_says_so(self):
        self.measure(Engine(forgets_at=14000))
        window = model_limits.window_of("fake", "m")
        r, said = {"num_ctx": 32768, "modele": "m", "moteur": "fake"}, []
        self.addCleanup(agent.context.TOLD["fenetre"].pop, "limits", None)
        with mock.patch.object(agent, "current_engine", lambda *a: Engine()):
            self.assertEqual(agent.context.effective_window(r), (window, "mesure"))
            self.assertEqual(agent.context.effective_window(r, measured=False), (32768, ""))
            self.assertEqual(agent.context.effective_window(dict(r, machine="other"))[1], "", "another machine")
            self.assertTrue(agent.context.fit_window(r, said.append, "limits"))
            self.assertEqual(r["num_ctx"], window)
            self.assertIn("au-delà il oublie", said[0]["texte"])
            model_limits.ignore("fake", "m", True)
            self.assertEqual(agent.context.effective_window(dict(r, num_ctx=32768))[1], "")
            model_limits.ignore("fake", "m", False)
            self.assertEqual(agent.context.effective_window(dict(r, num_ctx=32768))[1], "mesure")

    def test_a_damaged_file_limits_nothing(self):
        (_core.DATA / model_limits.FILE).write_text("[broken", encoding="utf-8")
        self.assertIsNone(model_limits.window_of("fake", "m"))
        (_core.DATA / model_limits.FILE).write_text(json.dumps({"fake|m": {"fenetre": "x"}}), encoding="utf-8")
        self.assertIsNone(model_limits.window_of("fake", "m"))
        with self.assertRaises(LookupError):
            model_limits.ignore("fake", "unknown", True)

    def test_ended_or_refused_nothing_is_kept(self):
        engine = Engine()
        real = engine.chat_stream

        def ended(body, timeout):
            self.assertTrue(model_limits.stop())
            return real(body, timeout)

        engine.chat_stream = ended
        self.assertIsNone(self.measure(engine))
        self.assertFalse(engine_metrics.STATE["en_cours"])
        self.assertFalse(model_limits.stop(), "nothing runs any more")

        def refused(_body, _timeout):
            yield {"error": "out of memory"}

        engine.chat_stream = refused
        self.assertIsNone(self.measure(engine))
        self.assertIn("out of memory", engine_metrics.STATE["erreur"])
        with self.assertRaises(ValueError):
            model_limits.launch(engine, "unknown", 8192, False)
        engine_metrics.STATE["en_cours"] = True
        with self.assertRaises(ValueError):
            model_limits.launch(engine, "m", 8192, False)


class WhatEveryRequestCarries(unittest.TestCase):
    """A local model reads the instructions and the tools before the first word of a conversation: on a processor each
    thousand tokens is several seconds. They stay small (3.0, E.10)."""

    def test_the_instructions_and_the_tools_stay_small(self):
        r = dict(_core.settings(), mode="polyvalent")
        with (
            mock.patch.object(_core, "read_memory", lambda name: ""),
            mock.patch.object(_core, "list_skills", list),
            mock.patch.object(_core, "plan_text", lambda *a: ""),
        ):
            system = len(prompts.system_instructions(r)) // 3
        tools = len(json.dumps(tool_calls.mode_tools(dict(r, _sans_mcp=True)), ensure_ascii=False)) // 3
        self.assertLess(system, 800)
        self.assertLess(tools, 4600)


if __name__ == "__main__":
    unittest.main()
