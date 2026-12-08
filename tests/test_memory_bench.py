"""P-5, the memory benchmark (MEMORY-014): `tests/eval/memory_bench.py` on its fixed dataset, against its baseline.

What is fixed here: no score falls below `tests/eval/memory_baseline.json`, a project's notes never come out in another
project, and the benchmark measures what it claims (a search that returns nothing scores 0, a perfect one scores 1).

    LUTIN_MEMORY_BASELINE=write python -B tests/test_memory_bench.py    rewrites the baseline (on purpose only)
"""

import json
import os
import sys
import unittest
from pathlib import Path

import test_projects as P  # its temporary data folder with M-4 done (imported as a module: its tests do not run here)

sys.path.insert(0, str(Path(__file__).resolve().parent / "eval"))
import memory_bench  # noqa: E402


class Benchmark(P.Base):
    def test_no_score_falls_below_the_baseline(self):
        result = memory_bench.measure()
        print(
            "\nmemory benchmark: "
            + ", ".join(f"{name} {result[name]}" for name in (*memory_bench.METRICS, "leaks", "notes")),
            file=sys.stderr,
        )
        missed = [d["q"] for d in result["details"] if d.get("context_recall", 1) < 1]
        print("missed: " + " | ".join(missed), file=sys.stderr)
        if os.environ.get("LUTIN_MEMORY_BASELINE") == "write":
            memory_bench.BASELINE.write_text(
                json.dumps({name: result[name] for name in memory_bench.METRICS}, indent=1) + "\n", encoding="utf-8"
            )
        baseline = json.loads(memory_bench.BASELINE.read_text(encoding="utf-8"))
        for name in memory_bench.METRICS:
            self.assertGreaterEqual(result[name], baseline[name], name)
        self.assertEqual(result["leaks"], 0, "a project's notes stay in it")
        self.assertEqual(result["notes"], 300 + len(memory_bench.load()["notes"]))


class Bounds(P.Base):
    def test_nothing_found_scores_zero(self):
        result = memory_bench.measure(lambda q, project, k: [])
        self.assertEqual((result["context_recall"], result["context_precision"], result["mrr"]), (0.0, 0.0, 0.0))

    def test_the_needed_notes_score_one(self):
        from lutin import memory_store

        data = memory_bench.load()
        needs = {question["q"]: question["expected"] for question in data["questions"]}
        texts = {note["key"]: note["text"] for note in data["notes"]}

        def perfect(q, project, k):
            stored = {}
            for scope, owner in (("user", ""), ("project", "site"), ("project", "roman")):
                for memory in memory_store.listing(scope, owner):
                    stored[memory["text"]] = memory
            return [stored[texts[key]] for key in needs[q]]

        result = memory_bench.measure(perfect)
        self.assertEqual(
            (result["context_recall"], result["context_precision"], result["mrr"], result["leaks"]), (1.0, 1.0, 1.0, 0)
        )


if __name__ == "__main__":
    unittest.main()
