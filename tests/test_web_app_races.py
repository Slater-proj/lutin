"""What the page does when an answer comes late, or not at all: in a real Chrome, against a real server and the fake engine.

A person goes quickly from one conversation to another, writes while something is on its way, loses the network, or comes back after an update.
Each test holds or refuses one request of the page itself, so the moment is certain instead of a matter of speed. What must hold: nothing of a
conversation is shown, sent or deleted in another one, and nothing that was typed is lost.
Skipped without a build of the interface (frontend/: npm ci, npm run build) or without a browser (variable CHROME to name one)."""

import json
import os
import threading
import time
import unittest
from unittest import mock

import test_web_app_chat as W  # the harness: the browser, the server and the helpers (imported as a module: its tests do not run here)

T, js = W.T, W.js

# `__rules`: the requests to hold (their answer comes once `__go` is true, or the rule is `free`), to refuse, or to answer here. `__log`: what the page asked for.
NETWORK = """
window.__rules = []; window.__log = []; window.__go = false;
(() => {
  const real = window.fetch.bind(window), opened = async rule => { while (!window.__go && !rule.free) await new Promise(done => setTimeout(done, 20)); };
  window.fetch = async (input, init = {}) => {
    const method = init.method || 'GET', path = String(input).replace('/api/v1', '');
    window.__log.push(method + ' ' + path);
    const rule = window.__rules.find(one => one.method === method && new RegExp(one.path).test(path));
    if (!rule) return real(input, init);
    if (rule.fail) { if (!rule.now) await opened(rule); throw new TypeError('Failed to fetch'); }
    if (rule.answer) { if (!rule.now) await opened(rule); return new Response(JSON.stringify(rule.answer), {status: rule.status || 200, headers: {'Content-Type': 'application/json'}}); }
    const answer = await real(input, init);
    await opened(rule);
    return answer;
  };
})();
"""
SEND = "document.querySelector('.composer button[type=submit]')"
THREAD = "(document.querySelector('.thread')?.innerText ?? '')"
FIELD = "document.querySelector('#message')?.value"

FORM = {"titre": "Where to", "questions": [{"question": "Which way", "type": "texte"}]}

REFUSED = {"error": {"code": "page_token", "message": "Jeton de page invalide : recharge la page."}}


class Races(unittest.TestCase):
    eventually = W.Chat.eventually
    press = W.Chat.press
    axe = W.Chat.axe
    axe_violations = W.Chat.axe_violations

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

    def let_through(self, path):
        """Only what this rule held comes in; the others still wait."""
        self.page.evaluer(
            "window.__rules.filter(rule => rule.path === %s).forEach(rule => (rule.free = true))" % js(path)
        )

    def leaving_while_another_is_read(self, **turns):
        """Enter pressed in A, B asked for before the message could leave, then the message leaves while B is still being read."""
        first, second = self.conversation("A"), self.conversation("B")
        self.visit(second, "Answer B1")
        self.rule("GET", "^/online/place")
        self.click_conversation(first, "Answer A1")
        self.rule("GET", "^/conversations/%s$" % second)
        if turns:
            self.rule("POST", "/turns$", **turns)
        T.SCENARIO[:] = [[{"content": "Answer A2"}]]
        self.fill("Said in A")
        self.enter()
        self.page.evaluer("location.hash = %s" % js("#/chat/" + second))
        self.page.attendre("window.__log.filter(line => line === %s).length > 1" % js("GET /conversations/" + second))
        self.assertEqual(self.asked("POST /conversations/%s/turns" % first), [], "it has not left yet")
        self.let_through("^/online/place")
        self.page.attendre("window.__log.includes(%s)" % js("POST /conversations/%s/turns" % first))
        return first, second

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

    def test_04_a_research_that_answers_late_does_not_show_in_another_conversation(self):
        p = self.page
        first, second = self.conversation("A"), self.conversation("B")
        self.visit(second, "Answer B1")
        part = {
            "question": "Where from",
            "query": "where",
            "searches": [],
            "read": False,
            "checked": False,
            "checks": [],
        }
        plan = {
            "id": "0123456789ab",
            "conversation": first,
            "depth": "quick",
            "state": "plan",
            "parts": [part],
            "pages": [],
            "seconds": 0,
        }
        plan |= {
            "question": "What of it",
            "title": "What of it",
            "why": "",
            "error": "",
            "now": "",
            "preview": "",
            "creation": "",
        }
        plan["limits"] = {"parts": 3, "pages": 10, "minutes": 10}
        self.rule("GET", "^/conversations/%s/research$" % first, answer={"research": plan}, now=True)
        self.click_conversation(first, "Answer A1")
        p.attendre("!!document.querySelector('.research .primary')")
        self.rule("PATCH", "^/research/", answer={**plan, "state": "paused"})
        self.press("document.querySelector('.research .primary')")
        self.assertEqual(len(self.asked("PATCH /research/")), 1)
        self.click_conversation(second, "Answer B1")
        p.attendre("!document.querySelector('.research')")
        self.let_go()
        self.assertFalse(p.evaluer("!!document.querySelector('.research')"), "it belongs to the other conversation")

    # -- nothing that was typed is lost, nor sent elsewhere -------------------------------------------------------------------------------

    def test_10_an_edit_that_could_not_leave_never_reaches_another_conversation(self):
        """It used to come back in the field of the conversation on screen, still as an edit: the next message replaced that one's messages."""
        p = self.page
        first, second = self.conversation("A"), self.conversation("B", turns=2)
        self.visit(first, "Answer A1")
        self.rule("POST", "/turns$", fail=True)
        self.press("document.querySelector('.thread .mine .edit')")
        self.fill("Request A1, said better")
        self.enter()
        self.click_conversation(second, "Answer B2")
        self.fill("Typed in B")
        self.let_go()
        self.assertEqual(self.field(), "Typed in B")
        self.assertFalse(p.evaluer("!!document.querySelector('.editing')"))
        self.assertFalse(p.evaluer("!!document.querySelector('.dock .problem')"), "nothing went wrong in this one")
        T.SCENARIO[:] = [[{"content": "Answer B3"}]]
        self.enter()
        p.attendre(THREAD + ".includes('Answer B3')")
        self.ended(second)
        self.assertEqual(
            self.stored(second), ["Request B1", "Answer B1", "Request B2", "Answer B2", "Typed in B", "Answer B3"]
        )
        self.click_conversation(first, "Answer A1")
        self.assertEqual(self.field(), "Request A1, said better", "it waits in its own conversation")
        self.assertTrue(p.evaluer("!!document.querySelector('.dock .problem')"), "which says why it did not leave")

    def test_11_a_message_that_could_not_leave_comes_back_before_what_was_typed_since(self):
        self.visit(self.conversation("A"), "Answer A1")
        self.rule("POST", "/turns$", fail=True)
        self.fill("First")
        self.enter()
        self.page.attendre(FIELD + " === ''")
        self.fill("Second")
        self.let_go()
        self.page.attendre("!!document.querySelector('.dock .problem')")
        self.assertEqual(self.field(), "First\n\nSecond")

    def test_12_enter_pressed_twice_makes_one_conversation_and_sends_one_message(self):
        p = self.page
        self.load("#/chat")
        p.attendre("!!document.querySelector('.welcome')")
        self.rule("POST", "^/conversations$")
        T.SCENARIO[:] = [[{"content": "Answer one"}], [{"content": "Answer two"}]]
        self.fill("Once")
        self.enter()
        self.enter()
        self.fill("And then")  # written while the conversation is being made: it waits, and goes in the same one
        self.enter()
        self.let_go()
        p.attendre(THREAD + ".includes('Answer two')")
        kept = T.appel("GET", "/conversations")["conversations"]
        self.assertEqual(len(kept), 1)
        self.ended(kept[0]["id"])
        self.assertEqual(self.stored(kept[0]["id"]), ["Once", "Answer one", "And then", "Answer two"])

    def test_12b_what_is_typed_after_enter_does_not_take_the_place_of_the_message(self):
        """Enter is pressed while the page still reads who answers: the message is the text of that moment. What is typed during the wait is another
        one, sent if Enter is pressed again, kept in the field otherwise."""
        p = self.page
        for again in (True, False):
            with self.subTest(again=again):
                self.load("#/chat")
                p.attendre("!!document.querySelector('.welcome')")
                before = {c["id"] for c in T.appel("GET", "/conversations")["conversations"]}
                self.rule("GET", "^/online/place")
                p.evaluer("[...document.querySelectorAll('.list .new')].forEach(b => b.click())")
                p.attendre(
                    "window.__log.at(-1).startsWith('GET /online/place') || window.__log.slice(-5).some(l => l.startsWith('GET /online/place'))"
                )
                T.SCENARIO[:] = [[{"content": "Answer one"}], [{"content": "Answer two"}]]
                self.fill("Once")
                self.enter()
                self.enter()
                self.fill("And then")
                if again:
                    self.enter()
                self.let_go()
                p.attendre(THREAD + ".includes('Answer %s')" % ("two" if again else "one"))
                kept = [c["id"] for c in T.appel("GET", "/conversations")["conversations"] if c["id"] not in before]
                self.assertEqual(len(kept), 1)
                self.ended(kept[0])
                said = ["Once", "Answer one"] + (["And then", "Answer two"] if again else [])
                self.assertEqual(self.stored(kept[0]), said)
                self.assertEqual(self.field(), "" if again else "And then")

    def test_13_what_is_being_written_stays_with_its_conversation(self):
        """Another conversation, another screen, a new conversation and a reload: the text is there again, in its own conversation only."""
        p = self.page
        first, second = self.conversation("A"), self.conversation("B")
        self.visit(first, "Answer A1")
        self.fill("Not sent yet, for A")
        self.click_conversation(second, "Answer B1")
        self.assertEqual(self.field(), "")
        self.fill("Not sent yet, for B")
        p.evaluer("location.hash = '#/models'")
        p.attendre("!document.querySelector('#message')")
        self.click_conversation(first, "Answer A1")
        self.assertEqual(self.field(), "Not sent yet, for A")
        p.evaluer("[...document.querySelectorAll('.list .new')].forEach(b => b.click())")
        p.attendre("!!document.querySelector('.welcome')")
        self.assertEqual(self.field(), "")
        self.click_conversation(second, "Answer B1")
        self.visit(second, "Answer B1")
        self.assertEqual(self.field(), "Not sent yet, for B", "after a reload too")
        T.SCENARIO[:] = [[{"content": "Answer B2"}]]
        self.enter()
        p.attendre(THREAD + ".includes('Answer B2')")
        self.ended(second)
        self.visit(second, "Answer B2")
        self.assertEqual(self.field(), "", "sent: it does not come back")

    def test_14_a_message_that_waits_leaves_in_its_own_conversation_only(self):
        p = self.page
        first, second = self.conversation("A"), self.conversation("B")
        self.visit(first, "Answer A1")
        T.SCENARIO[:] = [
            [{"content": "Being written "}, {"attendre": 2}, {"content": "done."}],
            [{"content": "Answer A3"}],
        ]
        self.fill("Request A2")
        self.enter()
        p.attendre(THREAD + ".includes('Being written')")
        self.fill("Request A3")
        self.enter()
        p.attendre("document.querySelector('.queue')?.innerText.includes('Request A3')")
        self.click_conversation(second, "Answer B1")
        self.assertFalse(p.evaluer("!!document.querySelector('.queue')"))
        self.ended(first)
        time.sleep(1)
        self.assertEqual(self.stored(second), ["Request B1", "Answer B1"])
        self.click_conversation(first, "Being written done.")
        p.attendre(THREAD + ".includes('Answer A3')")
        self.ended(first)
        self.assertEqual(self.stored(first)[2:], ["Request A2", "Being written done.", "Request A3", "Answer A3"])
        self.assertEqual(self.stored(second), ["Request B1", "Answer B1"])

    def test_15_asking_again_editing_and_a_suggestion_leave_what_is_being_written(self):
        p = self.page
        self.visit(self.conversation("A"), "Answer A1")
        self.fill("Being written")
        T.SCENARIO[:] = [[{"content": "Another answer"}], [{"content": "Answer to the edit"}]]
        self.press("[...document.querySelectorAll('.thread button')].find(b => b.innerText === 'Répondre de nouveau')")
        p.attendre(THREAD + ".includes('Another answer') && !!" + SEND)
        self.assertEqual(self.field(), "Being written")
        self.press("document.querySelector('.thread .mine .edit')")
        p.attendre(FIELD + " === 'Request A1'")
        p.evaluer("document.querySelector('.editing button').click()")
        p.attendre(FIELD + " === 'Being written'")
        self.press("document.querySelector('.thread .mine .edit')")
        self.fill("Request A1, edited")
        self.enter()
        p.attendre(THREAD + ".includes('Answer to the edit') && !!" + SEND)
        self.assertEqual(self.field(), "Being written")
        self.assertNotIn("Another answer", p.evaluer(THREAD), "the edit took the place of the request")
        p.evaluer("[...document.querySelectorAll('.list .new')].forEach(b => b.click())")
        p.attendre("!!document.querySelector('.suggestions .chip')")
        self.fill("My own words")
        p.evaluer("document.querySelector('.suggestions .chip').click()")
        p.attendre(FIELD + " === 'My own words\\n\\nAide-moi à rédiger un message'")

    def test_16_the_request_is_shown_once_when_the_person_comes_back_to_its_answer(self):
        p = self.page
        first, second = self.conversation("A"), self.conversation("B")
        self.visit(first, "Answer A1")
        T.SCENARIO[:] = [
            [T.appel_outil("lister", chemin=".")],
            [{"content": "After the tool "}, {"attendre": 3}, {"content": "done."}],
        ]
        self.fill("Asked once")
        self.enter()
        p.attendre(THREAD + ".includes('After the tool')")
        self.click_conversation(second, "Answer B1")
        self.click_conversation(first, "Asked once")
        p.attendre(THREAD + ".includes('After the tool')")
        shown = p.evaluer(THREAD)
        self.assertNotIn("done.", shown, "the answer is still being written")
        self.assertEqual(shown.count("Asked once"), 1)
        self.assertIn("Answer A1", shown)
        self.ended(first)
        p.attendre(THREAD + ".includes('done.') && !!" + SEND)
        self.assertEqual(p.evaluer(THREAD).count("Asked once"), 1)

    def test_17_an_edit_begun_is_there_again_after_another_conversation_and_a_reload(self):
        """The text, and that it is an edit: sent as a plain message, it would ask twice instead of taking the place of the request."""
        p = self.page
        first, second = self.conversation("A", turns=2), self.conversation("B")
        self.visit(first, "Answer A2")
        self.fill("Written before the edit")
        self.press("document.querySelector('.thread .mine .edit')")
        p.attendre(FIELD + " === 'Request A1'")
        self.fill("Request A1, said better")
        self.click_conversation(second, "Answer B1")
        self.assertEqual((self.field(), p.evaluer("!!document.querySelector('.editing')")), ("", False))
        self.click_conversation(first, "Answer A2")
        p.attendre("!!document.querySelector('.editing')")
        self.assertEqual(self.field(), "Request A1, said better")
        self.visit(first, "Answer A2")
        p.attendre("!!document.querySelector('.editing')")
        self.assertEqual(self.field(), "Request A1, said better", "after a reload too")
        T.SCENARIO[:] = [[{"content": "Answer to the edit"}]]
        self.enter()
        p.attendre(THREAD + ".includes('Answer to the edit') && !!" + SEND)
        self.ended(first)
        self.assertEqual(self.stored(first), ["Request A1, said better", "Answer to the edit"])
        self.assertEqual(self.field(), "Written before the edit", "what waited under the edit is back")

    def test_18_a_file_whose_upload_ends_late_joins_the_message_it_was_added_to(self):
        p = self.page
        first, second = self.conversation("A"), self.conversation("B")
        self.visit(first, "Answer A1")
        self.rule("POST", "^/(files|attachments|uploads|images)")
        self.fill("With this file")
        p.evaluer(
            "(() => { const box = document.querySelector('#file-input'), files = new DataTransfer();"
            " files.items.add(new File(['The word is zephyr.'], 'late.txt', {type: 'text/plain'}));"
            " box.files = files.files; box.dispatchEvent(new Event('change', {bubbles: true})); })()"
        )
        p.attendre("!!document.querySelector('.composer .chips .state')")
        self.click_conversation(second, "Answer B1")
        self.assertFalse(
            p.evaluer("!!document.querySelector('.composer .chips')"), "it belongs to the other conversation"
        )
        self.let_go()
        self.assertFalse(p.evaluer("!!document.querySelector('.composer .chips')"), "nor when it ends")
        self.click_conversation(first, "Answer A1")
        p.attendre("document.querySelector('.composer .chips')?.innerText.includes('late.txt')")
        p.attendre("!document.querySelector('.composer .chips .state')")
        self.assertEqual(self.field(), "With this file")
        T.SCENARIO[:] = [[{"content": "Answer A2"}]]
        self.enter()
        p.attendre(THREAD + ".includes('Answer A2') && !!" + SEND)
        self.assertIn("zephyr", json.dumps(T.RECUES[-1]), "the model received the file")

    def test_19_an_answer_asked_elsewhere_is_followed_while_this_page_answers_in_another(self):
        """Another tab, a phone: the answer shows as it is written, even when this page has one of its own on the way."""
        p = self.page
        first, second = self.conversation("A"), self.conversation("B")
        T.REPONDEUR[:] = [
            lambda body: (
                [{"content": "From elsewhere "}, {"attendre": 4}, {"content": "whole."}]
                if "Asked elsewhere" in json.dumps(body)
                else [{"content": "Being written "}, {"attendre": 4}, {"content": "done."}]
            )
        ]
        self.addCleanup(T.REPONDEUR.clear)
        self.visit(first, "Answer A1")
        self.fill("Something long")
        self.enter()
        p.attendre(THREAD + ".includes('Being written')")
        sender = threading.Thread(target=lambda: T.chat("Asked elsewhere", second), daemon=True)
        sender.start()
        self.click_conversation(second, "Answer B1")
        p.attendre(THREAD + ".includes('From elsewhere')", 20)
        self.assertNotIn("whole.", p.evaluer(THREAD), "shown while it is written")
        p.attendre(THREAD + ".includes('whole.')", 20)
        sender.join(20)
        self.assertNotIn("Being written", p.evaluer(THREAD))
        self.click_conversation(first, "Being written done.")

    # -- the cards of a conversation while an answer is written ---------------------------------------------------------------------------

    def slow_answer(self, seconds, then=()):
        """An answer that is being written for `seconds`, then the answers of `then`."""
        T.SCENARIO[:] = [
            [{"content": "Being written "}, {"attendre": seconds}, {"content": "done."}],
            *[[{"content": text}] for text in then],
        ]
        self.fill("Something long")
        self.enter()
        self.page.attendre(THREAD + ".includes('Being written')")

    def test_20_a_form_filled_while_another_answer_is_written_is_sent_after_it(self):
        """The server took the answers and the page, busy elsewhere, dropped them: the card was gone and nothing had been said to the model."""
        p = self.page
        first, second = self.conversation("A"), T.appel("POST", "/conversations", {}, attendu=201)["id"]
        T.chat("Ask me", second, reponses=[[T.appel_outil("demander", **FORM)]])
        self.visit(first, "Answer A1")
        self.slow_answer(3, then=["To the left, then"])
        p.evaluer("location.hash = %s" % js("#/chat/" + second))
        p.attendre("!!document.querySelector('.dock .form fieldset')")
        self.fill("To the left", ".dock .form fieldset input")
        send = "document.querySelector('.dock .form button[type=submit]')"
        self.assertTrue(p.evaluer(send + ".disabled"))
        self.assertIn(
            "Une réponse est en train d'être écrite", p.evaluer("document.querySelector('.dock .form').innerText")
        )
        self.press(send)
        p.attendre(THREAD + ".includes('To the left, then')")
        self.ended(second)
        self.assertIn("Which way : To the left", "\n".join(self.stored(second)))
        self.assertEqual(len(self.stored(first)), 4)

    def test_21_answers_the_server_takes_late_go_to_their_own_conversation(self):
        p = self.page
        first, second = self.conversation("A"), T.appel("POST", "/conversations", {}, attendu=201)["id"]
        T.chat("Ask me", second, reponses=[[T.appel_outil("demander", **FORM)]])
        self.load("#/chat/" + second)
        p.attendre("!!document.querySelector('.dock .form fieldset')")
        self.fill("To the left", ".dock .form fieldset input")
        self.rule("POST", "/form$")
        self.press("document.querySelector('.dock .form button[type=submit]')")
        self.click_conversation(first, "Answer A1")
        self.let_go()
        self.assertEqual(self.stored(first), ["Request A1", "Answer A1"])
        T.SCENARIO[:] = [[{"content": "To the left, then"}]]
        p.evaluer("location.hash = %s" % js("#/chat/" + second))
        p.attendre(THREAD + ".includes('To the left, then')")
        self.ended(second)
        self.assertEqual(self.stored(first), ["Request A1", "Answer A1"])

    def test_22_a_plan_being_edited_stays_open_when_an_answer_ends(self):
        p = self.page
        identifier = self.conversation("A")
        T.appel("PUT", "/conversations/%s/plan/structure" % identifier, {"goal": "The goal", "steps": ["One", "Two"]})
        self.visit(identifier, "Answer A1")
        self.slow_answer(2)
        p.attendre("!!document.querySelector('.dock .progress')")
        self.press("document.querySelector('.tools-button')")
        self.press("document.querySelector('#tools-tab-follow')")
        p.attendre("!!document.querySelector('.splan')")
        self.press("[...document.querySelectorAll('.splan button')].find(b => b.innerText === 'Modifier le plan')")
        p.attendre("!!document.querySelector('.splan textarea')")
        self.fill("Said another way", ".splan textarea")
        self.ended(identifier)
        p.attendre(THREAD + ".includes('done.') && !!" + SEND)
        time.sleep(0.4)
        self.assertEqual(p.evaluer("document.querySelector('.splan textarea')?.value"), "Said another way")
        self.press("document.querySelector('.splan form button[type=submit]')")
        p.attendre("document.querySelector('.splan')?.innerText.includes('Said another way')")

    def test_23_a_command_that_waits_says_so_and_leaves_what_is_typed_meanwhile(self):
        p = self.page
        self.visit(self.conversation("A"), "Answer A1")
        self.rule("POST", "/compact$", answer={"before": 9, "after": 2})
        self.fill("/compact")
        self.enter()
        p.attendre(
            "document.querySelector('.command-notice')?.innerText.startsWith('/compact est en cours…')"
        )  # then its ×
        self.assertEqual(self.field(), "")
        self.fill("Typed meanwhile")
        self.let_go()
        p.attendre("document.querySelector('.command-notice')?.innerText.includes('9 messages')")
        self.assertEqual(self.field(), "Typed meanwhile")
        self.assertEqual(len(self.asked("POST /conversations")), 1)

    # -- the network goes away, Lutin restarts ------------------------------------------------------------------------------------------------

    def test_30_an_answer_followed_by_this_page_goes_on_after_a_lost_question(self):
        """One reading of the status that failed was taken for the end of the answer: what was written left the screen and never came back."""
        p = self.page
        identifier = self.conversation("A")
        said = [[{"content": "Followed "}, {"attendre": 7}, {"content": "to the end."}]]
        sender = threading.Thread(target=lambda: T.chat("Request A2", identifier, reponses=said), daemon=True)
        sender.start()
        self.eventually(lambda: identifier in T.appel("GET", "/status")["active_turns"], "the answer began")
        self.load("#/chat/" + identifier)
        p.attendre(THREAD + ".includes('Followed')")
        self.assertIn("tu la vois arriver ici", p.evaluer("document.querySelector('.elsewhere').innerText"))
        self.rule("GET", "^/status$", fail=True, now=True)
        time.sleep(2.6)
        self.assertGreater(len(self.asked("GET /status")), 1)
        p.evaluer("window.__rules = []")
        self.assertIn("Followed", p.evaluer(THREAD))
        sender.join(30)
        p.attendre(THREAD + ".includes('to the end.') && !!" + SEND)

    def test_31_after_a_restart_of_lutin_the_page_loads_itself_again_and_keeps_the_message(self):
        p = self.page
        identifier = self.conversation("A")
        self.visit(identifier, "Answer A1")
        self.fill("Not sent yet")
        self.rule("GET", "^/status$", answer=REFUSED, status=403, now=True)
        p.evaluer("window.__before = true")
        p.attendre("!window.__before && " + THREAD + ".includes('Answer A1')")
        self.assertEqual(self.field(), "Not sent yet")
        # refused again at once: it does not turn in a circle, the person decides
        self.rule("GET", "^/status$", answer=REFUSED, status=403, now=True)
        p.evaluer("window.__before = true")
        p.attendre("!!document.querySelector('.reload-notice button')")
        self.assertTrue(p.evaluer("window.__before"))
        self.assertIn("Lutin a redémarré", p.evaluer("document.querySelector('.reload-notice').innerText"))
        self.axe("with the banner that offers to load the page again")
        p.evaluer("document.querySelector('.reload-notice button').click()")
        p.attendre("!window.__before && " + THREAD + ".includes('Answer A1')")
        self.assertEqual(self.field(), "Not sent yet")

    def test_32_the_page_does_not_load_itself_again_over_what_is_typed_elsewhere(self):
        p = self.page
        self.load("#/memory/memories")
        p.attendre("!!document.querySelector('#mcentre-text')")
        self.fill("A note being written", "#mcentre-text")
        self.rule("GET", "^/status$", answer=REFUSED, status=403, now=True)
        p.evaluer("window.__before = true")
        p.attendre("!!document.querySelector('.reload-notice button')")
        self.assertTrue(p.evaluer("window.__before"))
        self.assertEqual(p.evaluer("document.querySelector('#mcentre-text').value"), "A note being written")

    def test_33_a_list_that_could_not_be_read_does_not_say_that_it_is_empty(self):
        p = self.page
        self.conversation("A")
        script = p.commande(
            "Page.addScriptToEvaluateOnNewDocument",
            source="window.__rules = ['^/conversations$', '^/models$'].map(path => ({method: 'GET', path, fail: true, now: true}));",
        )["identifier"]
        try:
            self.load("#/chat")
            p.attendre(
                "document.querySelector('.list .empty')?.innerText === \"La liste des conversations n'a pas pu être lue.\""
            )
            p.attendre("document.querySelector('.pick-model')?.innerText.includes('Modèles non lus')")
        finally:
            p.commande("Page.removeScriptToEvaluateOnNewDocument", identifier=script)
        p.evaluer("window.__rules = []")  # the server answers again: the lists come by themselves
        p.attendre("!!document.querySelector('.list .entry')")
        p.attendre("!document.querySelector('.pick-model').innerText.includes('Modèles non lus')")
        self.assertNotIn("Aucun modèle", p.evaluer("document.querySelector('.pick-model').innerText"))

    def test_34_a_screen_whose_file_is_gone_says_so_and_offers_to_load_the_page_again(self):
        """Its file has another name after an update of Lutin; or the network is away."""
        p = self.page
        self.load("#/chat")
        p.attendre("!!document.querySelector('#message')")
        p.commande("Network.enable")
        self.addCleanup(p.commande, "Network.disable")
        p.commande("Network.setBlockedURLs", urls=["*/app/assets/*"])
        p.evaluer("location.hash = '#/journal'")
        p.attendre("!!document.querySelector('main .reload-notice button')")
        self.assertIn("n'a pas pu être chargée", p.evaluer("document.querySelector('main').innerText"))
        p.commande("Network.setBlockedURLs", urls=[])
        p.evaluer("document.querySelector('.reload-notice button').click()")
        p.attendre("document.querySelector('main h1')?.innerText === 'Journal'")

    # -- an answer that goes on while the person looks elsewhere ------------------------------------------------------------------------------

    def test_40_stop_puts_the_message_that_waited_back_in_the_field(self):
        p = self.page
        identifier = self.conversation("A")
        self.visit(identifier, "Answer A1")
        self.slow_answer(3)
        self.fill("It waits")
        self.enter()
        p.attendre("!!document.querySelector('.queue')")
        self.fill("Typed since")
        self.press("document.querySelector('.composer .stop')")
        p.attendre("!document.querySelector('.queue')")
        self.assertEqual(self.field(), "It waits\n\nTyped since")
        self.ended(identifier)
        p.attendre("!!" + SEND)
        time.sleep(0.5)
        self.assertNotIn("It waits", self.stored(identifier), "stop means stop: it does not leave")

    def test_41_a_conversation_just_begun_is_in_the_list_while_it_answers(self):
        p = self.page
        other = self.conversation("B")
        self.load("#/chat")
        p.attendre("!!document.querySelector('.list .entry')")
        self.slow_answer(8)
        begun = self.page.evaluer("location.hash").rsplit("/", 1)[-1]
        self.click_conversation(other, "Answer B1")
        p.attendre("document.querySelectorAll('.list .entry').length === 2", 7)
        self.assertIn("répond", p.evaluer("document.querySelector('.list').innerText"))
        self.ended(begun)

    def test_42_coming_back_to_a_first_answer_shows_its_end(self):
        """The answer written while another screen was open is followed from its first event: the thread stayed at its top."""
        p = self.page
        self.load("#/chat")
        p.attendre("!!document.querySelector('.welcome')")
        long = "\n\n".join("Paragraph %d of a long answer." % number for number in range(60))
        T.SCENARIO[:] = [[{"content": long}, {"attendre": 5}, {"content": "\n\nThe end."}]]
        self.fill("Something long")
        self.enter()
        p.attendre(THREAD + ".includes('Paragraph 59')")
        identifier = p.evaluer("location.hash").rsplit("/", 1)[-1]
        p.evaluer("location.hash = '#/models'")
        p.attendre("!document.querySelector('#message')")
        self.click_conversation(identifier, "Paragraph 59")
        at_the_end = "(e => e.scrollHeight - e.scrollTop - e.clientHeight < 80)(document.querySelector('.scroll'))"
        p.attendre(at_the_end, 3)
        self.assertNotIn("The end.", p.evaluer(THREAD))
        self.assertLessEqual(p.evaluer(THREAD).count("Something long"), 1, "never twice, stored already or not")
        notice = p.evaluer(
            "(() => { const n = document.querySelector('.elsewhere').getBoundingClientRect(), t = document.querySelector('.thread').getBoundingClientRect();"
            " return [n.left > t.left, n.right < t.right]; })()"
        )
        self.assertEqual(notice, [True, True], "the notice is in the column of the messages")
        self.ended(identifier)
        p.attendre(THREAD + ".includes('The end.') && !!" + SEND)
        self.assertEqual(p.evaluer(THREAD).count("Something long"), 1)

    # -- screens that read again by themselves, and devices that only read ------------------------------------------------------------------

    def test_43_the_mark_of_the_tab_stays_when_the_chat_is_left_before_the_server_lists_the_answer(self):
        """The hourglass follows what the server lists; on a busy machine that list comes late, and the mark went away with the Chat."""
        p = self.page
        self.load("#/chat")
        p.attendre("!!document.querySelector('.welcome')")
        self.rule("GET", "^/status")
        T.SCENARIO[:] = [[{"content": "Begun. "}, {"attendre": 4}, {"content": "Ended."}]]
        self.fill("Write slowly")
        self.enter()
        p.attendre("document.title.startsWith('⏳')")
        p.evaluer("location.hash = '#/settings'")
        p.attendre("!document.querySelector('#message') && !!document.querySelector('main h1')")
        self.assertTrue(p.evaluer("document.title.startsWith('⏳')"))
        self.let_go()
        p.attendre("!document.title.startsWith('⏳')")

    def test_50_a_screen_that_was_left_asks_for_nothing_any_more(self):
        """Left while a reading was on its way, the goals and the tasks set a timer that nothing stopped: one more at each visit."""
        p = self.page
        self.load("#/settings")
        p.attendre("!!document.querySelector('main h1')")
        readings = ("GET /goals", "GET /missions", "GET /task-tree")
        for path in readings:
            self.rule("GET", "^%s$" % path.split()[1])
        for screen in ("#/agents/goals", "#/agents/overview"):
            p.evaluer("location.hash = %s" % js(screen))
            p.attendre("window.__log.length && !!document.querySelector('main h1')")
            time.sleep(0.4)
        self.assertEqual([len(self.asked(path)) for path in readings], [1, 1, 1])
        p.evaluer("location.hash = '#/settings'")
        p.attendre("!!document.querySelector('#setting-temperature')")
        self.let_go()
        p.evaluer("window.__log.length = 0")
        time.sleep(16)  # they are read every 15 s at most
        self.assertEqual([self.asked(path) for path in readings], [[], [], []])
        self.assertTrue(self.asked("GET /status"), "the page still runs")

    def test_51_a_refusal_stays_until_the_next_action(self):
        """The next reading of the list erased it, a few seconds after the person pressed the button."""
        p = self.page
        self.load("#/agents/goals")
        p.attendre("!!document.querySelector('.goals form')")
        said = {"error": {"code": "refused", "message": "Not this goal."}}
        self.rule("POST", "^/goals$", answer=said, status=400, now=True)
        self.fill("A goal", "#goal-goal")
        self.fill("The tests pass", "#goal-criteria")
        p.evaluer("document.querySelector('.goals form').requestSubmit()")
        p.attendre("document.querySelector('.goals .problem')?.innerText === 'Not this goal.'")
        p.evaluer("window.__log.length = 0")
        self.eventually(lambda: self.asked("GET /goals"), "the goals are read again", 20)
        time.sleep(0.5)
        self.assertEqual(p.evaluer("document.querySelector('.goals .problem')?.innerText"), "Not this goal.")

    def test_52_a_device_that_only_reads_looks_at_a_creation_and_is_offered_no_change(self):
        p = self.page
        identifier = self.conversation("A")
        made = T.appel(
            "POST",
            "/creations",
            {"conversation": identifier, "kind": "document", "title": "A note", "content": "# A note\n\nSome words."},
            attendu=201,
        )["id"]
        T.appel("PATCH", "/creations/" + made, {"content": "# A note\n\nOther words.", "base": 1})
        with mock.patch.object(T.A.Handler, "_read_only_device", lambda handler: True):
            self.load("#/creations/" + made)
            p.attendre("(document.querySelector('.creation-panel')?.innerText ?? '').includes('Other words.')")
            p.attendre("!document.querySelector('.creation-panel .views')")
            self.press(
                "[...document.querySelectorAll('.creation-panel button')].find(b => b.ariaLabel?.startsWith('Plus d'))"
            )
            p.attendre("document.querySelectorAll('.menu-line').length > 1")
            lines = p.evaluer("[...document.querySelectorAll('.menu-line')].map(line => line.innerText.trim())")
            self.assertIn("Télécharger", " ".join(lines))
            for change in ("Renommer", "Supprimer"):
                self.assertNotIn(change, " ".join(lines))
            self.axe("on a creation seen from a device that only reads")
        self.load("#/creations/" + made)
        p.attendre("!!document.querySelector('.creation-panel .views')")

    def test_54_a_memory_changed_elsewhere_leaves_the_choice_and_both_texts(self):
        p = self.page
        before = T.appel("GET", "/memory")
        self.addCleanup(lambda: T.appel("PATCH", "/memory", before))
        T.appel("PATCH", "/memory", {"context": "I write games."})
        for button, kept in (("Garder mon texte", "I write music."), ("Prendre la nouvelle version", "I write books.")):
            T.appel("PATCH", "/memory", {"context": "I write games."})
            self.load("#/memory/context")
            p.attendre("document.querySelector('#memory-context')?.value === 'I write games.'")
            T.appel("PATCH", "/memory", {"context": "I write books."})
            self.fill("I write music.", "#memory-context")
            self.press("document.querySelector('.memory form button[type=submit]')")
            p.attendre("document.querySelector('.memory .other')?.innerText.includes('I write books.')")
            self.assertEqual(p.evaluer("document.querySelector('#memory-context').value"), "I write music.")
            self.axe("on a memory changed elsewhere")
            self.press(
                "[...document.querySelectorAll('.memory .other button')].find(b => b.innerText === %s)" % js(button)
            )
            p.attendre("!document.querySelector('.memory .other')")
            p.attendre("document.querySelector('#memory-context').value === " + js(kept))
            self.eventually(lambda kept=kept: T.appel("GET", "/memory")["context"] == kept, button)

    def test_55_on_a_phone_an_approval_and_the_field_are_whole_without_scrolling(self):
        p = self.page
        self.addCleanup(lambda: p.commande("Emulation.clearDeviceMetricsOverride"))
        self.addCleanup(lambda: p.commande("Emulation.setTouchEmulationEnabled", enabled=False))
        p.commande("Emulation.setDeviceMetricsOverride", width=390, height=844, deviceScaleFactor=2, mobile=True)
        p.commande("Emulation.setTouchEmulationEnabled", enabled=True)
        self.visit(self.conversation("A"), "Answer A1")
        long = "".join("line %d of a file that is long enough\n" % n for n in range(40))
        T.SCENARIO[:] = [
            [T.appel_outil("ecrire", chemin="phone-page.txt", contenu=long)],
            [{"content": "Not written."}],
        ]
        self.fill("Write it")
        self.enter()
        p.attendre("!!document.querySelector('.dock .approval .button.danger')")
        time.sleep(0.4)
        over = p.evaluer(
            "(d => [d.scrollHeight - d.clientHeight, d.clientHeight, [...d.children].map(c => c.className + ' ' + c.offsetHeight)])(document.querySelector('.dock .over'))"
        )
        self.press("document.querySelector('.dock .approval .button.danger')")
        p.attendre(THREAD + ".includes('Not written.')")
        self.assertLessEqual(over[0], 0, over)

    def test_56_a_message_that_leaves_while_another_conversation_is_read_is_not_kept_as_a_draft(self):
        """The field was put away as it was when the other conversation was asked for: the message sent was found there again, ready to leave twice."""
        first, _ = self.leaving_while_another_is_read()
        self.page.attendre(FIELD + " === ''")
        self.fill("Typed for B")
        self.let_go()
        self.page.attendre(THREAD + ".includes('Answer B1')")
        self.assertEqual(self.field(), "Typed for B", "what is typed since is for the one asked for")
        self.ended(first)
        self.click_conversation(first, "Answer A2")
        self.assertEqual(self.field(), "")
        self.assertEqual(self.stored(first), ["Request A1", "Answer A1", "Said in A", "Answer A2"])

    def test_57_a_message_refused_while_another_conversation_is_read_comes_back_in_its_own(self):
        """Not taken for something typed since, which goes with the person into the other conversation."""
        first, _ = self.leaving_while_another_is_read(fail=True, now=True)
        self.page.attendre(FIELD + " === 'Said in A'")
        self.let_go()
        self.page.attendre(THREAD + ".includes('Answer B1')")
        self.assertEqual(self.field(), "")
        self.click_conversation(first, "Answer A1")
        self.assertEqual(self.field(), "Said in A", "once, where it was written")

    def test_53_the_example_of_a_recipe_is_in_the_language_of_the_page(self):
        p = self.page
        with mock.patch.dict(os.environ, {"LUTIN_LANGUE": "en"}):
            self.load("#/automations/recipes")
            p.attendre("!!document.querySelector('.recipes')")
            self.press("document.querySelector('.recipes details.newform > summary')")
            self.press(
                "[...document.querySelectorAll('.recipes button')].find(b => b.innerText === 'Fill with an example')"
            )
            p.attendre("!!document.querySelector('#recipe-json').value")
            example = json.loads(p.evaluer("document.querySelector('#recipe-json').value"))
        self.assertEqual(example["title"], "Repair the tests")
        self.assertIn("{{module}}", example["goal"])


if __name__ == "__main__":
    unittest.main()
