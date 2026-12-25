"""What the page does when an answer comes late, or not at all: in a real Chrome, against a real server and the fake engine.

A person goes quickly from one conversation to another, writes while something is on its way, loses the network, or comes back after an update.
Each test holds or refuses one request of the page itself, so the moment is certain instead of a matter of speed. What must hold: nothing of a
conversation is shown, sent or deleted in another one, and nothing that was typed is lost.
Skipped without a build of the interface (frontend/: npm ci, npm run build) or without a browser (variable CHROME to name one)."""

import time
import unittest

import test_web_app_chat as W  # the harness: the browser, the server and the helpers (imported as a module: its tests do not run here)

T, js = W.T, W.js

# `__rules`: the requests to hold (their answer comes once `__go` is true), to refuse, or to answer here. `__log`: what the page asked for.
NETWORK = """
window.__rules = []; window.__log = []; window.__go = false;
(() => {
  const real = window.fetch.bind(window), opened = async () => { while (!window.__go) await new Promise(done => setTimeout(done, 20)); };
  window.fetch = async (input, init = {}) => {
    const method = init.method || 'GET', path = String(input).replace('/api/v1', '');
    window.__log.push(method + ' ' + path);
    const rule = window.__rules.find(one => one.method === method && new RegExp(one.path).test(path));
    if (!rule) return real(input, init);
    if (rule.fail) { if (!rule.now) await opened(); throw new TypeError('Failed to fetch'); }
    if (rule.answer) { await opened(); return new Response(JSON.stringify(rule.answer), {status: 200, headers: {'Content-Type': 'application/json'}}); }
    const answer = await real(input, init);
    await opened();
    return answer;
  };
})();
"""
SEND = "document.querySelector('.composer button[type=submit]')"
THREAD = "(document.querySelector('.thread')?.innerText ?? '')"
FIELD = "document.querySelector('#message')?.value"


class Races(unittest.TestCase):
    eventually = W.Chat.eventually
    press = W.Chat.press

    @classmethod
    def setUpClass(cls):
        W.Chat.setUpClass.__func__(cls)
        cls.page.commande("Page.addScriptToEvaluateOnNewDocument", source=NETWORK)

    def setUp(self):
        for stored in T.A.conv_list():
            T.A.conv_delete(stored["id"])
        T.SCENARIO.clear()
        T.RECUES.clear()
        T.TITRE[0] = ""
        self.addCleanup(T.SCENARIO.clear)
        self.page.evaluer("sessionStorage.clear()")
        self.page.erreurs.clear()

    # -- what a person does -------------------------------------------------------------------------------------------------------------

    def conversation(self, name, turns=1):
        """A conversation of this machine that holds `turns` requests, each with its answer."""
        identifier = T.appel("POST", "/conversations", {}, attendu=201)["id"]
        for number in range(1, turns + 1):
            T.chat(f"Request {name}{number}", identifier, reponses=[[{"content": f"Answer {name}{number}"}]])
        return identifier

    def load(self, address):
        """A real load of the page at this address: `address` is a hash."""
        self.page.aller(T.BASE + "/app/?load=%f%s" % (time.time(), address))

    def visit(self, identifier, shown):
        self.load("#/chat/" + identifier)
        self.page.attendre(THREAD + ".includes(%s)" % js(shown))
        self.page.attendre("!!" + SEND)

    def click_conversation(self, identifier, shown):
        """The other conversation, through its address as the list does, until it is on screen."""
        self.page.evaluer("location.hash = %s" % js("#/chat/" + identifier))
        self.page.attendre(THREAD + ".includes(%s)" % js(shown))

    def rule(self, method, path, **what):
        self.page.evaluer("window.__go = false, window.__rules.push(%s)" % js({"method": method, "path": path, **what}))

    def let_go(self):
        """What was held comes in, and the page has the time to draw it."""
        self.page.evaluer("window.__go = true, window.__rules = [], new Promise(done => setTimeout(done, 400))")

    def asked(self, start):
        return [line for line in self.page.evaluer("window.__log") if line.startswith(start)]

    def fill(self, text, selector="#message"):
        self.page.evaluer(
            "(() => { const box = document.querySelector(%s); box.value = %s; box.dispatchEvent(new Event('input', {bubbles: true})); })()"
            % (js(selector), js(text))
        )

    def enter(self):
        self.page.evaluer(
            "document.querySelector('#message').dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter', bubbles: true, cancelable: true}))"
        )

    def field(self):
        return self.page.evaluer(FIELD)

    def stored(self, identifier):
        """What the person said and what was answered, as the server holds it."""
        return [
            m["content"]
            for m in T.appel("GET", "/conversations/" + identifier)["messages"]
            if m["role"] in ("user", "assistant") and m.get("content")
        ]

    def ended(self, identifier):
        self.eventually(lambda: identifier not in T.appel("GET", "/status")["active_turns"], "the answer ended", 20)

    # -- one conversation over another ----------------------------------------------------------------------------------------------------

    def test_01_a_rename_that_answers_late_does_not_bring_its_conversation_back(self):
        """Leaving the title for another conversation is what saves it: the answer comes when the other one is on screen."""
        p = self.page
        first, second = self.conversation("A"), self.conversation("B")
        self.visit(first, "Answer A1")
        self.rule("PATCH", "^/conversations/")
        self.press("document.querySelector('.rename-button')")
        p.attendre("document.activeElement?.id === 'title'")
        self.fill("A new name", "#title")
        p.evaluer("document.querySelector('#title').dispatchEvent(new FocusEvent('blur'))")
        self.click_conversation(second, "Answer B1")
        self.let_go()
        self.assertIn("Answer B1", p.evaluer(THREAD))
        self.assertNotIn("Answer A1", p.evaluer(THREAD), "the conversation opened since stays on screen")
        self.assertEqual(T.appel("GET", "/conversations/" + first)["title"], "A new name", "and the name is kept")
        self.press("document.querySelector('.pin-button')")
        p.attendre("document.querySelector('.pin-button').getAttribute('aria-pressed') === 'true'")

    def test_02_a_pin_that_answers_late_does_not_bring_its_conversation_back(self):
        p = self.page
        first, second = self.conversation("A"), self.conversation("B")
        self.visit(first, "Answer A1")
        self.rule("PATCH", "^/conversations/")
        self.press("document.querySelector('.pin-button')")
        self.click_conversation(second, "Answer B1")
        self.let_go()
        self.assertNotIn("Answer A1", p.evaluer(THREAD))
        self.assertEqual(p.evaluer("document.querySelector('.pin-button').getAttribute('aria-pressed')"), "false")

    def test_03_the_options_of_a_conversation_are_not_shown_in_another(self):
        """What is approved without asking is among them: the panel must say what holds for the conversation on screen."""
        p = self.page
        first, second = self.conversation("A"), self.conversation("B")
        self.visit(first, "Answer A1")
        self.rule("PATCH", "/options$")
        W.open_panel(p, "tools")
        self.press(W.option_of("auto_approve_writes"))
        self.click_conversation(second, "Answer B1")
        self.let_go()
        W.open_panel(p, "tools")
        self.assertFalse(p.evaluer(W.option_of("auto_approve_writes") + ".checked"))
        self.assertTrue(T.appel("GET", "/conversations/%s/options" % first)["auto_approve_writes"])
        W.close_panel(p, "tools")


if __name__ == "__main__":
    unittest.main()
