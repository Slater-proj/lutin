"""A long conversation is drawn from its end, and what is older comes when one goes up to it (3.0 C.2), in a real Chrome against a real
server. Skipped without a build of the interface (frontend/: npm ci, npm run build) or without a browser (variable CHROME to name one)."""

import shutil
import tempfile
import time
import unittest

import test_engine as T

import cdp  # noqa: E402
from lutin import store, web_app  # noqa: E402
from test_web_app_chat import CHROME, WATCH  # noqa: E402

MESSAGES = 160
TOP = "document.querySelector('.thread').closest('.scroll')"
ROWS = "document.querySelectorAll('.thread > li:not(.older)').length"


def conversation(count):
    c = T.A.conv_new()
    c["titre"] = "A long one"
    for n in range(count // 2):
        c["messages"] += [
            {"role": "user", "content": "Question %d" % n, "ts": "2026-11-10T09:00:00"},
            {"role": "assistant", "content": "Answer **%d**\n\n- one\n- two" % n, "ts": "2026-11-10T09:00:01"},
        ]
    store.write(c)
    return c["id"]


class LongThread(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not web_app.built():
            raise unittest.SkipTest("no build of the interface in this copy (frontend/: npm ci, npm run build)")
        if not CHROME:
            raise unittest.SkipTest("no browser found (variable CHROME to name one)")
        profile = tempfile.mkdtemp(prefix="lutin-chrome-")
        cls.addClassCleanup(shutil.rmtree, profile, True)
        cls.page = cdp.Page(CHROME, profile, "1280,900")
        cls.addClassCleanup(cls.page.fermer)
        cls.page.commande("Page.addScriptToEvaluateOnNewDocument", source=WATCH)

    def open(self, count):
        ident = conversation(count)
        self.addCleanup(T.A.conv_delete, ident)
        self.page.aller(T.BASE + "/app/?again=%s#/chat/%s" % (time.time(), ident))  # loaded again
        self.page.attendre("%s > 0" % ROWS)
        return ident

    def test_the_end_is_drawn_and_the_rest_comes_as_one_goes_up(self):
        p = self.page
        self.open(MESSAGES)
        p.attendre("%s === 60 && !!document.querySelector('.thread > li.older')" % ROWS)
        self.assertIn(
            "Answer 79",
            p.evaluer("document.querySelector('.thread > li:last-child').innerText"),
            "at the last message",
        )
        self.assertIn("(100)", p.evaluer("document.querySelector('.thread > li.older').textContent"))
        # one goes up by the height of a screen, like a person: what is read does not jump when older messages are put above it
        step = (
            "(async () => { const s = %s, frame = () => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)));"
            " s.scrollTop = Math.max(1, s.scrollTop - 700); await new Promise(r => requestAnimationFrame(r));"
            " const seen = [...document.querySelectorAll('.thread > li:not(.older)')].find(li => li.getBoundingClientRect().bottom > 200);"
            " const at = seen.getBoundingClientRect().top; await frame(); await frame();"
            " return [Math.abs(seen.getBoundingClientRect().top - at), s.scrollTop <= 1 && !document.querySelector('.thread > li.older')]; })()"
        ) % TOP
        moved = 0
        for _ in range(200):
            shift, at_the_top = p.evaluer(step)
            moved = max(moved, shift)
            if at_the_top:
                break
        self.assertLessEqual(moved, 2, "what is read stays in its place")
        self.assertEqual(p.evaluer(ROWS), MESSAGES)
        self.assertIn("Question 0", p.evaluer("document.querySelector('.thread > li').innerText"))
        self.assertEqual(p.erreurs, [])

    def test_going_straight_to_the_top_does_not_draw_everything(self):
        p = self.page
        self.open(MESSAGES * 2)
        p.attendre("%s === 60" % ROWS)
        self.assertLessEqual(
            p.evaluer(
                "(async () => { const s = %s, frame = () => new Promise(r => requestAnimationFrame(() => setTimeout(r, 30)));"
                " const seen = document.querySelector('.thread > li:not(.older)'); s.scrollTop = 0; const at = seen.getBoundingClientRect().top;"
                " for (let n = 0; n < 40; n++) await frame(); return Math.abs(seen.getBoundingClientRect().top - at); })()"
                % TOP
            ),
            2,
            "what is read stays in its place",
        )
        drawn = p.evaluer(ROWS)
        self.assertGreater(drawn, 60)
        self.assertLess(drawn, MESSAGES * 2)
        # with the keyboard: the button keeps the focus from one press to the next
        p.evaluer("document.querySelector('.thread > li.older button').focus(); document.activeElement.click()")
        p.attendre("%s > %d" % (ROWS, drawn))
        self.assertTrue(p.evaluer("!!document.activeElement.closest('.older')"))
        self.assertEqual(p.erreurs, [])

    def test_the_button_works_without_scrolling_and_another_conversation_starts_from_its_end(self):
        p = self.page
        # nothing is watched: only the button brings the older messages
        script = p.commande(
            "Page.addScriptToEvaluateOnNewDocument",
            source="window.IntersectionObserver = class { observe() {} unobserve() {} disconnect() {} }",
        )["identifier"]
        try:
            self.open(100)
            p.attendre("%s === 60" % ROWS)
            p.evaluer("document.querySelector('.thread > li.older button').click()")
            p.attendre("%s === 80" % ROWS)
            p.evaluer("document.querySelector('.thread > li.older button').click()")
            p.attendre("%s === 100 && !document.querySelector('.thread > li.older')" % ROWS)
            for count in (120, 20):  # without a new load of the page
                ident = conversation(count)
                self.addCleanup(T.A.conv_delete, ident)
                p.evaluer("location.hash = '#/chat/%s'" % ident)
                p.attendre("%s === %d" % (ROWS, min(count, 60)))
            p.attendre("%s === 20 && !document.querySelector('.thread > li.older')" % ROWS)
            self.assertEqual(p.erreurs, [])
        finally:
            p.commande("Page.removeScriptToEvaluateOnNewDocument", identifier=script)


if __name__ == "__main__":
    unittest.main()
