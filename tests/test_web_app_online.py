"""The online providers in the pages (3.0, part D), in a real Chrome against a real server: a key, the budget, the models of the
menus, the request read before it leaves, the ways to answer it, and what it cost.

Hermetic: one fake server speaks for the providers and is said to be on the Internet. What the server does is tested in
tests/test_online_providers.py. Skipped without a build of the interface or without a browser. SHOTS=<folder> keeps a picture
of each step."""

import base64
import json
import os
import shutil
import tempfile
import threading
import time
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

import test_engine as T  # the fake engine of this machine and a server at the " this machine " level

import cdp  # noqa: E402
import temp_folders  # noqa: E402
from lutin import attachments, engines, locality, offline, outbound_log, outbound_policy, web_app  # noqa: E402
from lutin.agent import long_reading  # noqa: E402
from lutin.providers import IDS, budget, prices  # noqa: E402
from test_online_providers import KEY, PATHS, PUBLIC, Provider, claude_events, text_block  # noqa: E402
from test_web_app_chat import AXE, CHROME, SETTLED, WATCH  # noqa: E402

MODEL = "claude-opus-5-6"
CARD = "document.querySelector('.consent')"
MENU = "document.querySelector('.pop-model')"


class Online(unittest.TestCase):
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
        Provider.received, Provider.asked, Provider.whole, Provider.code = [], [], {}, 200
        Provider.events = list(claude_events(text_block("La réponse ", "venue de loin.")))
        server = ThreadingHTTPServer(("127.0.0.1", 0), Provider)
        threading.Thread(target=server.serve_forever, args=(0.02,), daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        port, real = str(server.server_address[1]), locality.of
        patches = [
            mock.patch.object(offline, "is_active", lambda *a: False),
            mock.patch.object(locality, "of", lambda a, **k: locality.INTERNET if port in str(a) else real(a, **k)),
            mock.patch.object(prices, "refresh", lambda: None),
        ]
        patches += [
            mock.patch.object(type(engines.ENGINES[ident]), "base", f"http://127.0.0.1:{port}{PATHS[ident]}")
            for ident in IDS
        ]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)
        self.forget()
        self.addCleanup(self.forget)
        path = T.A.DATA / "cache" / prices.LIST_FILE
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"data": PUBLIC}), encoding="utf-8")
        prices._READ["stamp"] = None
        self.addCleanup(self.page.commande, "Emulation.clearDeviceMetricsOverride")

    def forget(self):
        for name in (budget.FILE, budget.SPENDING, prices.TYPED_FILE, outbound_policy.FILE):
            temp_folders.removed(T.A.DATA / name)
        outbound_log.clear()
        for ident in IDS:
            engines.ENGINES[ident].set_key("")
            engines.ENGINES[ident].choose([])

    def with_claude(self, month=50):
        claude = engines.ENGINES["anthropic"]
        claude.set_key(KEY)
        claude.choose([MODEL])
        if month:
            budget.put(month)

    def js(self, expression):
        return self.page.evaluer(expression)

    def open(self, address, ready):
        self.page.aller(T.BASE + "/app/?again=%s#%s" % (time.time(), address))
        self.page.attendre("!!document.querySelector(%s)" % json.dumps(ready))

    def click(self, expression):
        self.page.attendre("!!(%s) && !(%s).disabled" % (expression, expression))
        self.js("(%s).click()" % expression)

    def button(self, words, inside="document"):
        return "[...(%s?.querySelectorAll('button') ?? [])].find(b => b.innerText.includes(%s))" % (
            inside,
            json.dumps(words),
        )

    def fill(self, selector, text):
        self.page.attendre("!!document.querySelector(%s)" % json.dumps(selector))
        self.js(
            "(() => { const box = document.querySelector(%s); box.value = %s;"
            " box.dispatchEvent(new Event('input', {bubbles: true})); })()" % (json.dumps(selector), json.dumps(text))
        )

    def shot(self, name):
        if os.environ.get("SHOTS"):
            self.page.attendre(SETTLED)
            data = self.page.commande("Page.captureScreenshot", format="png")["data"]
            Path(os.environ["SHOTS"], name + ".png").write_bytes(base64.b64decode(data))

    def clean(self, where):
        """axe-core on the page, in both themes."""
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
        self.assertEqual(self.js("window.__violations"), [], "the page's security policy refused something")

    def say(self, text):
        self.fill(".composer textarea", text)
        self.click("document.querySelector('.composer button[type=submit]')")

    def choose_claude(self):
        self.click("document.querySelector('.pick-model')")
        self.click("%s?.querySelector('.online .one')" % MENU)
        self.page.attendre("document.querySelector('.pick-model .pick-text').innerText === %s" % json.dumps(MODEL))

    def answer(self, text):
        self.page.attendre(
            "[...document.querySelectorAll('.thread .assistant')].at(-1)?.innerText.includes(%s) "
            "&& !document.querySelector('.consent')" % json.dumps(text)
        )

    def test_a_key_a_budget_then_the_models_of_the_menus(self):
        self.open("/models/online", "[data-provider=anthropic]")
        self.assertEqual(self.js("document.querySelectorAll('[data-provider]').length"), len(IDS))
        self.assertFalse(self.js("!!document.querySelector('.month')"), "no money is spoken of before there is a key")
        self.clean("online-no-key")
        self.click(self.button("Ajouter une clé", "document.querySelector('[data-provider=anthropic]')"))
        self.fill("#key-anthropic", "wrong-key")
        self.click(self.button("Vérifier et garder"))
        self.page.attendre("!!document.querySelector('.online [role=alert]')")
        self.assertFalse(engines.ENGINES["anthropic"].api_key())
        self.fill("#key-anthropic", KEY)
        self.click(self.button("Vérifier et garder"))
        self.page.attendre("!!document.querySelector('.catalogue [data-model=%s]')" % json.dumps(MODEL))
        self.assertNotIn(KEY, self.js("document.documentElement.outerHTML"), "a key is never shown again")
        self.click(self.button("Fixer le budget"))
        self.page.attendre("document.querySelector('.month')?.dataset.state === 'ok'")
        self.assertEqual(budget.get()["month"], 10)
        self.click("document.querySelector('.catalogue [data-model=%s] input[role=switch]')" % json.dumps(MODEL))
        self.page.attendre("document.querySelector('.chosen .chip')?.innerText.includes(%s)" % json.dumps(MODEL))
        self.assertEqual(engines.ENGINES["anthropic"].chosen(), [MODEL])
        self.clean("online-chosen")
        self.click(self.button("Oublier la clé"))
        self.click(self.button("Oublier la clé", "document.querySelector('.confirm')"))
        self.page.attendre("document.querySelector('[data-provider=anthropic] .tag').innerText === 'Pas de clé'")
        self.assertFalse(engines.ENGINES["anthropic"].api_key())

    def test_a_model_without_a_price_gets_one(self):
        engines.ENGINES["anthropic"].set_key(KEY)
        budget.put(10)
        self.open("/models/online", "[data-provider=anthropic]")
        self.click(self.button("Choisir les modèles"))
        line = "document.querySelector('.catalogue [data-model=claude-old-1]')"
        self.page.attendre("%s?.innerText.includes('Prix inconnu')" % line)
        self.click(self.button("Indiquer le prix", line))
        self.fill(".priced label:nth-of-type(1) input", "0,5")
        self.fill(".priced label:nth-of-type(2) input", "abc")
        self.click(self.button("Enregistrer", line))
        self.page.attendre("!!%s.querySelector('[role=alert]')" % line)
        self.fill(".priced label:nth-of-type(2) input", "2")
        self.click(self.button("Enregistrer", line))
        self.page.attendre("%s.innerText.includes('prix indiqué par toi')" % line)
        self.assertEqual(engines.ENGINES["anthropic"].price("claude-old-1")["output"], 2)

    def test_what_would_leave_is_read_then_leaves_once(self):
        self.with_claude()
        self.open("/chat", ".pick-model")
        self.choose_claude()
        self.assertIn("En ligne · ", self.js("document.querySelector('.memory.online').innerText"))
        self.assertIn("En ligne", self.js("document.querySelector('.trust .segment').innerText"))
        self.say("Le contact est jean@example.org")
        self.page.attendre("%s?.innerText.includes('Coût maximal')" % CARD)
        self.assertEqual(Provider.received, [], "nothing left")
        self.clean("consent")
        self.click(self.button("Lire ce qui partirait", CARD))
        panel = "document.querySelector('.preview-panel')"
        self.page.attendre("%s?.innerText.includes('[EMAIL_1]')" % panel)
        read = self.js(panel + ".innerText")
        self.assertNotIn("jean@example.org", read)
        self.assertIn("Consignes de Lutin", read, "the instructions leave too: they are shown")
        self.clean("preview")
        self.click(panel + ".querySelector('.close')")
        self.page.attendre("!%s" % panel)
        self.click(self.button("Envoyer cette fois", CARD))
        self.answer("venue de loin")
        self.assertEqual(len(Provider.received), 1)
        self.assertEqual(
            self.js("document.querySelectorAll('.thread .mine').length"), 1, "the message is not there twice"
        )
        self.assertEqual([entry["consent"] for entry in outbound_log.entries(5)], ["once"])
        self.assertGreater(budget.state()["spent"], 0)
        self.say("Et encore")
        self.page.attendre("!!%s" % CARD)
        self.assertEqual(len(Provider.received), 1, "once is once")
        self.click(self.button("Répondre sur cette machine", CARD))
        self.page.attendre("!%s && document.querySelectorAll('.thread .assistant').length === 2" % CARD)
        self.page.attendre("!document.querySelector('.memory.online')")
        self.assertEqual(len(Provider.received), 1)

    def test_always_for_this_project_then_a_reload_goes_on(self):
        self.with_claude()
        self.open("/chat", ".pick-model")
        self.choose_claude()
        self.say("Bonjour")
        self.click(self.button("Toujours pour ce projet", CARD))
        self.assertFalse(outbound_policy.allows("", locality.INTERNET), "not before the yes")
        self.click(self.button("Autoriser", CARD))
        self.answer("venue de loin")
        self.assertTrue(outbound_policy.allows("", locality.INTERNET))
        self.assertFalse(outbound_policy.allows("", locality.LOCAL_NETWORK), "the other switch did not move")
        address = self.js("location.hash.slice(1)")
        self.open(address, ".memory.online")
        self.say("Encore")
        self.page.attendre("document.querySelectorAll('.thread .assistant').length === 2")
        self.page.attendre("!document.querySelector('.thread .enter')")
        self.assertEqual(len(Provider.received), 2)

    def test_an_answer_of_this_machine_is_done_again_online(self):
        self.with_claude()
        outbound_policy.put("", local_network=False, internet=True)
        self.open("/chat", ".pick-model")
        self.say("Bonjour")
        self.page.attendre("!!document.querySelector('.thread .redo')")
        self.assertEqual(Provider.received, [])
        self.js("document.querySelector('.thread .redo').focus()")
        for kind in ("keyDown", "keyUp"):
            self.page.commande(
                "Input.dispatchKeyEvent", type=kind, key="Enter", code="Enter", windowsVirtualKeyCode=13, text="\r"
            )
        self.page.attendre(
            "[...document.querySelectorAll('[role=menuitem]')].some(e => e.innerText.includes('claude'))"
        )
        self.shot("redo")
        self.click("[...document.querySelectorAll('[role=menuitem]')].find(e => e.innerText.includes('claude'))")
        self.answer("venue de loin")
        self.assertEqual(self.js("document.querySelectorAll('.thread .mine').length"), 1)
        self.assertFalse(self.js("!!document.querySelector('.memory.online')"), "that answer alone was online")

    def test_a_hard_request_is_answered_here_then_offered_online(self):
        self.with_claude()
        T.regler({"modele": "qwen3:8b", "conseil_en_ligne": "balanced"})
        outbound_policy.put("", local_network=False, internet=True)
        self.open("/chat", ".pick-model")
        self.say("Compare ces deux architectures")
        self.page.attendre("!!document.querySelector('.advice')")
        self.assertEqual(Provider.received, [], "the answer of this machine came first, nothing left")
        self.assertIn(MODEL, self.js("document.querySelector('.advice').innerText"))
        self.clean("advice")
        self.click("document.querySelector('.advice .button')")
        self.answer("venue de loin")
        self.assertFalse(self.js("!!document.querySelector('.advice')"))
        self.open("/models/online", "input[name=online-when]")
        self.click("document.querySelector('input[name=online-when][value=off]')")
        self.page.attendre("document.querySelector('input[name=online-when][value=off]').checked")
        self.open("/chat", ".pick-model")
        self.assertEqual(T.A.settings()["conseil_en_ligne"], "off")
        self.say("Compare ces deux architectures")
        self.page.attendre("!!document.querySelector('.thread .redo')")
        self.assertFalse(self.js("!!document.querySelector('.advice')"))

    def place(self, value):
        self.open("/models/online", "input[name=answer-place]")
        self.click("document.querySelector('input[name=answer-place][value=%s]')" % value)
        for _ in range(100):
            if T.A.settings()["lieu_reponses"] == value:
                return
            time.sleep(0.05)
        self.fail("the choice was not kept: %s" % T.A.settings()["lieu_reponses"])

    def test_the_person_chooses_where_answers_come_from(self):
        self.with_claude()
        self.addCleanup(T.regler, {"lieu_reponses": "prefer_local"})
        T.regler({"modele": "qwen3:8b", "lieu_reponses": "prefer_local", "conseil_en_ligne": "off"})
        shown = "document.querySelector('.pick-model .pick-text')?.dataset.model"
        # a closed project: the model of this machine takes over, and the page says why
        self.place("prefer_online")
        self.page.attendre("!!document.querySelector('.place .note')")
        self.clean("place")
        self.open("/chat", ".place-note")
        self.assertIn("permissions", self.js("document.querySelector('.place-note a').getAttribute('href')"))
        self.assertEqual(self.js(shown), "|qwen3:8b")
        # allowed: the conversation starts online, and one message may stay here
        outbound_policy.put("", local_network=False, internet=True)
        self.open("/chat", ".pick-model")
        self.page.attendre("(%s ?? '').startsWith('online:')" % shown)
        self.assertFalse(self.js("!!document.querySelector('.place-note')"))
        self.assertNotIn("Tout tourne sur cette machine", self.js("document.querySelector('.welcome').innerText"))
        self.click("document.querySelector('.other-place')")
        self.page.attendre("document.querySelector('.other-place').getAttribute('aria-pressed') === 'true'")
        self.clean("once")
        self.say("Bonjour")
        self.page.attendre("!!document.querySelector('.thread .answer-actions')")
        self.assertEqual(Provider.received, [], "this message alone stayed here")
        self.assertEqual(self.js("document.querySelector('.other-place').getAttribute('aria-pressed')"), "false")
        self.say("Et maintenant ?")
        self.answer("venue de loin")
        # nothing is loaded here, and nothing is offered here
        self.place("online_only")
        self.open("/chat", ".pick-model")
        self.page.attendre("(%s ?? '').startsWith('online:')" % shown)
        self.assertFalse(self.js("!!document.querySelector('.other-place')"))
        # only this machine: the online models leave the answers too
        self.place("local_only")
        self.open("/chat", ".pick-model")
        self.page.attendre("%s === '|qwen3:8b'" % shown)
        self.assertFalse(self.js("!!document.querySelector('.other-place')"))
        self.say("Bonjour")
        self.page.attendre("!!document.querySelector('.thread .answer-actions .regenerate')")
        self.assertFalse(self.js("!!document.querySelector('.thread .redo')"))

    def test_one_conversation_goes_online_and_is_asked_about_once_never_in_red(self):
        self.with_claude()
        T.regler({"modele": "qwen3.8:27b", "lieu_reponses": "prefer_local"})
        self.addCleanup(T.regler, {"lieu_reponses": "prefer_local"})
        self.open("/chat", ".pick-model")
        self.js(
            "window.__red = 0; new MutationObserver(() => { if (document.querySelector('.thread .error, .dock .problem'))"
            " window.__red++; }).observe(document.body, {subtree: true, childList: true})"
        )
        self.choose_claude()
        self.say("Bonjour")
        self.page.attendre("!!%s" % CARD)
        self.assertEqual(Provider.received, [])
        self.click(self.button("Pour toute cette conversation", CARD))
        self.answer("venue de loin")
        self.say("Et encore")
        self.page.attendre("document.querySelectorAll('.thread .mine').length === 2")
        self.answer("venue de loin")
        self.assertEqual(len(Provider.received), 2, "asked about once for the whole conversation")
        self.assertEqual(self.js("window.__red"), 0, "nothing went wrong: nothing is red, even for a moment")
        # the button of the model says who answers next, and holds the choice for this conversation alone
        self.click("document.querySelector('.pick-model')")
        self.page.attendre("document.querySelector('.pop-model .where')?.innerText.includes('chez Anthropic')")
        self.assertFalse(self.js("%s.scrollWidth > %s.clientWidth" % (MENU, MENU)), "the menu holds its words")
        self.clean("place-of-one")
        self.click("[...%s.querySelectorAll('.one')].find(e => e.innerText.includes('qwen3.8:27b'))" % MENU)
        self.click("document.querySelector('.pick-model')")
        self.page.attendre("document.querySelector('.pop-model .where')?.innerText.includes('ton modèle local')")
        T.SCENARIO[:] = [[{"content": "Réponse de cette machine."}]]
        self.addCleanup(T.SCENARIO.clear)
        self.click("document.querySelector('.pick-model')")
        self.say("Ici ?")
        self.answer("de cette machine")
        self.assertEqual(len(Provider.received), 2)

    def test_an_earlier_answer_is_asked_again_online_in_a_branch(self):
        self.with_claude()
        T.regler({"modele": "qwen3:8b", "conseil_en_ligne": "off"})
        outbound_policy.put("", local_network=False, internet=True)
        self.open("/chat", ".pick-model")
        self.say("Première question")
        self.page.attendre("!!document.querySelector('.thread .redo')")
        self.say("Deuxième question")
        self.page.attendre("document.querySelectorAll('.thread .redo').length === 2")
        first = self.js("location.hash")
        self.click("document.querySelector('.thread .redo')")
        self.click("[...document.querySelectorAll('[role=menuitem]')].find(e => e.innerText.includes('claude'))")
        self.answer("venue de loin")
        self.assertNotEqual(self.js("location.hash"), first, "what was said since is kept, in the first conversation")
        self.assertEqual(self.js("document.querySelectorAll('.thread .mine').length"), 1)
        self.assertIn("Première question", self.js("document.querySelector('.thread .mine').innerText"))
        self.assertEqual(len(T.A.conv_read(first.rsplit("/", 1)[1])["messages"]), 4)

    def test_a_long_document_is_read_here_and_only_its_passages_are_in_the_text(self):
        self.with_claude()
        self.addCleanup(T.SCENARIO.clear)
        T.regler({"modele": "qwen3.8:27b"})
        self.open("/chat", ".pick-model")
        T.SCENARIO[:] = [[{"content": "Je regarde ce document."}]] * 3
        self.say("Quel est le délai de recours ?")
        self.answer("regarde")
        fact = "Le délai de recours est de quarante-deux jours."
        text = "\n".join(f"Article {n} : la règle numéro {n} s'applique aux dossiers." for n in range(900))
        conversation = T.A.conv_read(self.js("location.hash.split('/').pop()"))
        ident, name, _size = attachments.save((text + "\n" + fact).encode("utf-8"), "reglement.txt")
        next(m for m in conversation["messages"] if m["role"] == "user")["pieces"] = [{"id": ident, "nom": name}]
        T.A.conv_write(conversation)
        gate = threading.Event()
        self.addCleanup(gate.set)

        def reads(r, function, body, timeout):
            asked = body["messages"][-1]["content"]
            if asked.count("\n") and fact not in asked:
                gate.wait(40)  # longer than the page waits: a busy machine must not miss the reading
            return {"message": {"content": "> " + fact if fact in asked else "RIEN"}}

        with mock.patch.object(long_reading, "near_chat", reads):
            self.click("document.querySelector('.thread .redo')")
            self.click("[...document.querySelectorAll('[role=menuitem]')].find(e => e.innerText.includes('Préparer'))")
            self.page.attendre("!!document.querySelector('.brief progress')")
            self.assertIn("lit le document en entier", self.js("document.querySelector('.brief').innerText"))
            self.clean("reading")
            T.SCENARIO[:] = [[{"content": "## But\nTrouver le délai."}]] * 3
            gate.set()
            self.page.attendre("!!document.querySelector('.brief textarea')")
        written = self.js("document.querySelector('.brief textarea').value")
        self.assertIn(fact, written)
        self.assertNotIn("Article 12 ", written)
        self.assertIn("1 passage", self.js("document.querySelector('.brief .found').innerText"))
        self.assertEqual(Provider.received, [], "nothing left")
        self.clean("extracts")

    def test_a_request_is_prepared_here_read_then_sent_alone(self):
        self.with_claude()
        self.addCleanup(T.SCENARIO.clear)
        T.regler({"modele": "qwen3.8:27b"})
        self.open("/chat", ".pick-model")
        T.SCENARIO[:] = [[{"content": "Le premier brouillon, avec un secret de famille."}]]
        self.say("Compare deux bases de données")
        self.answer("brouillon")
        T.SCENARIO[:] = [[{"content": "## But\nComparer deux bases de données pour une petite application."}]] * 3
        self.js("document.querySelector('.thread .redo').focus()")
        for kind in ("keyDown", "keyUp"):
            self.page.commande(
                "Input.dispatchKeyEvent", type=kind, key="Enter", code="Enter", windowsVirtualKeyCode=13, text="\r"
            )
        line = "[...document.querySelectorAll('[role=menuitem]')].find(e => e.innerText.includes('Préparer'))"
        self.click(line)
        self.page.attendre("!!document.querySelector('.brief textarea')")
        self.assertIn("## But", self.js("document.querySelector('.brief textarea').value"))
        self.assertEqual(Provider.received, [], "nothing left while it was written")
        self.clean("brief")
        self.fill(".brief textarea", "Compare SQLite et PostgreSQL.")
        self.click(self.button("Envoyer ce texte", "document.querySelector('.brief')"))
        # the project keeps everything here: the consent card still comes, and what it lets leave is that text
        self.page.attendre("!!%s && !document.querySelector('.brief')" % CARD)
        self.assertEqual(Provider.received, [])
        self.click(self.button("cette fois", CARD))
        self.answer("venue de loin")
        ((_path, body, _headers),) = Provider.received
        self.assertEqual(len(body["messages"]), 1)
        self.assertIn("Compare SQLite et PostgreSQL.", json.dumps(body, ensure_ascii=False))
        self.assertNotIn("famille", json.dumps(body, ensure_ascii=False))
        self.assertEqual(self.js("document.querySelectorAll('.thread .mine').length"), 1)

    def test_a_failure_offers_the_other_side_and_says_so(self):
        self.with_claude()
        T.regler({"modele": "qwen3.8:27b", "conseil_en_ligne": "balanced"})
        outbound_policy.put("", local_network=False, internet=True)
        self.addCleanup(T.SCENARIO.clear)
        self.open("/chat", ".pick-model")
        self.choose_claude()
        Provider.code = 500
        self.say("Bonjour")
        self.page.attendre("!!document.querySelector('.dock .advice')")
        self.assertEqual(len(Provider.received), 1, "a paid request is not sent again by itself")
        self.assertIn("a répondu une erreur : refused", self.js("document.querySelector('.thread').innerText"))
        self.assertFalse(self.js("!!document.querySelector('.dock .problem')"), "said once")
        self.clean("fallback-local")
        T.SCENARIO[:] = [[{"content": "Réponse de cette machine."}]]
        self.click(self.button("Demander à qwen3.8:27b", "document.querySelector('.dock .advice')"))
        self.answer("de cette machine")
        self.assertFalse(self.js("!!document.querySelector('.dock .advice') || !!document.querySelector('.problem')"))
        self.assertEqual(len(Provider.received), 1)
        # the other way: the engine of this machine fails, an online model is offered, nothing leaves before the click
        Provider.code = 200
        self.click("document.querySelector('.pick-model')")
        self.click("[...%s.querySelectorAll('.one')].find(e => e.innerText.includes('qwen3.8:27b'))" % MENU)
        T.SCENARIO[:] = [[{"error": "model requires more system memory"}]] * 3
        self.say("Et maintenant ?")
        self.page.attendre("!!document.querySelector('.dock .advice')")
        self.assertIn(MODEL, self.js("document.querySelector('.dock .advice').innerText"))
        self.assertEqual(len(Provider.received), 1)
        self.click("document.querySelector('.dock .advice .button')")
        self.answer("venue de loin")

    def test_without_a_budget_the_card_leads_to_it(self):
        self.with_claude(month=None)
        outbound_policy.put("", local_network=False, internet=True)
        self.open("/chat", ".pick-model")
        self.choose_claude()
        self.say("Bonjour")
        self.page.attendre("%s?.innerText.includes('budget')" % CARD)
        self.assertEqual(Provider.received, [])
        self.click(CARD + ".querySelector('a.button')")
        self.page.attendre("!!document.querySelector('#budget-month')")
        self.assertEqual(self.js("location.hash"), "#/journal/budget")

    def test_the_budget_says_where_the_money_went(self):
        self.with_claude(10)
        for ident, project, cost in (("anthropic", "", 6.2), ("mistral", "", 2.1)):
            key = "k" + ident
            budget.reserve(key, ident, 0.01)
            budget.settle(key, ident, project, cost, 120_000, 8_000)
        data = json.loads((T.A.DATA / budget.SPENDING).read_text(encoding="utf-8"))
        data["2020-01"] = {"providers": {"anthropic": {"cost": 4.0}}}
        (T.A.DATA / budget.SPENDING).write_text(json.dumps(data), encoding="utf-8")
        self.open("/journal/budget", ".month")
        self.assertEqual(self.js("document.querySelector('.month').dataset.state"), "alert")
        self.assertIn("8,30", self.js("document.querySelector('.month .amount').innerText"))
        self.assertIn("janvier 2020", self.js("document.querySelector('.budget').innerText"))
        self.clean("budget")
        self.click(self.button("Changer le budget"))
        self.fill("#budget-month", "8")
        self.click(self.button("Enregistrer"))
        self.page.attendre("document.querySelector('.month').dataset.state === 'reached'")
        self.fill(".budget form input[placeholder]", "5,5")
        self.fill("#budget-task", "0,5")
        self.click(self.button("Enregistrer les limites"))
        self.page.attendre(
            "[...document.querySelectorAll('.budget .done')].some(e => e.innerText.includes('Enregistré'))"
        )
        self.assertEqual(budget.get(), {"month": 8.0, "providers": {"anthropic": 5.5}, "task": 0.5})

    def test_on_a_phone_nothing_overflows(self):
        self.with_claude()
        self.page.commande(
            "Emulation.setDeviceMetricsOverride", width=390, height=844, deviceScaleFactor=1, mobile=True
        )
        for address, ready in (("/models/online", "[data-provider=anthropic]"), ("/journal/budget", ".month")):
            self.open(address, ready)
            self.assertLessEqual(self.js("document.documentElement.scrollWidth"), 390, address)
            self.shot("phone" + address.replace("/", "-"))
        self.open("/chat", ".pick-model")
        self.choose_claude()
        self.say("Bonjour")
        self.page.attendre("%s?.innerText.includes('Coût maximal')" % CARD)
        self.assertLessEqual(self.js("document.documentElement.scrollWidth"), 390)
        self.shot("phone-consent")
        under = "document.querySelector('.composer button[type=submit]').getBoundingClientRect().bottom"
        self.assertLessEqual(self.js(under), self.js("document.querySelector('.dock').getBoundingClientRect().bottom"))
        # every button of the row stays inside the field, « send » included
        out = (
            "(() => { const box = document.querySelector('.composer').getBoundingClientRect();"
            " return [...document.querySelectorAll('.composer .row > *')].filter((e) => e.offsetWidth &&"
            " e.getBoundingClientRect().right > box.right).length; })()"
        )
        self.assertEqual(self.js(out), 0)


if __name__ == "__main__":
    unittest.main()
