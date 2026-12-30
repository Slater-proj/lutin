"""The form the model puts to the person (lutin.forms, 2.1), in a real Chrome, against a real server and the fake engine of tests/test_engine.py.

What is fixed here: the form the model asked for shows above the message box as fields (one choice, several choices, an answer of one's own, yes/no, a
text), what the model wrote is shown as text and not as markup, a required question left empty is pointed at and nothing is sent, the answers go as the
next message at once and the model reads them, Escape closes the form, the card passes the automatic accessibility checks and the content security policy.
Skipped without a build of the interface (frontend/: npm ci, npm run build) or without a browser (variable CHROME to name one)."""

import base64
import json
import os
import shutil
import tempfile
import time
import unittest
from pathlib import Path

import test_api_v1_turns as U  # its caller of the v1 API, on the server of tests/test_engine.py
import test_engine as T  # the fake engine and a server at the " this machine " level (imported as a module: its tests do not run here)

import cdp  # noqa: E402
from lutin import web_app  # noqa: E402
from test_web_app_chat import AXE, CHROME, SETTLED, WATCH  # noqa: E402  # the browser lookup and the policy watcher of the Chat page test

FORM = {
    "titre": "Valider les <b>ADR</b>",
    "intro": "Deux décisions attendent.",
    "questions": [
        {"question": "Moteur par défaut", "type": "choix", "options": ["llama.cpp", "Ollama"], "defaut": "Ollama"},
        {"question": "Plateformes", "type": "choix_multiple", "options": ["Windows", "Linux", "macOS"]},
        {"question": "Garder SQLite ?", "type": "oui_non"},
        {"question": "Remarques", "type": "texte_long", "requis": False},
    ],
}


def js(value):
    return json.dumps(value)


class FormPage(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not web_app.built():
            raise unittest.SkipTest("no build of the interface in this copy (frontend/: npm ci, npm run build)")
        if not CHROME:
            raise unittest.SkipTest("no browser found (variable CHROME to name one)")
        profile = tempfile.mkdtemp(prefix="lutin-chrome-")
        cls.addClassCleanup(shutil.rmtree, profile, True)
        cls.page = cdp.Page(CHROME, profile, "1280,1200")
        cls.addClassCleanup(cls.page.fermer)
        cls.page.commande("Page.addScriptToEvaluateOnNewDocument", source=WATCH)

    def ask(self, again):
        conversation = T.appel("POST", "/conversations", {}, attendu=201)["id"]
        T.chat(
            "Pose-moi les questions pour valider les ADR", conversation, reponses=[[T.appel_outil("demander", **FORM)]]
        )
        self.page.aller(T.BASE + "/app/?again=%s#/chat/%s" % (again, conversation))
        self.page.attendre("!!document.querySelector('.dock .form fieldset')")
        return conversation

    def server_form(self, conversation):
        status, body = U.api("GET", "/api/v1/conversations/%s/form" % conversation)
        self.assertEqual(status, 200, body)
        return body["form"]

    def click(self, question, label):
        """Clicks the choice `label` of the question numbered `question` (from 1)."""
        found = self.page.evaluer(
            "(() => { const box = document.querySelectorAll('.dock .form fieldset')[%d];"
            " const pick = [...box.querySelectorAll('label.pick')].find(l => l.innerText.trim() === %s);"
            " if (!pick) return false; pick.querySelector('input').click(); return true; })()"
            % (question - 1, js(label))
        )
        self.assertTrue(found, "no choice %r in question %d" % (label, question))

    def type_in(self, selector, text):
        self.page.evaluer(
            "(() => { const field = document.querySelector(%s); field.value = %s;"
            " field.dispatchEvent(new Event('input', {bubbles: true})); })()" % (js(selector), js(text))
        )

    def picture(self, name):
        """A screenshot of the page into the folder named by LUTIN_SCREENSHOTS, when there is one (for the review of the pages by a person)."""
        folder = os.environ.get("LUTIN_SCREENSHOTS")
        if folder:
            Path(folder).mkdir(parents=True, exist_ok=True)
            data = self.page.commande("Page.captureScreenshot", format="png", captureBeyondViewport=True)["data"]
            (Path(folder) / (name + ".png")).write_bytes(base64.b64decode(data))

    def axe(self, where):
        if not AXE.is_file():
            return
        p = self.page
        if not p.evaluer("typeof axe === 'object'"):
            p.evaluer(AXE.read_text(encoding="utf-8"))
        p.attendre(SETTLED)  # half-way through a fade, the colours are not those of the design
        found = json.loads(
            p.evaluer(
                "axe.run(document, {runOnly: {type: 'tag', values: ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa']}}).then(r => JSON.stringify(r.violations.map(v => ({id: v.id, help: v.help, nodes: v.nodes.slice(0, 3).map(n => n.target.join(' '))}))))"
            )
        )
        self.assertEqual(found, [], "accessibility violations %s: %s" % (where, json.dumps(found, ensure_ascii=False)))

    def test_1_the_form_is_filled_in_and_the_answers_go_as_the_next_message(self):
        p = self.page
        conversation = self.ask(1)
        card = p.evaluer("document.querySelector('.dock .form').innerText")
        self.assertIn("Valider les <b>ADR</b>", card, "what the model wrote is shown as text, not as markup")
        self.assertFalse(p.evaluer("!!document.querySelector('.dock .form h2 b')"))
        self.assertIn("Deux décisions attendent.", card)
        self.assertEqual(p.evaluer("document.querySelectorAll('.dock .form fieldset').length"), 4)
        self.assertTrue(
            p.evaluer("document.querySelector('.dock .form fieldset').contains(document.activeElement)"),
            "the first field has the focus",
        )
        self.assertTrue(
            p.evaluer(
                "[...document.querySelectorAll('.dock .form fieldset')[0].querySelectorAll('input')].find(i => i.checked).value === 'Ollama'"
            ),
            "the answer the model recommends is chosen already",
        )
        self.axe("on a form put by the model")
        self.picture("form")
        self.addCleanup(p.commande, "Emulation.clearDeviceMetricsOverride")
        for width, height in ((1440, 1000), (1280, 660), (390, 844), (360, 640)):
            p.commande(
                "Emulation.setDeviceMetricsOverride",
                width=width,
                height=height,
                deviceScaleFactor=1,
                mobile=width < 600,
            )
            p.attendre("innerHeight === %d" % height)
            p.attendre(SETTLED)
            self.picture(f"form-{width}x{height}")
            seen = p.evaluer(
                "(() => { const at = s => document.querySelector(s).getBoundingClientRect(); const send = at('.dock .form button[type=submit]');"
                " return [send.bottom <= at('.dock .over').bottom, send.top >= at('.dock .form .questions').bottom, at('.dock .form .questions').height > 40,"
                " at('.meter').bottom <= at('.main').bottom]; })()"
            )
            self.assertEqual(seen, [True] * 4, f"only the questions scroll at {width}×{height}")
        p.commande("Emulation.clearDeviceMetricsOverride")
        for shown in ("!%s", "!!%s"):  # folded to its title, then back, with what it asks
            p.evaluer("document.querySelector('.dock .form .fold').click()")
            p.attendre(shown % "document.querySelector('.dock .form fieldset').offsetParent")

        # Required questions left empty: pointed at, nothing is sent.
        p.evaluer("document.querySelector('.dock .form button[type=submit]').click()")
        p.attendre("document.querySelectorAll('.dock .form fieldset.unanswered').length === 2")
        time.sleep(0.3)
        self.assertIsNotNone(self.server_form(conversation), "nothing was sent")
        self.axe("on a form with questions left empty")
        self.picture("form-unanswered")

        self.click(1, "Autre…")
        p.attendre("!!document.querySelector('.dock .form fieldset input.own')")
        self.type_in(".dock .form fieldset input.own", "vLLM")
        self.click(2, "Linux")
        self.click(2, "macOS")
        self.click(3, "Non")
        T.SCENARIO[:] = [[{"content": "Merci, je note : vLLM."}]]
        p.evaluer("document.querySelector('.dock .form button[type=submit]').click()")
        p.attendre(
            "!document.querySelector('.dock .form') && document.querySelector('.thread-area').innerText.includes('Merci, je note')"
        )
        sent = json.dumps(T.RECUES[-1]["messages"], ensure_ascii=False)
        self.assertIn("Réponses au formulaire « Valider les <b>ADR</b> »", sent)
        self.assertIn("- Moteur par défaut : vLLM", sent)
        self.assertIn("- Plateformes : Linux, macOS", sent)
        self.assertIn("- Garder SQLite ? : non", sent)
        self.assertIn("- Remarques : (sans réponse)", sent)
        self.assertIsNone(self.server_form(conversation))
        self.assertEqual(p.evaluer("window.__violations"), [], "the content security policy blocked something")

    def test_2_escape_closes_the_form_and_nothing_is_sent(self):
        p = self.page
        conversation = self.ask(2)
        asked = len(T.RECUES)
        p.evaluer(
            "document.querySelector('.dock .form fieldset input').dispatchEvent(new KeyboardEvent('keydown', {key: 'Escape', bubbles: true}))"
        )
        p.attendre("!document.querySelector('.dock .form')")
        time.sleep(0.3)
        self.assertIsNone(self.server_form(conversation), "closed: it no longer waits")
        self.assertEqual(len(T.RECUES), asked, "closing sends nothing to the model")

    def test_2b_escape_after_typing_asks_before_dropping_the_answers(self):
        p = self.page
        conversation = self.ask("2b")
        self.click(1, "Autre…")
        p.attendre("!!document.querySelector('.dock .form fieldset input.own')")
        self.type_in(".dock .form fieldset input.own", "vLLM")
        escape = (
            "document.querySelector('.dock .form fieldset input.own')"
            ".dispatchEvent(new KeyboardEvent('keydown', {key: 'Escape', bubbles: true}))"
        )
        p.evaluer(escape)
        p.attendre("!!document.querySelector('.dock .form .closing')")
        time.sleep(0.3)
        self.assertIsNotNone(self.server_form(conversation), "the first Escape only asks")
        p.evaluer(
            "[...document.querySelectorAll('.dock .form .closing button')].find(b => b.innerText === 'Le garder').click()"
        )
        p.attendre("!document.querySelector('.dock .form .closing')")
        self.assertEqual(p.evaluer("document.querySelector('.dock .form fieldset input.own').value"), "vLLM")
        p.evaluer(escape)
        p.attendre("!!document.querySelector('.dock .form .closing')")
        p.evaluer(escape)  # a second Escape confirms
        p.attendre("!document.querySelector('.dock .form')")
        self.assertIsNone(self.server_form(conversation), "closed on the server")

    def test_3_questions_written_in_the_answer_are_shown_as_a_form_under_it(self):
        p = self.page
        written = "Voici un petit test.\n\n1. Which sentence is correct?\na) She don't like coffee.\nb) She doesn't like coffee.\n\n2. Depuis quand apprends-tu l'anglais ?"
        conversation = T.appel("POST", "/conversations", {}, attendu=201)["id"]
        T.chat("Teste mon niveau d'anglais", conversation, reponses=[[{"content": written}]])
        p.aller(T.BASE + "/app/?again=3#/chat/%s" % conversation)
        p.attendre("!!document.querySelector('.dock .form fieldset')")
        card = p.evaluer("document.querySelector('.dock .form').innerText")
        self.assertIn("Lutin a repris ces questions de la réponse", card)
        self.assertEqual(p.evaluer("document.querySelectorAll('.dock .form fieldset').length"), 2)
        self.assertEqual(
            p.evaluer(
                "document.querySelectorAll('.dock .form fieldset')[0].querySelectorAll('input[type=radio]').length"
            ),
            3,
            "two choices and « Autre »",
        )
        self.assertIn("Voici un petit test.", p.evaluer("document.body.innerText"), "the answer stays as written")
        self.axe("on a form read from the answer")

    def test_4_answering_while_a_message_is_being_edited_keeps_the_history_and_the_edit(self):
        p = self.page
        written = "Petit test.\n\n1. Which sentence is correct?\na) She don't like coffee.\nb) She doesn't like coffee.\n\n2. Depuis quand apprends-tu ?"
        conversation = T.appel("POST", "/conversations", {}, attendu=201)["id"]
        T.chat("Teste-moi", conversation, reponses=[[{"content": written}]])
        p.aller(T.BASE + "/app/?again=4#/chat/%s" % conversation)
        p.attendre("!!document.querySelector('.dock .form fieldset')")
        p.evaluer("document.querySelectorAll('.thread .mine .edit')[0].click()")
        p.attendre("!!document.querySelector('.editing')")
        self.assertEqual(p.evaluer("document.querySelector('#message').value"), "Teste-moi")
        T.SCENARIO[:] = [[{"content": "Corrigé, bravo."}]]
        p.evaluer("document.querySelector('.dock .form button[type=submit]').click()")
        p.attendre("document.querySelector('.thread-area').innerText.includes('Corrigé, bravo.')")
        p.attendre("!!document.querySelector('.composer button[type=submit]')")
        sent = [m["content"] for m in T.RECUES[-1]["messages"] if m["role"] == "user"]
        self.assertEqual(sent[0], "Teste-moi", "the answers did not replace the message being edited")
        self.assertTrue(sent[-1].startswith("Réponses au formulaire"), sent)
        self.assertEqual(
            p.evaluer("[document.querySelector('#message').value, !!document.querySelector('.editing')]"),
            ["Teste-moi", True],
            "the edit in progress is left as it was",
        )


if __name__ == "__main__":
    unittest.main()
