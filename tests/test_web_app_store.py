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
from fake_github import FauxGithub, depot_type

import cdp  # noqa: E402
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
        cls.page.aller(T.BASE + "/app/#/agents/store")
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
            p.evaluer("document.querySelector('nav a[aria-current=page]').getAttribute('href')"), "#/agents"
        )
        p.attendre("document.querySelectorAll('.skills .cards .card').length >= 10")
        self.assertIn("pdf", p.evaluer("document.querySelector('.skills .cards .card').innerText"))
        self.assertEqual(self.github.appels, [], "listing the picks reads nothing from GitHub")
        self.assertEqual(
            p.evaluer("document.querySelector('.modes [aria-current=page]').innerText.split('\\n')[0]"), "Skills"
        )
        self.assertEqual(self.overflow(), 0)
        self.axe("on the skills of the store")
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
        p.aller(T.BASE + "/app/?again=2#/agents/store")
        p.attendre("document.querySelectorAll('.skills .cards .card').length >= 10")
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
        p.aller(T.BASE + "/app/?again=3#/agents/store/connectors")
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
        p.aller(T.BASE + "/app/?again=4#/agents/connectors")
        p.attendre("!!document.querySelector('.connectors .banner a')")
        self.assertEqual(
            p.evaluer("document.querySelector('.connectors .banner a').getAttribute('href')"),
            "#/agents/store/connectors",
        )
        self.assertFalse(
            p.evaluer("!!document.querySelector('.connectors .catalog')"), "the catalogue lives in the store only"
        )
        p.aller(T.BASE + "/app/?again=5#/settings/tools")
        p.attendre("!!document.querySelector('.tps .banner a')")
        self.assertEqual(p.evaluer("document.querySelector('.tps .banner a').getAttribute('href')"), "#/agents/store")

    def test_5_nothing_sticks_out_of_a_phone_screen(self):
        p = self.page
        p.commande("Emulation.setDeviceMetricsOverride", width=390, height=844, deviceScaleFactor=1, mobile=True)
        try:
            for address in ("#/agents/store", "#/agents/store/connectors"):
                p.aller(T.BASE + "/app/?phone=" + address[-1] + address)
                p.attendre("!!document.querySelector('.store .modes')")
                p.attendre("document.querySelectorAll('.skills .card, .catalog .entry-card').length > 0")
                self.assertEqual(self.overflow(), 0, address)
                self.picture("store-phone-" + address.rsplit("/", 1)[-1])
        finally:
            p.commande("Emulation.clearDeviceMetricsOverride")


if __name__ == "__main__":
    unittest.main()
