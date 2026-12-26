"""What a person adds to the models of llama.cpp (3.0), in a real Chrome against a real server: a file another tool
downloaded, a LoRA adapter with its strength, a helper model measured then kept, the choices of the conversation cache.

Hermetic: tiny GGUF files built here, a llama-server that is never started (its measures are given), a fictitious
machine. What each request does is tested in tests/test_model_files.py.
Skipped without a build of the interface (frontend/: npm ci, npm run build) or without a browser (variable CHROME to name one)."""

import base64
import json
import os
import shutil
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import test_web_app_chat as W  # its helpers for the menus (imported as a module: its tests do not run here)
import test_engine as T  # the fake engine and a server at the " this machine " level (imported as a module: its tests do not run here)

import cdp  # noqa: E402
from lutin import engines, hardware, llamacpp_sweep, llamacpp_tuning, model_fit, offline, web_app  # noqa: E402
from lutin import llamacpp_engine as ml  # noqa: E402
from lutin.llamacpp_engine import command_line, llamacpp  # noqa: E402
from test_model_files import HELP, adapter, model  # noqa: E402  # the tiny GGUF files
from test_web_app_chat import AXE, CHROME, SETTLED, WATCH  # noqa: E402

FORM = "document.querySelector('.add-file')"
EXTRAS = "document.querySelector('.extras')"
SETTINGS = "document.querySelector('#eset-cache-help')?.parentElement"
# What a finger must reach: the buttons, fields and lists of a part of the page, and the lines that hold a box to tick.
SMALL = (
    "[...%s.querySelectorAll('button, select, summary, input:not([type=checkbox]):not([type=radio]), label.check')]"
    ".filter(e => e.getClientRects().length && e.getBoundingClientRect().height < 43.5).map(e => e.outerHTML.slice(0, 90))"
)


class ModelFiles(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not web_app.built():
            raise unittest.SkipTest("no build of the interface in this copy (frontend/: npm ci, npm run build)")
        if not CHROME:
            raise unittest.SkipTest("no browser found (variable CHROME to name one)")
        profile = tempfile.mkdtemp(prefix="lutin-chrome-")
        cls.addClassCleanup(shutil.rmtree, profile, True)
        cls.page = cdp.Page(CHROME, profile, "1366,1000")
        cls.addClassCleanup(cls.page.fermer)
        cls.page.commande("Page.addScriptToEvaluateOnNewDocument", source=WATCH)

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="lutin-files-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.other = self.tmp / "other tool" / "models"
        self.engine = ml.LlamaCppEngine()
        self.speeds = {False: 10.0, True: 18.0}
        known = {"profil": hardware.demo_profile(), "quand": time.time() + 3600, "en_cours": False}

        def figures(_engine, _name, options):
            time.sleep(0.5)  # long enough for the page to show that it measures
            return {"ecriture": self.speeds["brouillon" in options], "lecture": 400, "ram_libre": 9, "vram_libre": 5}

        for patch in (
            mock.patch.dict(os.environ, {"LUTIN_TESTS": "1"}),
            mock.patch.dict(engines.CONTEXT, {"donnees": lambda: self.tmp}),
            mock.patch.dict(engines.ENGINES, {"llamacpp": self.engine}),
            mock.patch.dict(model_fit._state, known),
            mock.patch.object(offline, "is_active", lambda *a, **k: False),
            mock.patch.object(self.engine, "server_ready", lambda: Path("llama-server")),
            mock.patch.object(command_line, "server_help", lambda exe: HELP),
            mock.patch.object(llamacpp_sweep, "_figures", figures),
        ):
            patch.start()
            self.addCleanup(patch.stop)
        self.addCleanup(llamacpp.SERVER.update, {"mesures_refuse": frozenset()})
        llamacpp_tuning.STATE.update(llamacpp_tuning._blank())
        model(self.engine.models_folder() / "big.gguf", layers=12)
        model(self.engine.models_folder() / "small.gguf", layers=1)
        ml.configure("llamacpp", variante_installee="cpu", modele="big")
        settings = T.A.DATA / "reglages.json"
        before = settings.read_text(encoding="utf-8") if settings.exists() else None
        self.addCleanup(
            lambda: settings.unlink(missing_ok=True) if before is None else settings.write_text(before, "utf-8")
        )
        T.A.save_settings({"moteur": "llamacpp"})
        self.go("installed")
        self.page.attendre("document.querySelectorAll('.model-card').length === 2")

    def go(self, tab):
        self.page.aller(T.BASE + "/app/?again=%s#/models/%s" % (time.time(), tab))

    def js(self, expression):
        return self.page.evaluer(expression)

    def click(self, words, inside):
        button = (
            "[...(%s)?.querySelectorAll('button') ?? []].find(b => b.innerText.trim().startsWith(%s) && !b.disabled)"
        )
        button %= (inside, json.dumps(words))
        self.page.attendre("!!(%s)" % button)
        self.js("(%s).click()" % button)

    def fill(self, at, value, event="input"):
        self.page.attendre("!!(%s)" % at)
        self.js(
            "(e => { e.value = %s; e.dispatchEvent(new Event('%s', {bubbles: true})); })(%s)"
            % (json.dumps(str(value)), event, at)
        )

    def card(self, name):
        return "document.querySelector('.model-card[data-model=%s]')" % json.dumps(name)

    def says(self, at, words):
        self.page.attendre("(%s)?.innerText.includes(%s)" % (at, json.dumps(words)))

    def phone(self):
        self.page.commande(
            "Emulation.setDeviceMetricsOverride", width=390, height=844, deviceScaleFactor=1, mobile=True
        )
        self.addCleanup(self.page.commande, "Emulation.clearDeviceMetricsOverride")

    def picture(self, name, at):
        if folder := os.environ.get("LUTIN_SCREENSHOTS"):
            self.js("(%s).scrollIntoView({block: 'start'})" % at)
            self.page.attendre(SETTLED)
            data = self.page.commande("Page.captureScreenshot", format="png")["data"]
            Path(folder, name + ".png").write_bytes(base64.b64decode(data))

    def clean(self, at, name):
        """Nothing wider than the page, targets a finger can reach, both themes readable, no error."""
        self.assertLessEqual(self.js("document.documentElement.scrollWidth - innerWidth"), 0, name)
        self.assertEqual(self.js(SMALL % at), [], name)
        if AXE.is_file():
            self.js(AXE.read_text(encoding="utf-8"))
            for theme in ("light", "dark"):
                self.js("document.documentElement.dataset.theme = '%s'" % theme)
                self.page.attendre(SETTLED)
                found = self.js(
                    "axe.run(%s, {runOnly: {type: 'tag', values: ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa']}})"
                    ".then(r => r.violations.map(v => v.id + ' ' + v.nodes.map(n => n.html.slice(0, 160)).join(' | ')))"
                    % at
                )
                self.assertEqual(found, [], f"{name}, {theme}")
                self.picture(f"{name}-{theme}", at)
        self.assertEqual(self.js("window.__violations"), [], "the content policy")
        self.assertEqual(self.page.erreurs, [])

    def look_at(self, path):
        self.click("Ajouter un fichier de ce PC", FORM)
        self.fill(FORM + ".querySelector('input[type=text]')", path)
        self.click("Regarder", FORM)

    def test_a_file_of_another_tool_is_used_where_it_is_and_never_deleted(self):
        path = model(self.other / "mine-Q4_K_M.gguf")
        self.look_at(path)
        self.says(FORM, "mine-Q4_K_M")
        self.says(FORM, "Q4_K_M")
        self.assertTrue(self.js("!!%s.querySelector('.fit')" % FORM), "it says whether it fits")
        self.assertEqual(self.js(self.card("mine-Q4_K_M")), None, "nothing is added before the click")
        self.assertTrue(self.js(FORM + ".querySelector('input[type=radio]').checked"), "in place unless asked")
        self.clean(FORM, "add-file")
        self.click("Ajouter 1 modèle", FORM)
        self.says(self.card("mine-Q4_K_M"), "Fichier de ce PC")
        self.says(FORM, "Ajouté : mine-Q4_K_M.")
        self.assertFalse((self.engine.models_folder() / path.name).exists(), "nothing was copied")
        W.choose_other(self.page, self.card("mine-Q4_K_M") + ".querySelector('.others')", "Retirer de la liste")
        self.says(self.card("mine-Q4_K_M"), "Son fichier reste sur le disque.")
        self.click("Oui, retirer", self.card("mine-Q4_K_M"))
        self.page.attendre("!%s" % self.card("mine-Q4_K_M"))
        self.assertTrue(path.is_file())
        self.says("document.body", "Retrait de la liste de mine-Q4_K_M")
        self.assertNotIn("Suppression de mine", self.js("document.body.innerText"))

    def test_the_folder_of_another_tool_can_be_copied_and_says_what_cannot_be_used(self):
        self.phone()
        model(self.other / "someone" / "first-Q4_K_M.gguf")
        model(self.other / "someone" / "second-Q4_K_M.gguf")
        adapter(self.other / "someone" / "style.gguf")
        self.look_at(self.other)
        self.page.attendre("%s.querySelectorAll('li').length === 3" % FORM)
        self.assertEqual(self.js("%s.querySelectorAll('li input:disabled').length" % FORM), 1, "the adapter")
        self.clean(FORM, "add-folder-phone")
        self.js(
            "[...%s.querySelectorAll('li input')].filter(i => i.checked !== i.value.includes('first')).forEach(i => i.click())"
            % FORM
        )
        self.js(FORM + ".querySelectorAll('input[type=radio]')[1].click()")
        self.click("Copier 1 modèle", FORM)
        self.page.attendre("!!%s" % self.card("first-Q4_K_M"), 30)
        self.assertTrue((self.engine.models_folder() / "first-Q4_K_M.gguf").is_file())
        self.assertNotIn("Fichier de ce PC", self.js(self.card("first-Q4_K_M") + ".innerText"))
        self.assertTrue((self.other / "someone" / "first-Q4_K_M.gguf").is_file())

    def test_what_is_wrong_is_said_beside_the_field(self):
        self.click("Ajouter un fichier de ce PC", FORM)
        self.page.attendre("document.activeElement === %s.querySelector('input[type=text]')" % FORM)
        self.page.commande("Input.insertText", text=str(self.other / "nobody.gguf"))
        for kind in ("keyDown", "keyUp"):
            self.page.commande(
                "Input.dispatchKeyEvent", type=kind, key="Enter", code="Enter", windowsVirtualKeyCode=13, text="\r"
            )
        self.page.attendre("%s.querySelector('[role=alert]')?.innerText.length > 10" % FORM)
        self.assertEqual(self.page.erreurs, [])

    def test_an_adapter_is_added_with_its_strength_then_removed(self):
        self.phone()
        path = adapter(self.other / "style.gguf", layers=12)
        wrong = adapter(self.other / "foreign.gguf", architecture="qwen3")
        W.choose_other(self.page, self.card("big") + ".querySelector('.others')", "Compléter ce modèle")
        field = EXTRAS + ".querySelector('.adapters input[type=text]')"
        self.fill(field, wrong)
        self.click("Ajouter l'adaptateur", EXTRAS)
        self.page.attendre("%s.querySelector('.adapters [role=alert]')?.innerText.length > 10" % EXTRAS)
        self.assertEqual(self.engine.adapters("big"), [])
        self.fill(field, path)
        self.click("Ajouter l'adaptateur", EXTRAS)
        self.says(self.card("big"), "+ style (force 1)")
        self.fill(EXTRAS + ".querySelector('.adapters input[type=number]')", 0.5, "change")
        self.page.attendre("/force 0[.,]5/.test(%s.innerText)" % self.card("big"))
        self.clean(EXTRAS, "extras-phone")
        self.click("Retirer", EXTRAS + ".querySelector('.adapters')")
        self.page.attendre("!%s.innerText.includes('+ style')" % self.card("big"))
        self.assertTrue(path.is_file())
        self.click("Fermer", EXTRAS)
        self.page.attendre("!%s" % EXTRAS)

    def test_a_helper_model_is_measured_and_kept_only_when_it_is_faster(self):
        W.choose_other(self.page, self.card("big") + ".querySelector('.others')", "Compléter ce modèle")
        self.page.attendre("%s.querySelectorAll('.draft option').length === 1" % EXTRAS)
        self.click("Mesurer", EXTRAS + ".querySelector('.draft')")
        self.says(EXTRAS, "Mesure en cours")
        self.page.attendre("%s.innerText.includes('small l\\'aide en ce moment.')" % EXTRAS, 30)
        self.says(EXTRAS, "1,8 fois plus vite : gardé")
        self.says(self.card("big"), "Aidé par small")
        gap = "%s.querySelector('.draft .field').getBoundingClientRect().height" % EXTRAS
        self.assertLess(self.js(gap), 120, "no hole under the list")
        self.clean(EXTRAS, "extras-draft")
        self.speeds[True] = 9.0
        self.click("Mesurer", EXTRAS + ".querySelector('.draft')")
        self.page.attendre("%s.innerText.includes('pas gardé')" % EXTRAS, 30)
        self.page.attendre("!%s.innerText.includes('Aidé par')" % self.card("big"))
        self.js(EXTRAS + ".querySelector('.draft summary').click()")
        self.click("Le garder sans mesurer", EXTRAS)
        self.says(self.card("big"), "Aidé par small")
        self.click("Ne plus utiliser", EXTRAS)
        self.page.attendre("!%s.innerText.includes('Aidé par')" % self.card("big"))

    def test_the_cache_and_flash_attention_are_chosen_in_the_advanced_settings(self):
        self.phone()
        self.go("engines")
        row = "[...document.querySelectorAll('li')].find(l => l.innerText.includes('llama.cpp') && [...l.querySelectorAll('button')].some(b => b.innerText.trim().startsWith('Réglages')))"
        self.click("Réglages", row)
        self.page.attendre("!!(%s)" % SETTINGS)
        lists = "[...document.querySelectorAll('select[aria-describedby^=eset-]')]"
        self.assertEqual(self.js(lists + ".map(s => s.value)"), ["auto", "auto"])
        self.fill(lists + "[0]", "q8_0", "change")
        self.fill(lists + "[1]", "on", "change")
        self.clean(SETTINGS, "cache-phone")
        self.picture("cache-phone", "document.querySelector('[aria-describedby=eset-cache-help]').parentElement")
        self.js(
            "[...document.querySelector('#eset-flash-help').parentElement.querySelectorAll('.actions button')]"
            ".find(b => b.compareDocumentPosition(document.querySelector('#eset-flash-help')) & 2).click()"
        )
        end = time.monotonic() + 10
        while not self.engine.config().get("type_cache") and time.monotonic() < end:
            time.sleep(0.05)
        kept = self.engine.config()
        self.assertEqual((kept["type_cache"], kept["attention_flash"]), ("q8_0", "on"))


if __name__ == "__main__":
    unittest.main()
