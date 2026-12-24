"""The saved-prompts manager (Extensions > Saved prompts) in a real Chrome, against a real server (the harness of tests/test_web_app_chat.py): a prompt is written,
listed, changed, called back by its slash command's text and deleted, a name that is a command of Lutin is refused, and the screen is clean for axe-core.
Hermetic: the prompts of the temporary data folder are removed. Skipped without a build of the interface or without a browser."""

import json
import unittest

import test_web_app_chat as W  # the harness: the browser, the server and the helpers (imported as a module: its tests do not run here)

T = W.T

from lutin import prompt_library  # noqa: E402

SET = "(id, value) => { const box = document.querySelector(id); box.value = value; box.dispatchEvent(new Event('input', {bubbles: true})); }"


class SavedPrompts(unittest.TestCase):
    setUpClass = classmethod(W.Chat.setUpClass.__func__)
    eventually = W.Chat.eventually
    press = W.Chat.press
    axe = W.Chat.axe
    axe_violations = W.Chat.axe_violations

    def setUp(self):
        self.page.aller(T.BASE + "/app/#/chat")
        self.page.evaluer("window.__old = true; location.reload()")
        self.page.attendre("!window.__old && (!!document.querySelector('#message'))", 10)

    def tearDown(self):
        for entry in prompt_library.listing():
            prompt_library.delete(entry["name"])

    def submit(self, name, text):
        form = "document.querySelector('[data-testid=saved-prompts] .add')"
        script = "(() => { const set = %s; " % SET
        if name is not None:
            script += "set('#prompt-name', %s); " % json.dumps(name)
        script += "set('#prompt-text', %s); %s.requestSubmit(); })()" % (json.dumps(text), form)
        self.page.evaluer(script)

    def test_a_prompt_is_written_listed_changed_and_deleted(self):
        p = self.page
        p.evaluer("location.hash = '#/extensions/prompts'")
        p.attendre("!!document.querySelector('#prompt-name')")
        self.assertTrue(p.evaluer("!!document.querySelector('.prompts-empty')"), "no prompt yet: the page says so")
        self.submit("recap", "Résume en 3 points : $ARGUMENTS")
        p.attendre("!!document.querySelector('[data-prompt=recap]')")
        self.assertEqual(prompt_library.read("recap"), "Résume en 3 points : $ARGUMENTS")
        self.assertIn("/recap", p.evaluer("document.querySelector('[data-prompt=recap]').innerText"))
        self.assertIn("Résume en 3 points", p.evaluer("document.querySelector('[data-prompt=recap]').innerText"))
        # changed: the name stays, the text is the one the server holds
        p.evaluer(
            "[...document.querySelectorAll('[data-prompt=recap] .button')].find(b => b.innerText === 'Modifier').click()"
        )
        p.attendre("document.querySelector('#prompt-text').value.startsWith('Résume en 3')")
        self.assertFalse(p.evaluer("!!document.querySelector('#prompt-name')"), "the name of a prompt is not changed")
        self.submit(None, "Résume en 1 phrase : $ARGUMENTS")
        p.attendre("document.querySelector('[data-prompt=recap]').innerText.includes('1 phrase')")
        self.assertEqual(prompt_library.read("recap"), "Résume en 1 phrase : $ARGUMENTS")
        self.assertEqual(len(prompt_library.listing()), 1, "changing is not adding")
        if W.AXE.is_file():
            self.axe("on the saved prompts")
        # deleted, after a question
        p.evaluer(
            "[...document.querySelectorAll('[data-prompt=recap] .button')].find(b => b.innerText === 'Supprimer').click()"
        )
        p.attendre("!!document.querySelector('[data-prompt=recap] .confirm')")
        self.assertEqual(len(prompt_library.listing()), 1, "asking is not deleting")
        p.evaluer("document.querySelector('[data-prompt=recap] .confirm .danger').click()")
        p.attendre("!!document.querySelector('.prompts-empty')")
        self.assertEqual(prompt_library.listing(), [])
        self.assertEqual(p.erreurs, [])

    def test_a_name_that_is_a_command_of_lutin_is_refused_before_it_is_sent(self):
        p = self.page
        p.evaluer("location.hash = '#/extensions/prompts'")
        p.attendre("!!document.querySelector('#prompt-name')")
        p.evaluer("(() => { const set = %s; set('#prompt-name', 'help'); set('#prompt-text', 'Un texte'); })()" % SET)
        p.attendre("!!document.querySelector('#prompt-name-help ~ .problem')")
        self.assertTrue(
            p.evaluer("document.querySelector('[data-testid=saved-prompts] .add button[type=submit]').disabled")
        )
        self.assertEqual(prompt_library.listing(), [])


if __name__ == "__main__":
    unittest.main()
