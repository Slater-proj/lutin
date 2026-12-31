"""Settings and options (docs/v2/PLAN_2_2.md §3.8 point 4), in a real Chrome, against a real server (the harness of tests/test_web_app_chat.py).

The choices of Settings > General > Display are cards with a small picture drawn in the theme's own colours and a sample that enters again
when « Animations » changes; the theme spreads in a disc from where it was chosen (transform, then opacity), never with « Animations »
reduced or off; a switch is a track and a knob that springs across (only the knob moves); the Ctrl+K palette reaches a conversation, a
screen or an action, and gives the focus back when it closes. Nothing loops at rest. Skipped without a build of the interface (frontend/:
npm ci, npm run build) or without a browser (variable CHROME to name one)."""

import time
import unittest

import test_web_app_chat as W  # the harness: the browser, the server and the helpers (imported as a module: its tests do not run here)
import test_web_app_motion as MOTION

T, js = W.T, W.js

# Every animation that starts on the page, by name, from now on.
RECORD = """(() => { window.__anims = [];
  document.addEventListener('animationstart', e => window.__anims.push(e.animationName + ' on ' + (e.target.getAttribute('class') || e.target.tagName)), true);
  return true; })()"""
# Every disc of a theme change that enters the page, from now on.
SWEEPS = """(() => { window.__sweeps = [];
  new MutationObserver(list => list.forEach(m => m.addedNodes.forEach(n => n.classList?.contains('theme-sweep') && window.__sweeps.push(n.style.backgroundColor))))
    .observe(document.body, {childList: true});
  return true; })()"""
THEME = "document.documentElement.getAttribute('data-theme')"
PALETTE_LABELS = "[...document.querySelectorAll('#palette-list [role=option] .label')].map(e => e.textContent)"


class Options(unittest.TestCase):
    setUpClass = classmethod(W.Chat.setUpClass.__func__)
    axe = W.Chat.axe
    picture = W.Chat.picture
    axe_violations = W.Chat.axe_violations

    def setUp(self):
        p = self.page
        p.commande(
            "Emulation.setEmulatedMedia", features=[{"name": "prefers-reduced-motion", "value": "no-preference"}]
        )
        p.commande("Emulation.setFocusEmulationEnabled", enabled=True)  # a headless page has no focus of its own
        self.addCleanup(p.commande, "Emulation.setEmulatedMedia", features=[])
        self.addCleanup(
            p.evaluer, "localStorage.removeItem('lutin.motion'); localStorage.removeItem('lutin.theme'); true"
        )

    def visit(self, address, ready, motion="full"):
        p = self.page
        if motion == "full":
            p.evaluer("localStorage.removeItem('lutin.motion'); true")
        else:
            p.evaluer("localStorage.setItem('lutin.motion', %s); true" % js(motion))
        p.evaluer("localStorage.setItem('lutin.theme', 'light'); true")
        p.aller(T.BASE + "/app/" + address)
        p.evaluer("window.__old = true; location.reload()")
        p.attendre("!window.__old && %s" % ready, 15)
        p.evaluer(RECORD)
        p.evaluer(SWEEPS)

    def key(self, key, code, vk, text="", modifiers=0):
        for kind in ("keyDown", "keyUp"):
            extra = {"text": text} if kind == "keyDown" and text else {}
            self.page.commande(
                "Input.dispatchKeyEvent",
                type=kind,
                key=key,
                code=code,
                windowsVirtualKeyCode=vk,
                modifiers=modifiers,
                **extra,
            )

    def display(self, motion="full"):
        self.visit("#/settings/general", "!!document.querySelector('[data-choice=theme] .card')", motion)

    def test_1_the_display_choices_are_cards_drawn_in_their_own_colours(self):
        p = self.page
        self.display()
        cards = "[...document.querySelectorAll('[data-choice=%s] .card')]"
        self.assertEqual(p.evaluer((cards % "theme") + ".length"), 3)
        self.assertEqual(p.evaluer((cards % "motion") + ".length"), 4)
        # The miniature of the dark theme is drawn in the dark tokens while the page is light, and the other way round.
        background = "getComputedStyle(document.querySelector('[data-choice=theme] .card:has(input[value=%s]) .window')).backgroundColor"
        page_bg = "getComputedStyle(document.body).backgroundColor"
        self.assertEqual(p.evaluer(background % "light"), p.evaluer(page_bg))
        self.assertNotEqual(p.evaluer(background % "dark"), p.evaluer(page_bg))
        self.assertEqual(
            p.evaluer("document.querySelectorAll('[data-choice=theme] .card:has(input[value=system]) .window').length"),
            2,
        )
        # « Animations » changed: the sample enters again, once.
        MOTION.Motion.choose(self, "motion", "full")
        p.attendre("window.__anims.some(a => a.includes('sample-in'))", 5)
        time.sleep(0.6)
        self.assertEqual(p.evaluer(MOTION.LOOPS), [], "nothing loops on the Display settings")
        self.axe("on the cards of the Display settings")
        self.assertEqual(p.erreurs, [])

    def test_2_the_theme_spreads_in_a_disc_from_the_choice_then_the_disc_goes(self):
        p = self.page
        self.display()
        light_bg = p.evaluer("getComputedStyle(document.body).backgroundColor")
        dark_bg = p.evaluer(
            "getComputedStyle(document.querySelector('[data-choice=theme] .card:has(input[value=dark]) .window')).backgroundColor"
        )
        p.evaluer("document.querySelector('[data-choice=theme] input[value=dark]').click()")
        p.attendre("window.__sweeps.length === 1", 5)
        self.assertEqual(p.evaluer("window.__sweeps[0]"), dark_bg, "the disc is the new background")
        self.assertNotEqual(dark_bg, light_bg, "not the one it covers")
        p.attendre("window.__anims.some(a => a.startsWith('theme-sweep-grow'))", 5)
        p.attendre(THEME + " === 'dark'", 5)
        p.attendre("window.__anims.some(a => a.startsWith('theme-sweep-fade'))", 5)
        p.attendre("!document.querySelector('.theme-sweep')", 5)
        self.assertEqual(p.evaluer("localStorage.getItem('lutin.theme')"), "dark")
        # With the keyboard: the arrows move between the choices, the disc starts from the card.
        p.evaluer("document.querySelector('[data-choice=theme] input[value=dark]').focus()")
        self.key("ArrowRight", "ArrowRight", 39)
        p.attendre(THEME + " === null", 5)  # after « dark » comes « like the system » (no attribute)
        p.attendre("window.__sweeps.length === 2 && !document.querySelector('.theme-sweep')", 5)
        # Two choices in a row: the last one stays, whatever the disc was doing.
        p.evaluer("document.querySelector('[data-choice=theme] input[value=light]').click()")
        p.evaluer("document.querySelector('[data-choice=theme] input[value=dark]').click()")
        p.attendre("!document.querySelector('.theme-sweep')", 5)
        time.sleep(0.3)
        self.assertEqual(p.evaluer(THEME), "dark")
        self.assertTrue(p.evaluer("document.querySelector('[data-choice=theme] input[value=dark]').checked"))
        # The button of the rail does the same, from the click.
        p.evaluer("document.querySelector('button.theme').click()")
        p.attendre("window.__sweeps.length === 4", 5)
        p.attendre(THEME + " === null && !document.querySelector('.theme-sweep')", 5)
        self.assertEqual(p.erreurs, [])

    def test_3_a_switch_springs_and_answers_to_the_keyboard(self):
        p = self.page
        self.visit("#/settings/general", "!!document.querySelector('input[role=switch]')")
        switch = "document.querySelector('input[role=switch]')"
        knob = "getComputedStyle(%s, '::before')" % switch
        self.assertIn("transform", p.evaluer(knob + ".transitionProperty"))
        self.assertEqual(p.evaluer("getComputedStyle(%s).appearance" % switch), "none")
        before = p.evaluer(switch + ".checked")
        moved = p.evaluer(knob + ".transform")
        p.evaluer(switch + ".focus()")
        self.key(" ", "Space", 32, " ")
        p.attendre("%s.checked === %s" % (switch, js(not before)), 5)
        self.assertNotEqual(p.evaluer(knob + ".transform"), moved, "the knob crossed")
        self.key(" ", "Space", 32, " ")  # back as it was: the setting is the server's
        p.attendre("%s.checked === %s" % (switch, js(before)), 5)
        # Reduced: the knob jumps (its transform is not eased), the track still changes colour briefly.
        self.visit("#/settings/general", "!!document.querySelector('input[role=switch]')", "reduced")
        self.assertNotIn("transform", p.evaluer(knob + ".transitionProperty"))
        self.assertIn("background-color", p.evaluer(knob + ".transitionProperty"))
        self.assertEqual(p.erreurs, [])

    def test_4_the_palette_reaches_a_conversation_a_screen_and_an_action(self):
        p = self.page
        c = T.A.conv_new()
        c["titre"] = "Réglage du hublot"
        c["messages"] = [{"role": "user", "content": "Bonjour."}, {"role": "assistant", "content": "Bonjour."}]
        T.A.conv_write(c)
        self.addCleanup(T.A.conv_delete, c["id"])
        self.visit("#/settings/general", "!!document.querySelector('[data-choice=theme] .card')")
        p.evaluer("document.querySelector('[data-choice=motion] input[value=full]').focus()")
        self.key("k", "KeyK", 75, "", modifiers=2)  # Ctrl+K
        p.attendre("document.activeElement?.id === 'palette-box'", 5)
        p.attendre("window.__anims.some(a => a.includes('palette-in'))", 5)
        p.commande("Input.insertText", text="hublot")
        p.attendre("%s[0] === 'Réglage du hublot'" % PALETTE_LABELS, 10)
        self.assertEqual(
            p.evaluer("document.querySelector('#palette-list [role=option]').dataset.kind"), "conversation"
        )
        self.axe("with the palette open on a conversation")
        self.key("Escape", "Escape", 27)
        p.attendre("!document.querySelector('.palette')", 5)
        self.assertEqual(
            p.evaluer("document.activeElement?.value"), "full", "the focus is back where it was before the palette"
        )
        # A conversation is opened by its title.
        self.key("k", "KeyK", 75, "", modifiers=2)
        p.attendre("document.activeElement?.id === 'palette-box'", 5)
        p.commande("Input.insertText", text="hublot")
        p.attendre("%s[0] === 'Réglage du hublot'" % PALETTE_LABELS, 10)
        self.key("Enter", "Enter", 13, "\r")
        p.attendre("location.hash === %s" % js("#/chat/" + c["id"]), 5)
        p.attendre("document.body.textContent.includes('Réglage du hublot')", 10)
        # An action: the dark theme, without a disc (nothing was clicked in the page), the focus given back.
        self.key("k", "KeyK", 75, "", modifiers=2)
        p.attendre("document.activeElement?.id === 'palette-box'", 5)
        p.commande("Input.insertText", text="sombre")
        p.attendre("%s[0] === 'Thème : Sombre'" % PALETTE_LABELS, 5)
        self.key("Enter", "Enter", 13, "\r")
        p.attendre(THEME + " === 'dark'", 5)
        self.assertFalse(p.evaluer("!!document.querySelector('.palette')"))
        self.assertEqual(p.evaluer("window.__sweeps"), [])
        # Another: « Animations : Aucune », applied at once and kept.
        self.key("k", "KeyK", 75, "", modifiers=2)
        p.attendre("document.activeElement?.id === 'palette-box'", 5)
        p.commande("Input.insertText", text="animations aucune")
        p.attendre("%s[0] === 'Animations : Aucune'" % PALETTE_LABELS, 5)
        self.key("Enter", "Enter", 13, "\r")
        p.attendre("document.documentElement.dataset.motion === 'none'", 5)
        self.assertEqual(p.evaluer("localStorage.getItem('lutin.motion')"), "none")
        self.assertEqual(p.erreurs, [])

    def test_4b_what_lutin_can_do_is_found_with_the_words_of_another_tool(self):
        p = self.page
        self.visit("#/settings/general", "!!document.querySelector('[data-choice=theme] .card')")

        def find(typed, label):
            self.key("k", "KeyK", 75, "", modifiers=2)
            p.attendre("document.activeElement?.id === 'palette-box'", 5)
            p.commande("Input.insertText", text=typed)
            p.attendre("%s.includes(%s)" % (PALETTE_LABELS, js(label)), 5)
            p.evaluer(
                "[...document.querySelectorAll('#palette-list [role=option]')].find(e => e.innerText.includes(%s)).click()"
                % js(label)
            )
            p.attendre("!document.querySelector('.palette')", 5)

        # from another screen, the chat opens and does it
        find("incognito", "Discuter sans rien garder")
        p.attendre(
            "location.hash.startsWith('#/chat') && document.body.innerText.includes('Conversation temporaire')", 10
        )
        find("top p", "Changer la façon de répondre")
        p.attendre("!!document.querySelector('.pop-mode .chip')", 10)
        time.sleep(0.4)  # the panel has come in: the picture shows it whole
        self.picture("palette-style")
        # that panel is still open: the palette takes the focus from it
        find("deep research", "Faire une recherche approfondie avec des sources")
        p.attendre("document.querySelector('.deep-switch').getAttribute('aria-pressed') === 'true'", 10)
        self.picture("palette-research")
        find("cursor", "Brancher une autre application sur Lutin")
        p.attendre("location.hash === '#/machines/api'", 10)
        self.assertEqual(p.erreurs, [])

    def test_5_reduced_and_none_start_no_animation_and_keep_every_use(self):
        p = self.page
        for value in ("reduced", "none"):
            with self.subTest(motion=value):
                self.display(value)
                p.evaluer("document.querySelector('[data-choice=theme] input[value=dark]').click()")
                p.attendre(THEME + " === 'dark'", 5)  # at once, with no disc
                self.assertEqual(p.evaluer("window.__sweeps"), [])
                self.key("k", "KeyK", 75, "", modifiers=2)
                p.attendre("document.activeElement?.id === 'palette-box'", 5)
                self.key("Escape", "Escape", 27)
                p.attendre("!document.querySelector('.palette')", 5)
                if value == "none":
                    self.assertEqual(p.evaluer("document.getAnimations().length"), 0)
                self.assertEqual(p.evaluer("window.__anims"), [], "no animation started in « %s »" % value)
        self.assertEqual(p.erreurs, [])


if __name__ == "__main__":
    unittest.main()
