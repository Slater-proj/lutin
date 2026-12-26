"""How much of a remote model works for each word (lutin.expert_share): read in the first kilobytes of its file, so that
a model with experts is not called too big, and hidden, on its size alone.

Hermetic: a fictitious machine, headers built here, and a registry that is a function."""

import json
import unittest
from unittest import mock

import gguf_files
import test_fit_assistant as F  # its fictitious machine and its helpers (imported as a module: its tests do not run here)

from lutin import engines, expert_share, fit_assistant, lmstudio_catalog, managed_models, updates

setUpModule = F.setUpModule
LLAMACPP, LMSTUDIO = engines.ENGINES["llamacpp"], engines.ENGINES["lmstudio"]


def head(experts=128, used=4, layers=36, before=(), words=20000):
    """The start of a file as the site gives it: the shape, then the words of the tokenizer, cut in the middle of them."""
    shape = {
        "general.architecture": "newmoe",
        "newmoe.block_count": layers,
        "newmoe.context_length": 262144,
        "newmoe.embedding_length": 4096,
        "newmoe.attention.head_count": 32,
        "newmoe.attention.head_count_kv": 4,
    }
    if experts:
        shape.update({"newmoe.expert_count": experts, "newmoe.expert_used_count": used})
    whole = gguf_files.header(
        dict(before, **shape, **{"tokenizer.ggml.tokens": [f"word{number}" for number in range(words)]})
    )
    return whole[: expert_share.HEAD]


class Share(F.Known):
    def setUp(self):
        super().setUp()
        expert_share._known.clear()
        self.asked = []

    def site(self, body, status=206):
        def get(address, headers, timeout, taille_max=0):
            self.asked.append((address, headers.get("Range")))
            if "/manifests/" in address:
                layer = {"mediaType": "application/vnd.ollama.image.model", "digest": "sha256:" + "a" * 64}
                return 200, {}, json.dumps({"layers": [layer]}).encode()
            return status, {}, body

        return get

    def judge(self, gb, **more):
        return fit_assistant.verdict(LLAMACPP, gb * 1e9, profile=F.model_fit.ready_profile(), **more)

    def test_the_first_kilobytes_say_the_share_at_work(self):
        entry = expert_share.of(LLAMACPP, "owner/repo", "a.gguf", self.site(head()))
        self.assertEqual((entry["couches"], entry["experts"], entry["ctx_max"]), (36, (128, 4), 262144))
        self.assertAlmostEqual(entry["actifs_b"] / entry["params_b"], 0.07, places=2)
        self.assertEqual(self.asked, [("https://huggingface.co/owner/repo/resolve/main/a.gguf", "bytes=0-65535")])
        expert_share.of(LLAMACPP, "owner/repo", "a.gguf", self.site(head()))
        self.assertEqual(len(self.asked), 1, "remembered")

    def test_a_dense_model_is_said_dense(self):
        entry = expert_share.of(LLAMACPP, "owner/repo", "a.gguf", self.site(head(experts=0)))
        self.assertEqual(entry["actifs_b"], entry["params_b"])
        self.assertNotIn("experts", entry)

    def test_what_cannot_be_read_says_nothing_and_never_fails(self):
        def silent(*_args, **_more):
            raise OSError("no answer")

        for name, site in {
            "silent": silent,
            "whole file": self.site(head(), status=200),
            "not a GGUF": self.site(b"<html>" * 100),
            "cut too short": self.site(head()[:60]),
            "empty": self.site(b""),
        }.items():
            with self.subTest(name):
                self.assertEqual(expert_share.of(LLAMACPP, "owner/repo", name + ".gguf", site), {})

    def test_offline_nothing_is_asked(self):
        with mock.patch.object(F.offline, "is_active", lambda *a: True):
            self.assertEqual(expert_share.of(LLAMACPP, "owner/repo", "a.gguf", self.site(head())), {})
        self.assertEqual(self.asked, [])

    def test_a_model_with_experts_of_the_library_is_no_longer_too_big(self):
        """31 GB for a card of 12 GB and 32 GB of memory: too big or too slow when dense, at ease with 7 % at work."""
        models = [{"nom": "newmoe", "tailles": ["60b"], "go": {"60b": 31.0}}]
        alone = self.judge(31.0)
        self.assertIn(alone["niveau"], expert_share.UNSURE)
        with mock.patch.object(updates, "http_get", self.site(head())):
            found = expert_share.judged(LLAMACPP, models, self.judge)[0]["evaluations"]["60b"]
        self.assertEqual((found["niveau"], found["go"]), ("bien", 31.0))
        self.assertGreater(found["placement"]["speed"][0], 5)

    def test_a_dense_one_keeps_its_verdict_and_a_hopeless_one_is_not_asked(self):
        models = [{"nom": "dense", "tailles": ["60b"], "go": {"60b": 31.0}}]
        with mock.patch.object(updates, "http_get", self.site(head(experts=0))):
            found = expert_share.judged(LLAMACPP, models, self.judge)[0]["evaluations"]["60b"]
        self.assertIn(found["niveau"], expert_share.UNSURE)
        self.asked.clear()
        models = [
            {"nom": "giant", "tailles": ["2000b"], "go": {"2000b": 1200.0}},
            {"nom": "small", "tailles": ["4b"], "go": {"4b": 2.5}},
        ]
        with mock.patch.object(updates, "http_get", self.site(head())):
            expert_share.judged(LLAMACPP, models, self.judge)
        self.assertEqual(self.asked, [], "neither the one nothing can save, nor the one that fits anyway")

    def test_one_file_is_read_for_a_repository_and_none_when_the_name_says_it(self):
        with mock.patch.object(updates, "http_get", self.site(head())):
            entry = expert_share.lightest(LLAMACPP, "owner/New-Large-GGUF", ["q2.gguf", "q4.gguf"])
            self.assertEqual(entry["experts"], (128, 4))
            self.assertEqual(len(self.asked), 1)
            self.assertIsNone(expert_share.lightest(LLAMACPP, "owner/New-60B-A4B-GGUF", ["q2.gguf"]))
            self.assertIsNone(expert_share.lightest(LLAMACPP, "owner/empty", []))
        self.assertEqual(len(self.asked), 1)

    def test_lm_studio_judges_its_precisions_with_the_share_at_work(self):
        listing = [{"type": "file", "path": "New-Large-Q4_K_M.gguf", "size": 31 * 10**9}]
        with mock.patch.object(lmstudio_catalog.base, "_json", lambda *a: listing):
            found = lmstudio_catalog.quantizations("owner/New-Large-GGUF")
        judge = managed_models._judge("lmstudio")
        self.assertIn(judge(found[0]["go"])["niveau"], expert_share.UNSURE)
        with mock.patch.object(updates, "http_get", self.site(head())):
            more = managed_models._beyond_size("lmstudio", LMSTUDIO, "owner/New-Large-GGUF", found)
        self.assertEqual(judge(found[0]["go"], **more)["niveau"], "bien")
        self.assertEqual(
            managed_models._beyond_size("exllamav3", None, "owner/x", found), {}, "it runs on the card alone"
        )


if __name__ == "__main__":
    unittest.main()
