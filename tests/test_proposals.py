"""A-1, what Lutin learns goes through proposals the person validates (ADR 0024, LEARNING-001, MEMORY-007).

What is fixed here: with the default settings the model's note is a proposal and no memory is written; accept writes
it (edited first if the person wants), refuse writes nothing, undo forgets it; a kind switched to « automatic » is written
at once, listed as validated by « auto » and undoable; a secret never becomes a proposal; a proposal never targets
Lutin's code or settings; a note the person writes on the page is not a proposal; before M-6 the note is written as in
1.x; a proposal decided once is not decided again.
"""

import random
import string
import unittest
from unittest import mock

import test_projects as P  # its temporary data folder with every migration done (imported as a module: its tests do not run here)

from lutin import core, memory_store, proposals, storage  # noqa: E402

A = P.A
# shaped like a key, drawn when the test runs: no key-like text in the repository (gitleaks reads it)
KEY = "".join(("gh", "p_", "".join(random.Random(6).choice(string.ascii_letters + string.digits) for _ in range(36))))


def texts(scope="user", project=""):
    return [m["text"] for m in memory_store.listing(scope, project)]


class Cycle(P.Base):
    def test_the_models_note_is_a_proposal_and_writes_nothing(self):
        answer = storage.add_note("Le serveur écoute sur le port 8777", author="model", source="0000000a")
        self.assertIn("Proposé", answer)
        self.assertEqual(texts(), [], "no memory before a validation")
        (proposal,) = proposals.listing()
        self.assertEqual((proposal["kind"], proposal["change"]["text"]), ("fact", "Le serveur écoute sur le port 8777"))
        self.assertEqual(proposal["evidence"], {"conversation": "0000000a"})

    def test_accept_refuse_and_undo(self):
        first = proposals.propose("fact", {"scope": "user"}, {"text": "Les tests lents sont à part"})
        second = proposals.propose("preference", {"scope": "user"}, {"text": "Répondre en trois phrases"})
        accepted = proposals.accept(first["id"])
        self.assertEqual((accepted["status"], accepted["decided_by"]), ("validated", "user"))
        self.assertEqual(texts(), ["Les tests lents sont à part"])
        memory = memory_store.get(accepted["result"]["memory"])
        self.assertEqual(
            (memory["kind"], memory_store.history(memory["id"])[0]["source"]), ("fact", "proposal:" + first["id"])
        )
        self.assertEqual(proposals.refuse(second["id"])["status"], "refused")
        self.assertEqual(texts(), ["Les tests lents sont à part"], "a refusal writes nothing")
        self.assertEqual(proposals.undo(first["id"])["status"], "undone")
        self.assertEqual(texts(), [], "undone: the memory is forgotten")
        self.assertEqual(memory_store.get(memory["id"])["status"], "deleted", "its history stays")

    def test_the_person_may_edit_before_accepting(self):
        proposal = proposals.propose("fact", {"scope": "user"}, {"text": "Le port est 8777"})
        proposals.accept(proposal["id"], text="Le port du serveur de développement est 8777")
        self.assertEqual(texts(), ["Le port du serveur de développement est 8777"])
        other = proposals.propose("fact", {"scope": "user"}, {"text": "Le jeton"})
        with self.assertRaises(ValueError):
            proposals.accept(other["id"], text="Le jeton est " + KEY)
        self.assertEqual(proposals.get(other["id"])["status"], "proposed", "a refused edit decides nothing")

    def test_a_project_note_becomes_a_project_proposal(self):
        self.add_site()
        storage.add_note("Le site se publie avec Hugo", author="model", source="test", project="site")
        (proposal,) = proposals.listing()
        proposals.accept(proposal["id"])
        self.assertEqual((texts(), texts("project", "site")), ([], ["Le site se publie avec Hugo"]))

    def test_a_decided_proposal_is_not_decided_again(self):
        proposal = proposals.propose("fact", {"scope": "user"}, {"text": "Une note"})
        proposals.refuse(proposal["id"])
        for decide in (proposals.accept, proposals.refuse, proposals.undo):
            with self.assertRaises(ValueError, msg=decide.__name__):
                decide(proposal["id"])
        with self.assertRaises(LookupError):
            proposals.accept("nowhere")


class Rules(P.Base):
    def test_an_automatic_kind_is_written_at_once_and_stays_undoable(self):
        A.save_settings({"apprentissage_auto": ["fact"]})
        self.addCleanup(A.save_settings, {"apprentissage_auto": []})
        answer = storage.add_note("Le chat s'appelle Moustache", author="model", source="test")
        self.assertIn("Noté", answer)
        self.assertEqual(texts(), ["Le chat s'appelle Moustache"])
        (done,) = proposals.listing("validated")
        self.assertEqual(done["decided_by"], "auto", "listed, with who decided")
        proposals.undo(done["id"])
        self.assertEqual(texts(), [])
        preference = proposals.propose("preference", {"scope": "user"}, {"text": "Tutoiement"})
        self.assertEqual(preference["status"], "proposed", "only the kinds chosen are automatic")

    def test_a_secret_never_becomes_a_proposal(self):
        with self.assertRaises(core.ToolError):
            storage.add_note("Le jeton GitHub est " + KEY, author="model", source="test")
        with self.assertRaises(ValueError):
            proposals.propose("fact", {"scope": "user"}, {"text": "jeton " + KEY})
        self.assertEqual(proposals.listing(), [])

    def test_a_proposal_never_targets_lutin_itself(self):
        for target in ({"path": "src/lutin/security.py"}, {"path": "C:\\data\\config.json"}):
            with self.assertRaises(ValueError, msg=target):
                proposals.propose("fact", target, {"text": "x"})
        for kind in ("approval_rule", "setting"):
            with self.assertRaises(ValueError, msg=kind):
                proposals.propose(kind, {"scope": "user"}, {"text": "x"})
        self.assertEqual(proposals.listing(), [])

    def test_the_persons_own_note_is_not_a_proposal(self):
        storage.add_note("Écrite à la main", author="user", source="page")
        self.assertEqual((texts(), proposals.listing()), (["Écrite à la main"], []))

    def test_before_m6_the_note_is_written_as_in_1x(self):
        with mock.patch.object(proposals, "ready", lambda: False):
            storage.add_note("Écrite par le modèle", author="model", source="test")
        self.assertEqual(texts(), ["Écrite par le modèle"])


if __name__ == "__main__":
    unittest.main()
