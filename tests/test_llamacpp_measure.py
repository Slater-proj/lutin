"""tools/llamacpp_measure.py (V2 E-5): each llama.cpp option is measured against the plain run and judged by its threshold;
what cannot be played is « non mesuré ». Against the fake llama-server (tests/fixtures/fake_llama_server.py), whose speeds
depend on the options: the tool's logic is tested here, the real measures are taken on a real machine."""

import importlib.util
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
FAKE = [sys.executable, str(HERE / "fixtures" / "fake_llama_server.py")]
spec = importlib.util.spec_from_file_location("llamacpp_measure", HERE.parent / "tools" / "llamacpp_measure.py")
tool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tool)


class Measure(unittest.TestCase):
    def setUp(self):
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder, True)
        self.model = folder / "model.gguf"
        self.model.write_bytes(b"x")
        for name in ("LUTIN_FAUX_DRAFT_SPEED", "LUTIN_FAUX_DRAFT_TEXT", "LUTIN_FAUX_MOE_ONLY", "LUTIN_FAUX_SPEC_HELP"):
            self.addCleanup(os.environ.pop, name, None)

    def test_every_option_is_judged_by_its_threshold(self):
        results = tool.measure(FAKE, self.model, draft=self.model, moe=8)
        self.assertEqual(results["plain"]["verdict"], "reference")
        self.assertEqual((results["draft"]["verdict"], results["draft"]["speedup"]), ("keep", 2.5))
        self.assertTrue(results["draft"]["same_text"])
        self.assertEqual((results["kv_q8"]["verdict"], results["kv_q8"]["ratio"]), ("keep", 0.95))
        self.assertEqual(results["moe"]["verdict"], "drop", "slower than the plain run that started")
        self.assertEqual(results["slot"]["verdict"], "keep")
        self.assertEqual((results["slot"]["cold_ms"], results["slot"]["restored_ms"]), (1000.0, 100.0))

    def test_a_draft_that_does_not_speed_up_enough_is_dropped(self):
        os.environ["LUTIN_FAUX_DRAFT_SPEED"] = "1.1"
        self.assertEqual(tool.measure(FAKE, self.model, draft=self.model)["draft"]["verdict"], "drop")

    def test_a_draft_that_changes_the_text_is_dropped_however_fast(self):
        os.environ["LUTIN_FAUX_DRAFT_TEXT"] = "another answer"
        result = tool.measure(FAKE, self.model, draft=self.model)["draft"]
        self.assertEqual((result["verdict"], result["same_text"], result["speedup"]), ("drop", False, 2.5))

    def test_moe_offload_is_kept_where_the_plain_run_does_not_start(self):
        os.environ["LUTIN_FAUX_MOE_ONLY"] = "1"
        results = tool.measure(FAKE, self.model, draft=self.model, moe=8)
        self.assertEqual(results["plain"]["verdict"], "did not start")
        self.assertEqual((results["moe"]["verdict"], results["moe"]["plain_started"]), ("keep", False))
        for option in ("draft", "kv_q8", "slot"):
            self.assertEqual(results[option]["verdict"], tool.NOT_MEASURED, option)

    def test_what_is_not_given_is_not_measured(self):
        results = tool.measure(FAKE, self.model)
        self.assertEqual(results["draft"]["verdict"], tool.NOT_MEASURED)
        self.assertEqual(results["moe"]["verdict"], tool.NOT_MEASURED)

    def test_pinning_the_conversation_to_a_slot_is_judged_on_what_the_next_turn_reuses(self):
        """The fake server gives a side request the conversation's slot unless slots are named: the measure must see it."""
        result = tool.measure(FAKE, self.model)["prefix"]
        self.assertEqual(result["verdict"], "keep", result)
        self.assertLess(
            result["reused_unpinned"], 0.1, "the side request took the slot: the conversation is read again"
        )
        self.assertGreater(result["reused_pinned"], 0.9, "pinned: the next turn takes its start from the cache")
        base = ["-m", str(self.model), "-c", "8192", "-ngl", "99"]
        with tool.Server(FAKE, [*base, "--parallel", "2"]) as server:
            total, reused = tool.prefix_run(server, pinned=True)
        self.assertGreater(total, len(tool.SYSTEM), "the whole first prompt is counted")
        self.assertGreater(reused, len(tool.SYSTEM))

    def test_ngram_speculation_takes_the_values_the_server_lists_and_keeps_the_fastest(self):
        self.assertEqual(tool.spec_types(FAKE), ["ngram-cache", "ngram-simple", "ngram-mod"])
        result = tool.measure(FAKE, self.model)["ngram"]
        self.assertEqual(
            (result["verdict"], result["type"], result["speedup"], result["same_text"]),
            ("keep", "ngram-mod", 1.6, True),
        )

    def test_ngram_speculation_is_not_measured_on_a_server_that_does_not_know_it(self):
        os.environ["LUTIN_FAUX_SPEC_HELP"] = "--draft-max N  tokens to draft"
        self.assertEqual(tool.spec_types(FAKE), [])
        self.assertEqual(tool.measure(FAKE, self.model)["ngram"]["verdict"], tool.NOT_MEASURED)

    def test_a_small_gain_of_ngram_speculation_is_dropped(self):
        os.environ["LUTIN_FAUX_SPEC_HELP"] = "--spec-type [none|ngram-simple]"
        result = tool.measure(FAKE, self.model)["ngram"]
        self.assertEqual((result["verdict"], result["type"], result["speedup"]), ("drop", "ngram-simple", 1.1))

    def test_the_server_listens_on_this_machine_only_and_stops(self):
        with tool.Server(FAKE, ["-m", str(self.model)]) as server:
            self.assertTrue(server.started)
            self.assertIn("127.0.0.1", server.proc.args)
        self.assertIsNotNone(server.proc.poll(), "stopped on exit")


if __name__ == "__main__":
    unittest.main()
