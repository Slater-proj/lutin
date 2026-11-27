"""Pages built by JavaScript (Reddit and others): Lutin reads what the server announces without JavaScript, says what it cannot
do, suggests what to do, and never tries to get round a block."""

import os
import tempfile
import unittest
from pathlib import Path

import context  # noqa: F401

_TEMP = Path(tempfile.mkdtemp(prefix="lutin-webjs-"))
for key, value in {
    "LUTIN_RACINE": str(_TEMP / "projet"),
    "LUTIN_DONNEES": str(_TEMP / "donnees"),
    "LUTIN_MEMOIRE": str(_TEMP / "memoire"),
    "LUTIN_SANS_DEMARRAGE": "1",
    "LUTIN_SANS_GARDE": "1",
}.items():
    os.environ.setdefault(key, value)
for d in ("projet", "donnees", "memoire"):
    (_TEMP / d).mkdir(exist_ok=True)

from lutin import core as A  # noqa: E402,F401
from lutin import web  # noqa: E402

SHELL = """<!DOCTYPE html><html><head><title>reddit</title>
<meta property="og:title" content="Quel moteur pour 32 Go de RAM ? : r/LocalLLaMA">
<meta property="og:description" content="Je cherche un moteur pour un modèle à experts, des avis ?">
<meta name="description" content="Fil de discussion">
<script type="application/ld+json">{"@type": "DiscussionForumPosting", "headline": "Quel moteur ?"}</script>
<style>.x{color:red}</style></head><body><shreddit-app></shreddit-app><script>window.__INIT__={}</script></body></html>"""


class Meta(unittest.TestCase):
    def test_meta_and_structured_data_are_read_without_the_script(self):
        page = web.MetaPage()
        page.feed(SHELL)
        text = page.texte()
        self.assertIn("Quel moteur pour 32 Go de RAM", text)
        self.assertIn("modèle à experts", text)
        self.assertIn("DiscussionForumPosting", text)
        self.assertNotIn("__INIT__", text)
        self.assertNotIn("color:red", text)

    def test_broken_html_does_not_crash(self):
        page = web.MetaPage()
        page.feed("<html><meta property='og:title' content='x'><script type='application/ld+json'>{ pas fini")
        self.assertIn("x", page.texte())


class Advice(unittest.TestCase):
    def test_general_advice(self):
        text = web.javascript_page_advice("https://exemple.org/page")
        self.assertIn("JavaScript", text)
        self.assertIn("trombone", text)
        self.assertNotIn("Reddit", text)

    def test_reddit_advice_tells_the_truth_without_promising_a_workaround(self):
        for address in (
            "https://www.reddit.com/r/LocalLLaMA/comments/abc/x/",
            "https://old.reddit.com/r/x/",
            "https://redd.it/abc",
        ):
            with self.subTest(adresse=address):
                text = web.javascript_page_advice(address)
                self.assertIn("Reddit refuse", text)
                self.assertIn("je n'essaie pas de passer outre", text)
        self.assertNotIn(
            "Reddit", web.javascript_page_advice("https://notreddit.com/x"), "un autre domaine n'est pas Reddit"
        )
        self.assertNotIn("Reddit", web.javascript_page_advice("https://exemple.org/reddit.com"))


if __name__ == "__main__":
    unittest.main()
