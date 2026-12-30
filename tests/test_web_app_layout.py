"""The changed files kept, compared and put back, and the panels one makes wider (3.0 C.4), in a real Chrome against a real
server and the fake engine of tests/test_engine.py.
Skipped without a build of the interface (frontend/: npm ci, npm run build) or without a browser (variable CHROME to name one)."""

import base64
import json
import os
import shutil
import tempfile
import time
import unittest
from pathlib import Path

import test_engine as T

import cdp  # noqa: E402
from lutin import page_layout, web_app  # noqa: E402
from test_web_app_chat import AXE, CHROME, SETTLED, TEXT, WATCH  # noqa: E402

OLD = "".join("line %d\n" % n for n in range(1, 31))


class LayoutPage(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not web_app.built():
            raise unittest.SkipTest("no build of the interface in this copy (frontend/: npm ci, npm run build)")
        if not CHROME:
            raise unittest.SkipTest("no browser found (variable CHROME to name one)")
        profile = tempfile.mkdtemp(prefix="lutin-chrome-")
        cls.addClassCleanup(shutil.rmtree, profile, True)
        cls.page = cdp.Page(CHROME, profile, "1440,900")
        cls.addClassCleanup(cls.page.fermer)
        cls.page.commande("Page.addScriptToEvaluateOnNewDocument", source=WATCH)

    def forget_the_layout(self):
        """On Windows the file cannot be removed while the server writes it: the page saves a width a little after the drag."""
        for _ in range(50):
            try:
                (T.A.DATA / page_layout.FILE).unlink(missing_ok=True)
                return
            except PermissionError:
                time.sleep(0.1)
        self.fail("the layout is still being written after five seconds")

    def setUp(self):
        self.addCleanup(self.forget_the_layout)

    def js(self, expression):
        return self.page.evaluer(expression)

    def open(self, place):
        self.page.aller(T.BASE + "/app/?again=%s#/%s" % (time.time(), place))

    def press(self, label, within="document"):
        at = "[...%s.querySelectorAll('button')].find(b => b.innerText.trim().startsWith(%s) && !b.disabled)" % (
            within,
            json.dumps(label),
        )
        self.page.attendre("!!(%s)" % at)
        self.js("(%s).click()" % at)

    def picture(self, name):
        if not (folder := os.environ.get("LUTIN_SCREENSHOTS")):
            return
        for theme in ("dark", "light"):
            self.js("document.documentElement.dataset.theme = '%s'" % theme)
            time.sleep(0.5)
            data = self.page.commande("Page.captureScreenshot", format="png")["data"]
            Path(folder, "%s-%s.png" % (name, theme)).write_bytes(base64.b64decode(data))

    def accessible(self):
        if not AXE.is_file():
            return
        self.js(AXE.read_text(encoding="utf-8"))
        for theme in ("light", "dark"):
            self.js("document.documentElement.dataset.theme = '%s'" % theme)
            self.page.attendre(SETTLED)
            found = self.js(
                "axe.run(document, {runOnly: {type: 'tag', values: ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa']}})"
                ".then(r => JSON.stringify(r.violations.map(v => [v.id, v.nodes.slice(0, 3).map(n => n.target.join(' '))])))"
            )
            self.assertEqual(json.loads(found), [], theme)

    def drag(self, selector, by):
        """The real pointer, from the middle of the edge."""
        x, y = json.loads(
            self.js(
                "(r => JSON.stringify([r.x + r.width / 2, r.y + Math.min(r.height, 600) / 2]))"
                "(document.querySelector(%s).getBoundingClientRect())" % json.dumps(selector)
            )
        )
        for kind, at in (
            ("mousePressed", x),
            ("mouseMoved", x + by / 2),
            ("mouseMoved", x + by),
            ("mouseReleased", x + by),
        ):
            self.page.commande("Input.dispatchMouseEvent", type=kind, x=at, y=y, button="left", buttons=1, clickCount=1)

    def width(self, selector):
        return round(self.js("document.querySelector(%s).getBoundingClientRect().width" % json.dumps(selector)))

    def key(self, selector, name):
        self.js(
            "document.querySelector(%s).dispatchEvent(new KeyboardEvent('keydown', {key: '%s', bubbles: true}))"
            % (json.dumps(selector), name)
        )

    def kept(self, panel, value):
        """The server keeps it a moment after the page shows it."""
        end = time.time() + 20  # three browsers at once on a small machine of the CI
        while (now := T.appel("GET", "/layout")["widths"].get(panel)) != value:
            self.assertLess(time.time(), end, "kept: %r, expected: %r" % (now, value))
            time.sleep(0.05)

    def widened(self, place, splitter, panel, name):
        p = self.page
        self.open(place)
        p.attendre("!!document.querySelector(%s)" % json.dumps(splitter))
        p.attendre(SETTLED)
        usual = self.width(panel)
        self.drag(splitter, 80)
        self.assertAlmostEqual(self.width(panel), usual + 80, delta=2)
        self.kept(name, self.width(panel))
        self.key(splitter, "ArrowLeft")
        self.assertAlmostEqual(self.width(panel), usual + 56, delta=2)
        self.kept(name, self.width(panel))
        wide = self.width(panel)
        self.open(place)  # kept by the server: the page is loaded again
        p.attendre(
            "Math.round(document.querySelector(%s)?.getBoundingClientRect().width) === %d" % (json.dumps(panel), wide)
        )
        self.picture("layout-" + name)
        self.accessible()
        self.key(splitter, "Home")
        p.attendre(
            "Math.round(document.querySelector(%s).getBoundingClientRect().width) === %d" % (json.dumps(panel), usual)
        )
        self.kept(name, None)
        self.assertEqual(p.erreurs, [])

    def test_the_list_of_conversations_is_made_wider_and_stays_so(self):
        self.widened("chat", ".main > .splitter", ".list", "list")

    def test_the_list_of_projects_is_made_wider_and_stays_so(self):
        self.widened("projects", ".content > .splitter", ".layout > .side", "projects")

    def test_the_changed_files_are_compared_kept_and_put_back(self):
        p = self.page
        folder = T.PROJET / "compare-page"
        shutil.rmtree(folder, ignore_errors=True)
        folder.mkdir()
        self.addCleanup(shutil.rmtree, folder, True)
        for name in ("a.py", "b.py", "c.py"):
            (folder / name).write_text(OLD, encoding="utf-8")
        T.SCENARIO[:] = [
            [
                T.appel_outil(
                    "modifier", chemin="compare-page/" + name, ancien="line 20\n", nouveau="line 200\nadded\n"
                )
                for name in ("a.py", "b.py", "c.py")
            ],
            [{"content": "Three files changed."}],
            [{"content": "Three files changed."}],  # it was told that nobody ran the code
        ]
        self.open("chat")
        p.attendre("!!document.querySelector('#message')")
        self.js(
            "(() => { const box = document.querySelector('#message'); box.value = 'Change them';"
            " box.dispatchEvent(new Event('input', {bubbles: true})); })()"
        )
        p.attendre("!document.querySelector('.composer button[type=submit]').disabled")
        self.js("document.querySelector('.composer button[type=submit]').click()")
        for _ in range(3):
            fresh = "document.querySelector('.card .button.primary:not([data-answered])')"
            p.attendre("!!" + fresh)
            self.js("(b => { b.dataset.answered = '1'; b.click(); })(%s)" % fresh)
        p.attendre(TEXT + ".includes('Three files changed.')")
        p.attendre("!!document.querySelector('.changes')")
        self.press("Voir", "document.querySelector('.changes')")
        p.attendre("document.querySelectorAll('.changes .files > li').length === 3")
        self.picture("changes")
        self.press("Comparer", "document.querySelector('.changes')")
        p.attendre("!!document.querySelector('.two .row')")
        p.attendre(SETTLED)
        self.assertIn("Changement 1 sur 3", self.js("document.body.textContent"))
        self.assertEqual(self.js("document.querySelector('.two .row.changed .before .text').innerText"), "line 20")
        self.assertEqual(self.js("document.querySelector('.two .row.changed .after mark').innerText"), "0")
        self.assertIn("20", self.js("document.querySelector('.two .row.changed .before').innerText"))
        self.picture("compare")
        self.accessible()
        inside = "document.querySelector('.two').closest('aside, section, [role=dialog]')"
        self.press("Garder", inside)
        p.attendre("document.body.textContent.includes('Changement 2 sur 3')")
        self.press("Défaire ce fichier", inside)
        p.attendre("document.body.textContent.includes('Changement 2 sur 2')")  # one less, and the last one waits
        self.assertEqual((folder / "b.py").read_text(encoding="utf-8"), OLD)
        self.press("Garder", inside)
        p.attendre("!document.querySelector('.two')")
        p.attendre("!document.querySelector('.changes')")  # all is kept: nothing left to say
        self.assertIn("line 200", (folder / "a.py").read_text(encoding="utf-8"))
        here = self.js("location.hash")
        self.open(here[2:])  # the marks are still there on the next visit
        p.attendre(TEXT + ".includes('Three files changed.')")
        p.attendre(SETTLED)
        self.assertFalse(self.js("!!document.querySelector('.changes')"))
        self.assertEqual(self.js("window.__violations"), [], "the content policy")
        self.assertEqual(p.erreurs, [])


if __name__ == "__main__":
    unittest.main()
