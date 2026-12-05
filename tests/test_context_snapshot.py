"""P-6, the context of a turn is compiled once and identified (MEMORY-011, scenario S4-9, ADR 0013).

What is fixed here: every step of a turn starts with the same system message, even when the model writes a note during
the turn; the note is read from the next turn; the turn's events carry the identifier of its context (event `contexte`,
`context` in /api/v1), the same while nothing changes and another one when the memory changed.
"""

import unittest

import test_engine as T  # the fake engine, its temporary folders and a server (imported as a module: its tests do not run here)

A = T.A


def identifiers(events):
    return [e["id"] for e in events if e["type"] == "contexte"]


class Snapshot(unittest.TestCase):
    def setUp(self):
        T.RECUES.clear()
        memory = A.MEMORY / "MEMOIRE.md"
        saved = memory.read_text(encoding="utf-8") if memory.exists() else None
        self.addCleanup(lambda: memory.write_text(saved, encoding="utf-8") if saved is not None else None)

    def test_a_note_written_during_a_turn_applies_from_the_next_turn(self):
        events = T.chat(
            "Retiens le port",
            reponses=[
                [T.appel_outil("memoriser", note="Le port du serveur snapshot est 8777")],
                [{"content": "Noté."}],
            ],
        )
        systems = [body["messages"][0]["content"] for body in T.RECUES]
        self.assertEqual(len(systems), 2, "two steps: the tool, then the answer")
        self.assertEqual(systems[0], systems[1], "the same start at every step of the turn")
        self.assertNotIn("8777", systems[1], "the note waits for the next turn")
        first = identifiers(events)
        self.assertEqual(len(first), 1, "one context per turn")
        self.assertRegex(first[0], r"^[0-9a-f]{16}$")
        conversation = next(e["conversation"] for e in events if e["type"] == "debut")
        # the model's note is a proposal (ADR 0024): the person accepts it between the two turns
        (proposal,) = T.appel("GET", "/proposals")["proposals"]
        T.appel("POST", "/proposals/%s/accept" % proposal["id"], {})
        T.RECUES.clear()
        events = T.chat("Et le port ?", conversation=conversation, reponses=[[{"content": "8777"}]])
        self.assertIn("Le port du serveur snapshot est 8777", T.RECUES[0]["messages"][0]["content"])
        self.assertNotEqual(identifiers(events), first, "the memory changed: another context")

    def test_the_same_context_keeps_its_identifier(self):
        events = T.chat("Bonjour", reponses=[[{"content": "Bonjour."}]])
        conversation = next(e["conversation"] for e in events if e["type"] == "debut")
        again = T.chat("Encore", conversation=conversation, reponses=[[{"content": "Encore."}]])
        self.assertEqual(identifiers(events), identifiers(again), "nothing changed: the same context")


if __name__ == "__main__":
    unittest.main()
