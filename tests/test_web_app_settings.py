"""Every setting of the page (frontend/src/lib/settings.ts), in a real Chrome, against the real server of tests/test_engine.py.

What is fixed here (maintainer's report, 2026-12-30: « I have the impression that this box cannot be ticked, check that every setting works »): each setting
is on its screen and is changed as a person does it (a real click that must reach the box, or typing), the server holds the new value, and the page opened
again shows it; a box the server refuses goes back to what is true; « tell me when a long answer is ready » can always be ticked, stays ticked, and the
title of the tab says it when the browser shows no notification. Skipped without a build of the interface or without a browser."""

import json
import re
import shutil
import tempfile
import time
import unittest
from pathlib import Path

import test_engine as T  # the fake engine and a server at the " this machine " level (imported as a module: its tests do not run here)

import cdp  # noqa: E402
from lutin import web_app  # noqa: E402
from test_web_app_chat import CHROME  # noqa: E402

SOURCE = (Path(__file__).resolve().parent.parent / "frontend" / "src" / "lib" / "settings.ts").read_text(
    encoding="utf-8"
)
PLACES = dict(re.findall(r'^  (\w+): "(#/[^"]+)",', SOURCE, re.M))
LINE = re.compile(r'\{ name: "(\w+)", group: "(\w+)", kind: "(\w+)"(.*?) \}')
NOTICE = "document.querySelector('#answer-notice')"


def js(value):
    return json.dumps(value)


def fields():
    """[{name, group, kind, options, min, max, step}] as the page declares them."""
    found = []
    for name, group, kind, rest in LINE.findall(SOURCE):
        limits = {key: float(value) for key, value in re.findall(r"(min|max|step): (-?[\d.]+)", rest)}
        found.append(dict(limits, name=name, group=group, kind=kind, options=re.findall(r'"([^"]+)"', rest)))
    return found


def other(field, old):
    """A value the server takes, which is not the one it holds."""
    kind = field["kind"]
    if kind == "boolean":
        return old is not True
    if kind == "select":
        return next(option for option in field["options"] if option != old)
    if kind == "strings":
        return ["calculer"] if field["name"] == "disabled_tools" else ["alpha"]
    if kind == "text":
        return "other:4b"
    step = field.get("step", 1)
    new = round((old if isinstance(old, (int, float)) else field["min"]) + step, 4)
    new = new if new <= field["max"] else round((old or field["max"]) - step, 4)
    return int(new) if float(new).is_integer() else new


class Settings(unittest.TestCase):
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
        cls.loads = 0

    def load(self, place, ready):
        type(self).loads += 1  # another address: the page is read anew, not just moved
        self.page.aller("%s/app/?settings=%s%s" % (T.BASE, self.loads, place))
        self.page.attendre("%s && !document.querySelector('[data-settling]')" % ready)

    def click(self, box):
        """A click of the mouse in the middle of the box; False when something else is there."""
        x, y, reached = self.page.evaluer(
            "(() => { const box = document.querySelector(%s); box.scrollIntoView({block: 'center'}); const r = box.getBoundingClientRect();"
            " const x = r.x + r.width / 2, y = r.y + r.height / 2; return [x, y, document.elementFromPoint(x, y) === box]; })()"
            % js(box)
        )
        for kind in ("mousePressed", "mouseReleased"):
            self.page.commande("Input.dispatchMouseEvent", type=kind, x=x, y=y, button="left", clickCount=1)
        return reached

    def keep_settings(self):
        before = dict(T.A.settings())
        self.addCleanup(lambda: T.A.save_settings(before))
        return T.appel("GET", "/settings")

    def test_1_each_setting_is_kept_and_shown_again(self):
        page, everything = self.page, fields()
        self.assertGreater(len(everything), 50, "the settings are found in the source of the page")
        held = self.keep_settings()
        for group, place in PLACES.items():
            wanted = {}
            self.load(place, "!!document.querySelector('.group .fields')")
            for field in (one for one in everything if one["group"] == group):
                name = field["name"]
                box = "#setting-" + name
                with self.subTest(setting=name):
                    self.assertTrue(page.evaluer("!!document.querySelector(%s)" % js(box)), "on its screen")
                    new = other(field, held.get(name))
                    if field["kind"] == "boolean":
                        self.assertTrue(self.click(box), "a click reaches the box")
                    else:
                        page.evaluer(
                            "(() => { const box = document.querySelector(%s); box.value = %s;"
                            " for (const kind of ['input', 'change']) box.dispatchEvent(new Event(kind, {bubbles: true})); })()"
                            % (js(box), js("\n".join(new) if isinstance(new, list) else str(new)))
                        )
                    wanted[name] = new
            # changed one right after the other: none may undo another
            limit = time.time() + 20
            while time.time() < limit:
                now = T.appel("GET", "/settings")
                if all(now.get(name) == new for name, new in wanted.items()):
                    break
                time.sleep(0.1)
            errors = page.evaluer("[...document.querySelectorAll('.row .error')].map(e => e.parentElement.innerText)")
            self.load(place, "!!document.querySelector('.group .fields')")
            for name, new in wanted.items():
                with self.subTest(setting=name):
                    self.assertEqual(now.get(name), new, "kept by the server; said on the page: %s" % errors)
                    shown = page.evaluer(
                        "(() => { const box = document.querySelector(%s); return box.type === 'checkbox' ? box.checked : box.value; })()"
                        % js("#setting-" + name)
                    )
                    if isinstance(new, (int, float)) and not isinstance(new, bool):
                        shown = float(shown or "nan")
                    self.assertEqual(shown, "\n".join(new) if isinstance(new, list) else new, "shown again")
        self.assertEqual(page.erreurs, [])

    def test_2_a_box_that_is_refused_goes_back_to_what_is_true(self):
        page = self.page
        box = "document.querySelector('.lutin-version .startup input')"
        self.load("#/settings/general", "!!" + box)
        before = page.evaluer(box + ".checked")
        page.evaluer(
            "(() => { const real = window.fetch; window.fetch = (url, options) => options?.method === 'PATCH' ? (window.__refused = true,"
            " Promise.resolve(new Response(JSON.stringify({error: {code: 'configurator', message: 'Refused here'}}), {status: 403}))) : real(url, options); })()"
        )
        self.assertTrue(self.click(".lutin-version .startup input"))
        page.attendre("window.__refused && document.querySelector('.lutin-version').innerText.includes('Refused here')")
        page.attendre("!%s.disabled" % box)
        self.assertEqual(page.evaluer(box + ".checked"), before, "the box says what the server holds")

    def test_3_told_of_a_long_answer_can_always_be_ticked(self):
        page = self.page
        for answer, state in (("new Promise(() => {})", "waiting"), ("Promise.resolve('denied')", "blocked")):
            with self.subTest(browser=state):
                script = page.commande(
                    "Page.addScriptToEvaluateOnNewDocument",
                    source="window.Notification = class { static permission = %s; static requestPermission() { return %s; } };"
                    % (js("denied" if state == "blocked" else "default"), answer),
                )["identifier"]
                self.load("#/settings/general", "!!" + NOTICE)
                self.assertFalse(page.evaluer(NOTICE + ".checked"))
                self.assertTrue(self.click("#answer-notice"))
                page.attendre(
                    "%s.checked && document.querySelector('.notice-choice').dataset.state === %s" % (NOTICE, js(state))
                )
                self.load("#/settings/general", "!!" + NOTICE)
                self.assertTrue(page.evaluer(NOTICE + ".checked"), "still ticked on the page opened again")
                self.assertIn(
                    "titre de l'onglet", page.evaluer("document.querySelector('#answer-notice-help').innerText")
                )
                self.assertTrue(self.click("#answer-notice"))
                page.attendre("!%s.checked" % NOTICE)
                page.commande("Page.removeScriptToEvaluateOnNewDocument", identifier=script)


if __name__ == "__main__":
    unittest.main()
