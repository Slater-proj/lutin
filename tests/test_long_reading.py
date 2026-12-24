"""A long document read by the model of this machine, part after part, before a request to an online model (roadmap D.2, after
Minions): only passages that stand in the document are kept, the person sees them, and the document never leaves."""

import threading
import time
import unittest
from unittest import mock

import test_brief as B  # its conversation, its fake engine and its fake provider (imported as a module: its tests do not run here)

from lutin import attachments  # noqa: E402
from lutin.agent import long_reading  # noqa: E402

A, T, U, api = B.A, B.T, B.U, B.api


def document(lines=900):
    return "\n".join(
        f"Article {n} : la règle numéro {n} s'applique aux dossiers ordinaires du service." for n in range(1, lines)
    )


FACT = "Le délai de recours est de quarante-deux jours après la notification."


class Pure(unittest.TestCase):
    def test_the_parts_cover_the_whole_document_and_know_their_line(self):
        text = document()
        made = long_reading.parts([("a.txt", text)])
        self.assertGreater(len(made), 5)
        lines = text.split("\n")
        for part in made:
            self.assertLessEqual(len(part["text"]), long_reading.PART)
            self.assertTrue(part["text"].startswith(lines[part["line"] - 1]), "a part begins at the line it says")
        joined = "\n".join(part["text"] for part in made)
        self.assertEqual([line for line in lines if line not in joined], [], "no line is lost between two parts")
        flat = long_reading.parts([("b.txt", "x" * 30000)])
        self.assertEqual(sum(len(p["text"]) for p in flat), 30000, "a text without lines is read too, and it ends")

    def test_only_what_stands_in_the_document_is_kept(self):
        part = {
            "name": "a.txt",
            "line": 10,
            "text": "Titre\n\nLe délai   de recours est\nde 42 jours.\nAutre ligne ici.",
        }
        said = "> Le délai de recours est de 42 jours.\n- « Autre ligne ici. »\n> Le délai est de 30 jours.\nRIEN\n> ok"
        self.assertEqual(
            long_reading.exact(said, part),
            [(12, "Le délai   de recours est\nde 42 jours."), (14, "Autre ligne ici.")],
        )

    def test_a_huge_document_is_read_where_it_is_closest_to_the_request(self):
        every = [{"name": "a", "line": i, "text": f"partie ordinaire {i}"} for i in range(500)]
        every[321]["text"] += " le tarif douanier du cacao"
        kept = long_reading.chosen(every, "Quel est le tarif douanier du cacao ?")
        self.assertEqual(len(kept), long_reading.MOST_PARTS)
        self.assertIn(every[321], kept)
        self.assertEqual([p["line"] for p in kept], sorted(p["line"] for p in kept))

    def test_too_many_passages_keep_the_closest_ones_in_order(self):
        many = [{"name": "a", "line": i, "text": f"phrase {i} " + "x" * 500} for i in range(60)]
        many[40]["text"] += " recours"
        kept = long_reading._fitting(many, "délai de recours")
        self.assertLess(len(kept), 60)
        self.assertIn(many[40], kept)
        self.assertLessEqual(sum(len(p["text"]) for p in kept), long_reading.EXTRACTS)


class Reading(B.Brief):
    """With a real server: the fake engine reads, the fake provider must receive nothing of the document."""

    def setUp(self):
        super().setUp()
        self.addCleanup(long_reading._close)
        text = document()
        self.text = text[:40000] + "\n" + FACT + "\n" + text[40000:]
        self.turn("Je l'ai lu.", message="Quel est le délai de recours ?")
        conversation = A.conv_read(self.id)
        ident, name, _size = attachments.save(self.text.encode("utf-8"), "reglement.txt")
        next(m for m in conversation["messages"] if m["role"] == "user")["pieces"] = [{"id": ident, "nom": name}]
        A.conv_write(conversation)
        self.asked = []

    def chat(self, r, function, body, timeout):
        asked = body["messages"][-1]["content"]
        self.asked.append(asked)
        if "<document>" not in asked:
            return {"message": {"content": "## But\nTrouver le délai."}}
        if FACT in asked:
            return {"message": {"content": f"> {FACT}\n> Le délai est de dix jours."}}
        return {"message": {"content": "RIEN"}}

    def finished(self, seconds=20):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            status, answer = api("GET", self.path + "/brief")[:2]
            if status != 200 or "brief" in answer:
                return status, answer
            time.sleep(0.05)
        raise AssertionError("the reading did not end")

    def test_the_document_is_read_whole_and_only_exact_passages_are_in_the_brief(self):
        with (
            mock.patch.object(long_reading, "side_chat", self.chat),
            mock.patch.object(B.brief, "side_chat", self.chat),
        ):
            status, answer = api("POST", self.path + "/brief", {})[:2]
            self.assertEqual((status, set(answer["reading"])), (202, {"done", "total"}))
            status, answer = self.finished()
        self.assertEqual(status, 200)
        self.assertEqual(answer["document"]["read"], answer["document"]["total"], "every part was read")
        self.assertEqual(answer["document"]["passages"], 1)
        self.assertIn("## But\nTrouver le délai.", answer["brief"])
        self.assertIn(f"> {FACT}\n— reglement.txt, ligne ", answer["brief"])
        self.assertNotIn("dix jours", answer["brief"], "what the model made up is thrown away")
        self.assertLessEqual(len(answer["brief"]), B.brief.LIMIT)
        self.assertNotIn("Article 5 :", self.asked[-1], "the writer reads the passages, not the start of the file")
        self.assertEqual(B.Provider.received, [], "nothing leaves")
        self.assertEqual(api("GET", self.path + "/brief")[0], 404, "given once")

    def test_closing_the_card_stops_the_reading(self):
        began, gate = threading.Event(), threading.Event()
        self.addCleanup(gate.set)

        def slow(*asked):
            began.set()
            gate.wait(5)
            return self.chat(*asked)

        with mock.patch.object(long_reading, "side_chat", slow):
            api("POST", self.path + "/brief", {})
            self.assertTrue(began.wait(5))
            self.assertEqual(api("DELETE", self.path + "/brief")[0], 200)
            gate.set()
            time.sleep(0.3)
        self.assertEqual(len(self.asked), 1, "the part under way was the last one")
        self.assertEqual(api("GET", self.path + "/brief")[0], 404)

    def test_an_engine_that_does_not_answer_is_said(self):
        with mock.patch.object(long_reading, "side_chat", side_effect=OSError("stopped")):
            api("POST", self.path + "/brief", {})
            status, answer = self.finished()
        self.assertEqual((status, answer["error"]["code"]), (502, "engine_failed"))


# The tests of the parent class are run by its own file.
for _name in [name for name in dir(B.Brief) if name.startswith("test_")]:
    setattr(Reading, _name, None)


if __name__ == "__main__":
    unittest.main()
