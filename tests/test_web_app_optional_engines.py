"""The engines for very large models on the engines page (3.0 E.7, ADR 0060), in a real Chrome against a real server and
the fake Basalt of tests/test_optional_engines.py: what the card allows, the folder, a model started, followed while it
loads, used and stopped, a GGUF converted after its room was shown, the accessibility in both themes.
Skipped without a build of the interface (frontend/: npm ci, npm run build) or without a browser (variable CHROME to name one)."""

import base64
import json
import os
import shutil
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import test_engine as T

import cdp  # noqa: E402
import temp_folders  # noqa: E402
import test_optional_engines as Fake  # the module, not its classes: its tests do not run here
from lutin import engines, model_fit, optional_engines, web_app  # noqa: E402
from test_web_app_chat import AXE, CHROME, SETTLED, WATCH  # noqa: E402

CARD = SimpleNamespace(nom="NVIDIA GeForce RTX 5080", fabricant="nvidia")
AT = "document.querySelector('[data-optional=basalt]')"


class OptionalEnginesPage(unittest.TestCase):
    script = Fake.Basalt.script

    @classmethod
    def setUpClass(cls):
        if not web_app.built():
            raise unittest.SkipTest("no build of the interface in this copy (frontend/: npm ci, npm run build)")
        if not CHROME:
            raise unittest.SkipTest("no browser found (variable CHROME to name one)")
        profile = tempfile.mkdtemp(prefix="lutin-chrome-")
        cls.addClassCleanup(shutil.rmtree, profile, True)
        cls.page = cdp.Page(CHROME, profile, "1280,1000")
        cls.addClassCleanup(cls.page.fermer)
        cls.page.commande("Page.addScriptToEvaluateOnNewDocument", source=WATCH)

    def setUp(self):
        Fake.Basalt.setUp(self)
        real = model_fit.ready_profile

        def profile(*given):
            known = real(*given)
            return SimpleNamespace(gpus=[CARD]) if known is None else mock.Mock(wraps=known, gpus=[CARD])

        self.used = []
        for patch in (
            mock.patch.object(optional_engines.model_fit, "ready_profile", profile),
            mock.patch.object(optional_engines, "_system", lambda: "windows"),
        ):
            patch.start()
            self.addCleanup(patch.stop)
        settings = T.A.DATA / "reglages.json"
        before = settings.read_text(encoding="utf-8") if settings.exists() else None
        self.addCleanup(
            lambda: temp_folders.removed(settings) if before is None else settings.write_text(before, "utf-8")
        )

    def js(self, expression):
        return self.page.evaluer(expression)

    def press(self, label):
        at = "[...%s.querySelectorAll('button')].find(b => b.innerText.trim().startsWith(%s) && !b.disabled)" % (
            AT,
            json.dumps(label),
        )
        self.page.attendre("!!(%s)" % at)
        self.js("(%s).click()" % at)

    def write(self, text):
        self.js(
            "(() => { const box = [...%s.querySelectorAll('input[type=text]')].at(-1); box.value = %s;"
            " box.dispatchEvent(new Event('input', {bubbles: true})); })()" % (AT, json.dumps(text))
        )

    def picture(self, name):
        if not (folder := os.environ.get("LUTIN_SCREENSHOTS")):
            return
        for theme in ("dark", "light"):
            self.js("document.documentElement.dataset.theme = '%s'" % theme)
            self.js("document.querySelector('.optional').scrollIntoView({block: 'start'})")
            time.sleep(0.5)
            data = self.page.commande("Page.captureScreenshot", format="png")["data"]
            Path(folder, "%s-%s.png" % (name, theme)).write_bytes(base64.b64decode(data))

    def test_basalt_is_found_started_used_stopped_and_fed_with_a_converted_model(self):
        p = self.page
        p.aller(T.BASE + "/app/?again=%s#/models/engines" % time.time())
        p.attendre("!!document.querySelector('.optional')")
        self.js("document.querySelector('.optional').open = true")
        p.attendre("%s.innerText.includes('format à lui')" % AT)
        self.assertIn("RTX 40", self.js("document.querySelector('.optional .cannot').innerText"), "not for this card")
        self.picture("optional")
        self.write(str(self.folder))
        self.press("Enregistrer")
        p.attendre("%s.innerText.includes('small')" % AT)
        self.press("Démarrer")
        p.attendre("%s.innerText.includes('répond')" % AT)
        self.picture("optional-running")
        with mock.patch.object(engines.ENGINES["openai"], "responds", lambda *a, **k: True, create=True):
            self.press("Répondre avec lui")
            p.attendre("!!document.querySelector('[data-engine=openai].current')")
        self.assertEqual(T.appel("GET", "/engines/openai/settings")["url"], optional_engines.ADDRESS + "/v1")
        self.press("Arrêter")
        p.attendre("!%s.innerText.includes('répond')" % AT)
        self.assertEqual(optional_engines.running_here(), "")
        # the room is shown before anything is written
        self.js("[...%s.querySelectorAll('details')].find(d => d.innerText.includes('GGUF')).open = true" % AT)
        self.write(str(self.gguf))
        self.press("Voir la place nécessaire")
        p.attendre("%s.innerText.includes('Il écrira environ')" % AT)
        self.assertFalse((self.folder / "models" / "big.basalt").exists())
        self.picture("optional-plan")
        self.press("Convertir")
        p.attendre("[...%s.querySelectorAll('.packs .name')].some(n => n.innerText === 'big')" % AT)
        if AXE.is_file():
            self.js(AXE.read_text(encoding="utf-8"))
            for theme in ("light", "dark"):
                self.js("document.documentElement.dataset.theme = '%s'" % theme)
                p.attendre(SETTLED)
                found = self.js(
                    "axe.run(document.querySelector('.optional'), {runOnly: {type: 'tag', values: ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa']}})"
                    ".then(r => JSON.stringify(r.violations.map(v => [v.id, v.nodes.slice(0, 3).map(n => n.target.join(' '))])))"
                )
                self.assertEqual(json.loads(found), [], theme)
        self.assertEqual(self.js("window.__violations"), [], "the content policy")
        self.assertEqual(p.erreurs, [])


if __name__ == "__main__":
    unittest.main()
