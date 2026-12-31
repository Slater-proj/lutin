"""The Health screen of the new interface (Machines > State and health), in a real Chrome, against a real server and the fake engine of tests/test_engine.py.

End to end with a demonstration machine (tests/health_demo.py): the overview and the gauges, the turns of the week, the speed curve and the
tools are drawn in SVG from what the server gives, every chart has its text equivalent, the colours follow the theme, nothing overflows at
390 px, and a check that is only information is not shown as a failure. Skipped without a build of the interface (frontend/: npm ci, npm run
build) or without a browser (variable CHROME to name one). Set LUTIN_SCREENSHOTS to a folder to keep pictures."""

import base64
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import health_demo
import test_engine as T  # the fake engine and a server at the " this machine " level (imported as a module: its tests do not run here)

import cdp  # noqa: E402
from lutin import web_app  # noqa: E402
from test_web_app_chat import AXE, CHROME, SETTLED, WATCH  # noqa: E402  # the browser lookup, axe-core and the policy watcher of the Chat page test


def js(value):
    return json.dumps(value)


class Browser(unittest.TestCase):
    """A Chrome on the Health screen; what the screen reads is the `patches()` of the subclass."""

    __test__ = False

    @classmethod
    def patches(cls):
        return []

    @classmethod
    def setUpClass(cls):
        if not web_app.built():
            raise unittest.SkipTest("no build of the interface in this copy (frontend/: npm ci, npm run build)")
        if not CHROME:
            raise unittest.SkipTest("no browser found (variable CHROME to name one)")
        cls.checks = {"result": health_demo.selftest}
        for patch in cls.patches():
            patch.start()
            cls.addClassCleanup(patch.stop)
        profile = tempfile.mkdtemp(prefix="lutin-chrome-")
        cls.addClassCleanup(shutil.rmtree, profile, True)
        cls.page = cdp.Page(CHROME, profile, "1280,900")
        cls.addClassCleanup(cls.page.fermer)
        cls.page.commande("Page.addScriptToEvaluateOnNewDocument", source=WATCH)
        cls.page.aller(T.BASE + "/app/")
        cls.page.attendre("!!document.querySelector('#message')")

    def setUp(self):
        self.page.commande(
            "Emulation.setDeviceMetricsOverride", width=1280, height=900, deviceScaleFactor=1, mobile=False
        )
        self.addCleanup(
            self.page.evaluer, "document.documentElement.removeAttribute('data-theme'); location.hash = '#/chat'"
        )

    def open(self):
        p = self.page
        p.evaluer("location.hash = '#/machines/health'")
        p.attendre("!!document.querySelector('.health .items .item')")
        p.attendre("!!document.querySelector('.health .chart')")

    def picture(self, name, element=None):
        folder = os.environ.get("LUTIN_SCREENSHOTS")
        if folder:
            if element:
                self.page.evaluer("(%s).scrollIntoView({block: 'center'})" % element)
            Path(folder).mkdir(parents=True, exist_ok=True)
            (Path(folder) / (name + ".png")).write_bytes(
                base64.b64decode(self.page.commande("Page.captureScreenshot", format="png")["data"])
            )

    def press(self, element):
        """Click a control once the page has finished its previous action (it disables its controls meanwhile)."""
        self.page.attendre("(e => !!e && !e.disabled)(%s)" % element)
        self.page.evaluer("(%s).click()" % element)

    def axe_in_both_themes(self, where=".health"):
        """axe-core (a development dependency of frontend/) on the Health section, WCAG 2.0, 2.1 and 2.2 levels A and AA, contrast included."""
        p = self.page
        for theme in ("light", "dark"):
            p.evaluer("document.documentElement.setAttribute('data-theme', %s)" % js(theme))
            if not p.evaluer("typeof axe === 'object'"):
                p.evaluer(AXE.read_text(encoding="utf-8"))
            p.attendre(SETTLED)  # half-way through a fade, the colours are not those of the design
            found = json.loads(
                p.evaluer(
                    "axe.run(document.querySelector("
                    + js(where)
                    + "), {runOnly: {type: 'tag', values: ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa']}}).then(r => JSON.stringify(r.violations.map(v => ({id: v.id, help: v.help, nodes: v.nodes.slice(0, 3).map(n => n.target.join(' ') + ' :: ' + (n.failureSummary || '').split(String.fromCharCode(10)).slice(0, 3).join(' | '))}))))"
                )
            )
            self.assertEqual(
                found,
                [],
                "accessibility violations (%s): %s" % (theme, json.dumps(found, indent=1, ensure_ascii=False)),
            )

    def quick_check(self):
        p = self.page
        button = "[...document.querySelectorAll('.health button')].find(b => b.innerText === 'Vérification rapide')"
        p.attendre("!%s?.disabled" % button)
        p.evaluer(button + ".click()")
        p.attendre("!!document.querySelector('.health .checks li')")


class HealthPage(Browser):
    __test__ = True

    @classmethod
    def patches(cls):
        selftest = mock.patch.object(T.A, "run_selftest", lambda profond=False: cls.checks["result"](profond))
        return [*health_demo.patches(T.A), selftest]

    def test_the_overview_and_the_gauges_are_drawn_from_the_measures(self):
        p = self.page
        self.open()
        strip = p.evaluer("document.querySelector('.health .strip svg').getAttribute('aria-label')")
        self.assertEqual(strip, "7 lignes : 6 bien, 1 à surveiller, 0 en problème.")
        tiles = p.evaluer(
            "[...document.querySelectorAll('.health .strip .tiles li')].map(li => li.innerText.replace(/\\s+/g, ' ').trim())"
        )
        self.assertEqual([t.split(" ", 1)[1] for t in tiles], ["6 Bien", "1 Attention", "0 Problème"])
        gauges = p.evaluer(
            "[...document.querySelectorAll('.health .items .item')].map(i => [i.querySelector('strong').innerText, i.querySelector('.gauge svg')?.getAttribute('aria-label') || null, i.querySelector('.gauge .fill')?.getAttribute('width') || null])"
        )
        by_name = {name: (label, width) for name, label, width in gauges}
        self.assertEqual(
            sum(1 for _, label, _ in gauges if label), 6, "one gauge per measured line; free commit has none"
        )
        self.assertIsNone(by_name["Mémoire + fichier d'échange"][0])
        label, width = by_name["Mémoire vive (RAM)"]
        self.assertIn("91 % utilisés", label)
        self.assertEqual(width, "90.625%", "29 GB used out of 32")
        label, width = by_name["Dossier de données de l'assistant"]
        self.assertIn("du plafond", label)
        self.assertAlmostEqual(float(width.rstrip("%")), 60, 3, "1.2 GB under a ceiling of 2")
        self.assertEqual(
            p.evaluer("document.querySelector('.health .item.warning .gauge .fill').classList.contains('warning')"),
            True,
        )
        self.picture("health-overview")

    def test_the_turns_the_speed_and_the_tools_are_drawn_with_their_words(self):
        p = self.page
        self.open()
        legend = p.evaluer(
            "[...document.querySelectorAll('.health .share .legend li')].map(li => li.innerText.replace(/\\s+/g, ' ').trim())"
        )
        self.assertEqual(legend, ["41 terminées (86 %)", "4 échouées (8 %)", "3 arrêtées (6 %)"])
        self.assertEqual(p.evaluer("document.querySelectorAll('.health .share svg rect.part').length"), 3)
        label = p.evaluer("document.querySelector('.health .share svg').getAttribute('aria-label')")
        self.assertEqual(label, "48 tours : 41 terminées, 4 échouées, 3 arrêtées.")
        # 30 answers: a line through 30 points, the same 30 in the table a screen reader reads
        path = p.evaluer("document.querySelector('.health .spark .line').getAttribute('d')")
        self.assertEqual((path[0], path.count("L")), ("M", 29))
        self.assertEqual(p.evaluer("document.querySelectorAll('.health .spark table tbody tr').length"), 30)
        self.assertEqual(p.evaluer("document.querySelectorAll('.health .spark circle.last').length"), 1)
        self.assertIn(
            "Vitesse des 30 dernières réponses",
            p.evaluer("document.querySelector('.health .spark svg').getAttribute('aria-label')"),
        )
        bars = p.evaluer("[...document.querySelectorAll('.health .bars li .text')].map(e => e.innerText)")
        self.assertEqual(
            bars, ["lire : 2 appels, 0 en échec", "commande : 1 appel, 1 en échec", "ecrire : 1 appel, 0 en échec"]
        )
        self.assertEqual(p.evaluer("document.querySelectorAll('.health .bars rect.failed').length"), 1)
        self.picture("health-activity")

    def test_every_chart_has_a_text_equivalent(self):
        self.open()
        self.quick_check()
        found = self.page.evaluer(
            "[...document.querySelectorAll('.health svg')].map(s => [s.getAttribute('role'), s.getAttribute('aria-hidden'), (s.getAttribute('aria-label') || '').length])"
        )
        self.assertGreaterEqual(len(found), 10)
        for role, hidden, length in found:
            self.assertTrue(hidden == "true" or (role == "img" and length > 10), (role, hidden, length))

    def test_the_colours_follow_the_theme_and_the_drawing_stays_inside_at_390_px(self):
        p = self.page
        self.open()
        fills = {}
        for theme in ("light", "dark"):
            p.evaluer("document.documentElement.setAttribute('data-theme', %s)" % js(theme))
            fills[theme] = p.evaluer(
                "[getComputedStyle(document.querySelector('.health .spark .line')).stroke, getComputedStyle(document.querySelector('.health .gauge .fill.warning')).fill, getComputedStyle(document.querySelector('.health .share rect.part.critical')).fill]"
            )
        self.assertNotEqual(fills["light"], fills["dark"])
        for colours in fills.values():
            self.assertEqual(len(set(colours)), 3, "the three tones are three colours")
            self.assertNotIn("none", colours)
        self.assertEqual(len({fills["light"][0]}), 1)
        p.commande("Emulation.setDeviceMetricsOverride", width=390, height=900, deviceScaleFactor=1, mobile=True)
        for theme in ("light", "dark"):
            p.evaluer("document.documentElement.setAttribute('data-theme', %s)" % js(theme))
            self.quick_check()
            overflow = p.evaluer(
                "(() => { const bad = [...document.querySelectorAll('.health *')].filter(e => { if (e.closest('.visually-hidden')) return false; const r = e.getBoundingClientRect(); return r.width > 0 && (r.right > innerWidth + 1 || r.left < -1); }).map(e => e.tagName + '.' + e.className); return [document.documentElement.scrollWidth > document.documentElement.clientWidth, bad.slice(0, 5)]; })()"
            )
            self.assertEqual(overflow, [False, []], "nothing overflows at 390 px (%s)" % theme)
            self.picture("health-390-" + theme)
        self.assertEqual(p.erreurs, [])

    def test_a_check_that_is_information_is_not_a_failure(self):
        p = self.page

        def selftest(profond=False):
            done = health_demo.selftest(profond)
            done["resultats"].append(
                {"nom": "Git", "ok": True, "info": True, "important": False, "detail": "Pas suivi", "duree": 0.0}
            )
            return done

        with mock.patch.dict(self.checks, {"result": selftest}):
            self.open()
            self.quick_check()
            p.attendre("document.querySelectorAll('.health .checks li').length === 4")
            kinds = p.evaluer(
                "[...document.querySelectorAll('.health .checks li')].map(li => [li.classList[0], li.querySelector('strong').innerText])"
            )
            self.assertEqual(
                kinds,
                [
                    ["ok", "Ollama répond"],
                    ["ok", "Écriture dans les données"],
                    ["critical", "Recherche web"],
                    ["info", "Git"],
                ],
            )
            tiles = p.evaluer(
                "[...document.querySelectorAll('.health .part:has(.checks) .tiles li')].map(li => li.classList[0])"
            )
            self.assertEqual(tiles, ["ok", "info", "critical"])
            self.assertEqual(
                p.evaluer("document.querySelector('.health .checks li.info .visually-hidden').innerText.trim()"),
                "Information :",
            )
            self.picture("health-checks")

    @unittest.skipUnless(AXE.is_file(), "axe-core is not installed")
    def test_axe_finds_nothing_in_either_theme(self):
        self.open()
        self.quick_check()
        self.axe_in_both_themes()


class GitFollowing(Browser):
    """The check of a work folder that git does not follow, on the real checks (what reads the computer is replaced), in a temporary folder."""

    __test__ = True

    @classmethod
    def patches(cls):
        return [
            mock.patch.object(T.A, "engine_state", return_value={"actif": True, "installes": ["m1"]}),
            mock.patch.object(T.A, "capabilities", return_value=None),
            mock.patch.object(T.A, "tool_web_search", return_value="resultats"),
            mock.patch.object(T.A, "system_measures", return_value=health_demo.measures(ram_free=20 * health_demo.GB)),
            mock.patch.object(T.A, "model_ps", return_value=None),
            mock.patch.object(T.A, "settings", return_value=dict(T.A.settings(), modele="m1")),
            *health_demo.patches(T.A)[1:],
        ]

    def setUp(self):
        super().setUp()
        base = Path(tempfile.mkdtemp(prefix="lutin-git-page-")).resolve()
        self.addCleanup(shutil.rmtree, base, True)
        self.home = base / "home"
        self.folder = self.home / "work"
        self.folder.mkdir(parents=True)
        (self.folder / "notes.txt").write_bytes(b"keep me\n")
        for patch in (
            mock.patch.object(Path, "home", return_value=self.home),
            mock.patch.object(T.A, "ROOT", self.folder),
        ):
            patch.start()
            self.addCleanup(patch.stop)

    def git_row(self):
        self.open()
        self.quick_check()
        self.page.attendre(
            "[...document.querySelectorAll('.health .checks li')].some(li => li.innerText.includes('Git'))"
        )
        return "[...document.querySelectorAll('.health .checks li')].find(li => li.innerText.includes('Git'))"

    def button(self, row, text):
        return "[...(%s).querySelectorAll('button')].find(b => b.innerText === %s)" % (row, js(text))

    @unittest.skipUnless(shutil.which("git"), "git is not installed")
    def test_it_says_what_git_is_for_and_turns_it_on_after_a_confirmation_that_names_the_folder(self):
        p = self.page
        row = self.git_row()
        self.assertEqual(p.evaluer("(%s).classList[0]" % row), "info", "information, not a failure")
        text = p.evaluer("(%s).innerText" % row)
        for said in (
            "chaque dossier de travail",
            "pas pour une conversation",
            "code ou de documents",
            "Projets",
            "rien n'est jamais poussé",
        ):
            self.assertIn(said, text)
        self.picture("health-git-info", row)
        if AXE.is_file():
            self.axe_in_both_themes()
        # asking names the folder and creates nothing; cancelling leaves things as they were
        self.press(self.button(row, "Activer le suivi (git init) dans ce dossier"))
        p.attendre("!!(%s).querySelector('.confirm')" % row)
        self.assertIn(str(self.folder), p.evaluer("(%s).querySelector('.confirm').innerText" % row))
        self.picture("health-git-confirm", row)
        if AXE.is_file():
            self.axe_in_both_themes()
        self.assertFalse((self.folder / ".git").exists())
        self.press(self.button(row, "Annuler"))
        p.attendre("!(%s).querySelector('.confirm')" % row)
        self.assertFalse((self.folder / ".git").exists())
        # confirming runs git init there, and the check runs again and finds a repository
        self.press(self.button(row, "Activer le suivi (git init) dans ce dossier"))
        p.attendre("!!(%s).querySelector('.confirm')" % row)
        self.press(self.button(row, "Oui, activer le suivi"))
        p.attendre("(%s).classList[0] === 'ok'" % row, 30)
        self.assertIn("branche", p.evaluer("(%s).innerText" % row))
        self.assertIn("Le suivi est activé", p.evaluer("document.querySelector('.health .notice').innerText"))
        self.assertTrue((self.folder / ".git").is_dir())
        self.assertEqual(sorted(path.name for path in self.folder.iterdir()), [".git", "notes.txt"])
        self.assertEqual((self.folder / "notes.txt").read_bytes(), b"keep me\n")
        self.picture("health-git-on", row)
        self.assertEqual(p.erreurs, [])

    @unittest.skipUnless(shutil.which("git"), "git is not installed")
    def test_projects_git_offers_the_same_set_up(self):
        """Projects › Git said only « not a repository »: it explains git and turns it on the same way."""
        p = self.page
        p.evaluer("location.hash = '#/projects/git'")
        p.attendre("!!document.querySelector('.project-git .git')")
        box = "document.querySelector('.project-git')"
        self.assertIn("chaque dossier de travail", p.evaluer("%s.innerText" % box))
        if AXE.is_file():
            self.axe_in_both_themes(".project-git")
        self.press(self.button(box, "Activer le suivi (git init) dans ce dossier"))
        p.attendre("!!%s.querySelector('.confirm')" % box)
        self.assertIn(str(self.folder), p.evaluer("%s.querySelector('.confirm').innerText" % box))
        self.press(self.button(box, "Oui, activer le suivi"))
        p.attendre("!%s.querySelector('.git') && %s.innerText.includes('Le suivi est activé')" % (box, box), 30)
        self.assertTrue((self.folder / ".git").is_dir())
        self.assertEqual(sorted(path.name for path in self.folder.iterdir()), [".git", "notes.txt"])
        if AXE.is_file():
            self.axe_in_both_themes(".project-git")
        self.assertEqual(p.erreurs, [])

    @unittest.skipUnless(shutil.which("git"), "git is not installed")
    def test_the_home_folder_is_not_offered(self):
        with mock.patch.object(T.A, "ROOT", self.home):
            row = self.git_row()
            self.assertEqual(self.page.evaluer("(%s).classList[0]" % row), "info")
            self.assertIn("dossier personnel", self.page.evaluer("(%s).innerText" % row))
            self.assertEqual(self.page.evaluer("(%s).querySelectorAll('button').length" % row), 0)

    def test_without_git_it_says_how_to_install_it_and_offers_no_button(self):
        real = shutil.which
        with mock.patch("shutil.which", lambda name, *a, **k: None if name == "git" else real(name, *a, **k)):
            row = self.git_row()
        p = self.page
        self.assertEqual(p.evaluer("(%s).classList[0]" % row), "info")
        text = p.evaluer("(%s).innerText" % row)
        self.assertIn("git n'est pas installé", text)
        self.assertIn("git-scm.com", text)
        self.assertEqual(p.evaluer("(%s).querySelectorAll('button').length" % row), 0)
        self.assertEqual(p.evaluer("(%s).querySelector('a').href" % row), "https://git-scm.com/downloads")
        self.assertEqual(p.evaluer("(%s).querySelector('a').rel" % row), "noopener noreferrer")


if __name__ == "__main__":
    unittest.main()
