"""What the person sees when the engine cannot start the model: why, in plain words, and the ways out in one click.

In a real Chrome, against a real server; the start of the engine alone is replaced by its refusal.
Skipped without a build of the interface (frontend/: npm ci, npm run build) or without a browser (variable CHROME to name one)."""

import unittest
from unittest import mock

import test_web_app_chat as W  # the harness: the browser, the server and the helpers (imported as a module: its tests do not run here)

from lutin import agent
from lutin.llamacpp_engine import start_failure

T, js = W.T, W.js
CARD = (
    "document.querySelector('.thread .failure')"  # with the answer: still there when one comes back to the conversation
)
SEND = "document.querySelector('.composer button[type=submit]')"


class EngineFailure(unittest.TestCase):
    eventually = W.Chat.eventually
    press = W.Chat.press
    axe = W.Chat.axe
    axe_violations = W.Chat.axe_violations
    picture = W.Chat.picture
    write = W.Chat.write

    @classmethod
    def setUpClass(cls):
        W.Chat.setUpClass.__func__(cls)

    def test_the_cause_and_the_ways_out_are_there_and_the_request_is_sent_again(self):
        p = self.page
        failed = start_failure.error(start_failure.Failure(start_failure.ARCHITECTURE, what="mistral9"), "Big model")
        p.aller(T.BASE + "/app/#/chat")
        p.attendre("!!document.querySelector('#message')")
        with mock.patch.object(agent, "agent_loop", side_effect=failed):
            self.write("Bonjour")
            p.evaluer(f"{SEND}.click()")
            p.attendre(f"!!{CARD}", 15)
        said = p.evaluer(f"{CARD}.innerText")
        self.assertIn("trop récent", said)
        self.assertNotIn("inattendue", said)
        self.assertEqual(p.evaluer(f"{CARD}.querySelector('a.button').getAttribute('href')"), "#/models/engines")
        self.assertEqual(
            p.evaluer("document.querySelectorAll('.dock .problem, .dock .failure').length"), 0, "said once"
        )
        self.assertEqual(self.axe_violations(), [])
        self.picture("engine-failure")
        conversation = p.evaluer("location.hash")
        p.evaluer("location.hash = '#/models'")
        p.attendre(f"!{CARD}")
        p.evaluer(f"location.hash = {js(conversation)}")
        p.attendre(f"!!{CARD}?.innerText.includes('trop récent')", 15)
        T.SCENARIO.append([{"content": "Me voici."}])
        p.evaluer(f"{CARD}.querySelector('button').click()")
        p.attendre("(document.querySelector('.thread')?.innerText ?? '').includes('Me voici.')", 15)
        self.assertFalse(p.evaluer(f"!!{CARD}"))


if __name__ == "__main__":
    unittest.main()
