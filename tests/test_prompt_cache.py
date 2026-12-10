"""The tokens an engine took from its prompt cache (2.1): read from llama.cpp's `timings.cache_n` or from the OpenAI
`usage.prompt_tokens_details.cached_tokens`, kept with the speed of the answer, given under its v1 name, and left out of
the reading speed (the engine did not read them). An engine that says nothing (Ollama) gives nothing: no zero is made up."""

import unittest

import context  # noqa: F401

from lutin import core as _m  # noqa: E402,F401  (before the others: otherwise a circular import)
from lutin import api_v1, openai_engine  # noqa: E402
from lutin.agent.context import compute_speed  # noqa: E402

ANSWER = {"eval_count": 66, "eval_duration": 2e9, "prompt_eval_duration": 5e8, "total_duration": 4e9}


class Counts(unittest.TestCase):
    def test_llamacpp_says_what_it_took_from_its_cache(self):
        figures = openai_engine.counts(
            {"prompt_tokens": 1300, "completion_tokens": 66},
            {"predicted_ms": 2000.0, "prompt_ms": 500.0, "prompt_n": 100, "cache_n": 1200},
        )
        self.assertEqual((figures["prompt_eval_count"], figures["prompt_cached_count"]), (1300, 1200))

    def test_an_openai_server_says_it_in_the_usage(self):
        figures = openai_engine.counts({"prompt_tokens": 900, "prompt_tokens_details": {"cached_tokens": 512}}, None)
        self.assertEqual(figures["prompt_cached_count"], 512)

    def test_an_engine_that_says_nothing_gives_nothing(self):
        for usage, timings in (
            ({"prompt_tokens": 9}, None),
            (None, {"prompt_n": 9}),
            ({"prompt_tokens_details": None}, {"cache_n": None}),
        ):
            self.assertNotIn("prompt_cached_count", openai_engine.counts(usage, timings), (usage, timings))
        self.assertEqual(openai_engine.counts(None, {"cache_n": 0})["prompt_cached_count"], 0, "none reused is said")

    def test_a_count_from_the_timings_is_said_to_leave_the_cached_tokens_out(self):
        figures = openai_engine.counts(None, {"prompt_n": 200, "cache_n": 150, "prompt_ms": 100.0})
        self.assertTrue(figures["prompt_count_without_cached"])
        self.assertNotIn("prompt_count_without_cached", openai_engine.counts({"prompt_tokens": 350}, {"cache_n": 150}))

    def test_a_figure_that_is_not_a_finite_number_is_ignored(self):
        for bad in (float("inf"), float("nan"), True, -3, "12", None):
            figures = openai_engine.counts(
                {"prompt_tokens": 9}, {"cache_n": bad, "predicted_ms": bad, "prompt_ms": bad, "prompt_n": 9}
            )
            for key in ("prompt_cached_count", "eval_duration", "prompt_eval_duration", "total_duration"):
                self.assertNotIn(key, figures, (bad, key))
        figures = openai_engine.counts({"prompt_tokens": 9}, {"cache_n": float("inf")})
        self.assertNotIn("prompt_cached_count", figures, "no crash on Infinity")


class Speed(unittest.TestCase):
    def test_the_reused_tokens_are_kept_and_not_counted_as_read(self):
        speed = compute_speed(dict(ANSWER, prompt_eval_count=1300, prompt_cached_count=1200))
        self.assertEqual(speed["repris"], 1200)
        self.assertEqual(speed["lecture"], 200, "100 tokens read in half a second, not 1,300")

    def test_a_count_that_already_leaves_the_cached_tokens_out_is_not_cut_again(self):
        # llama.cpp without `usage`: prompt_n = 200 read, cache_n = 150 reused, in 100 ms.
        figures = openai_engine.counts(
            None, {"predicted_ms": 2000.0, "prompt_ms": 100.0, "prompt_n": 200, "cache_n": 150}
        )
        speed = compute_speed(dict(figures, eval_count=66))
        self.assertEqual((speed["lecture"], speed["repris"]), (2000, 150))
        small = openai_engine.counts(None, {"predicted_ms": 2000.0, "prompt_ms": 100.0, "prompt_n": 60, "cache_n": 30})
        self.assertEqual(compute_speed(dict(small, eval_count=66))["lecture"], 600, "not dropped under 50")

    def test_without_the_figure_the_speed_is_what_it_was(self):
        speed = compute_speed(dict(ANSWER, prompt_eval_count=1234))
        self.assertNotIn("repris", speed)
        self.assertEqual(speed["lecture"], 2468)

    def test_a_figure_larger_than_the_prompt_is_not_trusted_for_the_reading_speed(self):
        self.assertEqual(compute_speed(dict(ANSWER, prompt_eval_count=100, prompt_cached_count=5000))["lecture"], 200)

    def test_under_its_v1_name(self):
        speed = compute_speed(dict(ANSWER, prompt_eval_count=1300, prompt_cached_count=1200))
        event = api_v1.event(dict(speed, type="vitesse"))
        self.assertEqual((event["type"], event["cached_tokens"], event["read_tokens_per_s"]), ("speed", 1200, 200))


class Conversation(unittest.TestCase):
    def test_the_page_reads_it_with_the_speed_of_the_last_answer(self):
        from lutin.api_v1 import chat

        stored = {
            "id": "c",
            "messages": [],
            "vitesse": compute_speed(dict(ANSWER, prompt_eval_count=1300, prompt_cached_count=1200)),
        }
        self.assertEqual(chat._conversation(stored)["speed"]["cached_tokens"], 1200)
        stored["vitesse"] = compute_speed(dict(ANSWER, prompt_eval_count=1300))
        self.assertNotIn("cached_tokens", chat._conversation(stored)["speed"], "not said by the engine: absent, not 0")


if __name__ == "__main__":
    unittest.main()
