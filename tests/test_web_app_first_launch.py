"""Models and first launch (docs/v2/PLAN_2_2.md §3.8 point 5), in a real Chrome, against a real server (the harness of
tests/test_web_app_chat.py).

The welcome of the first launch is three short screens, reached with their buttons, their dots or the arrows of the keyboard, each title taking
the focus; a download is a ring that fills by turning two halves (transform only); a model on its way into memory fills a small gauge; the
first answer of the first conversation is celebrated once, in this browser, and never again. With « Animations » reduced or off none of this
moves, and every use stays. Skipped without a build of the interface (frontend/: npm ci, npm run build) or without a browser (variable CHROME
to name one)."""

import threading
import time
import unittest
from unittest import mock

import test_web_app_chat as W  # the harness: the browser, the server and the helpers (imported as a module: its tests do not run here)
import test_web_app_motion as MOTION
from lutin import hardware, model_fit, prepare  # noqa: E402

T, js = W.T, W.js

RECORD = """(() => { window.__anims = [];
  document.addEventListener('animationstart', e => window.__anims.push(e.animationName + ' on ' + (e.target.getAttribute('class') || e.target.tagName)), true);
  return true; })()"""
SCREEN = "document.querySelector('.welcome')?.dataset.screen"
SUBMIT = "document.querySelector('.composer button[type=submit]')"
RING = "document.querySelector('.download-ring')"


class FirstLaunch(unittest.TestCase):
    setUpClass = classmethod(W.Chat.setUpClass.__func__)
    axe = W.Chat.axe
    axe_violations = W.Chat.axe_violations
    first_launch = W.Chat.first_launch

    def setUp(self):
        p = self.page
        p.commande(
            "Emulation.setEmulatedMedia", features=[{"name": "prefers-reduced-motion", "value": "no-preference"}]
        )
        p.commande("Emulation.setFocusEmulationEnabled", enabled=True)  # a headless page has no focus of its own
        self.addCleanup(p.commande, "Emulation.setEmulatedMedia", features=[])
        self.addCleanup(
            p.evaluer, "localStorage.removeItem('lutin.motion'); localStorage.removeItem('lutin.first_answer'); true"
        )
        self.addCleanup(T.SCENARIO.clear)

    def visit(self, address, ready, motion="full"):
        p = self.page
        if motion == "full":
            p.evaluer("localStorage.removeItem('lutin.motion'); true")
        else:
            p.evaluer("localStorage.setItem('lutin.motion', %s); true" % js(motion))
        p.aller(T.BASE + "/app/" + address)
        p.evaluer("window.__old = true; location.reload()")
        p.attendre("!window.__old && (%s)" % ready, 15)
        p.evaluer(RECORD)

    def click(self, label):
        self.page.evaluer(
            "[...document.querySelectorAll('.setup .button')].find(b => b.innerText.startsWith(%s)).click()" % js(label)
        )

    def key(self, key, code, vk):
        for kind in ("keyDown", "keyUp"):
            self.page.commande("Input.dispatchKeyEvent", type=kind, key=key, code=code, windowsVirtualKeyCode=vk)

    def downloading(self, name, done, total):
        T.A.PULLS[name] = {"statut": "en cours", "fait": done, "total": total, "texte": "téléchargement"}
        self.addCleanup(T.A.PULLS.pop, name, None)

    def send(self, message):
        p = self.page
        p.evaluer(
            "(() => { const box = document.querySelector('#message'); box.value = %s; box.dispatchEvent(new Event('input', {bubbles: true})); })()"
            % js(message)
        )
        p.attendre("!%s.disabled" % SUBMIT)
        p.evaluer("%s.click()" % SUBMIT)

    def test_1_the_welcome_is_three_screens_reached_with_the_buttons_the_dots_and_the_arrows(self):
        p = self.page
        self.first_launch()
        self.visit("", "!!document.querySelector('.setup h1')")
        self.assertEqual(p.evaluer(SCREEN), "here")
        self.assertEqual(p.evaluer("document.querySelectorAll('.welcome .dots button').length"), 3)
        self.assertEqual(p.evaluer("document.querySelectorAll('.setup .language input[type=radio]').length"), 3)
        self.axe("on the first screen of the welcome")
        self.assertEqual(
            p.evaluer("document.querySelector('.setup .button.primary').innerText"), "Prépare Lutin pour moi"
        )
        self.click("Suivant")
        p.attendre(SCREEN + " === 'asks'")
        p.attendre("document.activeElement?.tagName === 'H1'", 5)
        self.assertIn("demande", p.evaluer("document.activeElement.innerText"))
        p.attendre("window.__anims.some(a => a.includes('welcome-in'))", 5)
        # The arrows of the keyboard, from the title that has the focus.
        self.key("ArrowRight", "ArrowRight", 39)
        p.attendre(SCREEN + " === 'choose'")
        self.key("ArrowRight", "ArrowRight", 39)
        time.sleep(0.2)
        self.assertEqual(p.evaluer(SCREEN), "choose", "never past the last screen")
        self.key("ArrowLeft", "ArrowLeft", 37)
        p.attendre(SCREEN + " === 'asks'")
        p.attendre("window.__anims.some(a => a.includes('welcome-back'))", 5)
        # A dot leads straight to its screen; the arrows of the choice of the language stay with the language.
        p.evaluer("document.querySelectorAll('.welcome .dots button')[0].click()")
        p.attendre(SCREEN + " === 'here'")
        self.assertEqual(
            p.evaluer(
                "document.querySelector('.welcome .dots button[aria-current=step]') === document.querySelectorAll('.welcome .dots button')[0]"
            ),
            True,
        )
        # (a synthetic key: it reaches the welcome as a real one does, without changing the language, which loads the page again)
        p.evaluer(
            "document.querySelector('.setup .language input[type=radio]').dispatchEvent(new KeyboardEvent('keydown', {key: 'ArrowRight', bubbles: true}))"
        )
        time.sleep(0.2)
        self.assertEqual(p.evaluer(SCREEN), "here")
        time.sleep(0.5)
        self.assertEqual(p.evaluer(MOTION.LOOPS), [], "nothing loops on the welcome")
        # The last screen starts the guide.
        p.evaluer("document.querySelectorAll('.welcome .dots button')[2].click()")
        p.attendre(SCREEN + " === 'choose'")
        self.click("Je choisis moi-même")
        p.attendre("!!document.querySelector('.setup .card')", 15)
        self.assertEqual(p.erreurs, [])

    def test_1b_one_button_prepares_everything(self):
        """The plan with its sizes, one yes, the list that tells how far it is, then the end; a failure is said on its line."""
        p = self.page
        self.first_launch()
        prepare._reset()
        self.addCleanup(prepare._reset)
        self.addCleanup(lambda: T.A.save_settings({"routage": False}))
        gate, fails = threading.Event(), [True]

        def install(name):
            T.A.PULLS[name] = pull = {"statut": "en cours", "fait": 3, "total": 10, "texte": "téléchargement"}

            def work():
                gate.wait(20)
                if fails and "8b" not in name and fails.pop():
                    pull.update(statut="erreur", texte="Le disque est plein.")
                else:
                    T.INSTALLES.append(name)
                    pull.update(statut="termine", fait=10)

            threading.Thread(target=work, daemon=True).start()
            return pull

        for patch in (
            mock.patch.object(model_fit, "ready_profile", lambda *a: hardware.demo_profile()),
            mock.patch.object(T.A, "install_model", install),
        ):
            patch.start()
            self.addCleanup(patch.stop)
        self.visit("", "!!document.querySelector('.setup h1')")
        self.click("Prépare Lutin pour moi")
        p.attendre("!!document.querySelector('.prepare .go')", 15)
        steps = "[...document.querySelectorAll('.prepare .list li')].map(li => li.dataset.step + ' ' + li.className.split(' ')[0])"
        self.assertEqual(p.evaluer(steps), ["engine done", "model waiting", "settings waiting"])
        self.assertIn("à télécharger", p.evaluer("document.querySelector('.prepare .go').innerText"))
        self.axe("on the plan of the preparation")
        p.evaluer("document.querySelector('.prepare .wanted input[value=both]').click()")
        p.attendre("document.querySelectorAll('.prepare .list li').length === 4")
        time.sleep(0.6)
        W.Chat.picture(self, "prepare-plan")
        p.evaluer("document.querySelector('.prepare .go').click()")
        p.attendre("document.querySelector('.prepare li.running .download-ring')?.dataset.percent === '30'", 10)
        time.sleep(0.4)
        W.Chat.picture(self, "prepare-going")
        gate.set()
        p.attendre("!!document.querySelector('.prepare li.failed')", 10)
        self.assertIn("Le disque est plein.", p.evaluer("document.querySelector('.prepare li.failed').innerText"))
        W.Chat.picture(self, "prepare-failed")
        self.click("Reprendre")
        p.attendre("document.querySelector('.setup h1')?.innerText === 'Lutin à ta façon'", 15)
        time.sleep(0.5)
        W.Chat.picture(self, "prepare-yours")
        p.commande("Emulation.setDeviceMetricsOverride", width=390, height=844, deviceScaleFactor=1, mobile=True)
        self.assertLessEqual(p.evaluer("document.documentElement.scrollWidth"), 390)
        W.Chat.picture(self, "prepare-yours-phone")
        p.commande("Emulation.clearDeviceMetricsOverride")
        self.click("Continuer")
        p.attendre("document.querySelector('.setup h1')?.innerText === 'Tout est prêt'", 15)
        time.sleep(0.5)
        W.Chat.picture(self, "prepare-done")
        self.assertTrue(T.A.settings()["routage"], "both models: the automatic choice is on")
        self.assertEqual(p.erreurs, [])
        self.click("Ouvrir le chat")
        p.attendre("!!document.querySelector('.composer [data-model]')", 15)
        p.attendre("document.querySelector('.composer [data-model]').innerText === 'Auto'", 10)
        time.sleep(0.6)
        W.Chat.picture(self, "prepare-chat")
        # Picking a model by hand ends the automatic choice.
        p.evaluer("document.querySelector('.composer [data-model]').closest('button').click()")
        p.attendre("!!document.querySelector('.models .one.auto[aria-current=true]')")
        time.sleep(0.5)
        W.Chat.picture(self, "prepare-menu")
        p.evaluer("[...document.querySelectorAll('.models .one:not(.auto)')][0].click()")
        p.attendre("document.querySelector('.composer [data-model]').innerText !== 'Auto'", 10)
        self.assertFalse(T.A.settings()["routage"])

    def test_2_a_download_is_a_ring_that_fills_by_turning(self):
        p = self.page
        name = T.INSTALLES[
            0
        ]  # the ring is on the card of the model that comes down (another precision of it, or itself again)
        self.downloading(name, 250, 1000)
        self.visit("#/models/installed", "!!" + RING)
        self.assertEqual(p.evaluer(RING + ".dataset.percent"), "25")
        self.assertEqual(p.evaluer(RING + ".querySelector('.hole').innerText.trim()"), "25 %")
        self.assertEqual(p.evaluer(RING + ".querySelector('progress').value"), 25)
        turns = "[...%s.querySelectorAll('.fill')].map(f => f.style.transform)" % RING
        self.assertEqual(p.evaluer(turns), ["rotate(90deg)", "rotate(0deg)"])
        self.assertIn("transform", p.evaluer("getComputedStyle(%s.querySelector('.fill')).transitionProperty" % RING))
        self.axe("on a download ring")
        T.A.PULLS[name]["fait"] = 750  # the next reading of the server
        p.attendre(RING + ".dataset.percent === '75'", 10)
        self.assertEqual(p.evaluer(turns), ["rotate(180deg)", "rotate(90deg)"])
        # No total known yet: an empty ring and the bytes beside it.
        T.A.PULLS[name].update(fait=5_000_000, total=0)
        p.attendre(RING + ".dataset.percent === ''", 10)
        self.assertTrue(p.evaluer("!!%s.querySelector('.bytes')" % RING))
        self.assertEqual(p.erreurs, [])

    def test_3_a_model_on_its_way_into_memory_fills_a_gauge(self):
        p = self.page
        before = T.A.settings()["modele"]
        T.A.save_settings({"modele": T.INSTALLES[0]})  # a model in use that is installed: its size is known
        self.addCleanup(T.A.save_settings, {"modele": before})
        self.visit("#/chat", "!!document.querySelector('#message')")
        # What the server says while a model loads, read by the page as it reads it every few seconds: 1 GB of 4 GB taken.
        p.evaluer(
            """(() => { const real = window.fetch; window.__loading = 1e9;
              window.fetch = async (url, init) => {
                const answer = await real(url, init);
                if (String(url).endsWith('/api/v1/models/loaded')) {
                  return new Response(JSON.stringify({engine: 'x', model: 'm', known: true, loaded: false, state: 'loading', loading_bytes: window.__loading, size_bytes: 0}), {status: 200, headers: {'content-type': 'application/json'}});
                }
                if (String(url).endsWith('/api/v1/models') && (!init || !init.method || init.method === 'GET')) {
                  const body = await answer.json();
                  body.models = body.models.map(m => m.name === body.current ? {...m, size_bytes: 4e9} : m);
                  return new Response(JSON.stringify(body), {status: 200, headers: {'content-type': 'application/json'}});
                }
                return answer;
              };
              dispatchEvent(new CustomEvent('lutin-models-changed'));
              return true; })()"""
        )
        gauge = "document.querySelector('.memory.loading .gauge .fill')"
        p.attendre("!!" + gauge, 15)
        p.attendre("%s.style.transform === 'scaleX(0.25)'" % gauge, 10)
        self.assertEqual(
            p.evaluer("document.querySelectorAll('.memory .dot').length"), 0, "the gauge, not the turning dot"
        )
        p.evaluer("window.__loading = 3e9; true")
        p.attendre("%s.style.transform === 'scaleX(0.75)'" % gauge, 10)
        time.sleep(0.5)
        self.assertEqual(p.evaluer(MOTION.LOOPS), [], "a measured load does not loop")
        self.assertEqual(p.erreurs, [])

    def test_4_the_first_answer_is_celebrated_once(self):
        p = self.page
        self.assertEqual(T.A.conv_list(), [], "a Lutin with no conversation yet")
        self.visit("#/chat", "!!document.querySelector('#message')")
        T.SCENARIO[:] = [[{"content": "Bonjour, je suis là."}], [{"content": "Encore là."}]]
        self.send("Bonjour")
        p.attendre("!!document.querySelector('.first-answer')", 20)
        self.assertEqual(p.evaluer("document.querySelector('.first-answer').getAttribute('role')"), "status")
        self.assertIn("première réponse", p.evaluer("document.querySelector('.first-answer').innerText"))
        p.attendre("window.__anims.filter(a => a.includes('-spark')).length === 8", 5)
        self.assertEqual(p.evaluer("localStorage.getItem('lutin.first_answer')"), "1")
        self.axe("with the celebration of the first answer")
        time.sleep(0.6)
        self.assertEqual(p.evaluer(MOTION.LOOPS), [], "the sparks end")
        p.evaluer("document.querySelector('.first-answer .close').click()")
        p.attendre("!document.querySelector('.first-answer')")
        # The second answer is no longer the first.
        p.attendre("!%s.disabled || true" % SUBMIT)
        self.send("Encore")
        p.attendre("document.body.textContent.includes('Encore là.')", 20)
        time.sleep(0.5)
        self.assertFalse(p.evaluer("!!document.querySelector('.first-answer')"))
        for conversation in T.A.conv_list():
            T.A.conv_delete(conversation["id"])
        self.assertEqual(p.erreurs, [])

    def test_5_reduced_and_none_start_no_animation_and_keep_every_use(self):
        p = self.page
        self.downloading("anneau:2b", 500, 1000)
        for value in ("reduced", "none"):
            with self.subTest(motion=value):
                self.first_launch()
                self.visit("", "!!document.querySelector('.setup h1')", value)
                self.click("Suivant")
                p.attendre(SCREEN + " === 'asks'")
                p.attendre("document.activeElement?.tagName === 'H1'", 5)
                self.key("ArrowRight", "ArrowRight", 39)
                p.attendre(SCREEN + " === 'choose'")
                self.assertEqual(p.evaluer("window.__anims"), [], "no slide in « %s »" % value)
                W.api_v1._setup_path().write_text('{"done": true, "skipped": true}', encoding="utf-8")  # the guide left
                T.INSTALLES[:] = ["anneau:2b"]  # its card is where the ring is
                self.visit("#/models/installed", "!!" + RING, value)
                self.assertEqual(p.evaluer(RING + ".dataset.percent"), "50")
                if value == "none":
                    self.assertEqual(
                        p.evaluer("getComputedStyle(%s.querySelector('.fill')).transitionDuration" % RING), "0s"
                    )
                    self.assertEqual(p.evaluer("document.getAnimations().length"), 0)
                else:
                    self.assertNotIn(
                        "transform", p.evaluer("getComputedStyle(%s.querySelector('.fill')).transitionProperty" % RING)
                    )
                self.assertEqual(p.evaluer("window.__anims"), [], "no animation started in « %s »" % value)
        self.assertEqual(p.erreurs, [])


if __name__ == "__main__":
    unittest.main()
