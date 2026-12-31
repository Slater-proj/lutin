"""The encrypted store of secrets on the page (ADR 0061), in a real Chrome against a real server: the secrets of 2.2 that
wait, encrypted only after a second click; a password set, asked again and typed; a store that does not open here.

Skipped without a build of the interface (frontend/: npm ci, npm run build) or without a browser (variable CHROME to name one)."""

import json
import os
import shutil
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import test_engine as T  # the fake engine and a server at the " this machine " level (imported as a module: its tests do not run here)

import cdp  # noqa: E402
from lutin import github, sealed_store, secret_files, secret_vault, web_app  # noqa: E402
from test_web_app_chat import AXE, CHROME, SETTLED, WATCH  # noqa: E402  # the browser lookup and the policy watcher of the Chat page test

VALUE = "ghp_" + os.urandom(12).hex()  # drawn when the test runs: no key-like text in the repository
PASSWORD = "a long password"
BOX = "document.querySelector('.vault .store')"
FILL = "(() => { const box = %s; box.value = %s; box.dispatchEvent(new Event('input', {bubbles: true})); })()"


class Secrets(unittest.TestCase):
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
        self.store = secret_files.store(T.A.DATA)
        self.clean()
        self.addCleanup(self.clean)
        for patch in (
            mock.patch.object(sealed_store, "SCRYPT", {"n": 2**4, "r": 8, "p": 1}),
            mock.patch.dict(os.environ, {"LUTIN_TESTS": "1", "GITHUB_TOKEN": "", "LUTIN_SECRETS_PASSWORD": ""}),
        ):
            patch.start()
            self.addCleanup(patch.stop)

    def clean(self):
        self.store.lock()
        for path in [*Path(T.A.DATA).glob("sealed_secrets*"), T.A.DATA / "github.json", secret_vault.path()]:
            path.unlink(missing_ok=True)

    def open_it(self):
        self.page.aller(T.BASE + "/app/?again=%s#/settings/safety" % time.time())
        self.page.attendre("!!(%s)" % BOX)

    def js(self, expression):
        return self.page.evaluer(expression)

    def press(self, words):
        button = "[...%s.querySelectorAll('button')].find(b => b.innerText.includes(%s) && !b.disabled)" % (
            BOX,
            json.dumps(words),
        )
        self.page.attendre("!!(%s)" % button)
        self.js("(%s).click()" % button)

    def type(self, place, text):
        self.js(FILL % (f"{BOX}.querySelectorAll('input[type=password]')[{place}]", json.dumps(text)))

    def wait_for(self, words):
        self.page.attendre("%s.innerText.includes(%s)" % (BOX, json.dumps(words)))

    def accessible(self, where):
        if not AXE.is_file():
            return
        self.js(AXE.read_text(encoding="utf-8") + ";true")
        for theme in ("light", "dark"):
            self.js("document.documentElement.dataset.theme = %s" % json.dumps(theme))
            self.page.attendre(SETTLED)  # half-way between two themes, the colours are neither's
            found = self.page.evaluer(
                "axe.run('.vault', {resultTypes: ['violations']}).then(r => r.violations.map(v => v.id + ' ' + v.nodes[0].target))"
            )
            self.assertEqual(found, [], f"{where}, {theme}")

    def test_the_secrets_of_2_2_are_encrypted_after_a_second_click(self):
        kept = T.A.DATA / "github.json"
        kept.write_text(json.dumps({"jeton": VALUE}), encoding="utf-8")
        self.open_it()
        self.wait_for("attendent d'être chiffrés")
        self.wait_for("GitHub")
        self.accessible("secrets that wait")
        self.press("Les chiffrer")
        self.wait_for("lutin secrets undo")
        self.assertIn(VALUE, kept.read_text(encoding="utf-8"), "nothing before the second click")
        self.press("Chiffrer maintenant")
        self.wait_for("Secrets chiffrés")
        self.assertNotIn(VALUE, kept.read_text(encoding="utf-8"))
        self.assertEqual(github.github_token(), VALUE)
        self.assertNotIn(VALUE, self.js("document.body.innerText"))
        self.assertEqual(self.page.erreurs, [])

    def test_a_password_is_set_then_asked_again(self):
        secret_vault.put("DEPLOY_TOKEN", VALUE)
        self.open_it()
        self.js(BOX + ".querySelector('details').open = true")
        self.type(0, PASSWORD)
        self.type(1, "something else")
        self.wait_for("Les deux saisies diffèrent")
        self.type(1, PASSWORD)
        self.press("Enregistrer le mot de passe")
        self.wait_for("Mot de passe enregistré")
        self.assertEqual(self.js(BOX + ".querySelector('input[type=password]').value"), "", "it leaves the page")
        self.accessible("a store with a password")
        self.store.lock()  # as after a restart
        self.open_it()
        self.wait_for("Coffre verrouillé")
        self.accessible("a locked store")
        self.type(0, "not this one")
        self.press("Ouvrir le coffre")
        self.wait_for("n'ouvre pas le coffre")
        self.assertIsNone(self.store.value("vault/DEPLOY_TOKEN"))
        self.type(0, PASSWORD)
        self.press("Ouvrir le coffre")
        self.wait_for("Coffre ouvert")
        self.assertEqual(self.store.value("vault/DEPLOY_TOKEN"), VALUE)

    def test_a_store_that_does_not_open_here_gives_way_to_a_new_one(self):
        secret_vault.put("DEPLOY_TOKEN", VALUE)
        self.store.path.write_text("{", encoding="utf-8")
        self.open_it()
        self.wait_for("Coffre abîmé")
        self.accessible("a damaged store")
        self.press("Ouvrir un nouveau coffre…")
        self.wait_for("rien n'est supprimé")
        self.press("Ouvrir un nouveau coffre")
        self.wait_for("Saisis à nouveau tes secrets")
        self.assertEqual((self.store.state(), secret_vault.names()), ("ready", []))
        self.assertEqual(len(list(Path(T.A.DATA).glob("sealed_secrets.json.old-*"))), 1)


if __name__ == "__main__":
    unittest.main()
