"""What is asked for: a creation gets the bar said beside the request, anything else is left as it was."""

import unittest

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

    def test_everything_else(self):
        for request in (
            "corrige le jeu, la balle traverse les murs",
            "Explique-moi comment faire un jeu",
            "quelle heure est-il ?",
            "fix the page I made",
            "résume ce document",
            "écris un mail à mon propriétaire",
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


if __name__ == "__main__":
    unittest.main()
