import json
import tempfile
import time
import unittest
from pathlib import Path

import context  # noqa: F401
from lutin import model_info as im

GROUPED = True  # runs with other files in one process: group_runner.py (ADR 0014, stage 5)


def show_dense():
    return {
        "capabilities": ["completion", "tools"],
        "model_info": {
            "general.architecture": "llama",
            "general.parameter_count": 3212749888,
            "llama.context_length": 131072,
            "llama.block_count": 28,
            "llama.attention.head_count": 24,
            "llama.attention.head_count_kv": 8,
            "llama.embedding_length": 3072,
        },
    }


def show_experts():
    return {
        "capabilities": ["completion", "tools", "thinking"],
        "model_info": {
            "general.architecture": "qwen3moe",
            "general.parameter_count": 30532122624,
            "qwen3moe.context_length": 40960,
            "qwen3moe.block_count": 48,
            "qwen3moe.attention.head_count": 32,
            "qwen3moe.attention.head_count_kv": 4,
            "qwen3moe.attention.key_length": 128,
            "qwen3moe.embedding_length": 2048,
            "qwen3moe.expert_count": 128,
            "qwen3moe.expert_used_count": 8,
        },
    }


def show_hybride():
    return {
        "capabilities": ["completion", "tools"],
        "model_info": {
            "general.architecture": "granitehybrid",
            "general.parameter_count": 6940000000,
            "granitehybrid.context_length": 1048576,
            "granitehybrid.block_count": 40,
            "granitehybrid.attention.head_count": 12,
            "granitehybrid.attention.head_count_kv": [0] * 36 + [4] * 4,
            "granitehybrid.embedding_length": 1536,
            "granitehybrid.expert_count": 64,
            "granitehybrid.expert_used_count": 6,
        },
    }


class Extraction(unittest.TestCase):
    def test_dense_model(self):
        info = im.extract(show_dense())
        self.assertEqual((info["params_b"], info["actifs_b"], info["ctx_max"]), (3.21, 3.21, 131072))
        self.assertEqual(
            info["kv_mo_1k"], 115, "28 couches × 8 têtes × 128 × 2 (clés, valeurs) × 2 octets pour 1000 jetons"
        )
        self.assertEqual(info["capacites"], ["outils"])

    def test_model_with_experts_the_working_share(self):
        info = im.extract(show_experts())
        self.assertAlmostEqual(info["actifs_b"], 3.05, delta=0.3, msg="Qwen 3 30B : environ 3 milliards travaillent")
        self.assertEqual(info["capacites"], ["outils", "reflexion"])

    def test_hybrid_model_only_attention_layers_have_a_cache(self):
        info = im.extract(show_hybride())
        self.assertLess(info["kv_mo_1k"], 30, "4 couches sur 40 seulement")
        self.assertLess(info["actifs_b"], 1.2)

    def test_unusable_answer_invents_nothing(self):
        self.assertEqual(im.extract(None), {})
        self.assertEqual(im.extract({"model_info": "x"}), {})
        self.assertEqual(im.extract({"model_info": {"general.parameter_count": True}}), {})
        self.assertEqual(
            im.extract({"capabilities": ["completion"]}), {"capacites": []}, "sans outils : on le sait, on le dit"
        )

    def test_a_search_model_is_not_presented_as_one_that_does_not_call_tools(self):
        info = im.extract(
            {
                "capabilities": ["embedding"],
                "model_info": {"general.architecture": "bert", "general.parameter_count": 137000000},
            }
        )
        self.assertTrue(info["embedding"])
        self.assertIn("recherche par le sens", im.sentence(info))
        self.assertNotIn("outils", im.sentence(info))

    def test_the_installed_precision_is_read_and_old_readings_redone(self):
        info = im.extract(dict(show_dense(), details={"quantization_level": "Q8_0", "parameter_size": "3.2B"}))
        self.assertEqual(info["quantification"], "Q8_0")
        self.assertNotIn("quantification", im.extract(show_dense()), "pas de précision annoncée : rien d'inventé")
        with tempfile.TemporaryDirectory() as d:
            data_dir = Path(d)
            (data_dir / "infos-modeles.json").write_text(
                json.dumps({"ancien:3b": {"params_b": 3.2}, "recent:3b": {"params_b": 3.2, "v": im.VERSION}}),
                encoding="utf-8",
            )
            im._memory.clear()
            self.assertIsNone(
                im.already_known("ancien:3b", data_dir), "lecture d'avant la précision installée : à refaire"
            )
            self.assertEqual(im.already_known("recent:3b", data_dir)["params_b"], 3.2)

    def test_honest_sentence(self):
        sentence = im.sentence(im.extract(show_experts()))
        self.assertIn("30,53 milliards", sentence)
        self.assertIn("travaillent à chaque mot", sentence)
        self.assertIn("outils", sentence)
        self.assertIn(
            "n'appelle pas les outils",
            im.sentence(
                im.extract(
                    {
                        "model_info": {"general.architecture": "x", "general.parameter_count": 1e9},
                        "capabilities": ["completion"],
                    }
                )
            ),
        )
        self.assertEqual(im.sentence({}), "")


def show_thinking(end):
    earlier = (
        "{{ if and $.IsThinkSet .Thinking }}<think>{{ .Thinking }}</think>{{ end }}"  # the reflections already written
    )
    return {
        "capabilities": ["completion", "tools", "thinking"],
        "template": earlier + "{{- if $last }}<|im_start|>assistant\n" + end,
    }


class AlwaysThinks(unittest.TestCase):
    """Asked not to think, qwen3:4b (2507) wrote its reflection as the answer: titles, summaries and notes were lost."""

    def test_the_reflection_opened_whatever_is_asked(self):
        self.assertTrue(im.always_thinks(show_thinking("<think>\n{{ end }}\n{{- end }}")))

    def test_a_model_that_looks_at_the_setting(self):
        for end in (
            "{{ if and $.IsThinkSet (not $.Think) -}}\n<think>\n\n</think>\n\n{{ end -}}\n{{ end }}\n{{- end }}",
            "{{ if $.Think }}<think>\n{{ end }}{{ end }}",
            "{{ end }}{{ end }}",
        ):
            with self.subTest(end):
                self.assertFalse(im.always_thinks(show_thinking(end)))

    def test_nothing_is_supposed_of_what_is_not_told(self):
        for show in (None, {}, {"template": "{{ .Prompt }}", "capabilities": ["thinking"]}, {"template": "<think>"}):
            self.assertFalse(im.always_thinks(show))

    def test_the_answer_keeps_its_room(self):
        body = {"model": "m", "think": False, "options": {"num_predict": 8, "temperature": 0}}
        given = im.with_room_to_think(body)
        self.assertIs(given["think"], True)
        self.assertEqual(given["options"], {"num_predict": 8 + im.THINKING_ROOM, "temperature": 0})
        self.assertEqual(body["options"]["num_predict"], 8, "the request of the caller is left as it is")
        self.assertIs(im.with_room_to_think(dict(body, format="json"))["think"], False)
        self.assertEqual(im.with_room_to_think({"options": {"num_predict": -1}})["options"]["num_predict"], -1)

    def test_the_engine_asks_what_the_model_can_hold(self):
        from unittest import mock

        from lutin import agent
        from lutin.agent import ollama

        asked = []

        def answers(path, body=None, timeout=8):
            if path == "/api/show":
                return show_thinking("<think>\n{{ end }}" if body["model"] == "thinker" else "{{ end }}")
            asked.append(body)
            return {"message": {"content": "408", "thinking": "17 x 24"}}

        kept = mock.patch.dict(ollama.CAPABILITIES, clear=True), mock.patch.dict(ollama.ALWAYS_THINKS, clear=True)
        with kept[0], kept[1], mock.patch.object(agent, "ollama_json", answers):
            engine = ollama.OllamaEngine()
            for model, think in (("thinker", False), ("thinker", True), ("other", False)):
                engine.chat({"model": model, "think": think, "options": {"num_predict": 8}, "messages": []})
        self.assertEqual(
            [(b["think"], b["options"]["num_predict"]) for b in asked],
            [(True, 8 + im.THINKING_ROOM), (True, 8), (False, 8)],
        )


class Reading(unittest.TestCase):
    def test_background_reading_kept_on_disk_only_once(self):
        calls = []

        def show(m):
            calls.append(m)
            return show_dense()

        with tempfile.TemporaryDirectory() as d:
            data_dir = Path(d)
            im._memory.clear()
            self.assertIsNone(im.already_known("nouveau:3b", data_dir))
            im.ask(["nouveau:3b"], data_dir, show)
            for _ in range(100):
                if im.already_known("nouveau:3b", data_dir) is not None:
                    break
                time.sleep(0.05)
            self.assertEqual(im.already_known("nouveau:3b", data_dir)["params_b"], 3.21)
            im._memory.clear()  # new session: read back from disk, Ollama is not asked again
            im.ask(["nouveau:3b"], data_dir, show)
            self.assertEqual(im.already_known("nouveau:3b", data_dir)["params_b"], 3.21)
            time.sleep(0.2)
            self.assertEqual(calls, ["nouveau:3b"])

    def test_silent_ollama_will_retry(self):
        def show(m):
            raise OSError("pas de réponse")

        with tempfile.TemporaryDirectory() as d:
            data_dir = Path(d)
            im._memory.clear()
            im.ask(["x:1b"], data_dir, show)
            time.sleep(0.3)
            self.assertIsNone(im.already_known("x:1b", data_dir), "rien n'est gardé d'une panne")
            self.assertNotIn("x:1b", im._in_progress)


if __name__ == "__main__":
    unittest.main()
