"""The full GGUF reader (lutin.gguf_model, 3.0 E.1): the tensors by class, the shape of the conversation cache, the models
in several files, the cut downloads; and damaged or hostile files, which give {} and never raise. The headers are built
here with the names and the figures of real families; nothing is read from the machine."""

import io
import random
import shutil
import struct
import tempfile
import time
import unittest
from pathlib import Path

import context  # noqa: F401
import gguf_files
from lutin import gguf_header, gguf_model

F16, Q4_K, Q8_0, I32 = 1, 12, 8, 26
MIB = 1 << 20


def tensor(name, *shape, kind=Q4_K):
    """A tensor with the size its type gives it, computed apart from the reader."""
    per_value = {F16: (1, 2), Q4_K: (256, 144), Q8_0: (32, 34), I32: (1, 4)}[kind]
    rows = 1
    for length in shape[1:]:
        rows *= length
    return name, shape, kind, shape[0] // per_value[0] * per_value[1] * rows


def total(tensors, *words):
    """The bytes of the tensors whose name holds one of `words`."""
    return sum(size for name, _shape, _kind, size in tensors if any(word in name for word in words))


def facts_of(metadata, tensors=(), size=None):
    data = gguf_files.header(metadata, tensors)
    return gguf_model.parse(io.BytesIO(data), len(data) + gguf_files.data_size(tensors) if size is None else size)


def dense_model(layers=4):
    metadata = {
        "general.architecture": "llama",
        "general.name": "Dense 8B",
        "general.file_type": 15,
        "llama.block_count": layers,
        "llama.context_length": 131072,
        "llama.embedding_length": 4096,
        "llama.attention.head_count": 32,
        "llama.attention.head_count_kv": 8,
        "tokenizer.ggml.tokens": ["a", "b", "c"],
    }
    tensors = [tensor("token_embd.weight", 4096, 1000), tensor("output.weight", 4096, 1000, kind=Q8_0)]
    for layer in range(layers):
        tensors += [
            tensor(f"blk.{layer}.attn_q.weight", 4096, 4096),
            tensor(f"blk.{layer}.ffn_up.weight", 4096, 14336),
        ]
    return metadata, tensors


def expert_model(layers=4, dense_first=1, draft=1):
    """A mixture of experts: dense layers first, shared experts, a prediction head with its own experts at the end."""
    blocks = layers + draft
    metadata = {
        "general.architecture": "glm4moe",
        "glm4moe.block_count": blocks,
        "glm4moe.nextn_predict_layers": draft,
        "glm4moe.embedding_length": 2048,
        "glm4moe.attention.head_count": 32,
        "glm4moe.attention.head_count_kv": 4,
        "glm4moe.attention.key_length": 128,
        "glm4moe.attention.value_length": 128,
        "glm4moe.expert_count": 128,
        "glm4moe.expert_used_count": 8,
        "glm4moe.expert_shared_count": 1,
    }
    tensors = [tensor("token_embd.weight", 2048, 1000)]
    for layer in range(blocks):
        tensors.append(tensor(f"blk.{layer}.attn_q.weight", 2048, 4096))
        if layer < dense_first:
            tensors.append(tensor(f"blk.{layer}.ffn_up.weight", 2048, 8192))
            continue
        tensors += [tensor(f"blk.{layer}.ffn_{part}_exps.weight", 2048, 1024, 128) for part in ("gate", "down", "up")]
        tensors.append(tensor(f"blk.{layer}.ffn_up_shexp.weight", 2048, 1024))
    if draft:
        tensors.append(tensor(f"blk.{blocks - 1}.nextn.eh_proj.weight", 4096, 2048))
    return metadata, tensors


class Classes(unittest.TestCase):
    def test_a_dense_model(self):
        metadata, tensors = dense_model()
        facts = facts_of(metadata, tensors)
        self.assertEqual(
            (facts["architecture"], facts["name"], facts["kind"], facts["layers"], facts["context"]),
            ("llama", "Dense 8B", "model", 4, 131072),
        )
        self.assertEqual(
            facts["bytes"], {"dense": total(tensors, ""), "experts": 0, "lazy": 0, "vision": 0, "draft": 0}
        )
        self.assertEqual(facts["input_bytes"], total(tensors, "token_embd"))
        self.assertEqual(facts["layer_bytes"], [[total(tensors, "blk.0."), 0]] * 4)
        self.assertEqual(facts["types"]["Q8_0"], total(tensors, "output"))
        self.assertEqual((facts["missing_bytes"], facts["missing_parts"], facts["experts"]), (0, 0, 0))

    def test_a_mixture_of_experts_with_shared_experts_and_a_prediction_head(self):
        metadata, tensors = expert_model()
        facts = facts_of(metadata, tensors)
        trunk = [item for item in tensors if not item[0].startswith("blk.4.")]
        self.assertEqual((facts["layers"], facts["draft_layers"]), (4, 1))
        self.assertEqual((facts["experts"], facts["experts_used"], facts["experts_shared"]), (128, 8, 1))
        self.assertEqual(facts["bytes"]["experts"], total(trunk, "_exps."))
        self.assertEqual(facts["bytes"]["dense"], total(trunk, "") - total(trunk, "_exps."), "shared experts are dense")
        self.assertEqual(facts["bytes"]["draft"], total(tensors, "blk.4."), "the whole block of the head, experts too")
        self.assertEqual(facts["layer_bytes"][0][1], 0, "the first layer has no experts")
        self.assertEqual(facts["layer_bytes"][3][1], total(tensors, "blk.3.ffn_gate_exps") * 3)
        self.assertEqual(sum(experts for _dense, experts in facts["layer_bytes"]), facts["bytes"]["experts"])

    def test_other_names_of_experts(self):
        tensors = [
            tensor("blk.0.ffn_gate_up_exps.weight", 256, 8, 4),
            tensor("blk.0.ffn_up_chexps.weight", 256, 8, 4),
            tensor("blk.0.exp_probs_b.bias", 256),
            tensor("blk.0.ffn_gate_inp.weight", 256, 8),
        ]
        facts = facts_of({"general.architecture": "m", "m.block_count": 1}, tensors)
        self.assertEqual(facts["bytes"]["experts"], total(tensors, "exps."))
        self.assertEqual(facts["bytes"]["dense"], total(tensors, "probs", "inp"), "the router is read for every token")

    def test_a_table_read_on_demand(self):
        """The n-gram table of Qwen 4 (and the per-layer table of Gemma): apart from what every token reads."""
        metadata = {
            "general.architecture": "qwen4exp",
            "qwen4exp.block_count": 8,
            "qwen4exp.embedding_length": 2048,
            "qwen4exp.attention.head_count": 16,
            "qwen4exp.attention.head_count_kv": 4,
            "qwen4exp.attention.key_length": 128,
            "qwen4exp.attention.value_length": 128,
            "qwen4exp.ple.layers": [2],
        }
        tensors = [
            tensor("token_embd.weight", 2048, 1000),
            tensor("per_layer_token_embd.weight", 512, 20_000_000),
            tensor("blk.2.attn_q.weight", 2048, 2048),
        ]
        facts = facts_of(metadata, tensors)
        self.assertEqual(facts["bytes"]["lazy"], total(tensors, "per_layer"))
        self.assertGreater(facts["bytes"]["lazy"], 4 << 30, "past the size where llama.cpp leaves it on the disk")
        self.assertEqual(facts["bytes"]["dense"], total(tensors, "token_embd.", "blk.") - total(tensors, "per_layer"))
        self.assertEqual(facts["recurrent_layers"], 6, "a full attention every fourth layer, without the key")

    def test_an_image_projector_and_vision_experts(self):
        tensors = [tensor("v.blk.0.attn_q.weight", 256, 256), tensor("mm.0.weight", 256, 256, kind=F16)]
        facts = facts_of({"general.architecture": "clip", "clip.vision.block_count": 24}, tensors)
        self.assertEqual((facts["kind"], facts["bytes"]["vision"]), ("projector", total(tensors, "")))
        self.assertIsNone(facts["cache"])
        inside = [tensor("blk.0.vis_up.weight", 256, 256), tensor("blk.0.attn_q.weight", 256, 256)]
        facts = facts_of({"general.architecture": "cogvlm", "cogvlm.block_count": 1}, inside)
        self.assertEqual(facts["bytes"]["vision"], total(inside, "vis_"))
        self.assertEqual(facts["bytes"]["dense"], total(inside, "attn_q"))

    def test_a_file_that_is_a_part_of_a_model(self):
        head = {"general.architecture": "gemma4-assistant", "gemma4-assistant.block_count": 4}
        self.assertEqual(facts_of(dict(head, **{"gemma4-assistant.nextn_predict_layers": 4}))["kind"], "head")
        self.assertEqual(facts_of({"general.architecture": "llama", "general.type": "adapter"})["kind"], "adapter")
        self.assertEqual(facts_of({"general.architecture": "llama", "general.type": "imatrix"})["kind"], "matrix")

    def test_a_type_of_tensor_this_version_does_not_know(self):
        """Its size is the distance to the next tensor, or to the end of the file."""
        tensors = [("blk.0.a.weight", (256,), 99, 640), ("blk.0.b.weight", (256,), Q4_K, 144), ("c", (9,), 98, 320)]
        facts = facts_of({"general.architecture": "m", "m.block_count": 1}, tensors)
        self.assertEqual(facts["types"], {"type 99": 640, "Q4_K": 144, "type 98": 320})
        self.assertEqual(facts["missing_bytes"], 0)


class Cache(unittest.TestCase):
    """The figures expected are written as the products of the published sizes of each family."""

    def model(self, architecture, layers, **keys):
        metadata = {"general.architecture": architecture, f"{architecture}.block_count": layers}
        for key, value in keys.items():
            name = key.replace("attention_", "attention.", 1) if key.startswith("attention_") else key
            metadata[f"{architecture}.{name}"] = value
        return facts_of(metadata)

    def heads(self, count=16, key_heads=4, length=128):
        return {
            "embedding_length": 2048,
            "attention_head_count": count,
            "attention_head_count_kv": key_heads,
            "attention_key_length": length,
            "attention_value_length": length,
        }

    def test_a_whole_cache(self):
        facts = facts_of(*dense_model(layers=32))
        expected = 32 * 2 * (8 * 128) * 2 * 8192  # layers, keys and values, 8 heads of 4096 / 32, two bytes, tokens
        self.assertEqual(gguf_model.cache_bytes(facts, 8192), expected)
        self.assertEqual(expected, 1 << 30, "the known gigabyte of an 8B at 8,192 tokens")
        self.assertEqual(gguf_model.cache_bytes(facts, 8192, "q8_0", "q8_0"), expected * 34 // 64)
        self.assertEqual(gguf_model.cache_bytes(facts, 8192, "q8_0", "f16"), expected * 98 // 128)
        self.assertIsNone(gguf_model.cache_bytes(facts, 8192, "no such type"))

    def test_the_head_of_prediction_has_no_part_in_the_cache_of_the_model(self):
        self.assertEqual(len(facts_of(*expert_model(layers=4, draft=1))["cache"]), 4)

    def test_a_hybrid_attention(self):
        for keys in (
            {"full_attention_interval": 4},
            {"attention_recurrent_layers": [True, True, True, False] * 3},
            {},  # the rule of the family
        ):
            facts = self.model("qwen35moe", 12, **self.heads(), **keys)
            self.assertEqual(facts["recurrent_layers"], 9, keys)
            self.assertEqual(gguf_model.cache_bytes(facts, 1000), 3 * 2 * 4 * 128 * 2 * 1000, keys)

    def test_heads_layer_by_layer(self):
        """A layer without key heads (Jamba, Nemotron H, LFM2) holds no cache."""
        facts = self.model("jamba", 4, **self.heads(key_heads=[0, 4, 0, 2]))
        self.assertEqual(gguf_model.cache_bytes(facts, 1000), 2 * (4 + 2) * 128 * 2 * 1000)

    def test_a_sliding_window(self):
        window = {"attention_sliding_window": 1024}
        written = self.model("m", 6, **self.heads(), **window, attention_sliding_window_pattern=[True] * 5 + [False])
        by_rule = self.model("gemma3", 6, **self.heads(), **window)
        by_number = self.model("m", 6, **self.heads(), **window, attention_sliding_window_pattern=6)
        per_token = 2 * 4 * 128 * 2
        for facts in (written, by_rule, by_number):
            # 1,024 + a batch of 512 cells for five layers, the whole conversation for the sixth
            self.assertEqual(gguf_model.cache_bytes(facts, 32768), per_token * (5 * 1536 + 32768))
            self.assertEqual(gguf_model.cache_bytes(facts, 1000), per_token * 6 * 1000, "never more than the context")
            self.assertEqual(gguf_model.cache_bytes(facts, 32768, sequences=2), per_token * (5 * 2560 + 32768))
        ignored = self.model("llama", 6, **self.heads(), **window)
        self.assertEqual(gguf_model.cache_bytes(ignored, 32768), per_token * 6 * 32768, "no rule: counted whole")

    def test_sliding_layers_with_their_own_head_size_and_shared_caches(self):
        facts = self.model(
            "gemma4",
            6,
            **self.heads(length=512),
            attention_key_length_swa=256,
            attention_value_length_swa=256,
            attention_sliding_window=512,
            attention_sliding_window_pattern=[True, True, False, True, False, True],
            attention_shared_kv_layers=2,
        )
        self.assertEqual(
            facts["cache"], [[1024, 1024, 512], [1024, 1024, 512], [2048, 2048, 0], [1024, 1024, 512], [0] * 3, [0] * 3]
        )
        mapped = self.model("m", 3, **self.heads(), attention_kv_source_map=[0, 0, 2])
        self.assertEqual([bool(layer[0]) for layer in mapped["cache"]], [True, False, True])

    def test_a_shape_the_file_does_not_give_is_not_guessed(self):
        for facts in (
            self.model("m", 4),
            self.model("m", 4, attention_head_count=8),
            self.model("m", 4, **self.heads(key_heads=[4, 4])),
            {},
        ):
            self.assertIsNone(gguf_model.cache_bytes(facts, 4096))
        without = self.model("mamba", 4, embedding_length=2048, attention_head_count=0)
        self.assertEqual(gguf_model.cache_bytes(without, 4096), 0, "a model without attention has no such cache")


class Files(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.folder, ignore_errors=True)

    def write(self, name, metadata, tensors):
        data = gguf_files.header(metadata, tensors) + b"\0" * gguf_files.data_size(tensors)
        (self.folder / name).write_bytes(data)
        return self.folder / name

    def parts(self):
        """A model in three files, as llama-gguf-split writes them: only the first says what the model is."""
        metadata = {"general.architecture": "m", "m.block_count": 3, "m.expert_count": 4}
        tensors = [
            [tensor("token_embd.weight", 256, 16)],
            [tensor("blk.0.attn_q.weight", 256, 16), tensor("blk.0.ffn_up_exps.weight", 256, 16, 4)],
            [tensor("blk.2.ffn_up_exps.weight", 256, 16, 4)],
        ]
        for number, own in enumerate(tensors):
            split = {"split.no": number, "split.count": 3, "split.tensors.count": 4}
            self.write(f"big-{number + 1:05d}-of-00003.gguf", dict(split, **(metadata if number == 0 else {})), own)
        return [item for own in tensors for item in own]

    def test_a_model_in_several_files(self):
        tensors = self.parts()
        for number in (1, 3):
            facts = gguf_model.read(self.folder / f"big-{number:05d}-of-00003.gguf")
            self.assertEqual((facts["tensors"], facts["missing_parts"], facts["missing_bytes"]), (4, 0, 0))
            self.assertEqual(facts["bytes"]["experts"], total(tensors, "_exps"))
            self.assertEqual(facts["bytes"]["dense"], total(tensors, "attn", "token"))
            self.assertEqual([experts > 0 for _dense, experts in facts["layer_bytes"]], [True, False, True])

    def test_a_part_that_is_not_there(self):
        self.parts()
        (self.folder / "big-00002-of-00003.gguf").unlink()
        facts = gguf_model.read(self.folder / "big-00001-of-00003.gguf")
        self.assertEqual((facts["missing_parts"], facts["tensors"]), (1, 2))
        (self.folder / "big-00001-of-00003.gguf").unlink()
        self.assertEqual(gguf_model.read(self.folder / "big-00003-of-00003.gguf"), {}, "nothing describes the model")

    def test_a_cut_download(self):
        path = self.write("cut.gguf", *dense_small())
        self.assertEqual(gguf_model.read(path)["missing_bytes"], 0)
        with open(path, "r+b") as handle:
            handle.truncate(path.stat().st_size - 100)
        self.assertEqual(gguf_model.read(path)["missing_bytes"], 100)

    def test_paths_that_are_not_a_model(self):
        (self.folder / "text.gguf").write_text("not a model", encoding="utf-8")
        for path in (self.folder, self.folder / "nothing.gguf", self.folder / "text.gguf", f"{self.folder}/a\0b.gguf"):
            self.assertEqual(gguf_model.read(path), {}, path)
        self.assertEqual(len(gguf_model.files_of("x-00001-of-99999.gguf")), 1, "an absurd count is one file")


def dense_small():
    metadata = {"general.architecture": "m", "m.block_count": 1}
    return metadata, [tensor("token_embd.weight", 256, 4), tensor("blk.0.attn_q.weight", 256, 4)]


class Hostile(unittest.TestCase):
    def read(self, data, size=None):
        started = time.process_time()
        facts = gguf_model.parse(io.BytesIO(data), len(data) if size is None else size)
        self.assertLess(time.process_time() - started, 2.0)
        self.assertIsInstance(facts, dict)
        return facts

    def test_cut_at_every_offset(self):
        """The start of a remote file: {} until the whole header is there, then the facts."""
        for metadata, tensors in (dense_small(), expert_model(layers=2)):
            data = gguf_files.header(metadata, tensors)
            size = len(data) + gguf_files.data_size(tensors)
            whole = self.read(data, size)
            self.assertTrue(whole)
            for cut in range(len(data) + 1):
                self.assertIn(self.read(data[:cut], size), ({}, whole))

    def test_random_damage(self):
        chance = random.Random(20261223)
        original = gguf_files.header(*expert_model(layers=2))
        for _ in range(3000):
            data = bytearray(original)
            for _ in range(chance.randint(1, 6)):
                data[chance.randrange(len(data))] = chance.choice((0, 1, 8, 9, 255, chance.randrange(256)))
            facts = self.read(bytes(data))
            gguf_model.cache_bytes(facts, 8192)

    def test_absurd_counts(self):
        start = b"GGUF" + struct.pack("<I", 3)
        for tensors, entries in ((2**63, 0), (gguf_model.MAX_TENSORS + 1, 0), (0, 2**63), (5, 0)):
            self.assertEqual(self.read(start + struct.pack("<QQ", tensors, entries)), {})
        entry = gguf_files.header({"general.architecture": "m"})[24:]
        begin = start + struct.pack("<QQ", 1, 1) + entry[: len(gguf_files.text("general.architecture")) + 4 + 9]
        name = gguf_files.text("t")
        for tail in (
            struct.pack("<I", 2**31),  # dimensions
            struct.pack("<IQQIQ", 2, 2**63, 2**63, Q4_K, 0),
            struct.pack("<IQIQ", 1, 256, Q4_K, 2**63),
        ):
            self.assertEqual(self.read(begin + name + tail), {})
        self.assertTrue(self.read(begin + name + struct.pack("<IQIQ", 1, 256, Q4_K, 0)), "the same one, sound")

    def test_values_of_the_wrong_kind(self):
        """Every key of a model, with every kind of value: a figure that makes no sense is left out."""
        metadata, tensors = expert_model(layers=2)
        for key in [*metadata, "general.type", "general.alignment", "split.count", "glm4moe.full_attention_interval"]:
            for value in (0, 2**40, 1.5, True, "text", [1.5], [True], [2**40] * 3, ["a"], [0] * 600):
                data = gguf_files.header(dict(metadata, **{key: value}), tensors)
                gguf_model.cache_bytes(self.read(data), 4096)

    def test_a_long_array_of_numbers_is_skipped(self):
        long = [0] * (gguf_header.MAX_KEPT + 1)
        facts = facts_of({"general.architecture": "m", "m.attention.head_count": long, "m.block_count": 2})
        self.assertEqual((facts["layers"], facts["cache"]), (2, None))


if __name__ == "__main__":
    unittest.main()
