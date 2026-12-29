"""A model's reasoning left in its text (<think>…</think>) is returned apart, whatever the way the stream is cut; an ordinary
text is never touched."""

import random
import unittest

import context  # noqa: F401
from lutin import thinking

GROUPED = True  # runs with other files in one process: group_runner.py (ADR 0014, stage 5)


def split_chunks(text, size):
    return [text[i : i + size] for i in range(0, len(text), size)]


def read_all(chunks):
    splitter, out = thinking.Splitter(), []
    for m in chunks:
        out += splitter.alimenter(m)
    out += splitter.fin()
    thought = "".join(t for g, t in out if g == "pensee")
    text = "".join(t for g, t in out if g == "texte")
    return thought, text


class Stream(unittest.TestCase):
    TEXT = "<think>Je dois d'abord regarder le fichier.\nPuis répondre.</think>\n\nVoici la réponse : **bonjour**."

    def test_reasoning_and_answer_are_separated_for_every_cut(self):
        for size in (1, 2, 3, 5, 7, 11, 1000):
            thought, text = read_all(split_chunks(self.TEXT, size))
            self.assertEqual(thought, "Je dois d'abord regarder le fichier.\nPuis répondre.", size)
            self.assertEqual(text, "Voici la réponse : **bonjour**.", size)

    def test_a_random_cut_changes_nothing(self):
        rng = random.Random(7)
        for _ in range(200):
            chunks, i = [], 0
            while i < len(self.TEXT):
                n = rng.randint(1, 9)
                chunks.append(self.TEXT[i : i + n])
                i += n
            self.assertEqual(
                read_all(chunks),
                ("Je dois d'abord regarder le fichier.\nPuis répondre.", "Voici la réponse : **bonjour**."),
            )

    def test_case_and_the_other_tags_are_recognised(self):
        self.assertEqual(read_all(["<THINK>a</Think>b"]), ("a", "b"))
        self.assertEqual(read_all(["<thinking>a</thinking>b"]), ("a", "b"))
        self.assertEqual(
            read_all(["  \n<reasoning>a</reasoning>b"]), ("a", "b"), "des espaces avant la balise ne la cachent pas"
        )

    def test_a_model_that_thinks_several_times_leaves_no_mark_in_its_answer(self):
        text = "[/THINK][THINK]One.[/THINK]\n[THINK]Two.[/THINK]Here it is.[THINK]Three.[/THINK] Done."
        for size in (1, 2, 3, 5, 8, 1000):
            thought, answer = read_all(split_chunks(text, size))
            self.assertEqual(answer, "Here it is. Done.", size)
            self.assertEqual([p for p in ("One.", "Two.", "Three.") if p in thought], ["One.", "Two.", "Three."], size)

    def test_the_marks_in_a_piece_of_code_are_left_alone(self):
        for text in ("Mistral writes `[THINK]` first.", "```\n[THINK]x[/THINK]\n```", "A <think> in a sentence."):
            for size in (1, 4, 1000):
                self.assertEqual(read_all(split_chunks(text, size)), ("", text), size)

    def test_an_answer_stored_with_the_marks_is_read_without_them(self):
        stored = {"role": "assistant", "content": "[/THINK][THINK]Later.[/THINK]Yes.", "reflexion": "First."}
        self.assertEqual(
            thinking.cleaned(stored), {"role": "assistant", "content": "Yes.", "reflexion": "First.\n\nLater."}
        )
        self.assertIn("[THINK]", stored["content"], "the conversation of the person is not rewritten")
        for same in ({"role": "user", "content": "[THINK]x[/THINK]"}, {"role": "assistant", "content": "I think so."}):
            self.assertIs(thinking.cleaned(same), same)

    def test_a_text_without_tag_passes_through_with_no_useless_wait(self):
        splitter = thinking.Splitter()
        self.assertEqual(splitter.alimenter("Bonjour, "), [("texte", "Bonjour, ")])
        self.assertEqual(
            splitter.alimenter("<think> au milieu, ce n'est pas une réflexion"),
            [("texte", "<think> au milieu, ce n'est pas une réflexion")],
        )
        self.assertEqual(splitter.fin(), [])
        self.assertEqual(read_all(["def f():\n    return 1"]), ("", "def f():\n    return 1"))

    def test_the_start_of_a_tag_that_is_not_one_is_returned_at_the_end(self):
        self.assertEqual(read_all(["<thi"]), ("", "<thi"))
        self.assertEqual(read_all(["<thi", "s is html"]), ("", "<this is html"))
        self.assertEqual(read_all(["<b>gras</b>"]), ("", "<b>gras</b>"))

    def test_a_reasoning_never_closed_stays_a_reasoning(self):
        self.assertEqual(read_all(["<think>je réfléchis", " encore"]), ("je réfléchis encore", ""))

    def test_a_closing_tag_cut_in_two_does_not_appear_in_the_reasoning(self):
        self.assertEqual(read_all(["<think>idée</thi", "nk>réponse"]), ("idée", "réponse"))
        self.assertEqual(read_all(["<think>a < b</think>c"]), ("a < b", "c"))

    def test_the_empty_answer_after_the_reasoning_is_empty(self):
        self.assertEqual(read_all(["<think>seulement</think>"]), ("seulement", ""))

    def test_splitting_a_whole_text_already_recorded(self):
        self.assertEqual(
            thinking.split(self.TEXT),
            ("Je dois d'abord regarder le fichier.\nPuis répondre.", "Voici la réponse : **bonjour**."),
        )
        self.assertEqual(thinking.split("Bonjour"), ("", "Bonjour"))
        self.assertEqual(thinking.split(None), ("", ""))


if __name__ == "__main__":
    unittest.main()
