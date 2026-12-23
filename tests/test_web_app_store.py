"""The store of the Agents screen (skills and connectors), in a real Chrome, against a real server, a fake GitHub and the fake engine of tests/test_engine.py.

What is fixed here: the picks are listed without any network, a theme is a search made only when it is clicked, looking at a skill opens the same review as the Settings (a
second press copies, the copy waits in quarantine), the connectors can be filtered by category and by words, the popular ones come first, and neither side overflows a phone.
Skipped without a build of the interface (frontend/: npm ci, npm run build) or without a browser (variable CHROME to name one)."""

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
from fake_github import SKILL, FauxGithub, depot_type

import cdp  # noqa: E402
from lutin import core as _m  # noqa: E402
from lutin import mcp  # noqa: E402
from lutin import third_party_skills as skills  # noqa: E402
from lutin import web_app  # noqa: E402
from test_web_app_chat import AXE, CHROME, WATCH  # noqa: E402  # the browser lookup and the policy watcher of the Chat page test


def js(value):
    return json.dumps(value)


class StorePage(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not web_app.built():
            raise unittest.SkipTest("no build of the interface in this copy (frontend/: npm ci, npm run build)")
        if not CHROME:
            raise unittest.SkipTest("no browser found (variable CHROME to name one)")
        depots = {repo: {"README.md": "# nothing"} for repo, _name in skills.DEFAULT_SOURCES}
        depots["anthropics/skills"] = depot_type()
        cls.github = FauxGithub(depots)
        skills.CACHE.clear()
        patch = mock.patch.object(skills, "default_http", cls.github)
        patch.start()
        cls.addClassCleanup(patch.stop)
        cls.addClassCleanup(lambda: skills._sources_file().unlink(missing_ok=True))
        cls.folder = tempfile.mkdtemp(prefix="lutin-store-page-")
        cls.addClassCleanup(shutil.rmtree, cls.folder, True)
        root = T.A.ROOT
        cls.addClassCleanup(lambda: T.A.set_root(root))
        configuration = Path(tempfile.mkdtemp(prefix="lutin-store-page-config-"))
        cls.addClassCleanup(shutil.rmtree, configuration, True)
        (configuration / "config.json").write_bytes(
            json.dumps({"emplacements": {"travail": cls.folder}}).encode("utf-8")
        )
        environment = mock.patch.dict(os.environ, {"LUTIN_CONFIG": str(configuration / "config.json")})
        environment.start()
        cls.addClassCleanup(environment.stop)
        T.A.set_root(cls.folder)
        profile = tempfile.mkdtemp(prefix="lutin-chrome-")
        cls.addClassCleanup(shutil.rmtree, profile, True)
        cls.page = cdp.Page(CHROME, profile, "1280,1200")
        cls.addClassCleanup(cls.page.fermer)
        cls.page.commande("Page.addScriptToEvaluateOnNewDocument", source=WATCH)
        cls.page.aller(T.BASE + "/app/#/extensions/store")
        cls.page.attendre("!!document.querySelector('.skills')")

    def eventually(self, check, what, seconds=8):
        end = time.time() + seconds
        while time.time() < end:
            if check():
                return
            time.sleep(0.05)
        self.fail("never true within %s s: %s" % (seconds, what))

    def axe(self, where):
        if not AXE.is_file():
            return
        p = self.page
        if not p.evaluer("typeof axe === 'object'"):
            p.evaluer(AXE.read_text(encoding="utf-8"))
        found = json.loads(
            p.evaluer(
                "axe.run(document, {runOnly: {type: 'tag', values: ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa']}}).then(r => JSON.stringify(r.violations.map(v => ({id: v.id, help: v.help, nodes: v.nodes.slice(0, 3).map(n => n.target.join(' '))}))))"
            )
        )
        self.assertEqual(found, [], "accessibility violations %s: %s" % (where, json.dumps(found, ensure_ascii=False)))

    def picture(self, name):
        """A screenshot of the page into the folder named by LUTIN_SCREENSHOTS, when there is one (for the review of the pages by a person)."""
        folder = os.environ.get("LUTIN_SCREENSHOTS")
        if folder:
            Path(folder).mkdir(parents=True, exist_ok=True)
            data = self.page.commande("Page.captureScreenshot", format="png", captureBeyondViewport=True)["data"]
            (Path(folder) / (name + ".png")).write_bytes(base64.b64decode(data))

    def overflow(self):
        """How far the page is wider than the window, in pixels (0: nothing sticks out)."""
        return self.page.evaluer("document.documentElement.scrollWidth - document.documentElement.clientWidth")

    def button(self, scope, label):
        return (
            "[...document.querySelectorAll(%s + ' button, ' + %s + ' a.button')].find(b => b.innerText.trim() === %s && !b.disabled)"
            % (js(scope), js(scope), js(label))
        )

    def press(self, scope, label):
        self.page.attendre("!!(%s)" % self.button(scope, label))
        self.page.evaluer("(%s).click()" % self.button(scope, label))

    def test_1_the_picks_are_listed_without_the_network_and_a_theme_is_a_search_made_on_the_click(self):
        p = self.page
        self.assertEqual(
            p.evaluer("document.querySelector('nav a[aria-current=page]').getAttribute('href')"), "#/extensions"
        )
        p.attendre("document.querySelectorAll('.skills .cards .card').length >= 10")
        self.assertIn("pdf", p.evaluer("document.querySelector('.skills .cards .card').innerText"))
        self.assertEqual(self.github.appels, [], "listing the picks reads nothing from GitHub")
        self.assertEqual(
            p.evaluer("document.querySelector('.modes [aria-current=page]').innerText.split('\\n')[0]"), "Skills"
        )
        self.assertEqual(self.overflow(), 0)
        self.axe("on the skills of the store")
        self.use_sources()
        self.press(".skills .chips", "Documents et bureautique")
        p.attendre(
            "!!document.querySelector('.skills .group h3') && document.querySelectorAll('.skills .cards').length === 2"
        )
        self.assertTrue(self.github.appels, "the click on a theme is the request")
        found = p.evaluer(
            "[...document.querySelectorAll('.skills .cards')[0].querySelectorAll('.card strong')].map(e => e.innerText)"
        )
        self.assertEqual(sorted(found), ["docx", "pdf"], "the copy kept under .gemini is not another skill")
        self.assertTrue(
            p.evaluer(
                "document.querySelector('.skills .chip[aria-pressed=true]').innerText === 'Documents et bureautique'"
            )
        )
        self.axe("on the results of a theme")
        self.picture("store-skills")

    def test_2_looking_at_a_skill_opens_the_review_and_installing_goes_through_it(self):
        p = self.page
        pdf = Path(self.folder, ".claude", "skills", "pdf")
        p.aller(T.BASE + "/app/?again=2#/extensions/store")
        p.attendre("document.querySelectorAll('.skills .cards .card').length >= 10")
        self.use_sources()
        p.evaluer(
            "(() => { const box = document.querySelector('#store-sk-query'); box.value = 'pdf'; box.dispatchEvent(new Event('input', {bubbles: true})); document.querySelector('.skills form.search').requestSubmit(); })()"
        )
        p.attendre("document.querySelectorAll('.skills .cards').length === 2")
        p.evaluer(
            "[...document.querySelectorAll('.skills .cards')[0].querySelectorAll('.button')].find(b => b.innerText === 'Examiner et installer').click()"
        )
        p.attendre("!!document.querySelector('.skills .cardpanel')")
        self.assertIn(
            "Travailler avec des fichiers PDF", p.evaluer("document.querySelector('.skills .cardpanel').innerText")
        )
        self.assertFalse(pdf.exists(), "looking is not installing")
        self.axe("on the review of a skill in the store")
        self.press(".skills .cardpanel", "Installer")
        p.attendre("!!document.querySelector('.skills .cardpanel .warn')")
        self.assertFalse(pdf.exists(), "the first press only asks")
        self.press(".skills .cardpanel", "Oui, copier les fichiers")
        p.attendre("!!document.querySelector('.skills .done')")
        self.assertTrue((pdf / "SKILL.md").is_file() and (pdf / ".lutin-skill.json").is_file())
        text = p.evaluer("document.querySelector('.skills .done').innerText")
        self.assertIn("quarantaine", text)
        self.assertFalse(p.evaluer("!!document.querySelector('.skills .cardpanel')"), "the review closes once copied")
        shutil.rmtree(pdf, True)

    def test_3_the_connectors_are_filtered_by_category_and_by_words_and_the_popular_ones_come_first(self):
        p = self.page
        p.aller(T.BASE + "/app/?again=3#/extensions/store/connectors")
        p.attendre("document.querySelectorAll('.catalog .cards .entry-card').length >= 8")
        names = p.evaluer("[...document.querySelectorAll('.catalog .entry-card strong')].map(e => e.innerText)")
        popular = p.evaluer(
            "[...document.querySelectorAll('.catalog .entry-card')].map(c => !!c.querySelector('.badge.pop'))"
        )
        self.assertTrue(popular[0], "a popular one is first")
        self.assertEqual(
            popular, sorted(popular, reverse=True), "the popular ones come before the others: " + str(names)
        )
        self.assertEqual(self.overflow(), 0)
        self.axe("on the connectors of the store")
        self.picture("store-connectors")
        self.press(".catalog .chips", "Données")
        p.attendre("document.querySelectorAll('.catalog .entry-card').length < %d" % len(names))
        shown = p.evaluer("[...document.querySelectorAll('.catalog .entry-card strong')].map(e => e.innerText)")
        self.assertIn("Base SQLite", shown)
        self.assertNotIn("Dépôt Git", shown)
        self.press(".catalog .chips", "Tous")
        p.evaluer(
            "(() => { const box = document.querySelector('#catalog-query'); box.value = 'historique'; box.dispatchEvent(new Event('input', {bubbles: true})); })()"
        )
        p.attendre("document.querySelectorAll('.catalog .entry-card').length === 1")
        self.assertIn("Dépôt Git", p.evaluer("document.querySelector('.catalog .entry-card').innerText"))
        links = p.evaluer(
            "[...document.querySelectorAll('.catalog .entry-card a.source')].map(a => a.href + ' ' + a.rel)"
        )
        self.assertTrue(links and all(link.startswith("https://") and "noopener" in link for link in links), links)
        p.evaluer(
            "(() => { const box = document.querySelector('#catalog-query'); box.value = 'zzzzz'; box.dispatchEvent(new Event('input', {bubbles: true})); })()"
        )
        p.attendre("!!document.querySelector('.catalog .empty')")
        self.assertEqual(p.evaluer("window.__violations"), [], "the content security policy blocked something")
        self.assertEqual(p.erreurs, [])

    def test_4_the_pages_that_manage_what_is_installed_point_to_the_store(self):
        p = self.page
        p.aller(T.BASE + "/app/?again=4#/extensions/connectors")
        p.attendre("!!document.querySelector('.connectors .banner a')")
        self.assertEqual(
            p.evaluer("document.querySelector('.connectors .banner a').getAttribute('href')"),
            "#/extensions/store/connectors",
        )
        self.assertFalse(
            p.evaluer("!!document.querySelector('.connectors .catalog')"), "the catalogue lives in the store only"
        )
        p.aller(T.BASE + "/app/?again=5#/extensions/skills")
        p.attendre("!!document.querySelector('.tps .banner a')")
        self.assertEqual(
            p.evaluer("document.querySelector('.tps .banner a').getAttribute('href')"), "#/extensions/store"
        )

    def test_5_nothing_sticks_out_of_a_phone_screen(self):
        p = self.page
        p.commande("Emulation.setDeviceMetricsOverride", width=390, height=844, deviceScaleFactor=1, mobile=True)
        try:
            for address in ("#/extensions/store", "#/extensions/store/connectors"):
                p.aller(T.BASE + "/app/?phone=" + address[-1] + address)
                p.attendre("!!document.querySelector('.store .modes')")
                p.attendre("document.querySelectorAll('.skills .card, .catalog .entry-card').length > 0")
                self.assertEqual(self.overflow(), 0, address)
                self.picture("store-phone-" + address.rsplit("/", 1)[-1])
        finally:
            p.commande("Emulation.clearDeviceMetricsOverride")

    def use_sources(self):
        """Search the repositories of the sources (the page opens on the directory)."""
        self.page.evaluer("document.querySelector('.skills input[value=sources]').click()")

    def search_pdf(self, again):
        p = self.page
        p.aller(T.BASE + "/app/?again=%s#/extensions/store" % again)
        p.attendre("document.querySelectorAll('.skills .cards .card').length >= 10")
        self.use_sources()
        p.evaluer(
            "(() => { const box = document.querySelector('#store-sk-query'); box.value = 'pdf'; box.dispatchEvent(new Event('input', {bubbles: true})); document.querySelector('.skills form.search').requestSubmit(); })()"
        )
        p.attendre("document.querySelectorAll('.skills .cards').length === 2")

    def with_browser_translator(self, script, check):
        """Run `check` on pages that start with `script` (what the browser would offer as `Translator`), then take the script away."""
        p = self.page
        added = p.commande("Page.addScriptToEvaluateOnNewDocument", source=script)["identifier"]
        try:
            check()
        finally:
            p.commande("Page.removeScriptToEvaluateOnNewDocument", identifier=added)

    def test_5b_a_search_asked_before_the_store_was_read_is_carried_out(self):
        """The first reading of the store held the screen: on a slow machine, a search asked meanwhile did nothing and said nothing."""
        slow = (
            "const real = window.fetch; window.fetch = async (url, init) => {"
            " if (String(url).endsWith('/third-party-skills')) await new Promise((resolve) => setTimeout(resolve, 2500));"
            " return real(url, init); };"
        )
        self.with_browser_translator(slow, lambda: self.search_pdf("slow"))
        self.assertEqual(self.page.erreurs, [])

    def test_6_a_description_is_translated_on_the_device_when_the_browser_can_and_nothing_is_sent(self):
        p = self.page
        asked = []
        with mock.patch.object(_m, "translate_text", lambda *args: asked.append(args) or "never"):

            def check():
                self.search_pdf("t1")
                button = "document.querySelector('.skills .cards .card .row button:not([aria-expanded])')"
                p.attendre("!!%s && %s.innerText.startsWith('Traduire')" % (button, button))
                self.assertEqual(
                    p.evaluer("document.querySelector('.skills .cards .card .text').getAttribute('lang')"),
                    "en",
                    "the text says its language: a browser that translates pages can offer it",
                )
                p.evaluer("%s.click()" % button)
                p.attendre("document.querySelector('.skills .cards .card .text').innerText.startsWith('FR:')")
                self.assertEqual(
                    p.evaluer("document.querySelector('.skills .cards .card .text').getAttribute('lang')"), "fr"
                )
                self.assertIn(
                    "sur cet appareil", p.evaluer("document.querySelector('.skills .cards .card .row').innerText")
                )
                self.axe("on a translated description")
                self.press(".skills .cards .card .row", "Voir l'original")
                p.attendre("document.querySelector('.skills .cards .card .text').innerText.startsWith('Travailler')")

            self.with_browser_translator(
                "window.__made = []; window.Translator = {availability: async () => 'available', create: async (o) => (window.__made.push(o), {translate: async (t) => 'FR:' + t})};",
                check,
            )
        self.assertEqual(asked, [], "the model was not asked: the browser did it")
        self.assertEqual(p.evaluer("window.__made"), [{"sourceLanguage": "en", "targetLanguage": "fr"}])

    def test_7_without_a_browser_translator_the_model_translates_only_on_the_click(self):
        p = self.page
        asked = []

        def fake(text, target, settings):
            asked.append((text, target))
            return "TRADUIT"

        with mock.patch.object(_m, "translate_text", fake):

            def check():
                self.search_pdf("t2")
                button = "document.querySelector('.skills .cards .card .row button:not([aria-expanded])')"
                p.attendre("!!%s && %s.innerText === 'Traduire avec le modèle'" % (button, button))
                self.assertEqual(asked, [], "listing a description asks nothing")
                self.assertIn("modèle", p.evaluer("%s.title" % button))
                p.evaluer("%s.click()" % button)
                p.attendre("document.querySelector('.skills .cards .card .text').innerText === 'TRADUIT'")
                self.assertEqual(asked, [("Travailler avec des fichiers PDF", "fr")])
                self.assertIn("envoyé", p.evaluer("document.querySelector('.skills .cards .card .row').innerText"))

            self.with_browser_translator("Object.defineProperty(window, 'Translator', {value: undefined});", check)

    def test_8_a_pair_the_browser_refuses_goes_to_the_model_and_a_failing_model_is_said(self):
        p = self.page

        def fails(text, target, settings):
            raise ValueError("no answer")

        with mock.patch.object(_m, "translate_text", fails):

            def check():
                self.search_pdf("t3")
                button = "document.querySelector('.skills .cards .card .row button:not([aria-expanded])')"
                p.attendre("!!%s && %s.innerText === 'Traduire avec le modèle'" % (button, button))
                p.evaluer("%s.click()" % button)
                p.attendre("!!document.querySelector('.skills .cards .card .problem')")
                self.assertIn(
                    "n'a pas marché", p.evaluer("document.querySelector('.skills .cards .card .problem').innerText")
                )
                self.assertEqual(
                    p.evaluer("document.querySelector('.skills .cards .card .text').innerText"),
                    "Travailler avec des fichiers PDF",
                    "the original stays",
                )

            self.with_browser_translator(
                "window.Translator = {availability: async () => 'unavailable', create: async () => { throw new Error('no'); }};",
                check,
            )

    def test_9_the_text_of_the_interface_is_not_offered_a_translation(self):
        p = self.page
        p.aller(T.BASE + "/app/?again=t4#/extensions/store")
        p.attendre("document.querySelectorAll('.skills .cards .card').length >= 10")
        self.assertFalse(
            p.evaluer(
                "[...document.querySelectorAll('.skills .cards .card button')].some(b => b.innerText.startsWith('Traduire'))"
            ),
            "the picks are written in the language of the interface",
        )

    def fake_directory(self, *hits, failing=None):
        """skills.sh replaced by a fake that answers `hits` (or the status `failing`) and keeps what it was asked; everything else goes to the fake GitHub."""
        skills.CACHE.clear()  # a search made a minute ago is kept: this one must reach the fake
        asked = []

        def http(url, headers=None):
            if url.startswith(skills.DIRECTORY):
                asked.append((url, dict(headers or {})))
                if failing:
                    return failing, {}, b""
                return 200, {}, json.dumps({"skills": list(hits), "count": len(hits)}).encode("utf-8")
            return self.github(url, headers)

        patch = mock.patch.object(skills, "default_http", http)
        patch.start()
        self.addCleanup(patch.stop)
        return asked

    def search_directory(self, again, words):
        p = self.page
        p.aller(T.BASE + "/app/?again=%s#/extensions/store" % again)
        p.attendre("document.querySelectorAll('.skills .cards .card').length >= 10")
        p.evaluer(
            "(() => { const box = document.querySelector('#store-sk-query'); box.value = %s; box.dispatchEvent(new Event('input', {bubbles: true})); document.querySelector('.skills form.search').requestSubmit(); })()"
            % js(words)
        )

    def test_91_the_directory_is_asked_only_on_the_search_and_a_hit_goes_through_the_same_review(self):
        p = self.page
        stranger = "someone/else"
        self.github.depots[stranger] = {
            "tools/forms/SKILL.md": SKILL.format(nom="forms", desc="Remplir des formulaires"),
            "README.md": "# Dépôt",
        }
        self.addCleanup(lambda: self.github.depots.pop(stranger, None))
        self.addCleanup(
            lambda: skills.remove_source(stranger) if stranger in [s["depot"] for s in skills.sources()] else None
        )
        asked = self.fake_directory(
            {"source": "anthropics/skills", "skillId": "pdf", "name": "pdf", "installs": 245736},
            {"source": stranger, "skillId": "forms", "name": "forms", "installs": 3100},
            {"source": stranger, "skillId": "gone", "name": "gone", "installs": 12},
        )
        before = len(self.github.appels)
        sources_before = [entry["depot"] for entry in skills.sources()]
        p.aller(T.BASE + "/app/?again=91#/extensions/store")
        p.attendre("document.querySelectorAll('.skills .cards .card').length >= 10")
        text = p.evaluer("document.querySelector('.skills').innerText")
        self.assertIn("skills.sh", text, "the page says where the words go before anything is typed")
        self.assertIn("rien d'autre", text)
        self.assertEqual(
            p.evaluer(
                "document.getElementById(document.querySelector('#store-sk-query').getAttribute('aria-describedby')).innerText.includes('skills.sh')"
            ),
            True,
            "the search box is tied to the line that says where the words go",
        )
        self.assertEqual(asked, [], "opening the store asks the directory nothing")
        self.assertEqual(len(self.github.appels), before)
        self.search_directory("91b", "pdf")
        p.attendre("document.querySelectorAll('.skills .cards').length === 2")
        self.assertEqual(len(asked), 1)
        self.assertEqual(asked[0][0], "https://skills.sh/api/search?q=pdf&limit=30")
        self.assertNotIn("Authorization", asked[0][1], "the GitHub account never goes to the directory")
        names = p.evaluer(
            "[...document.querySelectorAll('.skills .cards')[0].querySelectorAll('.card strong')].map(e => e.innerText)"
        )
        self.assertEqual(names, ["pdf", "forms", "gone"], "the most installed first")
        first = p.evaluer("document.querySelector('.skills .cards .card').innerText")
        self.assertIn("246k installations", first)
        self.assertIn("Dans tes sources", first)
        self.assertEqual(
            p.evaluer("document.querySelector('.skills .cards .card a').getAttribute('href')"),
            "https://skills.sh/anthropics/skills/pdf",
        )
        self.assertFalse(
            p.evaluer(
                "[...document.querySelectorAll('.skills .cards')[0].querySelectorAll('.card')].slice(1).some(c => c.innerText.includes('Dans tes sources'))"
            )
        )
        self.assertIn(
            "n'est pas encore dans tes sources",
            p.evaluer("document.querySelectorAll('.skills .cards')[0].querySelectorAll('.card')[1].innerText"),
            "a hit of an unknown repository says that clicking adds a source",
        )
        self.axe("on the results of the directory")
        self.picture("store-skills-directory")
        self.assertEqual([entry["depot"] for entry in skills.sources()], sources_before, "asking changes no source")
        self.assertFalse([url for url in self.github.appels[before:] if stranger in url], "nothing read from a hit")
        # a hit of a repository that is already a source opens the card at once
        p.evaluer(
            "[...document.querySelectorAll('.skills .cards')[0].querySelectorAll('.card')][0].querySelector('button').click()"
        )
        p.attendre("!!document.querySelector('.skills .cardpanel')")
        self.assertIn(
            "Travailler avec des fichiers PDF", p.evaluer("document.querySelector('.skills .cardpanel').innerText")
        )
        self.assertFalse(Path(self.folder, ".claude", "skills", "pdf").exists(), "looking is not installing")
        self.press(".skills .cardpanel", "Annuler")
        # a hit of an unknown repository: one click adds the source, then the usual review
        self.press(".skills .cards .card:nth-child(2)", "Ajouter la source et examiner")
        p.attendre("!!document.querySelector('.skills .cardpanel')")
        self.assertIn(stranger, [entry["depot"] for entry in skills.sources()])
        self.assertIn("Remplir des formulaires", p.evaluer("document.querySelector('.skills .cardpanel').innerText"))
        self.assertIn(stranger, p.evaluer("document.querySelector('.skills .done').innerText"))
        self.assertFalse(Path(self.folder, ".claude", "skills", "forms").exists(), "adding the source copies nothing")
        self.press(".skills .cardpanel", "Installer")
        p.attendre("!!document.querySelector('.skills .cardpanel .warn')")
        self.assertFalse(
            Path(self.folder, ".claude", "skills", "forms").exists(), "the first press only asks: the same checks"
        )
        # a hit that is no longer in its repository: the source added for it does not stay behind
        skills.remove_source(stranger)
        p.aller(T.BASE + "/app/?again=91c#/extensions/store")
        self.search_directory("91d", "gone")
        p.attendre("document.querySelectorAll('.skills .cards').length === 2")
        self.press(".skills .cards .card:nth-child(3)", "Ajouter la source et examiner")
        p.attendre("!!document.querySelector('.skills .problem')")
        self.assertIn("plus dans son dépôt", p.evaluer("document.querySelector('.skills .problem').innerText"))
        self.assertNotIn(
            stranger,
            [entry["depot"] for entry in skills.sources()],
            "a source added only to read a missing skill is taken away",
        )

    def test_92_a_directory_that_fails_is_said_and_the_sources_search_still_works(self):
        p = self.page
        self.fake_directory(failing=503)
        self.search_directory("92", "pdf")
        p.attendre("!!document.querySelector('.skills .problem')")
        self.assertIn("annuaire", p.evaluer("document.querySelector('.skills .problem').innerText"))
        self.use_sources()
        p.evaluer("document.querySelector('.skills form.search').requestSubmit()")
        p.attendre("document.querySelectorAll('.skills .cards').length === 2")
        self.assertIn("pdf", p.evaluer("document.querySelector('.skills .cards .card').innerText"))

    def assert_no_card(self, seconds=2.5):
        """No suggestion card appears: the card is drawn once the catalogue is read, a moment after the answer, so absence is watched for a while."""
        end = time.time() + seconds
        while time.time() < end:
            self.assertFalse(
                self.page.evaluer("!!document.querySelector('.thread-area .suggestion')"), "a card appeared"
            )
            time.sleep(0.1)

    def suggest_in_conversation(self, message, connector, reason):
        conversation = T.appel("POST", "/conversations", {}, attendu=201)["id"]
        T.chat(
            message,
            conversation,
            reponses=[
                [T.appel_outil("suggerer_connecteur", connecteur=connector, raison=reason)],
                [{"content": "Voila."}],
            ],
        )
        return conversation

    def test_93_a_connector_suggested_by_the_model_is_a_card_that_leads_to_the_usual_setup(self):
        p = self.page
        before = dict(mcp.read()["serveurs"])
        conversation = self.suggest_in_conversation(
            "Regarde mes tickets", "github", "to read the open issues <b>now</b>"
        )
        p.aller(T.BASE + "/app/?again=93#/chat/%s" % conversation)
        p.attendre("!!document.querySelector('.thread-area .suggestion')")
        card = p.evaluer("document.querySelector('.thread-area .suggestion').innerText")
        self.assertIn("GitHub", card)
        self.assertIn("Suggéré par le modèle", card)
        self.assertIn(
            "to read the open issues <b>now</b>", card, "what the model wrote is shown as text, not as markup"
        )
        self.assertFalse(p.evaluer("!!document.querySelector('.thread-area .suggestion b')"))
        self.assertEqual(
            p.evaluer("document.querySelector('.thread-area .suggestion a.button').getAttribute('href')"),
            "#/extensions/store/connectors/github",
        )
        self.assertEqual(dict(mcp.read()["serveurs"]), before, "a suggestion plugs nothing in")
        self.axe("on the suggestion of a connector")
        self.picture("store-suggestion")
        p.evaluer("document.querySelector('.thread-area .suggestion a.button').click()")
        p.attendre("!!document.querySelector('#catalog-card-github form')")
        self.assertIn("GitHub", p.evaluer("document.querySelector('#catalog-card-github').innerText"))
        self.assertEqual(dict(mcp.read()["serveurs"]), before, "the set-up is open, and still nothing is plugged in")

    def test_94_a_connector_that_does_not_exist_gets_no_card(self):
        p = self.page
        conversation = self.suggest_in_conversation("Autre chose", "zzz-inconnu", "no such thing")
        p.aller(T.BASE + "/app/?again=94#/chat/%s" % conversation)
        p.attendre(
            "!!document.querySelector('.thread-area') && document.querySelector('.thread-area').innerText.includes('Voila.')"
        )
        self.assert_no_card()

    def test_95_a_connector_already_plugged_in_gets_no_card(self):
        from lutin import mcp_catalog

        p = self.page
        real = mcp_catalog.entries
        patch = mock.patch.object(
            mcp_catalog,
            "entries",
            lambda *args, **kwargs: [dict(entry, installe=entry["id"] == "github") for entry in real(*args, **kwargs)],
        )
        patch.start()
        self.addCleanup(patch.stop)
        conversation = self.suggest_in_conversation("Encore", "github", "already there")
        p.aller(T.BASE + "/app/?again=95#/chat/%s" % conversation)
        p.attendre(
            "!!document.querySelector('.thread-area') && document.querySelector('.thread-area').innerText.includes('Voila.')"
        )
        self.assert_no_card()


if __name__ == "__main__":
    unittest.main()
