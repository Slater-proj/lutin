"""The Log (3.0, B.4), in a real Chrome against a real server: how far the texts went, the list and its filters, what left
exactly, the permissions of a project, the mark under an answer that came from elsewhere, on a wide screen and a phone.

Hermetic: the sends are written by the test, nothing leaves. The gate itself is tested in tests/test_gate.py, the API in
tests/test_api_v1_outbound.py. Skipped without a build of the interface (frontend/: npm ci, npm run build) or without a
browser (variable CHROME to name one). SHOTS=<folder> keeps a picture of each step."""

import base64
import json
import os
import shutil
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import test_engine as T  # the fake engine and a server at the " this machine " level (imported as a module: its tests do not run here)

import cdp  # noqa: E402
from lutin import gate, locality, observatory, offline, outbound, outbound_log, outbound_policy, store, web_app  # noqa: E402
from test_web_app_chat import AXE, CHROME, SETTLED, WATCH  # noqa: E402  # the browser lookup and the policy watcher of the Chat page test

ROWS = "[...document.querySelectorAll('.sends tbody tr')]"
PANEL = "document.querySelector('.send-panel')"
DAY = 86400
STRFTIME = time.strftime


def send(days, place, service, model, project="", purpose="conversation", status="done", text="Bonjour", **more):
    """A send of the log as it would have been written that many days ago."""
    wire = {"messages": [{"role": "system", "content": "Réponds court."}, {"role": "user", "content": text}]}
    at = time.localtime(time.time() - days * DAY)
    with mock.patch.object(outbound_log.time, "strftime", lambda form, when=None: STRFTIME(form, when or at)):
        ident = outbound_log.begin(
            {
                "project": project,
                "purpose": purpose,
                "service": service,
                "model": model,
                "place": place,
                "host": "203.0.113.7",
                "consent": "paired" if place == locality.PAIRED_MACHINE else "project",
                "masked": 0,
                **more,
            },
            wire,
        )
    if status:
        outbound_log.end(ident, status, 2.4, 812, 96)
    return ident


class Journal(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not web_app.built():
            raise unittest.SkipTest("no build of the interface in this copy (frontend/: npm ci, npm run build)")
        if not CHROME:
            raise unittest.SkipTest("no browser found (variable CHROME to name one)")
        profile = tempfile.mkdtemp(prefix="lutin-chrome-")
        cls.addClassCleanup(shutil.rmtree, profile, True)
        cls.page = cdp.Page(CHROME, profile, "1366,900")
        cls.addClassCleanup(cls.page.fermer)
        cls.page.commande("Page.addScriptToEvaluateOnNewDocument", source=WATCH)

    def setUp(self):
        change = mock.patch.object(offline, "is_active", lambda *a: False)
        change.start()
        self.addCleanup(change.stop)
        outbound_log.clear()
        self.addCleanup(outbound_log.clear)
        self.addCleanup(lambda: (T.A.DATA / outbound_policy.FILE).unlink(missing_ok=True))
        self.addCleanup(self.page.commande, "Emulation.clearDeviceMetricsOverride")

    def js(self, expression):
        return self.page.evaluer(expression)

    def open(self, address, ready):
        self.page.aller(T.BASE + "/app/?again=%s#%s" % (time.time(), address))
        self.page.attendre("!!document.querySelector(%s)" % json.dumps(ready))

    def click(self, expression):
        self.page.attendre("!!(%s)" % expression)
        self.js("(%s).click()" % expression)

    def button(self, words, inside="document"):
        return "[...%s.querySelectorAll('button')].find(b => b.innerText.includes(%s))" % (inside, json.dumps(words))

    def shot(self, name):
        if os.environ.get("SHOTS"):
            self.page.attendre(SETTLED)
            data = self.page.commande("Page.captureScreenshot", format="png")["data"]
            Path(os.environ["SHOTS"], name + ".png").write_bytes(base64.b64decode(data))

    def clean(self, where):
        """axe-core on the page, in both themes; and nothing the page's security policy refused, no error."""
        for theme in ("light", "dark"):
            self.js("document.documentElement.setAttribute('data-theme', %s)" % json.dumps(theme))
            self.shot(f"{where}-{theme}")
            if AXE.is_file():
                if not self.js("typeof axe === 'object'"):
                    self.js(AXE.read_text(encoding="utf-8"))
                self.page.attendre(SETTLED)
                found = self.js(
                    "axe.run(document, {runOnly: {type: 'tag', values: ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', "
                    "'wcag22aa']}}).then(r => JSON.stringify(r.violations.map(v => ({id: v.id, nodes: v.nodes.slice(0, 3)"
                    ".map(n => n.target.join(' ') + ' ' + (n.failureSummary || ''))}))))"
                )
                self.assertEqual(json.loads(found), [], f"{where}, {theme}")
        self.assertEqual(self.page.erreurs, [])

    def seed(self):
        sends = [
            send(0.01, locality.INTERNET, "Fournisseur", "grand-modele", text="Résume ce devis", masked=2),
            send(1, locality.PAIRED_MACHINE, "PC du salon", "qwen3:14b", purpose="summaries"),
            send(3, locality.LOCAL_NETWORK, "vLLM", "mistral-small", status="failed"),
            send(9, locality.INTERNET, "Fournisseur", "grand-modele", status=""),
        ]
        outbound.record("tavily", "météo Lyon", ["e-mail"], True)
        return sends

    def test_nothing_left(self):
        self.open("/journal/sends", ".rings")
        self.assertIn("Rien n'est sorti", self.js("document.querySelector('.rings .headline').innerText"))
        self.assertEqual(self.js("document.querySelectorAll('.rings .dot, .sends table').length"), 0)
        self.assertTrue(self.js("!!document.querySelector('nav.rail [data-area=journal] a[aria-current=page]')"))
        self.clean("empty")

    def test_the_sends_their_filters_and_what_left_exactly(self):
        self.seed()
        self.open("/journal/sends", ".sends tbody tr")
        self.assertEqual(
            (self.js(ROWS + ".length"), self.js("document.querySelectorAll('.rings .dot').length")), (5, 5)
        )
        self.clean("sends")
        self.click("document.querySelector('.rings button.internet')")
        self.page.attendre(ROWS + ".length === 3")
        self.assertEqual(
            self.js("document.querySelector('.rings button.internet').getAttribute('aria-pressed')"), "true"
        )
        self.click(self.button("Tout montrer"))
        self.page.attendre(ROWS + ".length === 5")

        self.click(ROWS + ".find(r => r.innerText.includes('Secrets masqués : 2')).querySelector('button')")
        self.page.attendre("%s?.innerText.includes('Résume ce devis')" % PANEL)
        said = self.js(PANEL + ".innerText")
        for expected in (
            "203.0.113.7",
            "812 envoyés, 96 reçus",
            "Consignes de Lutin",
            "Répondre dans une conversation",
        ):
            self.assertIn(expected, said)
        self.clean("panel")
        address = self.js("location.hash")
        self.page.commande("Input.dispatchKeyEvent", type="keyDown", key="Escape", code="Escape")
        self.page.attendre("!" + PANEL)
        self.assertIn("Voir", self.js("document.activeElement.innerText"), "the focus is back on the line")
        self.open(address[1:], ".send-panel")  # the address of a line opens it again

    def test_the_texts_are_deleted_after_a_second_yes_and_the_lines_stay(self):
        self.seed()
        self.open("/journal/sends", ".sends tbody tr")
        self.click(self.button("Supprimer les textes"))
        self.page.attendre("!!document.querySelector('.sends .confirm')")
        self.assertTrue(all(outbound_log.payload(e["id"]) for e in outbound_log.entries(kind="model")))
        self.click("document.querySelector('.sends .confirm .danger')")
        self.page.attendre("document.querySelector('.sends').innerText.includes('Textes supprimés')")
        self.assertFalse(any(outbound_log.payload(e["id"]) for e in outbound_log.entries(kind="model")))
        self.assertEqual(self.js(ROWS + ".length"), 5)

    def test_the_internet_opens_after_a_yes_and_closes_at_once(self):
        self.open("/journal/permissions", ".policy")
        web = "document.getElementById('outbound---web')"
        self.click(web)
        self.page.attendre("!!document.querySelector('.policy .confirm')")
        self.assertFalse(self.js(web + ".checked"))
        self.assertFalse(outbound_policy.allows("", locality.INTERNET), "not before the yes")
        self.clean("permissions")
        self.click(self.button("Autoriser", "document.querySelector('.policy .confirm')"))
        self.page.attendre(web + ".checked && !" + web + ".disabled")
        self.assertTrue(outbound_policy.allows("", locality.INTERNET))
        self.click(web)
        self.page.attendre("!%s.checked && !%s.disabled" % (web, web))
        self.assertFalse(outbound_policy.allows("", locality.INTERNET))

    def test_an_answer_from_elsewhere_says_so_and_leads_to_its_line(self):
        ident = self.seed()[0]
        conversation = T.A.conv_new()
        stamp = {
            "id": ident,
            "place": "internet",
            "service": "Fournisseur",
            "model": "grand-modele",
            "host": "203.0.113.7",
        }
        conversation["messages"] = [
            {"role": "user", "content": "Résume ce devis"},
            {"role": "assistant", "content": "Trois lots.", "sent_to": stamp},
            {"role": "user", "content": "Merci"},
            {"role": "assistant", "content": "De rien."},
        ]
        T.A.conv_write(conversation)
        self.addCleanup(T.A.conv_delete, conversation["id"])
        self.open("/chat/" + conversation["id"], ".thread .went")
        self.assertEqual(self.js("document.querySelectorAll('.thread .went').length"), 1, "only the one that left")
        self.assertIn("Fournisseur · Internet", self.js("document.querySelector('.thread .went').innerText"))
        self.clean("answer")
        self.click("document.querySelector('.thread .went a')")
        self.page.attendre("%s?.innerText.includes('Résume ce devis')" % PANEL)

    def test_the_bar_says_when_the_engine_answers_elsewhere(self):
        bar = "document.querySelector('.trust .segment').innerText"
        self.open("/journal/sends", ".rings")
        self.assertIn("Local", self.js(bar))
        with mock.patch.object(gate, "place_shown", return_value=locality.INTERNET):
            self.open("/journal/sends", ".trust .away")
            self.assertIn("En ligne", self.js(bar))
            self.clean("away")

    def test_what_happened_is_told_in_lanes_and_in_a_list(self):
        """3.0 C.5: the first part of the Log; a block opens with what it holds and leads to its place, the arrows go from one to the next."""
        ident = "0000c5a1"
        store.write({"id": ident, "titre": "Tri des photos", "messages": [{"role": "user", "content": "x"}]})
        self.addCleanup(store.delete, ident)
        now = time.time()

        def date(ago, form):
            return STRFTIME(form, time.localtime(now - ago))

        call = {"type": "tour", "conv": ident, "modele": "qwen", "jetons": 1200, "duree_s": 40}
        turns = [{**call, "quand": date(ago, "%Y-%m-%d %H:%M:%S")} for ago in (7200, 18000)]
        change = {"conversation": ident, "outil": "modifier", "cible": "src/tri.py", "issue": "ok"}
        actions = [{**change, "ts": date(7000, "%Y-%m-%dT%H:%M:%S")}]
        for target, name, value in (
            (observatory, "read", lambda n=400: turns),
            (T.A, "read_log", lambda n=200: actions),
        ):
            patch = mock.patch.object(target, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        sent = send(0.1, locality.INTERNET, "Mistral", "small")
        self.open("/journal", ".timeline .block")
        blocks = "[...document.querySelectorAll('[data-lane=%s] .block')]"
        self.assertEqual(self.js((blocks % "answers") + ".length"), 2)
        self.assertEqual(self.js((blocks % "outside") + ".length"), 1)
        self.assertIn(
            "Aucun agent n'a travaillé", self.js("document.querySelector('.lane[data-lane=agents]').innerText")
        )
        self.clean("timeline")
        # Tab stops once in a lane, on its last block; the arrows do the rest
        self.assertEqual(self.js((blocks % "answers") + ".map(b => b.tabIndex)"), [-1, 0])
        press = "document.activeElement.dispatchEvent(new KeyboardEvent('keydown', {key: '%s', bubbles: true}))"
        self.js((blocks % "answers") + "[1].focus()")
        self.js(press % "ArrowLeft")
        self.page.attendre("document.activeElement === %s[0]" % (blocks % "answers"))
        self.js(press % "ArrowDown")
        self.page.attendre("document.activeElement === %s[0]" % (blocks % "changes"))
        self.js("document.activeElement.click()")
        card = "document.querySelector('.timeline .card')"
        self.page.attendre("(%s)?.innerText.includes('src/tri.py')" % card)
        self.assertEqual(self.js("%s.querySelector('a').getAttribute('href')" % card), "#/chat/" + ident)
        self.clean("timeline-card")
        self.click((blocks % "outside") + "[0]")
        self.page.attendre("!!(%s)?.querySelector('a[href$=\"%s\"]')" % (card, sent))
        # the same things to read, the latest first
        self.click("document.querySelector('input[name=timeline-display][value=list]')")
        self.page.attendre("document.querySelectorAll('.timeline .lines > li').length === 4")
        self.assertIn("Tri des photos", self.js("document.querySelector('.timeline .lines strong').innerText"))
        self.clean("timeline-list")
        self.click("document.querySelector('input[name=timeline-range][value=\"1\"]')")
        self.page.attendre("!!document.querySelector('.timeline .empty')")
        self.assertEqual(self.page.erreurs, [])

    def test_on_a_phone_nothing_overflows(self):
        self.seed()
        self.page.commande(
            "Emulation.setDeviceMetricsOverride", width=390, height=844, deviceScaleFactor=1, mobile=True
        )
        for address, ready in (
            ("/journal/timeline", ".timeline .lines"),
            ("/journal/sends", ".sends tbody tr"),
            ("/journal/permissions", ".policy"),
        ):
            self.open(address, ready)
            self.assertLessEqual(self.js("document.documentElement.scrollWidth"), 390, address)
            self.shot("phone" + address.replace("/", "-"))


if __name__ == "__main__":
    unittest.main()
