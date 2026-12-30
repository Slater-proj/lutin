"""The motion of the interface (docs/v2/PLAN_2_2.md §3.8), in a real Chrome, against a real server (the harness of tests/test_web_app_chat.py).

Nothing loops while Lutin waits for the person: on every main screen at rest, the running animations that never end are counted, and there are
none (the face moves a few times when its mood begins, then stays still). The setting « Animations » of Settings > General > Display is kept
in the browser and applied at once: « reduced » stops every movement, « none » stops everything, « like the system » follows the browser's
wish for less motion (what a remote desktop asks). A page out of sight pauses what moves. Skipped without a build of the interface
(frontend/: npm ci, npm run build) or without a browser (variable CHROME to name one)."""

import time
import unittest

import test_web_app_chat as W  # the harness: the browser, the server and the helpers (imported as a module: its tests do not run here)

T, js = W.T, W.js

# The animations of the page that never end and are running, named by what they move: a loop.
LOOPS = """document.getAnimations()
  .filter(a => a.playState === 'running' && a.effect && a.effect.getComputedTiming().endTime === Infinity)
  .map(a => (a.animationName || a.transitionProperty || '?') + ' on ' + (a.effect.target?.getAttribute?.('class') || a.effect.target?.tagName || '?'))"""

# A probe: three dots that breathe, the shared sign that Lutin works (styles/base.css), put in the page to see what the rules do to a loop.
PROBE = """(() => { document.getElementById('motion-probe')?.remove();
  document.body.insertAdjacentHTML('beforeend', '<span class="dots" id="motion-probe" aria-hidden="true"><i></i><i></i><i></i></span>');
  return true; })()"""
PROBE_STATES = "[...document.querySelectorAll('#motion-probe i')].flatMap(e => e.getAnimations().map(a => a.playState))"


def after_a_frame(expression):
    """`expression` read after the next frame: a headless browser tells a page that a media query changed only when it draws a frame, and a
    page where nothing moves may draw none."""
    return "new Promise(done => requestAnimationFrame(() => done(%s)))" % expression


class Motion(unittest.TestCase):
    setUpClass = classmethod(W.Chat.setUpClass.__func__)
    axe = W.Chat.axe
    axe_violations = W.Chat.axe_violations

    def setUp(self):
        # The wish of the system is set, never read from the machine that runs the tests (a remote session or a Windows with its animations off
        # asks for less motion).
        self.system_wish("no-preference")
        self.addCleanup(self.page.commande, "Emulation.setEmulatedMedia", features=[])
        self.addCleanup(
            self.page.evaluer, "localStorage.removeItem('lutin.motion'); localStorage.removeItem('lutin.theme'); true"
        )

    def system_wish(self, value):
        self.page.commande("Emulation.setEmulatedMedia", features=[{"name": "prefers-reduced-motion", "value": value}])

    def visit(self, address, ready="document.querySelector('main')?.textContent.trim().length > 20"):
        p = self.page
        p.aller(T.BASE + "/app/" + address)
        p.evaluer("window.__old = true; location.reload()")
        p.attendre("!window.__old && (%s)" % ready, 15)

    def conversation(self):
        """A conversation with every piece of the chat at rest: a reasoning, a finished tool and its check, the chips of the sources it
        cites, and a tool cut before its result (stored without one: it must not keep a sign of work)."""
        c = T.A.conv_new()
        c["titre"] = "Calme"
        c["messages"] = [
            {"role": "user", "content": "Bonjour."},
            {
                "role": "assistant",
                "thinking": "Une salutation.",
                "content": "",
                "tool_calls": [{"function": {"name": "carte", "arguments": {}}}],
            },
            {"role": "tool", "tool_name": "carte", "content": "[conv:0000calm] Une source"},
            {
                "role": "assistant",
                "content": "",
                "tool_calls": [{"function": {"name": "lire", "arguments": {"chemin": "a.txt"}}}],
            },
            {"role": "assistant", "content": "Bonjour, je t'écoute (conv:0000calm)."},
        ]
        T.A.conv_write(c)
        self.addCleanup(T.A.conv_delete, c["id"])
        return c["id"]

    def choose(self, group, value):
        self.page.attendre("!!document.querySelector('[data-choice=%s] input[value=%s]')" % (group, value))
        self.page.evaluer("document.querySelector('[data-choice=%s] input[value=%s]').click()" % (group, value))

    def test_1_no_screen_loops_while_lutin_waits(self):
        """Every main screen at rest, in the default motion: no animation that never ends runs (the counter itself is checked with a loop)."""
        p = self.page
        screens = [
            ("#/chat", "!!document.querySelector('#message')"),
            (
                "#/chat/" + self.conversation(),
                "document.body.textContent.includes('je t\\'écoute') && !!document.querySelector('.thread .chip')",
            ),
            ("#/projects", None),
            ("#/models", None),
            ("#/agents", None),
            ("#/settings/general", "!!document.querySelector('[data-choice=motion]')"),
        ]
        for address, ready in screens:
            with self.subTest(screen=address):
                self.visit(address, *([ready] if ready else []))
                time.sleep(0.8)  # what a screen starts when it opens has started
                self.assertEqual(p.evaluer("document.documentElement.dataset.motion"), "full")
                self.assertEqual(p.evaluer(LOOPS), [], "a loop runs on %s while Lutin waits" % address)
        # The counter sees a loop when there is one: the sign that Lutin works.
        p.evaluer(PROBE)
        self.assertEqual(len(p.evaluer(LOOPS)), 3)

    def test_2_the_face_moves_when_its_mood_begins_then_stays_still(self):
        """The face of the rail and of the welcome: a few blinks, then nothing; every one of its animations has an end."""
        p = self.page
        self.visit("#/chat", "!!document.querySelector('#message')")
        faces = "[...document.querySelectorAll('.lutin-face')].flatMap(f => [...f.querySelectorAll('*')].flatMap(e => e.getAnimations()))"
        self.assertTrue(p.evaluer("document.querySelectorAll('.lutin-face').length >= 2"))
        ends = p.evaluer(faces + ".map(a => a.effect.getComputedTiming().endTime)")
        self.assertTrue(all(isinstance(end, (int, float)) and end < 30000 for end in ends), ends)

    def test_3_the_setting_is_kept_in_the_browser_and_applied_at_once(self):
        """Settings > General > Display: « none » stops everything, at once and after a reload; « reduced » stops movement but keeps a fade."""
        p = self.page
        self.visit("#/settings/general", "!!document.querySelector('[data-choice=motion]')")
        self.assertTrue(p.evaluer("document.querySelector('[data-choice=motion] input[value=system]').checked"))
        p.evaluer(PROBE)
        self.assertEqual(p.evaluer(PROBE_STATES), ["running"] * 3)

        self.choose("motion", "none")
        self.assertEqual(p.evaluer("document.documentElement.dataset.motion"), "none")
        self.assertEqual(p.evaluer("localStorage.getItem('lutin.motion')"), "none")
        self.assertEqual(p.evaluer(PROBE_STATES), [])
        self.assertEqual(
            p.evaluer("getComputedStyle(document.querySelector('[data-choice=motion] label')).transitionDuration"), "0s"
        )
        self.visit("#/chat", "!!document.querySelector('#message')")
        self.assertEqual(p.evaluer("document.documentElement.dataset.motion"), "none")
        self.assertEqual(p.evaluer("document.getAnimations().length"), 0, "nothing at all moves or fades")

        self.visit("#/settings/general", "!!document.querySelector('[data-choice=motion]')")
        self.assertTrue(p.evaluer("document.querySelector('[data-choice=motion] input[value=none]').checked"))
        self.choose("motion", "reduced")
        self.assertEqual(p.evaluer("document.documentElement.dataset.motion"), "reduced")
        p.evaluer(PROBE)
        self.assertEqual(p.evaluer(PROBE_STATES), [])
        label = "getComputedStyle(document.querySelector('[data-choice=motion] label'))"
        self.assertEqual(
            p.evaluer(label + ".transitionProperty"), "opacity, color, background-color, border-color, fill, stroke"
        )
        self.assertNotEqual(p.evaluer(label + ".transitionDuration"), "0s")  # a colour still changes briefly
        self.assertEqual(
            p.evaluer("getComputedStyle(document.documentElement).getPropertyValue('--motion-rise').trim()"), "0px"
        )
        self.axe("in the Display settings")

    def test_4_like_the_system_follows_its_wish_for_less_motion(self):
        """« Like the system » is « reduced » when the browser asks for less motion (Windows does through a remote desktop), and says so."""
        p = self.page
        self.system_wish("reduce")
        self.visit("#/settings/general", "!!document.querySelector('[data-choice=motion]')")
        self.assertEqual(p.evaluer("document.documentElement.dataset.motion"), "reduced")
        help_text = p.evaluer("document.getElementById('display-motion-help').textContent")
        self.assertTrue(any(words in help_text for words in ("moins de mouvement", "less motion")), help_text)
        self.choose("motion", "full")  # the person's choice wins over the system's
        self.assertEqual(p.evaluer("document.documentElement.dataset.motion"), "full")
        self.system_wish("no-preference")
        self.choose("motion", "system")
        p.attendre("localStorage.getItem('lutin.motion') === null", 5)  # « like the system » is kept: nothing stored
        p.attendre(after_a_frame("document.documentElement.dataset.motion === 'full'"), 5)
        self.system_wish("reduce")
        p.attendre(
            after_a_frame("document.documentElement.dataset.motion === 'reduced'"), 5
        )  # followed while the page lives

    def test_4b_with_less_motion_a_change_of_theme_turns_the_texts_at_once(self):
        """« reduced » lets the colours of what has a transition turn: the frame of a part had one, and its texts kept the colour of the old theme on the
        background of the new one (seen on a Windows whose animations are off)."""
        p = self.page
        self.system_wish("reduce")
        self.visit("#/machines/health", "!!document.querySelector('#health-title')")
        p.attendre(
            "document.documentElement.dataset.motion === 'reduced' && !document.querySelector('[data-settling]')"
        )
        self.addCleanup(p.evaluer, "document.documentElement.removeAttribute('data-theme'); true")
        for theme in ("dark", "light", "dark"):
            title, page = p.evaluer(
                "(() => { document.documentElement.setAttribute('data-theme', %s);"
                " return ['#health-title', 'body'].map(s => getComputedStyle(document.querySelector(s)).color); })()"
                % js(theme)
            )
            self.assertEqual(title, page, theme)

    def test_5_a_page_out_of_sight_pauses_what_moves(self):
        p = self.page
        self.visit("#/chat", "!!document.querySelector('#message')")
        p.evaluer(PROBE)
        self.assertEqual(p.evaluer(PROBE_STATES), ["running"] * 3)
        p.evaluer(
            "Object.defineProperty(document, 'hidden', {configurable: true, get: () => true}); document.dispatchEvent(new Event('visibilitychange')); true"
        )
        self.assertEqual(p.evaluer(PROBE_STATES), ["paused"] * 3)
        p.evaluer("delete document.hidden; document.dispatchEvent(new Event('visibilitychange')); true")
        self.assertEqual(p.evaluer(PROBE_STATES), ["running"] * 3)

    def test_6_the_theme_chosen_in_the_settings_is_the_one_of_the_rail(self):
        p = self.page
        self.visit("#/settings/general", "!!document.querySelector('[data-choice=theme]')")
        self.choose("theme", "dark")
        p.attendre(
            "document.documentElement.dataset.theme === 'dark'", 5
        )  # once the disc of the change has grown (step 6.4)
        rail = "document.querySelector('button.theme').textContent"
        p.attendre("%s.includes('sombre') || %s.includes('dark')" % (rail, rail), 5)
        p.evaluer("document.querySelector('button.theme').click()")  # dark → system, from the rail
        p.attendre("document.querySelector('[data-choice=theme] input[value=system]').checked", 5)
        self.assertIsNone(p.evaluer("document.documentElement.dataset.theme ?? null"))


if __name__ == "__main__":
    unittest.main()
