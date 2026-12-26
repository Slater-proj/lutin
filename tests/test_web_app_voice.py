"""Voice in the page: an answer read aloud, a dictation, a recording attached and the notification of a long answer, in a real Chrome against a real
server and the fake engine.

The microphone, the voices of the device and the notifications are replaced in the page before it starts: no real microphone is ever opened, and what the
voices are asked to say is read here. The recording itself is real: a tone goes through the browser's own recorder and decoder.
Skipped without a build of the interface (frontend/: npm ci, npm run build) or without a browser (variable CHROME to name one)."""

import json
import struct
import time
import unittest
from unittest import mock

import test_web_app_chat as W  # the harness: the browser, the server and the helpers (imported as a module: its tests do not run here)

from lutin import attachments, engines
from lutin.agent import ollama

T, js = W.T, W.js
EARS = "gemma-ears:4b"

# `__voices`: those of the device. `__said`: {text, voice, rate} of each piece spoken; `__next()` ends the one being said.
DEVICE = """
window.__voices = JSON.parse(sessionStorage.getItem('voices') ?? '[["Cloud Français", "fr-FR", false, true], ["Zoé", "fr-FR", true], ["Paul", "fr-FR", true], ["Anna", "en-US", true]]')
  .map(([name, lang, localService, preferred]) => ({name, lang, localService, default: !!preferred, voiceURI: 'uri:' + name}));
window.__said = []; window.__cancelled = 0; window.__now = null;
Object.defineProperty(window, 'speechSynthesis', {value: {
  getVoices: () => window.__voices, addEventListener() {},
  speak(one) { window.__said.push({text: one.text, voice: one.voice?.name, rate: one.rate}); window.__now = one; },
  cancel() { window.__cancelled += 1; const one = window.__now; window.__now = null; one?.onerror?.({error: 'canceled'}); },
}});
window.SpeechSynthesisUtterance = class { constructor(text) { this.text = text; } };
window.__next = () => { const one = window.__now; window.__now = null; one?.onend?.(); };

window.__microphone = 'tone'; window.__opened = 0; window.__tracks = [];
navigator.mediaDevices.getUserMedia = async () => {
  window.__opened += 1;
  if (window.__microphone === 'refused') throw new DOMException('no', 'NotAllowedError');
  if (window.__microphone === 'none') throw new DOMException('no', 'NotFoundError');
  const sound = new AudioContext(), tone = sound.createOscillator(), loud = sound.createGain(), out = sound.createMediaStreamDestination();
  loud.gain.value = window.__microphone === 'silent' ? 0 : 0.4;
  tone.connect(loud).connect(out);
  tone.start();
  await sound.resume();
  window.__tracks.push(...out.stream.getTracks());
  return out.stream;
};

window.__notices = []; window.__asked = 0;
window.Notification = class {
  static permission = 'default';
  static async requestPermission() { window.__asked += 1; return (window.Notification.permission = window.__allow ?? 'granted'); }
  constructor(head, options) { window.__notices.push([head, options.body]); }
};
"""
MIC = "document.querySelector('.composer .dictate')"
STRIP = "document.querySelector('.composer .strip')"
READ = "document.querySelector('.thread li.assistant:last-child .read')"


def wav(seconds=0.5):
    samples = b"".join(struct.pack("<h", 12000 if n // 20 % 2 else -12000) for n in range(int(16000 * seconds)))
    head = struct.pack("<IHHIIHH", 16, 1, 1, 16000, 32000, 2, 16)
    return (
        b"RIFF"
        + struct.pack("<I", 36 + len(samples))
        + b"WAVEfmt "
        + head
        + b"data"
        + struct.pack("<I", len(samples))
        + samples
    )


class Voice(unittest.TestCase):
    eventually = W.Chat.eventually
    press = W.Chat.press
    axe = W.Chat.axe
    axe_violations = W.Chat.axe_violations
    picture = W.Chat.picture

    @classmethod
    def setUpClass(cls):
        W.Chat.setUpClass.__func__(cls)
        cls.page.commande("Page.addScriptToEvaluateOnNewDocument", source=DEVICE)
        cls.heard, cls.words = [], ["bonjour tout le monde"]
        real = T.FakeOllama.do_POST

        def hears(handler):
            if handler.path != "/v1/audio/transcriptions":
                return real(handler)
            body = handler.rfile.read(int(handler.headers["Content-Length"]))
            cls.heard.append(body[body.index(b"RIFF") :])
            return handler._json(200, {"text": cls.words[0]})

        fake = mock.patch.object(T.FakeOllama, "do_POST", hears)
        fake.start()
        cls.addClassCleanup(fake.stop)
        # no other engine of the machine that runs the tests is ever asked
        alone = mock.patch.object(engines, "entries", lambda: [engines.by_id("ollama")])
        alone.start()
        cls.addClassCleanup(alone.stop)

    def setUp(self):
        for stored in T.A.conv_list():
            T.A.conv_delete(stored["id"])
        T.SCENARIO.clear()
        self.heard.clear()
        self.words[0] = "bonjour tout le monde"
        self.ears(False)
        self.page.commande("Emulation.clearDeviceMetricsOverride")
        self.page.evaluer("(localStorage.clear(), sessionStorage.clear())")
        self.page.erreurs.clear()
        self.addCleanup(self.ears, False)

    def ears(self, installed):
        """A model that hears is installed beside the one that answers, or not."""
        T.INSTALLES[:] = ["qwen3.8:27b", *([EARS] if installed else [])]
        T.CAPACITES_FAUX.clear()
        T.CAPACITES_FAUX[EARS] = ["completion", "audio"]
        ollama.CAPABILITIES.clear()

    def load(self, address="#/chat"):
        self.page.aller(T.BASE + "/app/?load=%f%s" % (time.time(), address))

    def conversation(self, answer):
        identifier = T.appel("POST", "/conversations", {}, attendu=201)["id"]
        T.chat("A request", identifier, reponses=[[{"content": answer}]])
        return identifier

    def gesture(self, element):
        """A click as one of the person: a browser lets a page make or hear a sound only after one."""
        self.page.attendre("!!" + element)
        self.page.commande("Runtime.evaluate", expression=element + ".click()", userGesture=True)

    def said(self):
        return self.page.evaluer("window.__said.map(one => one.text)")

    # -- an answer read aloud

    def test_1_an_answer_is_read_with_a_voice_of_the_device_paused_and_stopped(self):
        p = self.page
        text = "# Le plan\n\nVoici **le code** pour toi et pour les autres.\n\n```py\nsecret = 1\n```\n\nEt voilà."
        identifier = self.conversation(text)
        self.load("#/chat/" + identifier)
        self.gesture(READ)
        p.attendre("window.__said.length === 1")
        self.assertEqual(
            p.evaluer("window.__said[0]"),
            {"text": "Le plan", "voice": "Paul", "rate": 1},
            "never the online voice, though it is the browser's own choice",
        )
        self.assertEqual(p.evaluer(READ + ".innerText.trim()"), "Pause")
        p.evaluer("window.__next()")
        self.press(READ)
        self.assertEqual(p.evaluer(READ + ".innerText.trim()"), "Reprendre")
        self.assertEqual(p.evaluer("window.__now"), None, "nothing is said while it is paused")
        self.press(READ)
        p.evaluer("(window.__next(), window.__next(), window.__next())")
        again = "Voici le code pour toi et pour les autres."
        self.assertEqual(self.said(), ["Le plan", again, again, "Un bloc de code, que je ne lis pas.", "Et voilà."])
        p.attendre(READ + ".innerText.trim() === 'Lire'")
        self.press(READ)
        self.press("document.querySelector('.read-stop')")
        p.attendre("document.activeElement === " + READ)
        self.assertFalse(p.evaluer("!!document.querySelector('.read-stop')"))
        self.assertEqual(p.erreurs, [])

    def test_2_one_reading_at_a_time_in_the_language_of_each_answer_and_none_after_leaving(self):
        p = self.page
        first = self.conversation("Le chat est dans la maison et il ne sort pas.")
        T.chat("In English", first, reponses=[[{"content": "The cat is in the house and it does not go out."}]])
        second = self.conversation("Autre chose.")
        self.load("#/chat/" + first)
        p.attendre("document.querySelectorAll('.thread .read').length === 2")
        p.evaluer("document.querySelectorAll('.thread .read')[0].click()")
        p.attendre("window.__said.length === 1")
        p.evaluer("document.querySelectorAll('.thread .read')[1].click()")
        p.attendre("window.__said.length === 2")
        self.assertEqual(p.evaluer("window.__said.map(one => one.voice)"), ["Paul", "Anna"])
        self.assertEqual(p.evaluer("document.querySelectorAll('.read-stop').length"), 1)
        p.evaluer("location.hash = '#/chat/%s'" % second)
        p.attendre("document.querySelector('.thread')?.innerText.includes('Autre chose')")
        self.assertEqual(p.evaluer("[window.__now, document.querySelectorAll('.read-stop').length]"), [None, 0])

    def test_3_without_a_voice_of_its_own_the_button_is_not_there_and_the_settings_say_why(self):
        p = self.page
        identifier = self.conversation("Bonjour.")
        p.evaluer("sessionStorage.setItem('voices', %s)" % js(json.dumps([["Cloud", "fr-FR", False, True]])))
        self.load("#/chat/" + identifier)
        p.attendre("!!document.querySelector('.thread .copy')")
        self.assertFalse(p.evaluer("!!document.querySelector('.thread .read')"))
        self.load("#/settings/general")
        p.attendre("document.querySelector('#g-voice')?.parentElement.innerText.includes('jamais les voix en ligne')")

    def test_4_the_voice_and_the_speed_are_chosen_in_the_settings_and_kept(self):
        p = self.page
        self.load("#/settings/general")
        p.attendre("document.querySelectorAll('#voice-fr option').length === 2")
        self.assertNotIn("Cloud", p.evaluer("document.querySelector('#voice-fr').innerText"))
        for field, value in (("#voice-fr", "uri:Zoé"), ("#voice-rate", "1.5")):
            p.evaluer(
                "(e => { e.value = %s; e.dispatchEvent(new Event('change', {bubbles: true})); })(document.querySelector('%s'))"
                % (js(value), field)
            )
        p.evaluer("document.querySelector('#voice-fr').parentElement.querySelector('button').click()")
        p.attendre("window.__said.length === 1")
        self.assertEqual(p.evaluer("[window.__said[0].voice, window.__said[0].rate]"), ["Zoé", 1.5])
        self.axe("the settings of the voice")
        self.load("#/chat/" + self.conversation("Le chat est dans la maison."))
        self.gesture(READ)
        p.attendre("window.__said.length === 1")
        self.assertEqual(p.evaluer("[window.__said[0].voice, window.__said[0].rate]"), ["Zoé", 1.5])

    # -- a dictation

    def test_5_nothing_that_hears_is_explained_with_where_to_go(self):
        p = self.page
        self.load()
        self.gesture(MIC)
        p.attendre("!!document.querySelector('.composer .told')")
        self.assertIn("il faut un modèle qui entend", p.evaluer(STRIP + ".innerText"))
        self.assertEqual(
            p.evaluer("[...document.querySelectorAll('.composer .told a')].map(a => a.getAttribute('href'))"),
            ["#/models/search", "#/extensions/addons"],
        )
        self.assertEqual(p.evaluer("window.__opened"), 0, "the microphone is not opened for nothing")
        self.picture("voice-nothing-hears")
        self.axe("the explanation")
        self.press("document.querySelector('.composer .told button')")
        self.assertFalse(p.evaluer("!!" + STRIP))
        for state, words in (("refused", "Autorise-le"), ("none", "pas de micro")):
            self.ears(True)
            p.evaluer("window.__microphone = %s" % js(state))
            self.gesture(MIC)
            p.attendre("%s?.innerText.includes(%s)" % (STRIP, js(words)))
            self.assertEqual(p.evaluer(MIC + ".getAttribute('aria-disabled')"), "false", "it can be tried again")

    def record(self, seconds=0.9):
        self.gesture(MIC)
        self.page.attendre("!!document.querySelector('.composer .listening')")
        self.page.evaluer("new Promise(done => setTimeout(done, %d))" % (seconds * 1000))

    def test_6_what_is_said_is_written_where_the_cursor_is_and_not_sent(self):
        p = self.page
        self.ears(True)
        self.load()
        p.attendre("!!" + MIC)
        p.evaluer(
            "(box => { box.value = 'Dis à Paul.'; box.dispatchEvent(new Event('input', {bubbles: true})); box.setSelectionRange(10, 10); })(document.querySelector('#message'))"
        )
        self.record()
        self.assertGreater(
            p.evaluer("parseFloat(document.querySelector('.composer .level span').style.width)"), 5, "the gauge moves"
        )
        self.picture("voice-listening")
        self.axe("the dictation")
        self.press("document.querySelector('.composer .finish')")
        p.attendre("document.querySelector('#message').value === 'Dis à Paul bonjour tout le monde.'")
        p.attendre("document.activeElement.id === 'message'")
        self.assertEqual(p.evaluer("document.querySelector('#message').selectionStart"), 32)
        self.assertEqual(T.A.conv_list(), [], "nothing was sent")
        self.assertEqual(
            p.evaluer("window.__tracks.map(track => track.readyState)"), ["ended"], "the microphone is given back"
        )
        sound = self.heard[0]
        rate, bits = struct.unpack("<I", sound[24:28])[0], struct.unpack("<H", sound[34:36])[0]
        self.assertEqual((sound[8:12], struct.unpack("<H", sound[22:24])[0], rate, bits), (b"WAVE", 1, 16000, 16))
        self.assertGreater(struct.unpack("<I", sound[40:44])[0], 16000, "half a second at least")
        self.assertFalse(
            attachments.folder().is_dir() and any(attachments.folder().glob("*.wav")), "nothing on the disk"
        )
        self.assertEqual(p.evaluer("window.__violations"), [])
        self.assertEqual(p.erreurs, [])

    def test_7_a_dictation_is_cancelled_by_its_button_or_by_leaving_and_silence_is_said(self):
        p = self.page
        self.ears(True)
        first, second = self.conversation("Un."), self.conversation("Deux.")
        self.load("#/chat/" + first)
        self.record(0.3)
        self.press("document.querySelector('.composer .cancel')")
        self.assertFalse(p.evaluer("!!" + STRIP))
        self.record(0.3)
        p.evaluer("location.hash = '#/chat/%s'" % second)
        p.attendre("document.querySelector('.thread')?.innerText.includes('Deux.') && !%s" % STRIP)
        self.assertEqual(p.evaluer("window.__tracks.map(track => track.readyState)"), ["ended", "ended"])
        p.evaluer("window.__microphone = 'silent'")
        self.record(0.6)
        self.gesture(MIC)  # the microphone itself ends it too
        p.attendre("%s?.innerText.includes('rien entendu')" % STRIP)
        self.assertEqual(self.heard, [], "no model is asked to make words up")
        self.assertEqual(p.evaluer("document.querySelector('#message').value"), "")

    # -- a recording attached

    def attach(self, name, kind):
        self.page.evaluer(
            "(() => { const all = new DataTransfer(); all.items.add(new File([new Uint8Array(%s)], %s, {type: %s}));"
            " const box = document.querySelector('#file-input'); box.files = all.files; box.dispatchEvent(new Event('change', {bubbles: true})); })()"
            % (js(list(wav())), js(name), js(kind))
        )

    def test_8_a_recording_attached_is_written_down_and_goes_with_the_message(self):
        p = self.page
        self.load()
        p.attendre("!!document.querySelector('#file-input')")
        self.attach("memo.wav", "audio/wav")
        p.attendre("document.querySelector('.dock .problem')?.innerText.includes('Installe un modèle qui entend')")
        self.assertEqual(p.evaluer("document.querySelectorAll('.chips li').length"), 0)
        self.ears(True)
        self.attach("memo.m4a", "audio/mp4")  # a kind the server does not read: the page converts it
        p.attendre("document.querySelector('.chips .state')?.innerText === 'transcrit'")
        self.assertEqual(p.evaluer("document.querySelector('.chips .name').innerText"), "memo.wav")
        self.assertFalse(
            p.evaluer("!!document.querySelector('.dock .problem')"),
            "the refusal of before does not stay beside a file that was taken",
        )
        self.picture("voice-attached")
        T.SCENARIO[:] = [[{"content": "Entendu."}]]
        p.evaluer(
            "(box => { box.value = 'Que dit-il ?'; box.dispatchEvent(new Event('input', {bubbles: true})); })(document.querySelector('#message'))"
        )
        self.press("document.querySelector('.composer button[type=submit]')")
        p.attendre("document.querySelector('.thread')?.innerText.includes('Entendu.')")
        told = [m["content"] for body in T.RECUES for m in body["messages"] if m["role"] == "user"]
        self.assertTrue(any("bonjour tout le monde" in text for text in told), told[-1:])

    # -- a long answer that ends while the page is out of sight

    def test_9_a_notification_only_when_asked_for_and_out_of_sight(self):
        p = self.page
        self.load("#/settings/general")
        p.attendre("!!document.querySelector('#answer-notice')")
        self.assertEqual(p.evaluer("[document.querySelector('#answer-notice').checked, window.__asked]"), [False, 0])
        p.evaluer("document.querySelector('#answer-notice').click()")
        p.attendre("document.querySelector('#answer-notice').checked && window.__asked === 1")
        p.evaluer("location.hash = '#/chat'")
        p.attendre("!!document.querySelector('.composer button[type=submit]')")
        # time goes twelve seconds further between the request and its end
        p.evaluer("(() => { const real = Date.now; let late = 0; Date.now = () => real() + (late += 6000); })()")
        for hidden in (False, True):
            p.evaluer("Object.defineProperty(document, 'hidden', {configurable: true, get: () => %s})" % js(hidden))
            T.SCENARIO[:] = [[{"content": "Fini %s." % hidden}]]
            p.evaluer(
                "(box => { box.value = 'Long travail'; box.dispatchEvent(new Event('input', {bubbles: true})); })(document.querySelector('#message'))"
            )
            self.press("document.querySelector('.composer button[type=submit]')")
            p.attendre("document.querySelector('.thread')?.innerText.includes('Fini %s.')" % hidden)
            p.attendre("!!document.querySelector('.composer button[type=submit]')")
            self.assertEqual(
                p.evaluer("window.__notices"), [["Ta réponse est prête", "Long travail"]] if hidden else []
            )

    # -- a phone, and both themes

    def test_a_everything_can_be_touched_on_a_phone_in_both_themes(self):
        p = self.page
        self.ears(True)
        identifier = self.conversation("Le chat est dans la maison et il ne sort pas.")
        p.commande("Emulation.setDeviceMetricsOverride", width=390, height=844, deviceScaleFactor=2, mobile=True)
        for theme in ("light", "dark"):
            p.evaluer("localStorage.setItem('lutin.theme', %s)" % js(theme))
            self.load("#/chat/" + identifier)
            self.gesture(READ)
            p.attendre("!!document.querySelector('.read-stop')")
            self.record(0.4)
            self.axe("a phone, " + theme)
            self.picture("voice-phone-" + theme)
            sizes = p.evaluer(
                "[...document.querySelectorAll('.composer button')].filter(b => b.offsetWidth).map(b => [b.className, b.getBoundingClientRect().width, b.getBoundingClientRect().height])"
            )
            self.assertEqual([one for one in sizes if min(one[1:]) < 44], [], sizes)
            # drawn smaller, touched on 44 px: what is 21 px above and below the middle is still the button
            for name in (".read", ".read-stop", ".read-choice"):
                middle = (
                    "(r => [r.left + r.width / 2, r.top + r.height / 2])(document.querySelector('%s').getBoundingClientRect())"
                    % name
                )
                self.assertGreaterEqual(p.evaluer("document.querySelector('%s').offsetWidth" % name), 44, name)
                p.evaluer("document.querySelector('%s').scrollIntoView({block: 'center'})" % name)
                x, y = p.evaluer(middle)
                for near in (-21, 21):
                    self.assertTrue(
                        p.evaluer("!!document.elementFromPoint(%f, %f)?.closest('%s')" % (x, y + near, name)),
                        (name, near),
                    )
            self.assertLessEqual(p.evaluer("document.documentElement.scrollWidth"), 390)
            row = p.evaluer("(r => [r.scrollWidth, r.clientWidth])(document.querySelector('.composer .row'))")
            self.assertLessEqual(row[0], row[1], "the row of the choices holds as before")
            self.press("document.querySelector('.composer .cancel')")


if __name__ == "__main__":
    unittest.main()
