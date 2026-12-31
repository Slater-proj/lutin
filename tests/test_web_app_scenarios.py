"""Customer scenarios, in a real Chrome, against a real server and the fake engine (the harness of tests/test_web_app_chat.py).

Each test is a short story told from the point of view of a person: a beginner who installs Lutin, a developer who works on a project, an
expert who pairs a second machine and automates tasks. A story crosses several screens and checks that they agree with each other: what one
screen did is what the next one shows, and what the server kept is what the person was told.
The catalogue of the stories is docs/modernization/SCENARIOS.md.

Hermetic: temporary folders, the fake engine, a temporary configuration file (nothing is written in the configuration of the person who runs the
tests). Skipped without a build of the interface (frontend/: npm ci, npm run build) or without a browser (variable CHROME to name one)."""

import json
import os
import shutil
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import test_web_app_chat as W  # the harness: the browser, the server and the helpers (imported as a module: its tests do not run here)

T, js, cdp = W.T, W.js, W.cdp


def flat(text):
    return " | ".join(text.split(chr(10)))


class Stories(unittest.TestCase):
    eventually = W.Chat.eventually
    press = W.Chat.press
    write = W.Chat.write
    first_launch = W.Chat.first_launch
    axe = W.Chat.axe
    axe_violations = W.Chat.axe_violations

    @classmethod
    def setUpClass(cls):
        # a configuration file of its own: a choice made in a story (the language, a folder) must not reach the one of the person who runs the tests
        configuration = Path(tempfile.mkdtemp(prefix="lutin-stories-config-"))
        cls.addClassCleanup(shutil.rmtree, configuration, True)
        (configuration / "config.json").write_text(
            json.dumps({"emplacements": {"travail": str(T.A.ROOT)}}), encoding="utf-8"
        )
        environment = mock.patch.dict(os.environ, {"LUTIN_CONFIG": str(configuration / "config.json")})
        environment.start()
        cls.addClassCleanup(environment.stop)
        cls.configuration = configuration / "config.json"
        cls.root = T.A.ROOT
        W.Chat.setUpClass.__func__(cls)

    def setUp(self):
        # a story that added a working folder (a temporary one, deleted afterwards) must not leave it as the folder of the next story
        self.configuration.write_text(json.dumps({"emplacements": {"travail": str(self.root)}}), encoding="utf-8")
        T.A.set_root(self.root)
        for stored in T.A.conv_list():  # every story starts from an empty list (the data folder is a temporary one)
            T.A.conv_delete(stored["id"])
        T.SCENARIO.clear()
        T.RECUES.clear()
        T.TITRE[0] = ""
        self.addCleanup(T.SCENARIO.clear)
        self.addCleanup(self.set_language, "fr")
        self.addCleanup(lambda: self.page.evaluer("location.hash = '#/chat'"))

    # -- what a person does -------------------------------------------------------------------------------------------------------------

    def set_language(self, code):
        """The language the server speaks: the tests fix it by LUTIN_LANGUE, which a person's choice in the settings never beats."""
        os.environ["LUTIN_LANGUE"] = code

    def open(self, address="#/chat"):
        """Open the page at an address, as a person who types it or follows a bookmark (a real load, so the language and the lists are read again)."""
        p = self.page
        p.aller(T.BASE + "/app/")
        p.evaluer("location.hash = %s" % js(address))
        p.evaluer("window.__old = true; location.reload()")
        p.attendre("!window.__old && (!!document.querySelector('nav') || !!document.querySelector('.setup h1'))")

    def go(self, address):
        """Click-less navigation inside the page (the address bar)."""
        self.page.evaluer("location.hash = %s" % js(address))

    def text(self, selector="main"):
        return self.page.evaluer("document.querySelector(%s)?.innerText ?? ''" % js(selector))

    def has(self, selector):
        return self.page.evaluer("!!document.querySelector(%s)" % js(selector))

    def fill(self, selector, value):
        self.page.evaluer(
            "(() => { const box = document.querySelector(%s); box.value = %s; box.dispatchEvent(new Event('input', {bubbles: true})); })()"
            % (js(selector), js(value))
        )

    def click_text(self, scope, text, tag="button", exact=False):
        """Click, once it is enabled, the control of `scope` whose text is (or starts with) `text`."""
        test = "b.innerText === %s" if exact else "b.innerText.startsWith(%s)"
        self.press("[...document.querySelectorAll(%s)].find(b => %s)" % (js(scope + " " + tag), test % js(text)))

    def new_conversation(self):
        p = self.page
        self.go("#/chat")
        p.attendre("!!document.querySelector('#message')")
        p.evaluer("[...document.querySelectorAll('.list .new')].forEach(b => b.click())")
        p.attendre("!!document.querySelector('.welcome')")

    def finished_turn(self):
        """The answer is written and the turn is over: the Send button is back."""
        self.page.attendre("!!document.querySelector('.composer button[type=submit]')", 20)

    def say(self, message, answer=None):
        """Write a message and send it; with `answer`, the fake engine answers that and the story waits for it."""
        p = self.page
        if answer is not None:
            T.SCENARIO[:] = [[{"content": answer}]]
        self.write(message)
        p.evaluer("document.querySelector('.composer button[type=submit]').click()")
        if answer is not None:
            p.attendre("(document.querySelector('.thread')?.innerText ?? '').includes(%s)" % js(answer), 20)
            self.finished_turn()

    def conversation_id(self):
        return self.page.evaluer("location.hash").rsplit("/", 1)[-1]

    # -- the beginner ---------------------------------------------------------------------------------------------------------------------

    def test_01_a_beginner_installs_lutin_picks_english_skips_the_model_and_downloads_it_later(self):
        """A person whose machine speaks English opens Lutin for the first time. The guide asks the language first. They have no model yet and
        choose to decide later: the chat says plainly that no model is there and where to get one, the Models screen offers one, and once the
        download ended the chat lists it and answers with it."""
        p = self.page
        flag = self.first_launch()
        self.set_language("en")
        self.open("#/chat")
        p.attendre("!!document.querySelector('.setup h1')")
        self.assertEqual(self.text(".setup h1"), "Welcome to Lutin")
        self.assertFalse(self.has("nav"), "the guide replaces the shell")
        self.click_text(".setup .actions", "Next", exact=True)  # the three screens of the welcome
        p.attendre("document.querySelector('.welcome')?.dataset.screen === 'asks'")
        self.click_text(".setup .actions", "Next", exact=True)
        p.attendre("document.querySelector('.welcome')?.dataset.screen === 'choose'")
        self.click_text(".setup", "I choose myself")
        p.attendre("!!document.querySelector('.setup .card .state.on')")
        self.click_text(".setup", "Continue", exact=True)
        p.attendre("!!document.querySelector('.setup .guide .pick h3')")
        self.click_text(".setup .actions", "Choose later", exact=True)
        p.attendre("document.querySelector('.setup h1')?.innerText === 'Lutin, your way'")
        self.click_text(".setup .actions", "Continue", exact=True)  # the advised settings are kept as they are
        p.attendre("document.querySelector('.setup h1')?.innerText === 'Everything is ready'")
        self.click_text(".setup", "Open the chat", exact=True)
        p.attendre("!!document.querySelector('nav') && !!document.querySelector('#message')")
        self.eventually(flag.exists, "the end of the guide was recorded")
        self.assertEqual(p.evaluer("document.documentElement.lang"), "en")
        # The banner first says what the page knew before the engine answered; the message is waited for, not read at once (CI, Windows)
        p.attendre(
            "(document.querySelector('.thread-area .banner')?.innerText ?? '').includes('No model is installed yet')"
        )
        self.assertIn(
            "No model is installed yet",
            self.text(".thread-area .banner"),
            "the chat says what is missing, in the person's language",
        )
        self.assertIn("No model installed", self.text(".pick-model") + self.text(".welcome") + self.text("header"))
        self.click_text(".thread-area .banner", "Go to Models", tag="a")
        p.attendre("!!document.querySelector('.models .engine') && !!document.querySelector('.models .model-card')")
        shown = self.text(".models")
        self.assertNotIn("milliards", shown, "the catalogue is shown in English, not in the language it is written in")
        self.assertNotIn("Récent", shown)
        self.assertIn("Ollama is running", shown)
        self.click_text(".models .sections", "Search", tag="a", exact=True)
        by_name = "document.querySelector('.engine-models input[placeholder=\"qwen3:8b\"]')"
        p.attendre("!!" + by_name)
        self.fill('.engine-models input[placeholder="qwen3:8b"]', "qwen3:8b")
        p.attendre("!%s.closest('.line').querySelector('.button')?.disabled" % by_name)
        p.evaluer("%s.closest('.line').querySelector('.button').click()" % by_name)
        p.attendre("!!%s.closest('.line').querySelector('.button.primary')" % by_name)
        self.assertEqual(T.INSTALLES, [], "asking is not downloading")
        p.evaluer("%s.closest('.line').querySelector('.button.primary').click()" % by_name)
        p.attendre("!!document.querySelector('.activity .task.done')", 20)
        self.assertEqual(T.INSTALLES, ["qwen3:8b"])
        # back in the chat the person writes at once: the model is listed, the notice is gone, the answer comes from it
        self.click_text("nav", "Conversations", tag="a")
        p.attendre("!!document.querySelector('#message')")
        p.attendre("document.querySelector('.pick-model')?.innerText.trim() === 'qwen3:8b'")
        self.assertFalse(self.has(".thread-area .banner"), "no notice once a model is there")
        self.say("Hello there", "Hello! How can I help?")
        self.assertEqual(T.RECUES[-1]["model"], "qwen3:8b")
        self.assertEqual(p.erreurs, [])

    def test_02_conversations_are_created_found_renamed_pinned_exported_and_deleted(self):
        """A person keeps two conversations: each is titled and listed, the words of one find it, a rename and a pin show in the list and survive a
        reload, the export holds what was said, and deleting the open conversation leaves a clean page; the browser's back button and a bookmark
        of a conversation that no longer exists end on a page that works."""
        p = self.page
        T.A.conv_list()
        self.open("#/chat")
        self.new_conversation()
        T.TITRE[0] = "Menus de la semaine"
        self.say("Prépare les menus de la semaine", "Voici sept dîners équilibrés.")
        self.eventually(
            lambda: any(c["title"] == "Menus de la semaine" for c in T.appel("GET", "/conversations")["conversations"]),
            "titled",
        )
        first = self.conversation_id()
        self.new_conversation()
        self.assertEqual(
            self.text(".list .entry[aria-current]"),
            "",
            "a new conversation is not in the list before its first message",
        )
        T.TITRE[0] = "Voyage à Lisbonne"
        self.say("Quels quartiers visiter à Lisbonne ?", "Alfama et Belém, pour commencer.")
        self.eventually(
            lambda: any(c["title"] == "Voyage à Lisbonne" for c in T.appel("GET", "/conversations")["conversations"]),
            "titled 2",
        )
        second = self.conversation_id()
        self.assertNotEqual(first, second)
        p.attendre("document.querySelectorAll('.list .entry').length === 2")
        # the server has the title: the page reads its list again after it, in its own time
        p.attendre(
            "[...document.querySelectorAll('.list .entry .title')].some(e => e.innerText === 'Voyage à Lisbonne')"
        )
        titles = p.evaluer("[...document.querySelectorAll('.list .entry .title')].map(e => e.innerText)")
        self.assertEqual(titles, ["Voyage à Lisbonne", "Menus de la semaine"], "the newest conversation is first")
        # the words of a message find the conversation, accents and capitals ignored
        self.fill("#conversation-search", "dineRs equilibres")
        p.attendre("document.querySelectorAll('.found .entry').length === 1")
        self.assertIn("Menus de la semaine", self.text(".found"))
        self.assertIn("sept", self.text(".found .extract"), "an extract shows where it was found")
        self.fill("#conversation-search", "")
        p.attendre("!document.querySelector('.found')")
        # the browser's Back button goes to the conversation the address names, and the page shows it (it kept the other one on screen)
        p.evaluer("history.back()")
        p.attendre("location.hash === '#/chat/%s'" % first)
        p.attendre("document.querySelector('header h1')?.innerText === 'Menus de la semaine'")
        p.evaluer("history.forward()")
        p.attendre("location.hash === '#/chat/%s'" % second)
        p.attendre("document.querySelector('header h1')?.innerText === 'Voyage à Lisbonne'")
        # leaving the Chat while a conversation is still being read must not pull the address back to it (the Settings stayed on screen under a
        # chat address, and the « Chat » link, pointing at that very address, did nothing)
        p.attendre("document.querySelectorAll('.list .entry').length === 2")
        p.evaluer(
            "(() => { [...document.querySelectorAll('.list .entry')].find(e => e.innerText.includes('Menus de la semaine')).click();"
            " [...document.querySelectorAll('nav a')].find(a => a.innerText.includes('Réglages')).click(); })()"
        )
        time.sleep(1.5)
        self.assertEqual(p.evaluer("location.hash"), "#/settings", "the address says where the person went")
        p.attendre("document.querySelector('main')?.innerText.includes('Un changement est gardé')")
        self.click_text("nav", "Conversations", tag="a")
        p.attendre("document.querySelectorAll('.list .entry').length === 2")
        p.evaluer(
            "[...document.querySelectorAll('.list .entry')].find(e => e.innerText.includes('Voyage à Lisbonne')).click()"
        )
        p.attendre("document.querySelector('header h1')?.innerText === 'Voyage à Lisbonne'")
        # a visit to another area and back: the conversation is still the one open (it used to come back as an empty page)
        self.click_text("nav", "Réglages", tag="a")
        p.attendre("location.hash === '#/settings'")
        self.click_text("nav", "Conversations", tag="a")
        p.attendre("document.querySelector('header h1')?.innerText === 'Voyage à Lisbonne'")
        self.assertEqual(p.evaluer("location.hash"), "#/chat/" + second)
        # rename the open one from the header, pin the other one
        self.assertEqual(p.evaluer("location.hash"), "#/chat/" + second)
        p.evaluer("document.querySelector('.pin-button').click()")
        p.attendre("document.querySelector('.pin-button').getAttribute('aria-pressed') === 'true'")
        p.evaluer("document.querySelector('.list .entry:not([aria-current])').click()")
        p.attendre("location.hash === '#/chat/%s'" % first)
        p.evaluer("document.querySelector('.rename-button').click()")
        p.attendre("document.activeElement && document.activeElement.id === 'title'")
        self.fill("#title", "Menus du mois")
        p.evaluer("document.querySelector('#title').form.requestSubmit()")
        p.attendre("document.querySelector('header h1').innerText === 'Menus du mois'")
        # go to the other one: nothing of what was just done by the person is « new »
        p.evaluer("document.querySelector('.list .entry:not([aria-current])').click()")
        p.attendre("location.hash === '#/chat/%s'" % second)
        time.sleep(1)
        self.assertEqual(
            p.evaluer(
                "[...document.querySelectorAll('.list ul[aria-labelledby=period-pinned] .title')].map(t => t.innerText)"
            ),
            ["Voyage à Lisbonne"],
            "the pin shows in the list: the pinned ones have their own group",
        )
        self.assertEqual(
            p.evaluer("document.querySelectorAll('.list .mark').length"), 0, "what the person did is not new to them"
        )
        # export
        p.evaluer(
            "window.__saved = []; const make = URL.createObjectURL.bind(URL); URL.createObjectURL = blob => { window.__blob = blob; return make(blob); };"
            " HTMLAnchorElement.prototype.click = function () { window.__blob.text().then(text => window.__saved.push([this.download, text])); };"
        )
        p.evaluer("document.querySelector('.tools-button').click()")
        p.attendre("!!document.querySelector('#tools-tab-share')")
        p.evaluer("document.querySelector('#tools-tab-share').click()")
        self.click_text("body", "Enregistrer la conversation en Markdown")
        p.attendre("window.__saved.length === 1")
        name, markdown = p.evaluer("window.__saved[0]")
        self.assertEqual(name, "conversation-voyage-a-lisbonne-%s.md" % time.strftime("%Y-%m-%d"))
        for said in ("# Voyage à Lisbonne", "Quels quartiers visiter à Lisbonne ?", "Alfama et Belém, pour commencer."):
            self.assertIn(said, markdown, "the export holds what was said")
        # delete the open one
        self.click_text("body", "Fermer") if False else None
        W.choose_in_list(p, "Voyage", "Supprimer…")
        p.attendre("!!document.querySelector('.delete-conversation')")
        self.press("document.querySelector('.delete-conversation .confirm-delete')")
        self.eventually(lambda: second not in [c["id"] for c in T.A.conv_list()], "deleted")
        time.sleep(1)
        p.attendre("!!document.querySelector('.welcome')")
        self.assertEqual(p.erreurs, [], "deleting the open conversation breaks nothing on the page")
        self.assertEqual(
            p.evaluer("location.hash"), "#/chat", "the address no longer names the conversation that is gone"
        )
        self.assertEqual(p.evaluer("document.querySelectorAll('.list .entry').length"), 1)
        # a bookmark of the deleted conversation ends on a page that works
        self.open("#/chat/" + second)
        p.attendre("!!document.querySelector('.welcome')")
        # the welcome shows while the conversation is still asked for: the address is rewritten when the server says it is gone
        p.attendre("location.hash === '#/chat'")
        self.assertEqual(p.erreurs, [])

    def with_models(self, installed, chosen):
        """The fake engine holds `installed`, and `chosen` is the model the person's settings name."""
        saved, model = list(T.INSTALLES), T.A.settings()["modele"]
        self.addCleanup(lambda: (T.INSTALLES.__setitem__(slice(None), saved), T.A.save_settings({"modele": model})))
        T.INSTALLES[:] = installed
        T.A.save_settings({"modele": chosen})

    def test_03_a_missing_model_is_said_before_the_message_and_the_installed_one_answers(self):
        """The model the settings name is not on the machine (it was removed, or only another one was downloaded). The person is told when the
        chat opens, not by an error after typing: the selector marks it, a notice says what to do and leads to the Models screen, and choosing
        an installed model removes the notice and sends the next message to it."""
        p = self.page
        self.with_models(["qwen3.8:27b"], "fantome:7b")
        self.open("#/chat")
        p.attendre("!!document.querySelector('.pick-model')?.innerText.includes('fantome:7b')")
        selected = self.text(".pick-model")
        self.assertIn("fantome:7b", selected)
        self.assertIn("pas installé", selected, "the selector says that the chosen model is not on this machine")
        p.attendre("!!document.querySelector('.thread-area .banner')")
        notice = self.text(".thread-area .banner")
        self.assertIn("fantome:7b", notice)
        self.assertEqual(
            p.evaluer("document.querySelector('.thread-area .banner a')?.getAttribute('href')"), "#/models"
        )
        W.choose_model(p, "|qwen3.8:27b")
        self.eventually(lambda: T.A.settings()["modele"] == "qwen3.8:27b", "the choice was kept")
        p.attendre("!document.querySelector('.thread-area .banner')")
        self.assertNotIn("pas installé", self.text(".pick-model"))
        self.say("Bonjour", "Bonjour à toi.")
        self.assertEqual(T.RECUES[-1]["model"], "qwen3.8:27b", "the message went to the model that is installed")
        self.assertEqual(p.erreurs, [])

    def test_04_with_no_model_at_all_the_chat_says_so_and_the_models_screen_is_one_click_away(self):
        """A machine whose engine runs but holds no model: the chat does not look ready. It says there is no model and leads to the Models screen;
        and with the engine stopped it says the engine is stopped (it used to say that no model was installed, which was not the cause)."""
        p = self.page
        self.with_models([], "qwen3:8b")
        self.open("#/chat")
        p.attendre("!!document.querySelector('.thread-area .banner')")
        self.assertIn("Aucun modèle", self.text(".thread-area .banner"))
        self.assertEqual(
            p.evaluer("document.querySelector('.thread-area .banner a')?.getAttribute('href')"), "#/models"
        )
        self.click_text(".thread-area .banner", "Aller aux modèles", tag="a")
        p.attendre("location.hash.startsWith('#/models') && !!document.querySelector('.models .engine')")
        self.assertEqual(
            p.evaluer("location.hash"),
            "#/models/recommended",
            "with nothing installed, the Models screen opens on what to download",
        )
        # the engine stops: the selector names the cause
        real, auto = T.A.OLLAMA, T.A.AUTO_START
        T.A.OLLAMA, T.A.AUTO_START = "http://127.0.0.1:9", False
        self.addCleanup(lambda: (setattr(T.A, "OLLAMA", real), setattr(T.A, "AUTO_START", auto)))
        self.open("#/chat")
        p.attendre(
            "!!document.querySelector('.thread-area .banner') && document.querySelector('.thread-area .banner').innerText.includes('ne tourne pas')"
        )
        self.assertNotIn("Aucun modèle installé", self.text(".pick-model"))
        p.attendre("document.querySelector('.pick-model').innerText.includes('arrêt')")  # once the list was read
        self.assertEqual(p.erreurs, [])

    def test_05_an_answer_is_stopped_asked_again_and_the_message_edited(self):
        """A person asks, sees the answer coming, stops it, and the server really stops (no turn left running, what was written is kept);
        then asks again with « Answer again », and finally edits the first message: the conversation goes on from the edit and what followed
        it is gone, in the page and in the stored conversation."""
        p = self.page
        self.new_conversation()
        T.SCENARIO[:] = [[{"content": "Voici le début"}, {"attendre": 6}, {"content": " et la fin."}]]
        self.write("Raconte une histoire")
        p.evaluer("document.querySelector('.composer button[type=submit]').click()")
        p.attendre("(document.querySelector('.thread')?.innerText ?? '').includes('Voici le début')")
        p.attendre("!!document.querySelector('.composer .stop')")
        self.press("document.querySelector('.composer .stop')")
        self.finished_turn()
        identifier = self.conversation_id()
        self.eventually(lambda: identifier not in T.A.ACTIVE_TURNS, "the server stopped the turn")
        text = self.text(".thread")
        self.assertNotIn("et la fin.", text)
        stored = T.A.conv_read(identifier)["messages"]
        self.assertEqual(
            [(m["role"], m["content"]) for m in stored],
            [("user", "Raconte une histoire"), ("assistant", "Voici le début")],
            "what was written before the stop is kept, not lost",
        )
        # asked again
        T.SCENARIO[:] = [[{"content": "Une autre histoire."}]]
        p.evaluer("document.querySelector('.thread .regenerate')?.click()")
        p.attendre("(document.querySelector('.thread')?.innerText ?? '').includes('Une autre histoire.')", 20)
        self.finished_turn()
        text = self.text(".thread")
        self.assertNotIn("Voici le début", text, "the new answer replaces the stopped one")
        self.assertEqual(text.count("Raconte une histoire"), 1, "the request is not repeated")
        self.assertEqual([m["role"] for m in T.A.conv_read(identifier)["messages"]], ["user", "assistant"])
        # edit the first message: the answer that followed is gone, the conversation goes on from the edit
        p.evaluer("document.querySelector('.thread .mine .edit').click()")
        p.attendre("!!document.querySelector('.editing')")
        self.assertEqual(p.evaluer("document.querySelector('#message').value"), "Raconte une histoire")
        self.say("Raconte une blague", "Pourquoi les plongeurs plongent-ils en arrière ?")
        text = self.text(".thread")
        self.assertIn("Raconte une blague", text)
        self.assertNotIn("Raconte une histoire", text)
        self.assertNotIn("Une autre histoire.", text, "what followed the edited message is gone")
        self.assertEqual(
            [(m["role"], m["content"]) for m in T.A.conv_read(identifier)["messages"]],
            [("user", "Raconte une blague"), ("assistant", "Pourquoi les plongeurs plongent-ils en arrière ?")],
        )
        self.assertEqual(p.erreurs, [])

    def test_06_a_developer_picks_a_project_refuses_then_accepts_a_change_undoes_it_and_allows_a_command_for_good(self):
        """A developer adds a working folder and makes it the current one. Lutin proposes a change to a file: the first time it is refused (the file
        is untouched), the second time it is accepted, the page lists the change and puts the file back. A command is allowed « always » from the
        card: the Settings list the rule, the same command is no longer asked, and removing the rule in the Settings brings the question back."""
        from lutin import approval_rules

        p = self.page
        folder = Path(tempfile.mkdtemp(prefix="lutin-story-project-"))
        self.addCleanup(shutil.rmtree, folder, True)
        notes = folder / "notes.txt"
        notes.write_text("version 1\n", encoding="utf-8")
        root = T.A.ROOT
        self.addCleanup(lambda: T.A.set_root(root))
        self.addCleanup(lambda: approval_rules._path().unlink(missing_ok=True))
        self.addCleanup(approval_rules._CHAT.clear)
        # the folder is added and used from the Projects screen
        self.open("#/projects/add")
        p.attendre("!!document.querySelector('#project-path')")
        self.fill("#project-path", str(folder))
        self.fill("#project-name", "Mon projet")
        p.evaluer("document.querySelector('.projects .add').requestSubmit()")
        p.attendre("[...document.querySelectorAll('.projects .card strong')].some(e => e.innerText === 'Mon projet')")
        p.attendre("document.querySelector('#project-title')?.innerText === 'Mon projet'")
        p.evaluer("document.querySelector('.project .actions .button.primary').click()")
        p.attendre("document.querySelector('.projects .card.current strong').innerText === 'Mon projet'")
        self.assertEqual(
            Path(T.A.ROOT).resolve(), folder.resolve(), "the folder of the next conversations is the chosen one"
        )
        # a change is proposed: refused first
        self.new_conversation()
        change = T.appel_outil("modifier", chemin="notes.txt", ancien="version 1", nouveau="version 2")
        T.SCENARIO[:] = [[change], [{"content": "Laissé tel quel."}]]
        self.write("Passe la note en version 2")
        p.evaluer("document.querySelector('.composer button[type=submit]').click()")
        p.attendre("!!document.querySelector('.card .button.danger')")
        card = self.text(".card")
        self.assertIn("notes.txt", card, "the card names the file")
        self.assertIn("version 2", card, "and shows the change")
        p.evaluer("document.querySelector('.card .button.danger').click()")
        p.attendre("(document.querySelector('.thread')?.innerText ?? '').includes('Laissé tel quel.')")
        self.finished_turn()
        self.assertEqual(notes.read_text(encoding="utf-8"), "version 1\n", "refused: the file is untouched")
        self.assertFalse(self.has(".changes"), "nothing changed, nothing to undo")
        # accepted the second time
        T.SCENARIO[:] = [[change], [{"content": "Fait."}]]
        self.say("Réessaie")
        p.attendre("!!document.querySelector('.card .button.primary')")
        p.evaluer("document.querySelector('.card .button.primary').click()")
        p.attendre("(document.querySelector('.thread')?.innerText ?? '').includes('Fait.')")
        self.finished_turn()
        self.assertEqual(notes.read_text(encoding="utf-8"), "version 2\n")
        W.Chat.wait_for_changes_region(self)
        # the change is undone from the page
        p.evaluer("[...document.querySelectorAll('.changes button')].find(b => b.innerText === 'Voir').click()")
        p.attendre("!!document.querySelector('.changes .files > li')")
        self.click_text(".changes", "Défaire")
        self.click_text(".changes .confirm", "Oui, remettre comme avant")
        p.attendre("document.querySelector('.changes .notice')?.innerText.includes('remis')")
        self.assertEqual(notes.read_text(encoding="utf-8"), "version 1\n", "the file is back as it was")
        # a command is allowed for good from the card
        T.SCENARIO[:] = [[T.appel_outil("executer", commande="hostname")], [{"content": "Premier nom."}]]
        self.say("Quel est le nom de la machine ?")
        p.attendre("!!document.querySelector('.card .button.danger')")
        self.click_text(".card", "Toujours autoriser cette commande")
        p.attendre("(document.querySelector('.thread')?.innerText ?? '').includes('Premier nom.')", 40)
        self.finished_turn()
        self.assertEqual([r["command"] for r in approval_rules.user_rules()], [approval_rules.normalise("hostname")])
        # the Settings show the rule
        self.go("#/settings/safety")
        p.attendre("[...document.querySelectorAll('.rules .list code')].some(c => c.innerText.includes('hostname'))")
        # and with the rule, the same command runs without a question
        self.go("#/chat")
        T.SCENARIO[:] = [[T.appel_outil("executer", commande="hostname")], [{"content": "Second nom."}]]
        self.say("Encore le nom", None)
        p.attendre("(document.querySelector('.thread')?.innerText ?? '').includes('Second nom.')", 40)
        self.assertFalse(self.has(".card .button.danger"), "an allowed command is not asked again")
        self.finished_turn()
        # removing the rule in the Settings brings the question back
        self.go("#/settings/safety")
        p.attendre("[...document.querySelectorAll('.rules .list code')].some(c => c.innerText.includes('hostname'))")
        p.evaluer("document.querySelector('.rules .list .button').click()")
        p.attendre("!!document.querySelector('.rules .list .button.danger')")  # removing asks once more
        self.assertTrue(
            p.evaluer(
                "[...document.querySelectorAll('.rules .list code')].some(c => c.innerText.includes('hostname'))"
            ),
            "nothing is removed before the confirmation",
        )
        p.evaluer("document.querySelector('.rules .list .button.danger').click()")
        p.attendre("![...document.querySelectorAll('.rules .list code')].some(c => c.innerText.includes('hostname'))")
        self.go("#/chat")
        T.SCENARIO[:] = [[T.appel_outil("executer", commande="hostname")], [{"content": "Troisième nom."}]]
        self.say("Et encore", None)
        p.attendre("!!document.querySelector('.card .button.danger')")
        p.evaluer("document.querySelector('.card .button.danger').click()")
        p.attendre("(document.querySelector('.thread')?.innerText ?? '').includes('Troisième nom.')", 40)
        self.assertEqual(p.erreurs, [])

    def use_folder(self, folder, name):
        """The person adds a working folder on the Projects screen and makes it the current one (the folder of the next conversations)."""
        p = self.page
        self.go("#/projects/add")
        p.attendre("!!document.querySelector('#project-path')")
        self.fill("#project-path", str(folder))
        self.fill("#project-name", name)
        p.evaluer("document.querySelector('.projects .add').requestSubmit()")
        p.attendre("[...document.querySelectorAll('.projects .card strong')].some(e => e.innerText === %s)" % js(name))
        p.attendre("document.querySelector('#project-title')?.innerText === %s" % js(name))
        p.evaluer("document.querySelector('.project .actions .button.primary').click()")
        p.attendre("document.querySelector('.projects .card.current strong').innerText === %s" % js(name))
        self.assertEqual(Path(T.A.ROOT).resolve(), Path(folder).resolve())

    def system_text(self):
        """What the engine received as the instructions of the last request."""
        return chr(10).join(str(m.get("content")) for m in T.RECUES[-1]["messages"] if m.get("role") == "system")

    def test_06b_the_conversation_goes_back_to_before_a_request_and_the_file_with_it(self):
        """Lutin changes a file. « Go back to here » under the request says which file comes back, puts it back, takes the request out of the
        conversation and leaves it in the field; the conversation as it was stays in the list."""
        p = self.page
        folder = Path(tempfile.mkdtemp(prefix="lutin-story-rewind-"))
        self.addCleanup(shutil.rmtree, folder, True)
        notes = folder / "notes.txt"
        notes.write_text("version 1\n", encoding="utf-8")
        root = T.A.ROOT
        self.addCleanup(lambda: T.A.set_root(root))
        self.configuration.write_text(json.dumps({"emplacements": {"travail": str(folder)}}), encoding="utf-8")
        T.A.set_root(folder)
        self.new_conversation()
        self.say("Bonjour", "Salut.")
        change = T.appel_outil("modifier", chemin="notes.txt", ancien="version 1", nouveau="version 2")
        T.SCENARIO[:] = [[change], [{"content": "Fait."}]]
        self.say("Passe la note en version 2")
        p.attendre("!!document.querySelector('.card .button.primary')")
        p.evaluer("document.querySelector('.card .button.primary').click()")
        p.attendre("(document.querySelector('.thread')?.innerText ?? '').includes('Fait.')")
        self.finished_turn()
        self.assertEqual(notes.read_text(encoding="utf-8"), "version 2\n")
        p.attendre("document.querySelectorAll('.thread .rewind').length === 2")
        p.evaluer("[...document.querySelectorAll('.thread .rewind')].at(-1).click()")
        p.attendre("!!document.querySelector('.ask .with-files')")
        self.assertIn("notes.txt", self.text(".ask"), "the dialog names the file")
        W.Chat.picture(self, "rewind")
        self.assertEqual(notes.read_text(encoding="utf-8"), "version 2\n", "nothing moves before the confirmation")
        if W.AXE.is_file():
            self.axe("on the dialog that goes back")
        self.click_text(".ask", "Revenir ici")
        p.attendre("!document.querySelector('.ask')")
        p.attendre("!(document.querySelector('.thread')?.innerText ?? '').includes('Fait.')")
        self.assertIn("Salut.", self.text(".thread"), "what came before stays")
        self.assertEqual(notes.read_text(encoding="utf-8"), "version 1\n", "the file came back with it")
        p.attendre("document.querySelector('#message').value === 'Passe la note en version 2'")
        self.assertEqual(len(T.A.conv_list()), 2, "the conversation as it was is kept")
        self.assertEqual(p.erreurs, [])

    def test_07_a_fact_is_remembered_shown_corrected_used_in_the_next_conversation_and_forgotten(self):
        """The model keeps a note about the person. It is listed in the Settings (knowledge), the person corrects its words, the next conversation
        sends the corrected note to the model, and forgetting it takes it out of what the model is given. The person never typed it in a form."""
        from lutin import memory_store

        p = self.page
        self.addCleanup(
            lambda: [
                memory_store.purge(m["id"])
                for st in ("active", "deleted")
                for m in memory_store.listing("user", status=st)
            ]
        )
        self.new_conversation()
        T.SCENARIO[:] = [
            [T.appel_outil("memoriser", note="Marie préfère les réponses courtes")],
            [{"content": "noté."}],
        ]
        self.say("Retiens que je préfère les réponses courtes")
        p.attendre("(document.querySelector('.thread')?.innerText ?? '').includes('noté.')", 30)
        self.finished_turn()
        self.assertEqual(
            [m["text"] for m in memory_store.listing("user")],
            [],
            "what the model learns waits for the person: nothing is kept yet",
        )
        # the chat says that a note waits, and where to decide (the model's own card only says « memoriser »)
        p.attendre("!!document.querySelector('.memory-waiting')")
        self.assertEqual(
            p.evaluer("document.querySelector('.memory-waiting a').getAttribute('href')"),
            "#/memory/waiting",
        )
        self.click_text(".memory-waiting", "Les voir", tag="a")
        p.attendre("document.querySelectorAll('.proposals .items > li').length === 1")
        self.press(
            "[...document.querySelectorAll('.proposals .items > li button')].find(b => b.innerText === 'Accepter')"
        )
        p.attendre("document.querySelectorAll('.proposals .items > li').length === 0")
        self.go("#/memory/memories")
        p.attendre(
            "[...document.querySelectorAll('.memory-centre .memories > li')].some(li => li.innerText.includes('réponses courtes'))"
        )
        row_text = p.evaluer(
            "[...document.querySelectorAll('.memory-centre .memories > li')].find(li => li.innerText.includes('réponses courtes')).innerText"
        )
        self.assertTrue(
            p.evaluer(
                "!![...document.querySelectorAll('.memory-centre .memories > li')].find(li => li.innerText.includes('réponses courtes')).querySelector('.owner.project')"
            ),
            "a note of the project says it belongs to the project: " + row_text,
        )
        # corrected from the page
        row = "[...document.querySelectorAll('.memory-centre .memories > li')].find(li => li.innerText.includes('réponses courtes'))"
        self.press("[..." + row + ".querySelectorAll('button')].find(b => b.innerText === 'Modifier')")
        p.attendre("!!document.querySelector('input[id^=mcentre-edit-]')")
        self.fill("input[id^=mcentre-edit-]", "Marie préfère les réponses courtes et en français")
        p.evaluer("document.querySelector('input[id^=mcentre-edit-]').closest('form').requestSubmit()")
        p.attendre("document.querySelector('.memory-centre .memories')?.innerText.includes('et en français')")
        # the next conversation is given the corrected note
        self.new_conversation()
        self.say("Bonjour", "Bonjour Marie.")
        given = self.system_text()
        self.assertIn("et en français", given, "the corrected note reaches the model")
        self.assertNotIn("courtes" + chr(10), given + chr(10), "not the old wording")
        # forgotten: the model is no longer given it
        self.go("#/memory")
        p.attendre("document.querySelector('.memory-centre .memories')?.innerText.includes('et en français')")
        row = "[...document.querySelectorAll('.memory-centre .memories > li')].find(li => li.innerText.includes('et en français'))"
        self.press("[..." + row + ".querySelectorAll('button')].find(b => b.innerText === 'Oublier')")
        p.attendre("!(document.querySelector('.memory-centre .memories')?.innerText ?? '').includes('et en français')")
        self.new_conversation()
        self.say("Et maintenant ?", "Je ne sais rien de toi.")
        self.assertNotIn("réponses courtes", self.system_text(), "a forgotten note is not given to the model")
        self.assertEqual(p.erreurs, [])

    def palette(self, typed):
        """Open the Ctrl+K palette, type, and return the labels it proposes."""
        p = self.page
        p.evaluer("document.dispatchEvent(new KeyboardEvent('keydown', {key: 'k', ctrlKey: true, bubbles: true}))")
        p.attendre("document.activeElement?.id === 'palette-box'")
        self.fill("#palette-box", typed)
        p.attendre("document.querySelectorAll('#palette-list [role=option]').length >= 0")
        return p.evaluer("[...document.querySelectorAll('#palette-list [role=option]')].map(e => e.innerText)")

    def test_10_every_link_of_the_navigation_the_tabs_the_palette_and_the_back_button_agree_with_the_address(self):
        """A person moves around with the mouse, the keyboard and the browser: each navigation link, each tab of Agents, Models and Settings
        and each palette entry leads to the page its address names, the marked link is the one shown, the Back button retraces the visit, and
        a deep link opens the right tab. Every tab of the three screens can be reached from the palette."""
        p = self.page
        self.open("#/chat")
        visited = []
        for area, label in (
            ("map", "Carte"),
            ("projects", "Projets"),
            ("memory", "Mémoire"),
            ("agents", "Agents"),
            ("automations", "Automatisations"),
            ("models", "Modèles"),
            ("machines", "Machines"),
            ("extensions", "Extensions"),
            ("settings", "Réglages"),
            ("chat", "Conversations"),
        ):
            self.click_text("nav", label, tag="a")
            p.attendre(
                "document.querySelector('nav a[aria-current=page]')?.getAttribute('href').startsWith('#/%s')" % area
            )
            self.assertTrue(p.evaluer("location.hash").startswith("#/" + area))
            visited.append(area)
        # the experts' sections of Settings (Diagnostic, Avancé) are offered only in « Mode avancé »: off (the default), the menu
        # leaves them out; the person ticks the mode, as a person who wants them does, and every tab is then within reach
        p.evaluer("location.hash = '#/settings/general'")
        p.attendre("!!document.querySelector('#setting-advanced')")
        for expert in ("diagnostics", "advanced"):
            self.assertFalse(
                p.evaluer("!!document.querySelector('main .sections a[href=\"#/settings/%s\"]')" % expert),
                "not offered before « Mode avancé »: " + expert,
            )
        self.press("document.querySelector('#setting-advanced')")
        p.attendre("!!document.querySelector('main .sections a[href=\"#/settings/diagnostics\"]')")
        # the tabs of each screen: the click changes the address and marks the tab
        for area, tabs in (
            (
                "agents",
                ["Objectifs", "Missions", "Équipe", "Travail de fond", "En cours"],
            ),
            ("automations", ["Tâches planifiées", "Recettes", "Notifications", "Vue d'ensemble"]),
            ("extensions", ["Extensions", "Skills", "Connecteurs", "Prompts enregistrés", "Boutique"]),
            (
                "memory",
                [
                    "À valider",
                    "Consignes",
                    "Documents et recherche",
                    "Vérifier et transférer",
                    "Apprentissage",
                    "Mémoires",
                ],
            ),
            (
                "machines",
                [
                    "Mémoire et limites",
                    "Machines appairées",
                    "Prêter cette machine",
                    "Appareils et accès",
                    "API",
                    "État et santé",
                ],
            ),
            ("models", ["Recommandés pour toi", "Rechercher", "Mesures", "Moteurs", "Installés"]),
            (
                "settings",
                ["Sécurité", "Recherche web", "Outils", "Diagnostic", "Données", "Avancé", "Général"],
            ),
        ):
            p.evaluer("document.querySelector('nav.rail a[href=\"#/%s\"]').click()" % area)
            p.attendre("!!document.querySelector('main .%s .sections, main .%s-screen .sections')" % (area, area))
            for tab in tabs:
                self.click_text("main .sections", tab, tag="a", exact=True)
                p.attendre("document.querySelector('main .sections a[aria-current=page]')?.innerText === %s" % js(tab))
                href = p.evaluer("document.querySelector('main .sections a[aria-current=page]').getAttribute('href')")
                self.assertEqual(p.evaluer("location.hash"), href, "the address names the tab shown: " + tab)
                self.assertEqual(
                    p.evaluer("document.querySelector('nav a[aria-current=page]').getAttribute('href')"), "#/" + area
                )
        self.assertEqual(p.erreurs, [])
        # the Back button retraces the tabs
        p.evaluer("history.back()")
        p.attendre("document.querySelector('main .sections a[aria-current=page]')?.innerText === 'Avancé'")
        # a deep link opens the right tab
        self.open("#/agents/goals")
        p.attendre("!!document.querySelector('.goals')")
        self.assertEqual(self.text("main .sections a[aria-current=page]"), "Objectifs")
        # every tab of the three screens can be reached from the palette (it used to leave out « At work » and the whole Models screen)
        for typed, expected in (
            ("En cours", "#/agents/overview"),
            ("Mesures", "#/models/measures"),
            ("Moteurs", "#/models/engines"),
            ("Machines", "#/machines"),
            ("Installés", "#/models/installed"),
            ("Recommandés", "#/models/recommended"),
            ("Rechercher", "#/models/search"),
        ):
            labels = self.palette(typed)
            self.assertTrue(labels, "the palette knows « %s »" % typed)
            p.evaluer(
                "document.querySelector('#palette-box').dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter', bubbles: true}))"
            )
            p.attendre("location.hash === %s" % js(expected))
        # « New conversation » from the palette inside a conversation gives an empty page
        self.new_conversation()
        self.say("Test de palette", "Réponse de palette.")
        self.palette("Nouvelle")
        p.evaluer(
            "document.querySelector('#palette-box').dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter', bubbles: true}))"
        )
        p.attendre("!!document.querySelector('.welcome')")
        self.assertEqual(p.evaluer("location.hash"), "#/chat")
        self.assertEqual(p.erreurs, [])

    def test_11_the_language_is_changed_in_the_middle_of_a_conversation_and_every_screen_follows(self):
        """A person chats in French, switches to English in the Settings (the page loads again) and goes back to the chat: the conversation is
        where they left it, the interface and the texts the server writes are in English, the conversation itself (what was said) is untouched, and
        the choice is kept in the configuration file. Then back to French."""
        p = self.page
        self.addCleanup(lambda: os.environ.__setitem__("LUTIN_LANGUE", "fr"))
        self.new_conversation()
        self.say("Bonjour Lutin", "Bonjour, comment puis-je aider ?")
        conversation = self.conversation_id()
        # the tests fix the language by LUTIN_LANGUE; a real person has only the choice kept in the configuration
        del os.environ["LUTIN_LANGUE"]
        self.click_text("nav", "Réglages", tag="a")
        p.attendre("!!document.querySelector('.language input[value=en]')")
        p.evaluer("document.querySelector('.language input[value=en]').click()")
        p.attendre("document.documentElement.lang === 'en' && !!document.querySelector('nav')")
        self.assertEqual(
            json.loads(self.configuration.read_text(encoding="utf-8")).get("langue"), "en", "the choice is kept"
        )
        self.assertEqual(p.evaluer("location.hash"), "#/settings", "the page loads again where it was")
        self.click_text("nav", "Conversations", tag="a")
        p.attendre(
            "location.hash === '#/chat/%s' && (document.querySelector('.thread')?.innerText ?? '').includes('Bonjour Lutin')"
            % conversation
        )
        shown = self.text(".thread")
        self.assertIn("Bonjour Lutin", shown, "what was said is not translated")
        self.assertIn("Copy", shown, "the buttons of the interface are in English")
        self.assertIn("Search the conversations", self.text(".list"))
        # a text written by the server is in English too: an unknown conversation, a refused choice
        self.assertEqual(T.appel("GET", "/language")["language"], "en")
        # the other screens
        for address, expected in (
            ("#/agents/goals", "Goals"),
            ("#/models", "Models"),
            ("#/projects", "Projects"),
            ("#/settings/safety", "Security at a glance"),
        ):
            self.go(address)
            p.attendre("document.querySelector('main').innerText.includes(%s)" % js(expected))
        self.assertEqual(p.erreurs, [])
        # and back to French
        self.go("#/settings")
        p.attendre("!!document.querySelector('.language input[value=fr]')")
        p.evaluer("document.querySelector('.language input[value=fr]').click()")
        p.attendre("document.documentElement.lang === 'fr' && !!document.querySelector('nav')")
        self.click_text("nav", "Conversations", tag="a")
        p.attendre(
            "location.hash === '#/chat/%s' && (document.querySelector('.thread')?.innerText ?? '').includes('Bonjour Lutin')"
            % conversation
        )
        self.assertIn("Répondre de nouveau", self.text(".thread"))

    def test_08_a_skill_is_written_and_a_project_command_is_run_from_the_chat(self):
        """A person who works on a folder writes a skill in the Settings: the next conversation lists it for the model; a command of the folder
        (/resume, a file of .claude/commands) is suggested while typing, runs as the message it stands for, and the model receives that text.
        Deleting the skill takes it out of what the model is given."""
        p = self.page
        folder = Path(tempfile.mkdtemp(prefix="lutin-story-skills-"))
        self.addCleanup(shutil.rmtree, folder, True)
        (folder / ".claude" / "commands").mkdir(parents=True)
        (folder / ".claude" / "commands" / "resume.md").write_text(
            "---"
            + chr(10)
            + "description: Résume un sujet"
            + chr(10)
            + "---"
            + chr(10)
            + "Résume $ARGUMENTS en trois lignes.",
            encoding="utf-8",
        )
        root = T.A.ROOT
        self.addCleanup(lambda: T.A.set_root(root))
        self.use_folder(folder, "Dossier des skills")
        # the skill is written from Extensions
        self.go("#/extensions/skills")
        p.attendre("!!document.querySelector('#skill-name')")
        self.fill("#skill-name", "cuisine.md")
        self.fill("#skill-text", "# Cuisine" + chr(10) + "À lire quand je parle de cuisine." + chr(10) + "Sel d abord.")
        p.evaluer("document.querySelector('.skills .add').requestSubmit()")
        p.attendre("[...document.querySelectorAll('.skills .item strong')].some(e => e.innerText === 'Cuisine')")
        self.assertTrue((folder / "skills" / "cuisine.md").is_file(), "the sheet is in the folder of the project")
        # the command is suggested, then run
        self.new_conversation()
        self.fill("#message", "/res")
        p.attendre("[...document.querySelectorAll('.slash li')].some(li => li.innerText.includes('/resume'))")
        T.SCENARIO[:] = [[{"content": "Trois lignes."}]]
        self.fill("#message", "/resume le rapport annuel")
        p.evaluer(
            "document.querySelector('#message').dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter', bubbles: true}))"
        )
        p.attendre("(document.querySelector('.thread')?.innerText ?? '').includes('Trois lignes.')", 20)
        self.finished_turn()
        last_user = [m for m in T.RECUES[-1]["messages"] if m["role"] == "user"][-1]["content"]
        self.assertEqual(
            last_user, "Résume le rapport annuel en trois lignes.", "the model receives the text the command stands for"
        )
        self.assertIn(
            "- skills/cuisine.md : Cuisine", self.system_text(), "the skill is listed for the model, with its title"
        )
        # deleting the skill takes it away
        self.go("#/extensions/skills")
        p.attendre("[...document.querySelectorAll('.skills .item strong')].some(e => e.innerText === 'Cuisine')")
        self.click_text(".skills .item", "Supprimer")
        p.attendre("!!document.querySelector('.skills .confirm')")
        p.evaluer("document.querySelector('.skills .confirm .danger').click()")
        p.attendre("!!document.querySelector('.skills-empty')")
        self.new_conversation()
        self.say("Bonjour", "Bonjour.")
        self.assertNotIn(
            "- skills/cuisine.md",
            self.system_text(),
            "a deleted skill is no longer listed (the project map may be a few minutes late)",
        )
        self.assertEqual(p.erreurs, [])

    def test_09_a_scheduled_task_is_created_run_and_its_result_is_found_in_the_chat(self):
        """An expert automates a request: the task is created on the Automations screen, run at once, and what it did is where the person looks next: the
        task says when it ran and how it ended, the overview counts it, and its conversation is in the Chat list with the answer in it."""
        from lutin import scheduled_tasks

        p = self.page
        self.addCleanup(lambda: [scheduled_tasks.remove(task["id"]) for task in scheduled_tasks.read()])
        self.go("#/automations/tasks")
        p.attendre("!!document.querySelector('#task-name')")
        self.fill("#task-name", "Notes du matin")
        self.fill("#task-request", "Résume mes notes")
        self.fill("#task-time", "07:45")
        p.evaluer("document.querySelector('.add').requestSubmit()")
        p.attendre("!!document.querySelector('.automations .tasks .card')")
        T.SCENARIO[:] = [[{"content": "Voici le résumé de tes notes."}]]
        self.click_text(".automations .tasks .card", "Lancer maintenant")
        self.eventually(
            lambda: scheduled_tasks.read()[0].get("derniere_etat") not in (None, "", "en_cours"), "the task ran", 40
        )
        task = scheduled_tasks.read()[0]
        self.assertEqual(task["derniere_erreur"], "")
        p.attendre("document.querySelector('.automations .tasks .card .badge')?.innerText === 'terminée'", 20)
        # the overview names the task and its last run
        self.go("#/agents/overview")
        p.attendre("document.querySelector('main').innerText.includes('dernier passage')")
        self.assertIn("Notes du matin", self.text("main"))
        # the conversation of the task is in the Chat list and holds the answer
        self.go("#/chat")
        p.attendre(
            "[...document.querySelectorAll('.list .entry .title')].some(e => e.innerText.includes('Notes du matin'))"
        )
        p.evaluer(
            "[...document.querySelectorAll('.list .entry')].find(e => e.innerText.includes('Notes du matin')).click()"
        )
        p.attendre("(document.querySelector('.thread')?.innerText ?? '').includes('Voici le résumé de tes notes.')", 20)
        self.assertEqual(p.evaluer("location.hash"), "#/chat/" + task["derniere_conv"])
        self.assertIn("Résume mes notes", self.text(".thread"), "the request of the task is the first message")
        # « See the result » of the task card leads to the same conversation
        self.go("#/automations/tasks")
        p.attendre("!!document.querySelector('.automations .tasks .card')")
        self.click_text(".automations .tasks .card", "Voir le résultat", tag="a")
        p.attendre("location.hash === '#/chat/%s'" % task["derniere_conv"])
        p.attendre("(document.querySelector('.thread')?.innerText ?? '').includes('Voici le résumé de tes notes.')", 20)
        self.assertEqual(p.erreurs, [])

    def test_12_a_read_only_device_follows_the_conversation_and_is_offered_nothing_it_cannot_do(self):
        """A phone paired without the write right follows a conversation: it reads the answer, and nothing on the page invites a change that the
        server would refuse (no composer, no rename, pin, delete, edit or retry), with the reason said where the composer would be."""
        from unittest import mock

        p = self.page
        c = T.A.conv_new()
        c["titre"] = "Lecture seule"
        c["messages"] = [{"role": "user", "content": "Question"}, {"role": "assistant", "content": "Réponse"}]
        T.A.conv_write(c)
        self.addCleanup(lambda: T.A.conv_delete(c["id"]))
        patch = mock.patch.object(T.A.Handler, "_read_only_device", lambda handler: True)
        patch.start()
        try:
            self.open("#/chat/" + c["id"])
            p.attendre("!!document.querySelector('.dock .read-only')")
            self.press("document.querySelector('.dock .read-only summary')")
            self.assertIn("Appareils", self.text(".dock"), "the way to get the right to write is one click away")
            p.attendre(
                "(document.querySelector('.thread')?.innerText ?? '').includes('Réponse')"
            )  # read from the server after the dock
            self.assertIn("Réponse", self.text(".thread"), "the answer is readable")
            self.assertFalse(self.has("#message"), "no composer")
            offered = p.evaluer(
                "[...document.querySelectorAll('.list button, header button, .thread button')].map(b => (b.className + ' ' + b.innerText).toLowerCase()).join('|')"
            )
            for write in (
                "rename-button",
                "pin-button",
                "supprimer",
                "modifier ce message",
                "répondre de nouveau",
                "nouvelle conversation",
            ):
                self.assertNotIn(write, offered, "a read-only device is not offered: " + write)
        finally:
            patch.stop()
        self.open("#/chat")
        self.assertEqual(p.erreurs, [])

    def test_13_a_read_only_device_is_told_on_every_screen_and_a_refused_change_says_why(self):
        """The Chat says a device paired without the write right only reads; the other screens say it too, once and up front, and a change the
        server refuses reads as that reason, not as a failure of the screen."""
        from unittest import mock

        from lutin import approval_rules

        p = self.page
        self.addCleanup(lambda: approval_rules._path().unlink(missing_ok=True))
        notes = "document.querySelectorAll('.read-only-note').length"
        patch = mock.patch.object(T.A.Handler, "_read_only_device", lambda handler: True)
        patch.start()
        try:
            self.open("#/settings/safety")
            p.attendre("!!document.querySelector('#rule-command') && %s > 0" % notes)
            for area in ("agents", "projects", "models", "settings/safety"):
                self.go("#/" + area)
                p.attendre(
                    "document.querySelector('main').innerText.length > 0 && location.hash === %s" % js("#/" + area)
                )
                self.assertEqual(p.evaluer(notes), 1, "said once on " + area)
                self.assertIn("ne fait que lire", self.text(".read-only-note"))
            p.evaluer("document.querySelector('.read-only-note summary').click()")
            self.assertIn("Machines › Appareils et accès", self.text(".read-only-note"))
            # a change the server refuses: the page says why, in words
            p.attendre("!!document.querySelector('#rule-command')")
            self.fill("#rule-command", "npm publish *")
            p.evaluer("document.querySelector('.rules .add').requestSubmit()")
            p.attendre("!!document.querySelector('.rules .problem')")
            problem = self.text(".rules .problem")
            self.assertIn("ne fait que lire", problem)
            self.assertIn("Refusé", problem)
            self.assertEqual(approval_rules.user_rules(), [], "and nothing was written")
            if W.AXE.is_file():
                self.axe("on a screen with the note of a device that only reads")
            # the Chat says it where its composer would be: one note, not two
            self.go("#/chat")
            p.attendre("!!document.querySelector('.dock .read-only')")
            self.assertEqual(p.evaluer("document.querySelectorAll('.read-only').length"), 1)
        finally:
            patch.stop()
        # a device that writes is told nothing
        self.open("#/settings/safety")
        p.attendre("!!document.querySelector('#rule-command')")
        self.assertEqual(p.evaluer(notes), 0)
        self.assertEqual(p.erreurs, [])


if __name__ == "__main__":
    unittest.main()
