"""An answer that goes on, is corrected or has other versions, in a real Chrome. What must hold: the page shows what is stored, the model reads what the
page shows, and nothing the person had is lost.
Skipped without a build of the interface (frontend/: npm ci, npm run build) or without a browser (variable CHROME to name one)."""

import base64
import json
import shutil
import unittest
from unittest import mock

import test_web_app_chat as W  # the harness: the browser, the server and the helpers (imported as a module: its tests do not run here)
import test_web_app_races as R

from lutin import images, produced_files

T, js = W.T, W.js
THREAD = R.THREAD
GO_ON = "document.querySelector('.thread .go-on')"
OTHERS = "[...document.querySelectorAll('.thread .others')].at(-1)"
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
        self.assertIn("n'est pas finie", p.evaluer(THREAD))
        self.assertIn("Appliquer et continuer", p.evaluer(THREAD), "and what gives it more room")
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

    def test_1b_what_gives_it_more_room_is_applied_in_one_click_and_the_answer_goes_on(self):
        p = self.page
        one = self.conversation("A")
        window = T.A.settings()["num_ctx"]
        self.addCleanup(T.A.save_settings, {"num_ctx": window})
        self.visit(one, "Answer A1")
        self.ask(one, "Tell me of the sea", [{"content": "The sea is very"}, {"done_reason": "length"}])
        apply = "document.querySelector('.thread .offer .button.primary')"
        p.attendre("!!" + apply)
        self.assertEqual(T.A.settings()["num_ctx"], window, "nothing changes before the click")
        p.commande("Emulation.setDeviceMetricsOverride", width=390, height=844, deviceScaleFactor=1, mobile=True)
        self.assertLessEqual(p.evaluer("document.documentElement.scrollWidth"), 390)
        self.picture("offer-phone")
        p.commande("Emulation.clearDeviceMetricsOverride")
        self.visit(self.conversation("B"), "Answer B1")
        self.visit(one, "The sea is very")  # it is still there when one comes back
        p.attendre("!!" + apply)
        T.SCENARIO[:] = [[{"content": " deep and blue."}]]
        self.press(apply)
        p.attendre(THREAD + ".includes('The sea is very deep and blue.')")
        self.ended(one)
        self.assertGreater(T.A.settings()["num_ctx"], window)
        self.assertFalse(p.evaluer("!!" + apply), "the offer is over")
        self.assertNotIn("said_by_lutin", self.messages(one)[-1])

    def test_1c_a_file_opens_in_the_browser_when_nobody_is_in_front_of_the_machine(self):
        """Lutin in a container, or read from another device: « Open » is an address of this browser."""
        p = self.page
        made = T.PROJET / "open-me"
        shutil.rmtree(made, ignore_errors=True)
        made.mkdir()
        self.addCleanup(shutil.rmtree, made, True)
        (made / "a.html").write_text(
            "<!DOCTYPE html><title>Mine</title><script src='a.js'></script><script>localStorage.setItem('a', 1)</script>",
            encoding="utf-8",
        )
        (made / "a.js").write_text("document.title = 'Played ' + origin", encoding="utf-8")
        link = "document.querySelector('.thread a[target=_blank][href^=\"/open/\"]')"
        with mock.patch.object(produced_files, "opening_possible", lambda: False):
            one = self.conversation("A")
            self.visit(one, "Answer A1")
            T.SCENARIO[:] = [[{"content": "It is [there](open-me/a.html)."}]]
            self.fill("A page?")
            self.enter()
            p.attendre("!!" + link)
            self.ended(one)
        here = p.evaluer("location.href")
        p.aller(p.evaluer(link + ".href"))
        p.attendre("document.title === 'Played null'")  # no origin: nothing of Lutin is within its reach
        self.assertRegex(p.evaluer("location.pathname"), r"^/shown/[\w-]{20,}/a\.html$")
        p.aller(here)
        self.assertEqual(p.erreurs, [])

    def test_2_an_answer_is_corrected_in_its_place(self):
        p = self.page
        one = self.conversation("A")
        self.visit(one, "Answer A1")
        W.choose_other(p, OTHERS, "Corriger cette réponse")
        p.attendre("document.activeElement?.id === 'correct-answer'")
        self.assertEqual(p.evaluer("document.querySelector('#correct-answer').value"), "Answer A1")
        self.axe("on an answer being corrected")
        self.picture("answer-correct")
        for kind in ("keyDown", "keyUp"):
            p.commande("Input.dispatchKeyEvent", type=kind, key="Escape", code="Escape", windowsVirtualKeyCode=27)
        p.attendre("!document.querySelector('#correct-answer')")
        self.assertIn("Answer A1", p.evaluer(THREAD))
        W.choose_other(p, OTHERS, "Corriger cette réponse")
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

    def test_5_an_image_made_here_is_the_start_of_the_next_request(self):
        p = self.page
        one = self.conversation("A")
        dot = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="
        picture = images.save(base64.b64decode(dot))
        stored = T.A.conv_read(one)
        stored["messages"] += [
            {"role": "user", "content": "A lighthouse"},
            {
                "role": "tool",
                "tool_name": "comfy_generer",
                "content": "Done.",
                "medias": [picture],
                "medias_fichiers": {picture: "C:/ComfyUI/output/lutin_00001_.png"},
            },
            {"role": "assistant", "content": "Here it is."},
        ]
        T.A.conv_write_as_is(stored)
        self.visit(one, "Here it is.")
        self.press("document.querySelector('.produced .change')")
        p.attendre("document.querySelector('#message').value === \"Modifie l'image lutin_00001_.png\\u00a0: \"")
        self.assertEqual(p.evaluer("document.activeElement?.id"), "message")
        self.picture("answer-image")


if __name__ == "__main__":
    unittest.main()
