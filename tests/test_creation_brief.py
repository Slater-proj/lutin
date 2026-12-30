"""What is asked for: a creation gets the bar said beside the request, anything else is left as it was."""

import unittest
from unittest import mock

import context  # noqa: F401
from lutin import creation_brief


class WhatIsAskedFor(unittest.TestCase):
    def test_a_game(self):
        for request in (
            "tu peux me faire un jeux de flipper style flipper 98 windows en navigateur la maintenant ?",
            "Fais-moi un casse-briques",
            "Crée un petit snake en HTML",
            "make me a pinball game I can play in the browser",
            "Write a tetris clone",
        ):
            self.assertEqual(creation_brief.kind(request), "game", request)

    def test_a_page_or_an_application(self):
        for request in (
            "Crée une page pour présenter mon chat",
            "build a dashboard for these numbers",
            "Code une application de liste de courses",
            "fais une simulation du système solaire",
        ):
            self.assertEqual(creation_brief.kind(request), "thing", request)

    def test_a_program(self):
        for request in (
            "écris-moi un script qui renomme mes photos",
            "Crée un petit bot Discord",
            "build me a command line tool to sort files",
            "Fais un jeu de snake en Python",
            "Code une application de stock avec Flask",
        ):
            self.assertEqual(creation_brief.kind(request), "program", request)
        self.assertEqual(creation_brief.kind("Fais un jeu en HTML et typescript"), "game", "a page all the same")
        self.assertNotIn(".html", creation_brief.instruction("program"))

    def test_everything_else(self):
        for request in (
            "corrige le jeu, la balle traverse les murs",
            "Explique-moi comment faire un jeu",
            "quelle heure est-il ?",
            "fix the page I made",
            "résume ce document",
            "écris un mail à mon propriétaire",
            "écris un article sur les outils de jardin",
            "",
            None,
        ):
            self.assertEqual(creation_brief.kind(request), "", request)

    def test_the_text(self):
        self.assertEqual(creation_brief.instruction(""), "")
        thing, game = creation_brief.instruction("thing"), creation_brief.instruction("game")
        self.assertNotIn("Pour un jeu", thing)
        self.assertIn("Pour un jeu", game)
        for text in (thing, game):
            self.assertTrue(text.startswith("[") and text.endswith("]"), "set apart from the person's words")


class APageInTheAnswer(unittest.TestCase):
    PAGE = "<!DOCTYPE html>\n<html><body>" + "<p>x</p>" * 100 + "</body></html>"

    def test_it_is_found_with_its_name(self):
        name, page, rest = creation_brief.page_in(f"Voici flipper.html :\n```html\n{self.PAGE}\n```\nAmuse-toi bien.")
        self.assertEqual((name, page), ("flipper.html", self.PAGE + "\n"))
        self.assertEqual(rest, "Voici flipper.html :\n\nAmuse-toi bien.")
        self.assertEqual(creation_brief.page_in(f"```html\n{self.PAGE}")[0], "index.html", "the fence never closed")

    def test_what_is_not_a_whole_page_is_left_in_the_answer(self):
        for answer in (
            "",
            None,
            "```html\n<!doctype html><html></html>\n```",
            f"```html\n{self.PAGE[:-7]}\n```",
            "```js\n" + "x();" * 400 + "\n```",
        ):
            self.assertIsNone(creation_brief.page_in(answer), answer)

    def test_a_question_about_a_page_or_a_game_creates_nothing(self):
        for request in (
            "Fais-moi un résumé de cette page",
            "Fais un résumé du site https://example.org",
            "Regarde le code de cette page et dis-moi",
            "What does the code of this app do?",
            "Écris un mail pour annoncer notre nouvelle application",
            "Write a review of this game",
            "Fais une liste des meilleurs jeux de société",
            "Qu'est-ce que je peux faire avec cette application ?",
        ):
            self.assertEqual(creation_brief.kind(request), "", request)


class AFileWhoseNameIsUnderTheFence(unittest.TestCase):
    def test_it_is_a_file_with_that_name(self):
        for line in ("file=flipper.html", "<!-- filename=flipper.html -->", "fichier=flipper.html"):
            with self.subTest(line=line):
                found = creation_brief.files_in(f"Voici :\n```html\n{line}\n<p>un</p>\n```\n")
                self.assertEqual([entry[:2] for entry in found[0]], [("flipper.html", "<p>un</p>\n")])

    def test_a_line_of_the_file_stays_one(self):
        for language, line in (("python", "path=data.json"), ("html", 'file="flipper.html"'), ("ini", "file=log.txt")):
            with self.subTest(line=line):
                self.assertFalse((creation_brief.files_in(f"```{language}\n{line}\nsuite\n```") or [[]])[0])


class WithoutTheInternet(unittest.TestCase):
    def test_a_page_made_offline_asks_for_no_address(self):
        for strict in (True, False):
            with mock.patch.object(creation_brief.offline, "is_active", return_value=strict):
                told = creation_brief.instruction("game")
            self.assertEqual("cdn.jsdelivr.net" in told, not strict)
            self.assertIn("5. Pour un jeu", told)
            self.assertTrue(told.endswith("]"))


if __name__ == "__main__":
    unittest.main()
