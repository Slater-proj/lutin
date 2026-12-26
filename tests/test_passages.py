"""`lutin.passages`: the exact passages of a page that answer a search, and the number each page keeps in a turn."""

import unittest
from unittest import mock

import context  # noqa: F401  (temporary folders before lutin is imported)

from lutin import passages, web

INTRO = "Welcome to this page about our town, its shops and its people, updated every week by the team. " * 12
FACT = "The bridge over the Orle was opened in 1931 and closed to lorries in 2004 after an inspection."
PAGE = "\n".join(["Menu", INTRO, "The market is held on Tuesdays in front of the church, all year long.", FACT, INTRO])


class Best(unittest.TestCase):
    def test_the_passage_that_answers_is_found_far_from_the_start(self):
        found = passages.best(PAGE, "when was the bridge of the Orle opened", 500)
        self.assertIn(FACT, found)
        self.assertLessEqual(len(found), 500)

    def test_every_piece_is_a_piece_of_the_page(self):
        flat = " ".join(PAGE.split())
        for part in passages.best(PAGE, "bridge market shops", 1500).split(passages.GAP):
            self.assertIn(part, flat, "word for word")

    def test_without_a_question_or_a_match_the_start_is_given(self):
        for question in ("", "quantum entanglement", "the and of"):
            self.assertTrue(passages.best(PAGE, question, 200).startswith("Welcome to this page"), question)

    def test_accents_plurals_and_numbers(self):
        self.assertEqual(passages.terms("Les écoles rénovées en 2004, et comment ?"), ["ecoles", "renove", "2004"])

    def test_nothing_to_read(self):
        self.assertEqual(passages.best("", "x", 100), "")
        self.assertEqual(passages.best("Menu\nHome", "home", 100), "")

    def test_a_list_without_a_full_stop_is_cut(self):
        for piece in passages.pieces("word " * 2000) + passages.pieces("x" * 5000):
            self.assertLessEqual(len(piece), 2 * passages.PIECE)


class Numbers(unittest.TestCase):
    def test_a_page_keeps_its_number_from_one_search_to_the_next(self):
        ctx = {}
        self.assertEqual(web.cite_number(ctx, "https://a.example/x"), 1)
        self.assertEqual(web.cite_number(ctx, "https://b.example/"), 2)
        self.assertEqual(web.cite_number(ctx, "https://www.a.example/x/"), 1)
        self.assertEqual(web.cite_number({}, "https://b.example/"), 1, "each turn counts from one")

    def test_an_answer_without_a_number_takes_those_of_its_pages(self):
        ctx = {}
        web.keep_page(ctx, "https://a.example/x", "The market", "The market is held on Tuesdays near the church.")
        web.keep_page(ctx, "https://b.example/", "The bridge", FACT)
        said = "The Orle bridge opened in 1931 and closed to lorries in 2004."
        numbered = "The Orle bridge opened in 1931 and closed to lorries in 2004 [2]."
        asked = "when was the bridge opened"
        for written, expected in (
            (said, numbered),
            ("Hello.\n\n" + said + "\n", "Hello.\n\n" + numbered + "\n"),
            ("Bears destroyed every wooden house.", "Bears destroyed every wooden house."),  # no page says it
            (said + " It is wooden [1].", said + " It is wooden [1]."),  # the model numbers its answer: left alone
            ("```\n" + said + "\n```", "```\n" + said + "\n```"),
            ("# " + said, "# " + said),
            ("| " + said + " |", "| " + said + " |"),
            ("", ""),
        ):
            with self.subTest(written):
                self.assertEqual(web.with_sources(written, ctx, asked), expected)
        self.assertEqual(web.with_sources(said, {}, asked), said, "no page read in this turn")

    def test_the_pages_are_read_once_whatever_the_length_of_the_answer(self):
        ctx = {}
        web.keep_page(ctx, "https://a.example/x", "The market", "The market is held on Tuesdays near the church.")
        real = passages.terms
        with mock.patch("lutin.passages.terms", side_effect=real) as counted:
            web.with_sources("\n".join(["Bears destroyed every wooden house."] * 50), ctx, "market")
        self.assertEqual(sum("Tuesdays" in call.args[0] for call in counted.call_args_list), 1)

    def test_the_page_read_after_the_search_has_the_same_number(self):
        ctx = {"web": True}
        found = [
            {"titre": "Town", "url": "https://a.example/town", "extrait": "A town."},
            {"titre": "Bridge", "url": "https://b.example/bridge", "extrait": "A bridge."},
        ]
        with (
            mock.patch.object(web, "search_results", return_value=(found, [])),
            mock.patch.object(web, "web_download", return_value=("https://b.example/bridge", "text/plain", PAGE)),
        ):
            result = web.tool_web_search("bridge Orle opened", 5, ctx, 2)
            read = web.tool_web_read("https://b.example/bridge", 0, ctx)
        self.assertIn("[2] Bridge\n   https://b.example/bridge", result)
        self.assertIn("   » ", result)
        self.assertIn(FACT, result)
        self.assertIn("[2] https://b.example/bridge", read)

    def test_a_small_window_gets_shorter_passages(self):
        self.assertEqual(web._excerpt_room({"plafond_resultat": 3000}), web.EXCERPT_MIN)
        self.assertEqual(web._excerpt_room({"plafond_resultat": 60000}), web.EXCERPT_CHARACTERS)
        self.assertEqual(web._excerpt_room({}), web.EXCERPT_CHARACTERS)


if __name__ == "__main__":
    unittest.main()
