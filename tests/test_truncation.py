"""Nothing is cut silently: CONTEXTE.md and MEMOIRE.md too long, old tool results shortened, context errors recognised precisely."""

import os
import tempfile
import unittest
from pathlib import Path

import context  # noqa: F401

_TEMP = Path(tempfile.mkdtemp(prefix="lutin-coupures-"))
for key, value in {
    "LUTIN_RACINE": str(_TEMP / "projet"),
    "LUTIN_DONNEES": str(_TEMP / "donnees"),
    "LUTIN_MEMOIRE": str(_TEMP / "memoire"),
    "LUTIN_SANS_DEMARRAGE": "1",
}.items():
    os.environ.setdefault(key, value)
(_TEMP / "projet").mkdir(exist_ok=True)

from lutin import core as A  # noqa: E402  (before dialogue: they import each other)
from lutin import agent  # noqa: E402


class Truncations(unittest.TestCase):
    def setUp(self):
        A.CUTS.clear()

    def test_too_long_context_is_cut_with_a_marker_and_reported(self):
        short = "# Projet\n" + "x" * 100
        self.assertEqual(A.bound_context(short), short)
        self.assertEqual(A.CUTS, {})
        long = "# Projet\n" + "y" * (A.CONTEXT_LIMIT + 500)
        read = A.bound_context(long)
        self.assertTrue(read.startswith("# Projet\n" + "y" * 100))
        self.assertIn("CONTEXTE.md coupé", read)
        self.assertIn("non relus", read)
        self.assertIn(str(len(long) - A.CONTEXT_LIMIT), read, "le marqueur dit combien manque")
        self.assertEqual(A.CUTS["CONTEXTE.md"], (len(long), A.CONTEXT_LIMIT))
        A.bound_context(short)
        self.assertEqual(A.CUTS, {}, "la mention disparaît quand le fichier tient de nouveau")

    def test_what_was_thought_goes_back_within_the_turn_only_and_leaves_first(self):
        step = {"role": "assistant", "content": "", "tool_calls": [{"function": {"name": "lire", "arguments": {}}}]}
        msgs = [
            {"role": "user", "content": "Before"},
            dict(step, reflexion="An earlier turn."),
            {"role": "tool", "content": "x"},
            {"role": "assistant", "content": "Done."},
            {"role": "user", "content": "Now"},
            dict(step, reflexion="I decide " + "x" * 9000 + " the ball."),
            {"role": "tool", "content": "x"},
        ]
        given = agent.context.with_thoughts(msgs)
        self.assertEqual([i for i, m in enumerate(given) if m.get("thinking")], [5])
        self.assertTrue(given[5]["thinking"].endswith(" the ball."))
        self.assertLessEqual(len(given[5]["thinking"]), agent.context.THOUGHT_MAX)
        self.assertNotIn("thinking", msgs[5], "the stored conversation is left as it is")
        roomy = agent.adjust_context([dict(m) for m in given], 100_000, 1.0, [])
        self.assertIn("the ball.", str(roomy))
        self.assertNotIn("An earlier turn.", str(roomy))
        tight = agent.adjust_context([dict(m) for m in given], 1500, 1.0, [])
        self.assertNotIn("the ball.", str(tight))
        self.assertIn("Now", str(tight))

    def test_long_memory_says_what_is_not_reread_within_budget(self):
        long = (
            "# Mémoire\n\n## Décisions\n- FIXE\n"
            + A.NOTES_MARKER
            + "\n"
            + "".join("- note %03d %s\n" % (i, "x" * 60) for i in range(200))
        )
        read = A.memory_text(long)
        self.assertLessEqual(len(read), 6000)
        self.assertIn("FIXE", read)
        self.assertIn("note 199", read)
        self.assertIn("plus anciens non relus", read)
        self.assertIn("MEMOIRE.md", A.CUTS)
        no_section = "début\n" + "z" * 7000
        read = A.memory_text(no_section)
        self.assertLessEqual(len(read), 6000)
        self.assertIn("plus anciens non relus", read)
        A.CUTS.clear()
        self.assertEqual(A.memory_text("court sans section"), "court sans section")
        self.assertEqual(A.CUTS, {})

    def test_old_shortened_tool_results_are_counted(self):
        msgs = [{"role": "system", "content": "s"}, {"role": "user", "content": "lis tout"}]
        for i in range(6):
            msgs += [
                {
                    "role": "assistant",
                    "content": "",
                    "tool_calls": [{"function": {"name": "lire", "arguments": {"chemin": "f%d" % i}}}],
                },
                {"role": "tool", "tool_name": "lire", "content": ("page %d " % i) * 400},
            ]
        report = {}
        out = agent.adjust_context(msgs, 3000, 1.0, [], report)
        self.assertGreater(report["raccourcis"] + report["retires"] + report["tronques"], 0, "il a fallu réduire")
        self.assertTrue(any("raccourci" in m.get("content", "") for m in out) or report["retires"] > 0)
        report = {}
        agent.adjust_context(msgs[:4], 100_000, 1.0, [], report)
        self.assertEqual(sum(report.values()), 0, "rien à réduire : rien n'est dit")

    def test_the_reduction_is_said_once_in_a_conversation(self):
        """Maintainer's report (2026-12-31): « this message comes back at every request »."""
        said, conv = [], A.conv_new()
        report = {"raccourcis": 2, "retires": 1, "tronques": 0, "tours": 0}
        nothing = dict.fromkeys(report, 0)
        agent.announce_reduction(nothing, said.append, {"conv": conv}, 8192)
        self.assertEqual(said, [], "rien de réduit : rien de dit")
        agent.announce_reduction(report, said.append, {"conv": conv}, 8192)
        self.assertEqual(len(said), 1)
        self.assertIn("8192", said[0]["texte"])
        self.assertIn("2 anciens résultats", said[0]["texte"])
        agent.announce_reduction(dict(report, tours=40), said.append, {"conv": conv}, 8192)
        A.conv_write(conv)
        self.addCleanup(A.conv_delete, conv["id"])
        agent.TOLD["reduction"].clear()  # Lutin was started again
        agent.announce_reduction(dict(report, tours=60), said.append, {"conv": A.conv_read(conv["id"])}, 8192)
        self.assertEqual(len(said), 1, "however much it grows, and after a restart")
        agent.announce_reduction(report, said.append, {"conv": {"id": "another"}}, 8192)
        self.assertEqual(len(said), 2, "another conversation has not been told")

    def test_ollama_repetition_loop_is_recognised(self):
        """ "prediction aborted, token repeat limit reached": the model repeats itself and Ollama cuts it. It is neither a crash nor a full context."""
        self.assertTrue(agent.RE_REPETITION.search("prediction aborted, token repeat limit reached"))
        self.assertFalse(agent.RE_REPETITION.search("the request exceeds the available context size"))

    def test_context_errors_are_recognised_by_precise_expressions(self):
        for genuine in (
            "the request exceeds the available context size",
            "prompt is too long: 9000 tokens",
            "no query found for input",
            "input is too large for n_ctx",
            "maximum context length is 4096",
        ):
            self.assertTrue(agent.RE_CONTEXT.search(genuine), genuine)
        for other in (
            "Unable to generate parser for this template",
            "unknown option prompt_format",
            "model prompt template invalid",
            "context deadline exceeded while loading",
            "invalid value for parameter",
        ):
            self.assertFalse(agent.RE_CONTEXT.search(other), other)


if __name__ == "__main__":
    unittest.main()
