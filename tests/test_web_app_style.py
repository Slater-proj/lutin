"""The style of a conversation, in a real Chrome: a ready style, one's own instruction, model and fine settings, kept under a name and used in another
conversation. What must hold: the model receives what the panel shows, the other conversations and the settings do not change.
Skipped without a build of the interface (frontend/: npm ci, npm run build) or without a browser (variable CHROME to name one)."""

import json
import unittest

import test_web_app_chat as W  # the harness: the browser, the server and the helpers (imported as a module: its tests do not run here)
import test_web_app_races as R

from lutin import answer_style

T, js = W.T, W.js
THREAD = R.THREAD
PRESSED = "[...document.querySelectorAll('.pop-mode .chip[aria-pressed=true]')].map(b => b.innerText)"


class Style(unittest.TestCase):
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
        for style in answer_style.listing():
            answer_style.delete(style["name"])
        self.page.commande("Emulation.clearDeviceMetricsOverride")

    def open(self):
        self.press("document.querySelector('.pick-mode')")
        self.press("document.querySelector('.pop-mode .to-style')")
        self.page.attendre("!!document.querySelector('.pop-mode .chip')")

    def close(self):
        """As a click elsewhere does: the panel is there no more."""
        if self.page.evaluer("!!document.querySelector('.pop-mode')"):
            self.press("document.querySelector('.pick-mode')")
            self.page.attendre("!document.querySelector('.pop-mode')")

    def change(self, selector, value):
        self.page.evaluer(
            "(() => { const box = document.querySelector(%s); box.value = %s; box.dispatchEvent(new Event('change', {bubbles: true})); })()"
            % (js(selector), js(value))
        )

    def style_of(self, identifier):
        return T.appel("GET", "/conversations/%s/options" % identifier)["style"]

    def ask(self, identifier, text):
        T.SCENARIO[:] = [[{"content": "Answer to " + text}]]
        T.RECUES.clear()
        self.fill(text)
        self.enter()
        self.page.attendre(THREAD + ".includes(%s)" % js("Answer to " + text))
        self.ended(identifier)
        return next(body for body in T.RECUES if text in json.dumps(body, ensure_ascii=False) and body.get("tools"))

    def test_1_a_ready_style_then_ones_own_reach_the_model_of_this_conversation_only(self):
        p = self.page
        first, second = self.conversation("A"), self.conversation("B")
        self.visit(first, "Answer A1")
        self.open()
        self.assertEqual(p.evaluer(PRESSED), ["Celui de Lutin"])
        self.press("[...document.querySelectorAll('.pop-mode .chip')].find(b => b.innerText === 'Créatif')")
        self.eventually(lambda: self.style_of(first).get("name") == "Créatif", "the style is kept by the conversation")
        self.assertEqual(p.evaluer(PRESSED), ["Créatif"])
        self.assertIn("Créatif", p.evaluer("document.querySelector('.pick-mode').innerText"))
        self.picture("style-ready")
        self.axe("on the style of a conversation")
        p.evaluer("document.querySelector('.pop-mode .fine').open = true")
        self.change("[data-sampling=temperature]", "0,35")
        self.change("[data-sampling=seed]", "42")
        self.change("#style-stop", "END\n\n###")
        self.change("#style-instruction", "Answer like a sailor.")
        self.eventually(lambda: self.style_of(first).get("instruction") == "Answer like a sailor.", "the instruction")
        self.assertEqual(p.evaluer("document.querySelector('[data-sampling=temperature]').value"), "0.35")
        self.assertTrue(
            p.evaluer("document.querySelector('.pop-mode .fine').open"), "it stays open while one changes the numbers"
        )
        for width in (1262, 1000, 760, 390):  # « Général · Personnalisé »: the longest the button says
            p.commande("Emulation.setDeviceMetricsOverride", width=width, height=800, deviceScaleFactor=1, mobile=False)
            over = p.evaluer("(r => r.scrollWidth - r.clientWidth)(document.querySelector('.composer .row'))")
            self.assertLessEqual(over, 0, "« send » stays in the box at %d px" % width)
        p.commande("Emulation.clearDeviceMetricsOverride")
        self.picture("style-fine")
        self.axe("on the fine settings of a style")
        asked = self.ask(first, "Where are we?")
        self.assertIn("Answer like a sailor.", asked["messages"][0]["content"])
        self.assertEqual(
            [asked["options"][name] for name in ("temperature", "seed", "stop", "min_p")],
            [0.35, 42, ["END", "###"], 0.05],
        )
        self.change("#style-effort", "high")
        self.eventually(
            lambda: T.appel("GET", "/conversations/%s/options" % first)["thinking"],
            "thinking is turned on with its length",
        )
        self.click_conversation(second, "Answer B1")
        p.attendre("document.querySelector('.pick-mode') && !document.querySelector('.pick-mode .style-name')")
        plain = self.ask(second, "And here?")
        self.assertNotIn("sailor", plain["messages"][0]["content"])
        self.assertNotIn("seed", plain["options"])
        self.assertEqual(p.erreurs, [])

    def test_2_a_style_is_kept_used_in_a_new_conversation_and_deleted(self):
        p = self.page
        self.visit(self.conversation("A"), "Answer A1")
        self.open()
        self.change("#style-instruction", "Explain with boats.")
        p.attendre("!!document.querySelector('#style-name')")
        self.fill("Marin", "#style-name")
        self.press("document.querySelector('.pop-mode form button')")
        p.attendre("document.querySelector('.pick-mode').innerText.includes('Marin')")
        self.close()
        p.evaluer("[...document.querySelectorAll('.list .new')].forEach(b => b.click())")
        p.attendre("!!document.querySelector('.welcome')")
        p.attendre("document.querySelector('.pick-mode') && !document.querySelector('.pick-mode .style-name')")
        self.open()
        p.attendre("[...document.querySelectorAll('.pop-mode .chip')].some(b => b.innerText === 'Marin')")
        self.press("[...document.querySelectorAll('.pop-mode .chip')].find(b => b.innerText === 'Marin')")
        T.SCENARIO[:] = [[{"content": "On a boat."}]]
        T.RECUES.clear()
        self.fill("Begin")
        self.enter()
        p.attendre(THREAD + ".includes('On a boat.')")
        self.close()
        self.assertTrue(
            any("Explain with boats." in json.dumps(body) for body in T.RECUES), "chosen before the first message"
        )
        self.open()
        self.press(
            "[...document.querySelectorAll('.pop-mode .keep button')].find(b => b.innerText.startsWith('Supprimer'))"
        )
        self.press("document.querySelector('.pop-mode .keep .danger')")
        self.eventually(lambda: T.appel("GET", "/styles")["styles"] == [], "the style is deleted")
        self.assertIn("Marin", p.evaluer("document.querySelector('.pick-mode').innerText"), "its copy stays here")

    def test_3_the_model_of_one_conversation_and_a_choice_by_hand_after(self):
        p = self.page
        stored, before, other = T.A.settings()["modele"], T.INSTALLES[0], "gemma4:12b"
        T.INSTALLES.append(other)
        self.addCleanup(T.INSTALLES.remove, other)
        self.addCleanup(lambda: T.appel("PATCH", "/settings", {"model": stored}))
        T.appel("PATCH", "/settings", {"model": before})
        identifier = self.conversation("A")
        self.visit(identifier, "Answer A1")
        self.open()
        p.attendre("!!document.querySelector('#style-model')")
        self.change("#style-model", other)
        self.eventually(lambda: self.style_of(identifier).get("model") == other, "kept")
        p.attendre("document.querySelector('.pick-model').innerText.includes(%s)" % js(other))
        self.assertEqual(self.ask(identifier, "Who answers?")["model"], other)
        self.assertEqual(T.A.settings()["modele"], before)
        self.press("document.querySelector('.pick-model')")
        self.press("document.querySelector('.pop-model .one[data-value=%s]')" % js("|" + before))
        self.eventually(lambda: not self.style_of(identifier).get("model"), "the choice by hand wins")
        p.attendre("document.querySelector('.pick-model').innerText.includes(%s)" % js(before))

    def test_4_on_a_phone_the_row_and_the_panel_hold(self):
        p = self.page
        p.commande("Emulation.setDeviceMetricsOverride", width=390, height=844, deviceScaleFactor=2, mobile=True)
        self.visit(self.conversation("A"), "Answer A1")
        self.picture("style-phone-row")
        self.open()
        p.evaluer("document.querySelector('.pop-mode .fine').open = true")
        self.assertEqual(p.evaluer("document.documentElement.scrollWidth"), 390)
        self.assertLessEqual(p.evaluer("(b => b.scrollWidth - b.clientWidth)(document.querySelector('.pop-mode'))"), 0)
        box = p.evaluer("(b => [b.left, b.right, b.top])(document.querySelector('.pop-mode').getBoundingClientRect())")
        self.assertTrue(box[0] >= 0 and box[1] <= 390 and box[2] >= 0, box)
        self.picture("style-phone")


if __name__ == "__main__":
    unittest.main()
