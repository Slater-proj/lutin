"""The chat, refined and alive (2.2 step 6.2, docs/v2/PLAN_2_2.md §3.8), in a real Chrome against a real server (the harness of tests/test_web_app_chat.py).

Each piece is checked for what it shows, for its use with the keyboard, and in the motion settings « reduced » and « none »:
- a message sent and the answer being written rise a little as they arrive; a conversation that opens shows its messages at once;
- the text being written fades in block by block (a paragraph, a list), never piece by piece;
- a tool at work shows one dot at the beat of work, then a check that draws itself once when it finishes; a stored check is still;
- a reasoning unfolds smoothly, opened and closed with the keyboard;
- the approval card rises from the field of the message and is answered with Y / O / N while the focus is in it: it takes the focus when it
  appears unless a message is being written, ignores the keyboard for its first 400 ms and the shortcuts with a modifier, and a key never
  gives more than « once »;
- the chips of the sources open the exact passage in a side panel (GET /api/v1/sources), Escape closes it and gives the focus back.
Animations are recorded with the `animationstart` events of the page: « reduced » and « none » start none of them. Skipped without a build of the
interface (frontend/: npm ci, npm run build) or without a browser (variable CHROME to name one)."""

import time
import unittest

import test_web_app_chat as W  # the harness: the browser, the server and the helpers (imported as a module: its tests do not run here)

T, js, TEXT = W.T, W.js, W.TEXT

# Every animation that starts in the page, named by its keyframes (Svelte prefixes the names of a component's keyframes) and what it moves.
RECORD = """(() => { window.__anims = [];
  if (!window.__recording) { window.__recording = true;
    document.addEventListener('animationstart', e => window.__anims.push(e.animationName + ' @ '
      + (e.target.getAttribute('class') || e.target.tagName)), true); }
  return true; })()"""
CARD = "document.querySelector('.card.approval')"
SUBMIT = "document.querySelector('.composer button[type=submit]')"


class ChatMotion(unittest.TestCase):
    setUpClass = classmethod(W.Chat.setUpClass.__func__)
    axe = W.Chat.axe
    axe_violations = W.Chat.axe_violations

    def setUp(self):
        self.page.commande(
            "Emulation.setEmulatedMedia", features=[{"name": "prefers-reduced-motion", "value": "no-preference"}]
        )
        self.addCleanup(self.page.commande, "Emulation.setEmulatedMedia", features=[])
        self.addCleanup(self.page.evaluer, "localStorage.removeItem('lutin.motion'); true")
        self.addCleanup(T.SCENARIO.clear)
        from lutin import approval_rules

        self.rules_before = approval_rules.user_rules()

    # ------------------------------------------------------------------ helpers

    def motion(self, value):
        """The setting « Animations », kept in the browser as the settings screen keeps it, read at the next load."""
        if value == "full":
            self.page.evaluer("localStorage.removeItem('lutin.motion'); true")
        else:
            self.page.evaluer("localStorage.setItem('lutin.motion', %s); true" % js(value))

    def visit(self, address, ready):
        p = self.page
        p.aller(T.BASE + "/app/" + address)
        p.evaluer("window.__old = true; location.reload()")
        p.attendre("!window.__old && (%s)" % ready, 15)

    def fresh_chat(self):
        self.visit("#/chat", "!!document.querySelector('#message')")
        self.page.evaluer("[...document.querySelectorAll('.list .new')].forEach(b => b.click())")
        self.page.attendre("!!document.querySelector('.welcome')")

    def send(self, message):
        p = self.page
        p.evaluer(
            "(() => { const box = document.querySelector('#message'); box.value = %s; box.dispatchEvent(new Event('input', {bubbles: true})); })()"
            % js(message)
        )
        p.attendre("!%s.disabled" % SUBMIT)
        p.evaluer("%s.click()" % SUBMIT)

    def settled(self):
        """The answer is over and stored: the field can send again and nothing of the answer being written is left."""
        self.page.attendre("!!%s && !document.querySelector('.thread li.enter')" % SUBMIT, 20)

    def key(self, key, modifiers=0):
        """A real key, sent to the element that has the focus (CDP), as a person presses it."""
        common = {
            "key": key,
            "code": "Key" + key.upper(),
            "windowsVirtualKeyCode": ord(key.upper()),
            "modifiers": modifiers,
        }
        self.page.commande("Input.dispatchKeyEvent", type="keyDown", text=key if not modifiers else "", **common)
        self.page.commande("Input.dispatchKeyEvent", type="keyUp", **common)

    def enter(self):
        common = {"key": "Enter", "code": "Enter", "windowsVirtualKeyCode": 13}
        self.page.commande("Input.dispatchKeyEvent", type="keyDown", text="\r", **common)
        self.page.commande("Input.dispatchKeyEvent", type="keyUp", **common)

    def escape(self):
        common = {"key": "Escape", "code": "Escape", "windowsVirtualKeyCode": 27}
        self.page.commande("Input.dispatchKeyEvent", type="keyDown", **common)
        self.page.commande("Input.dispatchKeyEvent", type="keyUp", **common)

    def started(self):
        return self.page.evaluer("window.__anims")

    def saw(self, part):
        """An animation named `part` started (its event comes with the next frame)."""
        self.page.attendre("window.__anims.some(a => a.split(' @ ')[0].includes(%s))" % js(part), 3)
        return self.named(part)

    def target(self):
        """A file of the project that a tool asks to change: the change waits for an approval."""
        path = T.PROJET / "motion-page.txt"
        path.write_text("avant\n", encoding="utf-8")
        self.addCleanup(path.unlink, True)
        return path

    @staticmethod
    def change(text):
        return T.appel_outil("modifier", chemin="motion-page.txt", ancien="avant", nouveau=text)

    def named(self, part):
        return [entry for entry in self.started() if part in entry.split(" @ ")[0]]

    def card_is_fresh(self):
        """As if the card had just appeared: its first moments ignore the keyboard."""
        self.page.evaluer("%s.dataset.shownAt = String(performance.now()); true" % CARD)

    def card_is_older(self):
        self.page.evaluer("%s.dataset.shownAt = String(performance.now() - 1000); true" % CARD)

    def stored(self, title, messages):
        c = T.A.conv_new()
        c["titre"] = title
        c["messages"] = messages
        T.A.conv_write(c)
        self.addCleanup(T.A.conv_delete, c["id"])
        return c["id"]

    def assert_rules_untouched(self):
        from lutin import approval_rules

        self.assertEqual(approval_rules.user_rules(), self.rules_before, "a key never keeps a « yes » for later")

    # ------------------------------------------------------------------ the pieces, in full motion

    def test_1_a_message_rises_and_the_answer_fades_in_block_by_block(self):
        p = self.page
        self.fresh_chat()
        p.evaluer(RECORD)
        T.SCENARIO[:] = [
            [
                {"content": "Premier bloc de la réponse.\n\n"},
                {"attendre": 0.6},
                {"content": "Second bloc, "},
                {"content": "écrit en deux morceaux.\n\n- une liste"},
                {"attendre": 0.6},
                {"content": " qui suit"},
            ]
        ]
        self.send("Raconte en deux blocs")
        p.attendre("!!document.querySelector('.thread li.assistant.enter .markdown.fresh > p')")
        self.settled()
        self.assertTrue(any("mine" in entry for entry in self.saw("rise")), self.started())
        self.assertTrue(any("assistant" in entry for entry in self.named("rise")), self.started())
        blocks = p.evaluer("document.querySelectorAll('.thread li.assistant:last-child .markdown > *').length")
        self.assertEqual(blocks, 3, "two paragraphs and a list")
        self.assertEqual(len(self.named("chunk-in")), blocks, "one fade per block, never one per piece of text")
        self.assertIn("écrit en deux morceaux.", p.evaluer(TEXT))
        self.assertEqual(p.evaluer("document.querySelectorAll('.thread .fresh, .thread .enter').length"), 0)

        # The same conversation opened again: its messages are there at once, nothing rises or fades.
        self.visit(p.evaluer("location.hash"), "document.body.textContent.includes('qui suit')")
        p.evaluer(RECORD)
        time.sleep(0.5)
        self.assertEqual(self.named("rise") + self.named("chunk-in"), [])
        self.assertEqual(p.erreurs, [])

    def test_2_the_approval_rises_takes_the_focus_and_answers_to_the_keyboard(self):
        p = self.page
        self.fresh_chat()
        p.evaluer(RECORD)
        path = self.target()
        T.SCENARIO[:] = [[self.change("refusé")], [{"attendre": 1.0}, {"content": "Laissé tel quel."}]]
        self.send("Change le fichier")
        p.attendre("!!" + CARD)
        self.assertTrue(p.evaluer("document.activeElement === %s" % CARD), "an empty field: the card takes the focus")
        self.assertTrue(self.saw("rise-up"), "it rises from the field")
        # The tool waits: one dot at the beat of work, a loop allowed only while Lutin works.
        dot = "document.querySelector('.thread li.enter .tool .working')"
        self.assertTrue(p.evaluer("!!" + dot))
        self.assertTrue(p.evaluer("%s.getAnimations()[0].effect.getComputedTiming().endTime === Infinity" % dot))
        keys = p.evaluer("[...document.querySelectorAll('.card.approval kbd')].map(k => k.innerText)")
        self.assertEqual(keys, ["O", "N"], "the keys are said on the card")

        self.card_is_fresh()
        self.key("n")
        time.sleep(0.2)
        self.assertTrue(p.evaluer("!!" + CARD), "a key in the first moments answers nothing")
        self.card_is_older()
        self.key("n", modifiers=2)  # Ctrl+N
        time.sleep(0.2)
        self.assertTrue(p.evaluer("!!" + CARD), "a shortcut is not an answer")
        self.key("n")
        p.attendre(TEXT + ".includes('Laissé tel quel.')")
        self.settled()
        self.assertFalse(p.evaluer("!!" + CARD))
        # The tool finished while the person watched: its check drew itself once; stored, it is still.
        self.assertEqual(path.read_text(encoding="utf-8"), "avant\n", "refused with N: untouched")
        self.assertTrue(self.saw("wipe"), "the tool finished while the person watched: its check draws itself")
        self.assertTrue(p.evaluer("!!document.querySelector('.thread .tool.done summary .check:not(.draw)')"))
        self.assertFalse(p.evaluer("!!document.querySelector('.thread .working')"))

        # A message being written: the card does not take the focus, and a key typed goes to the message. A command can be kept
        # « for this conversation »: Y approves it once only, so the same command is asked again.
        from lutin import approval_rules

        self.addCleanup(approval_rules._CHAT.clear)
        T.SCENARIO[:] = [
            [T.appel_outil("executer", commande="hostname")],
            [T.appel_outil("executer", commande="hostname")],
            [{"content": "Demandé deux fois."}],
        ]
        self.send("Lance la commande deux fois")
        p.evaluer(
            "(() => { const box = document.querySelector('#message'); box.focus(); box.value = 'oui mais'; box.dispatchEvent(new Event('input', {bubbles: true})); })()"
        )
        p.attendre("!!" + CARD)
        self.assertEqual(p.evaluer("%s.querySelectorAll('.button').length" % CARD), 4, "a command that can be kept")
        self.assertEqual(p.evaluer("document.activeElement.id"), "message", "never taken from a message being written")
        self.card_is_older()
        self.key("o")
        time.sleep(0.2)
        self.assertTrue(p.evaluer("!!" + CARD), "the key went to the message, not to the card")
        self.assertEqual(p.evaluer("document.querySelector('#message').value"), "oui maiso")
        p.evaluer(
            "(c => { c.dataset.answered = '1'; c.querySelector('.button').focus(); })(%s)" % CARD
        )  # reached with Tab
        self.key("y")
        fresh = "document.querySelector('.card.approval:not([data-answered])')"
        p.attendre("!!" + fresh, 20)  # approved once: the same command is asked again
        p.evaluer("(c => { c.dataset.shownAt = String(performance.now() - 1000); c.focus(); })(%s)" % fresh)
        self.key("n")
        p.attendre(TEXT + ".includes('Demandé deux fois.')", 40)
        self.settled()
        self.assertEqual(list(approval_rules._CHAT.values()), [], "nothing kept for this conversation")
        self.assert_rules_untouched()
        self.axe("on the chat after approvals answered with the keyboard")
        self.assertEqual(p.erreurs, [])

    def test_3_a_reasoning_unfolds_and_folds_with_the_keyboard(self):
        p = self.page
        ident = self.stored(
            "Réflexion",
            [
                {"role": "user", "content": "Pourquoi ?"},
                {"role": "assistant", "thinking": "Je pèse les deux pistes.", "content": "Parce que."},
            ],
        )
        self.visit("#/chat/" + ident, "document.body.textContent.includes('Parce que.')")
        p.evaluer(RECORD)
        details = "document.querySelector('.thread details.unfold')"
        self.assertFalse(p.evaluer(details + ".open"))
        p.evaluer(details + ".querySelector('summary').focus()")
        self.enter()
        p.attendre(details + ".open")
        self.assertTrue(self.saw("unfold"), "its content comes down and appears")
        body = "getComputedStyle(%s.querySelector('.body'))" % details
        self.assertEqual(p.evaluer(body + ".animationDuration"), "0.2s")
        self.assertIn("Je pèse les deux pistes.", p.evaluer(details + ".innerText"))
        self.enter()
        p.attendre("!" + details + ".open")
        self.assertEqual(p.erreurs, [])

    def test_4_a_source_chip_opens_the_exact_passage_beside_the_conversation(self):
        p = self.page
        source = self.stored(
            "Réglage de la pompe",
            [
                {"role": "user", "content": "Règle la pompe à 3 bars"},
                {"role": "assistant", "content": "La pompe est réglée à 3 bars."},
            ],
        )
        ident = self.stored(
            "Avec sources",
            [
                {"role": "user", "content": "Quelle pression ?"},
                {"role": "assistant", "content": "", "tool_calls": [{"function": {"name": "carte", "arguments": {}}}]},
                {
                    "role": "tool",
                    "tool_name": "carte",
                    "content": "[conv:%s] Réglage de la pompe\n[conv:0000gone] Partie" % source,
                },
                {"role": "assistant", "content": "3 bars, selon conv:%s. Voir aussi file:../dehors.txt." % source},
            ],
        )
        self.visit("#/chat/" + ident, "!!document.querySelector('.thread .chip')")
        p.evaluer(RECORD)
        chips = p.evaluer("[...document.querySelectorAll('.thread .chip')].map(c => c.dataset.source)")
        self.assertEqual(
            chips,
            ["conv:0000gone", "conv:" + source, "file:../dehors.txt"],
            "once each: under the answer that cites it, else under the tool",
        )
        chip = "document.querySelectorAll('.thread .chip')[1]"
        p.evaluer(chip + ".focus()")
        self.enter()
        p.attendre("!!document.querySelector('.source-panel pre.passage')")
        self.assertEqual(p.evaluer("document.activeElement.id"), "source-panel-title", "the panel takes the focus")
        passage = p.evaluer("document.querySelector('.source-panel pre.passage').innerText")
        self.assertIn("#0 Personne : Règle la pompe à 3 bars", passage)
        self.assertIn("#1 Lutin : La pompe est réglée à 3 bars.", passage)
        self.assertTrue(self.saw("slide-in"), "it comes from its side")
        self.assertTrue(p.evaluer("!!document.querySelector('#message')"), "the conversation stays usable beside it")
        self.axe("with the passage of a source open")
        self.escape()
        p.attendre("!document.querySelector('.source-panel')")
        self.assertEqual(p.evaluer("document.activeElement === %s" % chip), True, "the focus goes back to the chip")

        # A file the file tools refuse: the panel says why, and shows nothing of it.
        p.evaluer("document.querySelectorAll('.thread .chip')[2].click()")
        p.attendre("!!document.querySelector('.source-panel .problem')")
        self.assertIn("refusé", p.evaluer("document.querySelector('.source-panel .problem').innerText"))
        p.evaluer("document.querySelector('.source-panel .close').click()")
        p.attendre("!document.querySelector('.source-panel')")
        # A conversation deleted since the map cited it: the panel says it is gone.
        p.evaluer("document.querySelectorAll('.thread .chip')[0].click()")
        p.attendre("!!document.querySelector('.source-panel .problem')")
        self.assertIn("introuvable", p.evaluer("document.querySelector('.source-panel .problem').innerText"))
        self.escape()
        p.attendre("!document.querySelector('.source-panel')")
        self.assertEqual(p.erreurs, [])

    # ------------------------------------------------------------------ reduced and none

    def test_5_reduced_and_none_start_no_animation_and_keep_every_use(self):
        p = self.page
        source = self.stored("Source calme", [{"role": "user", "content": "Un fait."}])
        path = self.target()
        for value in ("reduced", "none"):
            with self.subTest(motion=value):
                self.motion(value)
                self.fresh_chat()
                self.assertEqual(p.evaluer("document.documentElement.dataset.motion"), value)
                p.evaluer(RECORD)
                T.SCENARIO[:] = [
                    [
                        {"thinking": "Je réfléchis."},
                        {"content": "Un bloc.\n\n"},
                        {"attendre": 0.3},
                        {"content": "Selon conv:%s." % source},
                        self.change(value),
                    ],
                    [{"content": "Fini en mode " + value + "."}],
                ]
                self.send("Avec tout")
                p.attendre("!!" + CARD)
                self.assertTrue(p.evaluer("document.activeElement === %s" % CARD))
                if value == "none":
                    self.assertEqual(p.evaluer("document.getAnimations().length"), 0, "nothing at all moves or fades")
                else:
                    self.assertEqual(
                        p.evaluer("document.querySelector('.thread .working').getAnimations().length"), 0, "a still dot"
                    )
                self.card_is_older()
                self.key("o")
                p.attendre(TEXT + ".includes(%s)" % js("Fini en mode " + value + "."))
                self.assertEqual(path.read_text(encoding="utf-8"), value + "\n", "approved with O")
                path.write_text("avant\n", encoding="utf-8")
                self.settled()
                p.evaluer("document.querySelector('.thread details.unfold summary').click()")
                p.attendre("document.querySelector('.thread details.unfold').open")
                p.evaluer("document.querySelector('.thread .chip').click()")
                p.attendre("!!document.querySelector('.source-panel pre.passage')")
                self.assertIn("Un fait.", p.evaluer("document.querySelector('.source-panel pre.passage').innerText"))
                self.escape()
                p.attendre("!document.querySelector('.source-panel')")
                self.assertEqual(self.started(), [], "no animation started in « %s »" % value)
                self.assert_rules_untouched()
        self.assertEqual(p.erreurs, [])


if __name__ == "__main__":
    unittest.main()
