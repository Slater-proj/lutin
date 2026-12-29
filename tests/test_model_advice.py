"""What the makers advise for their models: the right family from the name, the person's own numbers first, an effort the
model takes, the earlier thoughts given back to those that want them."""

import unittest

import context  # noqa: F401
from lutin import core, model_advice, storage
from lutin.agent import context as window


class TheFamily(unittest.TestCase):
    def test_from_every_way_a_model_is_named(self):
        for name, temperature, more in (
            ("qwen4:35b", 1.0, {"top_p": 0.95, "top_k": 20, "min_p": 0.0}),
            ("unsloth/Qwen4-35B-A3B-GGUF:UD-Q4_K_XL", 1.0, {"top_p": 0.95, "top_k": 20, "min_p": 0.0}),
            ("Qwen3.8-27B-Q4_K_M", 1.0, {"top_p": 0.95, "top_k": 20, "min_p": 0.0}),
            ("qwen3.6:35b", 0.6, {"top_p": 0.95, "top_k": 20, "min_p": 0.0}),
            ("Qwen3-Coder-Next-UD-Q3_K_XL", 1.0, {"top_p": 0.95, "top_k": 40, "min_p": 0.01}),
            ("qwen3-coder:30b", 0.7, {"top_p": 0.8, "top_k": 20, "repeat_penalty": 1.05}),
            ("gpt-oss:20b", 1.0, {"top_p": 1.0, "top_k": 0, "min_p": 0.0}),
            ("Mistral-Small-4-119B-2603-UD-IQ3_XXS", 0.7, {}),
            ("mistral-small3.2:24b", 0.15, {}),
            ("NemoChonk-Nano-95B-A7B-Preview", 1.0, {"top_p": 1.0, "top_k": 0, "min_p": 0.005}),
            ("devstral-small-2:24b", 0.15, {"min_p": 0.01}),
            ("somebody/unknown-7b", 0.6, {}),
            (None, 0.6, {}),
        ):
            self.assertEqual(model_advice.temperature(name, True), temperature, name)
            self.assertEqual(model_advice.numbers(name, True), more, name)

    def test_without_thinking_the_numbers_are_others(self):
        self.assertEqual(model_advice.temperature("qwen4:35b", False), 0.7)
        self.assertEqual(model_advice.numbers("qwen4:35b", False)["top_p"], 0.8)
        self.assertEqual(model_advice.temperature("Mistral-Small-4-119B", False), 0.2)

    def test_the_dictionaries_are_the_callers_own(self):
        model_advice.numbers("qwen4:35b", True)["top_k"] = 1
        self.assertEqual(model_advice.numbers("qwen4:35b", True)["top_k"], 20)


class Honesty(unittest.TestCase):
    def test_a_large_model_that_writes_code_badly_is_named(self):
        self.assertTrue(model_advice.weak_at_code("Mistral-Small-4-119B-2603-UD-IQ3_XXS"))
        for name in ("mistral-small3.2:24b", "qwen4:35b", "NemoChonk-Nano-95B-A7B-Preview", None):
            self.assertFalse(model_advice.weak_at_code(name), name)


class TheEffort(unittest.TestCase):
    def test_the_nearest_one_the_model_takes(self):
        for wanted, accepted, refused, expected in (
            ("high", ("low", "medium", "xhigh"), (), "xhigh"),
            ("medium", ("low", "high", "xhigh"), (), "high"),
            ("low", ("none", "high"), (), "high"),
            ("high", ("low", "medium"), (), "medium"),
            ("high", (), (), "high"),
            ("high", (), ("high",), ""),
            ("", ("low",), (), ""),
            ("enormous", (), (), ""),
        ):
            self.assertEqual(model_advice.effort(wanted, accepted, refused), expected, (wanted, accepted, refused))


class TheSettings(unittest.TestCase):
    def options(self, thinks=True, **chosen):
        r = dict(core.settings(), modele="qwen4:35b", **chosen)
        return {**core.model_options(r, r["temperature"]), **core.sampling_options(r, thinks)}

    def test_the_persons_own_numbers_win(self):
        self.assertEqual(self.options()["temperature"], 1.0)
        self.assertEqual(self.options(False)["temperature"], 0.7)
        self.assertEqual(self.options(temperature=0.3, top_k=5)["temperature"], 0.3)
        self.assertEqual(self.options(temperature=0.3, top_k=5)["top_k"], 5)

    def test_the_old_default_of_every_file_is_nobodys_choice(self):
        self.assertIsNone(storage.read_temperature(0.6))
        self.assertIsNone(storage.read_temperature(None))
        self.assertIsNone(storage.read_temperature("hot"))
        self.assertEqual(storage.read_temperature(0.4), 0.4)
        self.assertEqual(storage.read_temperature(9), 2.0)

    def test_0_6_chosen_by_hand_is_kept(self):
        path = core.DATA / "reglages.json"
        before = path.read_bytes() if path.is_file() else None
        self.addCleanup(lambda: path.unlink(missing_ok=True) if before is None else path.write_bytes(before))
        for chosen in (0.6, None, 0.6):
            core.save_settings({"temperature": chosen})
            self.assertEqual(core.settings()["temperature"], chosen)
        core.save_settings({"web": True})
        self.assertEqual(core.settings()["temperature"], 0.6, "another change keeps it")


class EarlierThoughts(unittest.TestCase):
    TALK = (
        {"role": "user", "content": "a"},
        {"role": "assistant", "content": "b", "reflexion": "old"},
        {"role": "user", "content": "c"},
        {"role": "assistant", "content": "", "tool_calls": [{}], "reflexion": "new"},
    )

    def test_given_back_only_where_the_maker_asks(self):
        def thoughts(model):
            keeps = model_advice.of(model).keeps_thoughts
            return [m.get(window.THOUGHT) for m in window.with_thoughts(list(self.TALK), keeps)]

        self.assertEqual(thoughts("qwen4:35b"), [None, "old", None, "new"])
        self.assertEqual(thoughts("Mistral-Small-4-119B"), [None, "old", None, "new"])
        self.assertEqual(thoughts("gpt-oss:20b"), [None, None, None, "new"])
        self.assertEqual(thoughts("gemma4:26b"), [None, None, None, "new"])


if __name__ == "__main__":
    unittest.main()
