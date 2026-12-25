"""An answer that goes on, is corrected or has other versions, in a real Chrome. What must hold: the page shows what is stored, the model reads what the
page shows, and nothing the person had is lost.
Skipped without a build of the interface (frontend/: npm ci, npm run build) or without a browser (variable CHROME to name one)."""

import json
import unittest

import test_web_app_chat as W  # the harness: the browser, the server and the helpers (imported as a module: its tests do not run here)
import test_web_app_races as R

T, js = W.T, W.js
THREAD = R.THREAD
GO_ON = "document.querySelector('.thread .go-on')"
CORRECT = "[...document.querySelectorAll('.thread .correct-this')].at(-1)"
VERSIONS = "document.querySelector('.thread .versions')"


class Answers(unittest.TestCase):
    eventually = W.Chat.eventually
    press = W.Chat.press
    axe = W.Chat.axe
    axe_violations = W.Chat.axe_violations
    picture = W.Chat.picture
    setUpClass = classmethod(R.Races.setUpClass.__func__)
    setUp = R.Races.setUp
    conversation = R.Races.conversation
    load = R.Races.load
    visit = R.Races.visit
    click_conversation = R.Races.click_conversation
    fill = R.Races.fill
    enter = R.Races.enter
    ended = R.Races.ended

    def tearDown(self):
        self.page.commande("Emulation.clearDeviceMetricsOverride")

    def messages(self, identifier):
        return T.appel("GET", "/conversations/%s" % identifier)["messages"]

    def ask(self, identifier, text, answer):
        T.SCENARIO[:] = [answer]
        self.fill(text)
        self.enter()
        self.page.attendre(THREAD + ".includes(%s)" % js(answer[0]["content"]))
        self.ended(identifier)

    def test_1_an_answer_at_its_longest_goes_on_from_its_last_word(self):
        p = self.page
        one = self.conversation("A")
        self.visit(one, "Answer A1")
        self.assertFalse(p.evaluer("!!" + GO_ON), "an answer that has its end offers nothing to go on with")
        self.ask(one, "Tell me of the sea", [{"content": "The sea is very"}, {"done_reason": "length"}])
        p.attendre("!!" + GO_ON)
        self.assertIn("longueur maximale", p.evaluer(THREAD))
        self.picture("answer-unfinished")
        self.fill("what I was typing")
        T.SCENARIO[:] = [[{"content": " deep and blue."}]]
        self.press(GO_ON)
        p.attendre(THREAD + ".includes('The sea is very deep and blue.')")
        self.ended(one)
        p.attendre("!" + GO_ON)
        self.assertEqual(p.evaluer("document.querySelector('#message').value"), "what I was typing")
        self.assertEqual([m["role"] for m in self.messages(one)].count("user"), 2, "no message was added")
        self.assertEqual(self.messages(one)[-1]["content"], "The sea is very deep and blue.")

    def test_2_an_answer_is_corrected_in_its_place(self):
        p = self.page
        one = self.conversation("A")
        self.visit(one, "Answer A1")
        self.press(CORRECT)
        p.attendre("document.activeElement?.id === 'correct-answer'")
        self.assertEqual(p.evaluer("document.querySelector('#correct-answer').value"), "Answer A1")
        self.axe("on an answer being corrected")
        self.picture("answer-correct")
        for kind in ("keyDown", "keyUp"):
            p.commande("Input.dispatchKeyEvent", type=kind, key="Escape", code="Escape", windowsVirtualKeyCode=27)
        p.attendre("!document.querySelector('#correct-answer')")
        self.assertIn("Answer A1", p.evaluer(THREAD))
        self.press(CORRECT)
        p.attendre("!!document.querySelector('#correct-answer')")
        p.evaluer(
            "(() => { const box = document.querySelector('#correct-answer'); box.value = 'The mast is 12 m high.';"
            " box.dispatchEvent(new Event('input', {bubbles: true})); })()"
        )
        p.evaluer("location.hash = '#/memory'")  # looked up elsewhere: what was typed is still there
        p.attendre("!document.querySelector('#correct-answer')")
        self.click_conversation(one, "Request A1")
        p.attendre("!!document.querySelector('#correct-answer')")
        self.assertEqual(p.evaluer("document.querySelector('#correct-answer').value"), "The mast is 12 m high.")
        self.press("document.querySelector('.correct [type=submit]')")
        p.attendre("!document.querySelector('#correct-answer') && %s.includes('The mast is 12 m high.')" % THREAD)
        self.assertIn("corrigée par toi", p.evaluer(THREAD))
        T.RECUES.clear()
        self.ask(one, "And the hull?", [{"content": "Steel."}])
        sent = json.dumps([body for body in T.RECUES if body.get("tools")], ensure_ascii=False)
        self.assertIn("The mast is 12 m high.", sent)
        self.assertNotIn("Answer A1", sent)

    def test_3_the_former_answers_of_a_request_come_back(self):
        p = self.page
        one = self.conversation("A")
        self.visit(one, "Answer A1")
        self.assertFalse(p.evaluer("!!" + VERSIONS))
        T.SCENARIO[:] = [[{"content": "Another answer"}]]
        self.press("document.querySelector('.thread .regenerate')")
        p.attendre(THREAD + ".includes('Another answer')")
        self.ended(one)
        p.attendre("!!%s && %s.innerText.includes('2 / 2')" % (VERSIONS, VERSIONS))
        self.assertNotIn("Answer A1", p.evaluer(THREAD))
        self.axe("on a request that has versions")
        self.picture("answer-versions")
        self.press(VERSIONS + ".querySelector('.back')")
        p.attendre("%s.includes('Answer A1') && %s.innerText.includes('1 / 2')" % (THREAD, VERSIONS))
        self.assertNotIn("Another answer", p.evaluer(THREAD))
        self.ask(one, "Go on with this one", [{"content": "From the first answer"}])
        self.press(VERSIONS + ".querySelector('.turn-to:not(.back)')")
        p.attendre("%s.includes('Another answer') && !%s.includes('From the first answer')" % (THREAD, THREAD))
        self.press(VERSIONS + ".querySelector('.back')")
        p.attendre(THREAD + ".includes('From the first answer')")

    def test_4_on_a_phone_the_actions_stay_in_the_page(self):
        p = self.page
        p.commande("Emulation.setDeviceMetricsOverride", width=390, height=844, deviceScaleFactor=1, mobile=True)
        one = self.conversation("A")
        self.visit(one, "Answer A1")
        T.SCENARIO[:] = [[{"content": "The sea is very"}, {"done_reason": "length"}]]
        self.press("document.querySelector('.thread .regenerate')")
        p.attendre("!!%s && !!%s" % (GO_ON, VERSIONS))
        self.ended(one)
        self.assertLessEqual(p.evaluer("document.documentElement.scrollWidth"), 390)
        self.assertEqual(
            p.evaluer(
                "[...document.querySelectorAll('.thread .answer-actions > *, .thread .meta > *')]"
                ".filter(e => { const r = e.getBoundingClientRect(); return r.width && (r.left < 0 || r.right > 390); }).map(e => e.className)"
            ),
            [],
        )
        self.picture("answer-phone")


if __name__ == "__main__":
    unittest.main()
