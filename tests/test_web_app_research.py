"""Deep research (ADR 0063) in a real Chrome against a real server: the switch of the field, the plan changed by the person, what is read and
written as it happens, a pause, the report beside the chat and the passage behind a number. The web and the model are replaced by what
`test_research` gives. Skipped without a build of the interface or without a browser. SHOTS=<folder> keeps a picture of each state."""

import base64
import json
import os
import shutil
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

import test_engine as T

import cdp  # noqa: E402
import test_research as R  # noqa: E402
from lutin import research, web_app  # noqa: E402
from test_web_app_chat import AXE, CHROME, WATCH  # noqa: E402
from test_web_app_online import SETTLED  # noqa: E402


class Research(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not web_app.built():
            raise unittest.SkipTest("no build of the interface in this copy (frontend/: npm ci, npm run build)")
        if not CHROME:
            raise unittest.SkipTest("no browser found (variable CHROME to name one)")
        profile = tempfile.mkdtemp(prefix="lutin-chrome-")
        cls.addClassCleanup(shutil.rmtree, profile, True)
        cls.page = cdp.Page(CHROME, profile, "1500,900")
        cls.addClassCleanup(cls.page.fermer)
        cls.page.commande("Page.addScriptToEvaluateOnNewDocument", source=WATCH)

    def js(self, expression):
        return self.page.evaluer(expression)

    def wait(self, expression):
        self.page.attendre(expression)

    def text(self, where):
        return self.js("(document.querySelector(%s) || {innerText: ''}).innerText" % json.dumps(where))

    def press(self, words, inside="document"):
        button = (
            "[...(%s?.querySelectorAll('button, [role=menuitem]') ?? [])].find(b => b.innerText.trim().startsWith(%s) && !b.disabled)"
            % (
                inside,
                json.dumps(words),
            )
        )
        self.wait("!!(%s)" % button)
        self.js("(%s).click()" % button)

    def shot(self, name):
        if os.environ.get("SHOTS"):
            self.page.attendre(SETTLED)
            data = self.page.commande("Page.captureScreenshot", format="png")["data"]
            Path(os.environ["SHOTS"]).mkdir(parents=True, exist_ok=True)
            Path(os.environ["SHOTS"], name + ".png").write_bytes(base64.b64decode(data))

    def clean(self, where):
        self.shot(where)
        self.wait(SETTLED)
        if AXE.is_file():
            if not self.js("typeof axe === 'object'"):
                self.js(AXE.read_text("utf-8"))
            found = self.js(
                "axe.run(document, {iframes: false, runOnly: ['wcag2a', 'wcag2aa', 'wcag21aa', 'wcag22aa']})"
                ".then(r => r.violations.map(v => v.id + ' ' + v.nodes.map(n => n.html.slice(0, 160)).join(' | ')))"
            )
            self.assertEqual(found, [], where)
        self.assertLessEqual(self.js("document.documentElement.scrollWidth - innerWidth"), 0, where)
        self.assertEqual(self.js("window.__violations"), [], "the page's security policy refused something")
        self.assertEqual(self.page.erreurs, [])

    def setUp(self):
        self.gate = threading.Event()
        self.gate.set()
        model = R.Model()

        def asked(r, messages, room, stop, temperature, told, form):
            answer = model(r, messages, room, stop, temperature, told, form)
            while told and not self.gate.wait(0.05):  # held while a part is written
                research._check(stop)
            time.sleep(0.05)
            return answer

        for target, new in (
            ("lutin.research._asked", asked),
            ("lutin.research._near", lambda r: None),
            ("lutin.offline.is_active", lambda *a: False),
            ("lutin.web.search_results", mock.Mock(side_effect=R.fake_search)),
            ("lutin.web.cached_page", mock.Mock(side_effect=R.fake_page)),
        ):
            patch = mock.patch(target, new)
            patch.start()
            self.addCleanup(patch.stop)
        self.addCleanup(self.gate.set)
        self.page.aller(T.BASE + "/app/?again=%s#/chat" % time.time())
        self.wait("!!document.querySelector('.deep-switch')")

    def ask(self, question):
        self.js("document.querySelector('.deep-switch').click()")
        self.wait("!!document.querySelector('.deep-note')")
        self.js(
            "(() => { const e = document.querySelector('#message'); e.value = %s; e.dispatchEvent(new Event('input', {bubbles: true})); })()"
            % json.dumps(question)
        )
        self.wait("!document.querySelector('.send').disabled")

    def state(self, name):
        self.wait("document.querySelector('.research')?.dataset.state === %s" % json.dumps(name))

    def test_from_the_question_to_the_passage_behind_a_number(self):
        self.ask("What do we know of the bees of the valley?")
        self.clean("research-switch")
        self.js("document.querySelector('.send').click()")
        self.state("plan")
        self.assertEqual(self.js("document.querySelector('#message').value"), "")
        self.assertFalse(self.js("!!document.querySelector('.welcome')"))
        self.clean("research-plan")
        self.press("Ajouter une question", "document.querySelector('.research')")
        self.wait("document.querySelectorAll('.research .plan li').length === 3")
        self.js("document.querySelectorAll('.research .plan li')[2].querySelector('button').click()")
        self.wait("document.querySelectorAll('.research .plan li').length === 2")
        self.gate.clear()
        self.press("Lancer la recherche", "document.querySelector('.research')")
        self.state("writing")
        self.wait("document.querySelector('.research .preview')?.innerText.includes('1240 hives')")
        self.assertIn("bees.example", self.text(".research .sites"))
        self.clean("research-writing")
        self.press("Mettre en pause", "document.querySelector('.research')")
        self.state("paused")
        self.clean("research-paused")
        # another visit finds it where it was
        self.page.aller(self.js("location.href.replace('again=', 'again=1')"))
        self.state("paused")
        self.gate.set()
        self.press("Reprendre", "document.querySelector('.research')")
        self.wait("!!document.querySelector('.creation-panel .markdown h3') && !document.querySelector('.research')")
        self.assertIn("There are 1240 hives.", self.text(".thread"))
        self.wait("!!document.querySelector('.creation-panel .cite')")
        self.clean("research-report")
        self.js("document.querySelector('.creation-panel .markdown p .cite').click()")
        self.wait("!!document.querySelector('.cited mark')")
        self.assertIn("The survey of 2023 counted 1240 hives", self.text(".cited mark"))
        self.clean("research-passage")

    def test_on_a_phone(self):
        self.page.commande(
            "Emulation.setDeviceMetricsOverride", width=390, height=844, deviceScaleFactor=1, mobile=True
        )
        try:
            self.ask("What do we know of the bees of the valley?")
            self.clean("research-phone-switch")
            self.js("document.querySelector('.send').click()")
            self.state("plan")
            self.clean("research-phone-plan")
            self.gate.clear()
            self.press("Lancer la recherche", "document.querySelector('.research')")
            self.state("writing")
            self.clean("research-phone-writing")
            self.press("Mettre en pause", "document.querySelector('.research')")
            self.state("paused")
            self.js("document.querySelector('.research header .quiet').click()")
            self.wait("!document.querySelector('.research')")
        finally:
            self.page.commande("Emulation.clearDeviceMetricsOverride")


if __name__ == "__main__":
    unittest.main()
