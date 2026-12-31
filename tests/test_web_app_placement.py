"""Where a model goes on this machine (3.0, E.3), in a real Chrome against a real server: the machine and what it keeps
for the rest of the PC, the plan of the first recommended model beside the list, its precisions with the one to take,
the three tanks, the speed, the length of the conversation, a blocked precision with its ways out, and the download.

Hermetic: a fictitious machine (`hardware.demo_profile`: a card of 12 GB, 32 GB of memory), precisions given here, no
download. The figures themselves are tested in tests/test_placement.py and tests/test_fit_assistant.py.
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

import cdp  # noqa: E402
from lutin import agent, engine_metrics, engines, hardware, llamacpp_engine, llamacpp_sweep, llamacpp_tuning  # noqa: E402
from lutin import measured_speed, model_compat, model_fit, model_limits, model_variants, offline, web_app  # noqa: E402
from lutin.llamacpp_engine import model_files  # noqa: E402
from test_web_app_chat import AXE, CHROME, SETTLED, WATCH  # noqa: E402  # the browser lookup and the policy watcher of the Chat page test

SHARES = (("q2_K", 0.55), ("q4_K_M", 1.0), ("q6_K", 1.35), ("q8_0", 1.75), ("fp16", 6.0))
PANEL = "document.querySelector('.placement-panel')"
CHOICES = "[...document.querySelectorAll('.placement-panel .choices label')]"


def variants(ref, *_args):
    size = next(model["go"] for model in T.A._CATALOGUE["modeles"] if model["id"] == ref)
    rows = [
        {"id": f"{ref}-{name}", "precision": name, "go": round(size * share, 1), "defaut": name == "q4_K_M"}
        for name, share in SHARES
    ]
    return {"modele": ref, "defaut": None, "variantes": rows}


class Placement(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not web_app.built():
            raise unittest.SkipTest("no build of the interface in this copy (frontend/: npm ci, npm run build)")
        if not CHROME:
            raise unittest.SkipTest("no browser found (variable CHROME to name one)")
        profile = tempfile.mkdtemp(prefix="lutin-chrome-")
        cls.addClassCleanup(shutil.rmtree, profile, True)
        cls.page = cdp.Page(CHROME, profile, "1366,1000")
        cls.addClassCleanup(cls.page.fermer)
        cls.page.commande("Page.addScriptToEvaluateOnNewDocument", source=WATCH)

    def setUp(self):
        self.asked = []
        known = {"profil": hardware.demo_profile(), "quand": time.time() + 3600, "en_cours": False}
        for patch in (
            mock.patch.dict(os.environ, {"LUTIN_TESTS": "1"}),  # the machine is the fictitious one, nothing is probed
            mock.patch.dict(model_fit._state, known),
            mock.patch.object(offline, "is_active", lambda *a: False),
            mock.patch.object(model_variants, "list_variants", variants),
            mock.patch.object(agent, "install_model", lambda name: self.asked.append(name) or {"etat": "en cours"}),
        ):
            patch.start()
            self.addCleanup(patch.stop)
        settings = T.A.DATA / "reglages.json"
        before = settings.read_text(encoding="utf-8") if settings.exists() else None
        self.addCleanup(
            lambda: settings.unlink(missing_ok=True) if before is None else settings.write_text(before, "utf-8")
        )
        self.page.aller(T.BASE + "/app/?again=%s#/models/recommended" % time.time())
        self.page.attendre("!!document.querySelector('.placement-panel .tanks')")

    def js(self, expression):
        return self.page.evaluer(expression)

    def click(self, expression):
        self.page.attendre("!!(%s)" % expression)
        self.js("(%s).click()" % expression)

    def button(self, words):
        return "[...%s.querySelectorAll('button')].find(b => b.innerText.includes(%s))" % (PANEL, json.dumps(words))

    def test_the_first_recommended_model_shows_where_it_goes_and_can_be_installed(self):
        first = self.js("document.querySelector('.model-card').dataset.model")
        self.assertEqual(self.js(PANEL + ".dataset.model"), first)
        beside = self.js(
            "document.querySelector('.model-card').getBoundingClientRect().right < %s.getBoundingClientRect().left"
            % PANEL
        )
        self.assertTrue(beside, "beside the list on a wide screen")
        self.assertEqual(self.js("document.querySelectorAll('.placement-panel .tanks > li').length"), 3)
        self.assertEqual(self.js("%s.length" % CHOICES), len(SHARES))
        advised = self.js(
            CHOICES + ".filter(l => l.querySelector('.advised')).map(l => l.querySelector('b').innerText)"
        )
        self.assertEqual(len(advised), 1, "one precision is the one to take")
        self.assertEqual(
            self.js(CHOICES + ".find(l => l.querySelector('input').checked).querySelector('b').innerText"), advised[0]
        )
        self.assertTrue(self.js("!!document.querySelector('.placement-panel .why')"), "and it says why")
        self.click(self.button("Installer ("))
        self.assertEqual(self.asked, [], "nothing before the second click")
        self.click(self.button("Télécharger"))
        self.page.attendre("document.querySelector('.engine-models .notice')?.innerText.length > 0")
        self.assertEqual(self.asked, [f"{first}-{advised[0]}"])

    def test_the_card_offers_the_precision_that_the_placement_advises(self):
        advised = self.js(CHOICES + ".find(l => l.querySelector('.advised')).querySelector('b').innerText")
        card = "document.querySelector('.model-card')"
        first = self.js(card + ".dataset.model")
        self.assertNotEqual(advised, "q4_K_M", "here the default precision is not the one to take")
        self.page.attendre(
            "%s.querySelector('.download-name code').innerText === %s" % (card, json.dumps(f"{first}-{advised}"))
        )
        self.click("[...%s.querySelectorAll('button')].find(b => b.innerText.includes('Télécharger'))" % card)
        self.assertEqual(self.asked, [], "nothing before the second click")
        self.click("%s.querySelector('[role=group] button.primary')" % card)
        self.page.attendre("document.querySelector('.engine-models .notice')?.innerText.length > 0")
        self.assertEqual(self.asked, [f"{first}-{advised}"], "the card and the panel take the same file")

    def test_the_models_wait_for_the_engine_to_be_known(self):
        """The state of the server names the engine. On a slow machine it came after the screen, which asked for the
        models of an engine without a name and kept « Route inconnue » instead of the recommended models."""
        late = self.page.commande(
            "Page.addScriptToEvaluateOnNewDocument",
            source="window.__asked = []; const real = window.fetch; window.fetch = async (url, init) => {"
            " window.__asked.push(String(url));"
            " if (String(url).endsWith('/status')) await new Promise((resolve) => setTimeout(resolve, 1500));"
            " return real(url, init); };",
        )
        try:
            self.page.aller(T.BASE + "/app/?again=%s#/models/recommended" % time.time())
            self.page.attendre("!!document.querySelector('.placement-panel .tanks')")
        finally:
            self.page.commande("Page.removeScriptToEvaluateOnNewDocument", identifier=late["identifier"])
        self.assertEqual(self.js("window.__asked.filter(url => url.includes('/engines//'))"), [])
        self.assertEqual(self.page.erreurs, [])

    def test_a_blocked_precision_says_why_and_how_to_get_out(self):
        self.click(CHOICES + ".at(-1)")
        self.page.attendre("!!document.querySelector('.placement-panel .notes li.blocks')")
        self.assertFalse(self.js("!!(%s)" % self.button("Installer (")), "a blocked model is not offered")
        self.assertRegex(self.js("document.querySelector('.placement-panel .notes li.blocks').innerText"), r"\d")
        self.click(self.button("Prendre "))
        self.page.attendre("!document.querySelector('.placement-panel .notes li.blocks')")
        self.assertTrue(self.js("!!(%s)" % self.button("Installer (")))

    def test_what_the_pc_keeps_changes_the_plan(self):
        kept = "document.querySelector('.placement-panel .tanks .vram .figures').innerText"
        self.page.attendre("!!document.querySelector('.pc-reserve.unanswered')")
        before = self.js(kept)
        self.click("document.querySelector('.pc-reserve input[value=games]')")
        self.page.attendre("!document.querySelector('.pc-reserve.unanswered')")
        self.page.attendre("%s !== %s" % (kept, json.dumps(before)))
        self.assertEqual(T.A.settings()["usage_pc"], "games")

    def test_the_length_of_the_conversation_is_planned(self):
        slider = PANEL + ".querySelector('.context input')"
        said = PANEL + ".querySelector('.tanks .vram .visually-hidden').innerText"
        before = self.js(said)
        self.js("(s => { s.value = '0'; s.dispatchEvent(new Event('input', {bubbles: true})); })(%s)" % slider)
        self.page.attendre("%s !== %s" % (said, json.dumps(before)))
        self.assertIn("4", self.js(PANEL + ".querySelector('.context output').innerText"))

    def test_another_model_opens_from_its_card_and_the_panel_closes(self):
        self.click("document.querySelectorAll('.model-card')[1].querySelector('[aria-expanded]')")
        second = self.js("document.querySelectorAll('.model-card')[1].dataset.model")
        self.page.attendre("%s?.dataset.model === %s" % (PANEL, json.dumps(second)))
        self.click("document.querySelector('.placement-panel .close')")
        self.page.attendre("!%s" % PANEL)

    def test_a_model_that_is_here_is_measured_and_its_own_figure_is_shown(self):
        kept = T.A.DATA / engine_metrics.FILE
        kept.unlink(missing_ok=True)
        self.addCleanup(lambda: kept.unlink(missing_ok=True))
        engine = engines.ENGINES["ollama"]
        here = {"actif": True, "installes": T.INSTALLES, "tailles": dict.fromkeys(T.INSTALLES, 5_200_000_000)}
        read = [{"jetons": 500, "tok_s": 40.0}, {"jetons": 3000, "tok_s": 37.5}]
        for patch in (
            mock.patch.object(type(engine), "models", lambda _engine: here),  # the fake engine tells no size
            mock.patch.object(engine_metrics.engine_bench, "reading", lambda *_: read),  # nor how fast it reads
        ):
            patch.start()
            self.addCleanup(patch.stop)
        self.page.aller(T.BASE + "/app/?again=%s#/models/installed" % time.time())
        self.click(
            "[...document.querySelectorAll('.model-card button')].find(b => b.innerText.startsWith('Où il se place'))"
        )
        self.page.attendre("!!%s?.querySelector('.tanks')" % PANEL)
        self.assertFalse(self.js("!!%s.querySelector('.speed .measured')" % PANEL), "only a prediction so far")
        self.click(self.button("Mesurer sa vitesse ici"))
        self.page.attendre("!!%s.querySelector('.speed .measured')" % PANEL, 30)
        measure = engine_metrics.load(T.A.DATA)[-1]
        self.assertGreater(measure["prevu"]["tok_s"], 0, "what was predicted is kept beside it")
        self.assertIn("Mesuré ici le", self.js(PANEL + ".querySelector('.speed .measured').innerText"))
        said = " ".join(self.js(PANEL + ".querySelector('.speed').innerText").split())
        self.assertIn("Relire une conversation de 3 000 jetons prend 1 min 20 s avant le premier mot.", said)
        self.assertIn("mesurés ici", self.js(PANEL + ".querySelector('.summary').innerText"))
        self.assertTrue(self.js("!!(%s)" % self.button("Mesurer de nouveau")))
        self.page.attendre("document.querySelector('.model-card .fit-bar .pace').innerText.includes('mesuré ici')")
        if os.environ.get("LUTIN_SCREENSHOTS"):
            self.js(PANEL + ".querySelector('.speed').scrollIntoView({block: 'center'})")

            data = self.page.commande("Page.captureScreenshot", format="png")["data"]
            Path(os.environ["LUTIN_SCREENSHOTS"], "measured.png").write_bytes(base64.b64decode(data))
        self.assertEqual(self.page.erreurs, [])

    def test_the_panel_passes_the_accessibility_checks(self):
        if not AXE.is_file():
            self.skipTest("axe-core is not installed (frontend/: npm ci)")
        self.js(AXE.read_text(encoding="utf-8"))
        for theme in ("light", "dark"):
            self.js("document.documentElement.dataset.theme = '%s'" % theme)
            self.page.attendre(SETTLED)  # the colours fade from one theme to the other: half-way, they are neither's
            found = self.js(
                "axe.run(document.querySelector('.engine-models'), {runOnly: {type: 'tag', values: ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa']}})"
                ".then(r => JSON.stringify(r.violations.map(v => [v.id, v.nodes.slice(0, 3).map(n => n.target.join(' '))])))"
            )
            self.assertEqual(json.loads(found), [], theme)
        self.assertEqual(self.js("window.__violations"), [], "the content policy")
        self.assertEqual(self.page.erreurs, [])


class Optimise(unittest.TestCase):
    """« Optimiser (5 min) » on an installed model of llama.cpp (the search itself: tests/test_llamacpp_sweep.py)."""

    MODEL = "Qwen3-8B-Q4_K_M"
    AT = "document.querySelector('.speed-search')"

    @classmethod
    def setUpClass(cls):
        Placement.setUpClass.__func__(cls)

    def setUp(self):
        engine = llamacpp_engine.LlamaCppEngine
        known = {"profil": hardware.demo_profile(), "quand": time.time() + 3600, "en_cours": False}
        self.kept, self.asked = {}, []
        self.state = {**llamacpp_tuning._blank(), "genre": "options"}
        listed = {
            "installes": [self.MODEL],
            "courant": self.MODEL,
            "actif": True,
            "tailles": {self.MODEL: 5_030_000_000},
        }
        measured = {
            "speed": 41.2,
            "first_token_s": 0.3,
            "when": "2026-01-10 10:00",
            "reading": {"tokens": 12000, "seconds": 9.0},
            "least_free": {"ram": 6_400_000_000, "vram": 1_200_000_000},
        }

        def start(_engine, model, _busy):
            self.asked.append(model)
            usual = {"options": {}, "ecriture": 41.0, "lecture": 1200, "ram_libre": 6e9, "vram_libre": 2e9}
            self.state.update(
                etat="en cours",
                modele=model,
                debut=time.time() - 140,
                essais=[{**usual, "erreur": "", "garde": True}],
            )

        def apply(_engine):
            best = self.state["meilleur"]
            self.kept[self.MODEL] = {**best["options"], "avant": best["avant"], "apres": best["apres"], "date": ""}

        for patch in (
            mock.patch.dict(os.environ, {"LUTIN_TESTS": "1"}),
            mock.patch.dict(model_fit._state, known),
            mock.patch.object(offline, "is_active", lambda *a: False),
            mock.patch.object(engine, "models", lambda self: listed),
            mock.patch.object(measured_speed, "of_model", lambda *a: dict(measured)),
            mock.patch.object(llamacpp_tuning, "view", lambda: json.loads(json.dumps(self.state))),
            mock.patch.object(llamacpp_tuning, "running", lambda: self.state["etat"] == "en cours"),
            mock.patch.object(llamacpp_sweep, "check", lambda *a: []),
            mock.patch.object(llamacpp_sweep, "start", start),
            mock.patch.object(llamacpp_sweep, "apply", apply),
            mock.patch.object(llamacpp_sweep, "forget", lambda _engine, model: self.kept.pop(model)),
            mock.patch.object(llamacpp_sweep, "options_kept", lambda _engine: dict(self.kept)),
        ):
            patch.start()
            self.addCleanup(patch.stop)
        settings = T.A.DATA / "reglages.json"
        before = settings.read_text(encoding="utf-8") if settings.exists() else None
        self.addCleanup(
            lambda: settings.unlink(missing_ok=True) if before is None else settings.write_text(before, "utf-8")
        )
        T.A.save_settings({"moteur": "llamacpp"})
        self.page.aller(T.BASE + "/app/?again=%s#/models/installed" % time.time())
        self.click(
            "[...document.querySelectorAll('button[aria-expanded]')].find(b => b.innerText.includes('Où il se place'))"
        )
        self.page.attendre("!!%s" % self.AT)

    js, click = Placement.js, Placement.click

    def button(self, words):
        return "[...%s.querySelectorAll('button')].find(b => b.innerText.includes(%s))" % (self.AT, json.dumps(words))

    def picture(self, name, at=AT):
        if folder := os.environ.get("LUTIN_SCREENSHOTS"):
            self.js("%s.scrollIntoView({block: 'end'})" % at)
            time.sleep(0.6)
            data = self.page.commande("Page.captureScreenshot", format="png")["data"]
            (Path(folder) / (name + ".png")).write_bytes(base64.b64decode(data))

    def test_the_search_is_followed_applied_and_given_back(self):
        self.assertIn("1,1 Go libres", self.js(PANEL + ".innerText"), "the tightest moment of the measure")
        self.assertEqual(self.asked, [], "nothing is measured before the click")
        self.click(self.button("Optimiser"))
        self.page.attendre("!!%s.querySelector('[role=progressbar]')" % self.AT)
        self.assertEqual(self.asked, [self.MODEL])
        self.picture("sweep-running")
        before = self.state["essais"][0]
        after = {**before, "options": {"ubatch": 2048}, "lecture": 2100, "garde": True}
        refused = {"options": {"ubatch": 2048, "mtp": True}, "ecriture": None, "lecture": None, "garde": False}
        self.state.update(
            etat="fini",
            essais=[before, {**after, "options": {"ubatch": 1024}, "lecture": 1700}, after, {**refused, "erreur": "x"}],
            meilleur={"options": {"ubatch": 2048}, "avant": before, "apres": after},
            conseil="Mieux avec un autre réglage : un long texte est lu 1,8 fois plus vite.",
        )
        self.page.attendre("%s.querySelectorAll('.trials li').length === 4" % self.AT)
        said = self.js(self.AT + ".innerText")
        self.assertIn("1,8 fois plus vite", said)
        self.assertIn("N'a pas démarré", said)
        self.assertEqual(self.kept, {}, "nothing is applied before the click")
        self.picture("sweep-done")
        self.click(self.button("Appliquer"))
        self.page.attendre("!!%s.querySelector('.in-use')" % self.AT)
        self.assertIn("2 048", self.js(self.AT + ".querySelector('.in-use').innerText"))
        self.assertFalse(self.js("!!(%s)" % self.button("Appliquer")), "it is in use: nothing left to apply")
        self.picture("sweep-applied")
        self.click(self.button("Revenir"))
        self.page.attendre("!%s.querySelector('.in-use')" % self.AT)
        self.assertEqual(self.kept, {})
        self.assertEqual(self.page.erreurs, [])

    def test_a_recommended_model_that_is_here_is_measured_while_llama_cpp_sleeps(self):
        """It was named after its repository, which the three buttons looked for in vain, and two of them asked for an engine already started."""
        several = [one for one in T.A._CATALOGUE["modeles"] if len(one.get("precisions") or ()) > 1]
        model = min(several, key=lambda one: one["precisions"][0]["go"])  # it fits the fictitious machine
        name = model_files.installed_name(model["precisions"][0]["fichier"])
        here = {"installes": [name], "actif": True, "tailles": {name: int(model["precisions"][0]["go"] * 1e9)}}
        asked = []

        def measured(_engine, wanted, *_):
            asked.append(("speed", wanted))
            time.sleep(1.0)
            return {"ok": True, "tok_s": 20.0}

        def follows(_engine, wanted, *_):
            asked.append(("limits", wanted))

        self.addCleanup(engine_metrics.STATE.update, en_cours=False, erreur="")
        self.addCleanup(lambda: (T.A.DATA / engine_metrics.FILE).unlink(missing_ok=True))
        engine = llamacpp_engine.LlamaCppEngine
        for patch in (
            mock.patch.object(engine, "models", lambda self: here),
            mock.patch.object(engine, "server_installed", lambda self: Path("llama-server")),
            mock.patch.object(engine, "server_ready", lambda self: Path("llama-server")),
            mock.patch.object(engine, "version", lambda self: "1"),
            mock.patch.object(engine, "is_external", lambda self: False),
            mock.patch.object(model_compat, "roles_for", lambda *a: {"polyvalent": mock.Mock(id="x", modele=model)}),
            mock.patch.object(engine_metrics.engine_bench, "measure", measured),
            mock.patch.object(engine_metrics.engine_bench, "reading", lambda *_: []),
            mock.patch.object(model_limits, "_measure", follows),
        ):
            patch.start()
            self.addCleanup(patch.stop)
        self.page.aller(T.BASE + "/app/?again=%s#/models/recommended" % time.time())
        self.page.attendre("!!%s" % self.AT)
        in_panel = "[...%s.querySelectorAll('button')].find(b => b.innerText.includes(%s))"
        self.click(in_panel % (PANEL, json.dumps("Mesurer de nouveau")))
        limits = in_panel % ("document.querySelector('.model-limits')", json.dumps("Mesurer"))
        self.page.attendre(
            "(%s)?.disabled === true" % limits
        )  # one measure at a time: its button waits for the end of the first
        self.page.attendre("(%s)?.disabled === false" % limits, 30)
        self.click(limits)
        for _ in range(200):
            if len(asked) > 1:
                break
            time.sleep(0.05)
        self.assertEqual(asked, [("speed", name), ("limits", name)])
        self.click(self.button("Optimiser"))
        self.page.attendre("!!%s.querySelector('[role=progressbar]')" % self.AT)
        self.assertEqual(self.asked, [name])
        self.assertFalse(self.js("!!%s.querySelector('.problem')" % PANEL))
        self.assertEqual(self.page.erreurs, [])

    def test_how_far_the_model_follows_is_shown_and_can_be_ignored(self):
        at = "document.querySelector('.model-limits')"
        words = "[...%s.querySelectorAll('button')].find(b => b.innerText.includes(%s))"
        self.addCleanup((T.A.DATA / model_limits.FILE).unlink, missing_ok=True)
        self.addCleanup(engine_metrics.STATE.update, en_cours=False)

        def launch(engine, model, _window, _thinks):
            engine_metrics.STATE.update(en_cours=True)
            held = [{"jetons": 4100, "trouves": 3, "s": 2.0}, {"jetons": 8200, "trouves": 3, "s": 4.0}]
            model_limits.PROGRESS.update(
                moteur=engine.id, modele=model, etape="longueur", essais=held, arret=False, termine=False
            )

        with mock.patch.object(model_limits, "launch", launch):
            self.click(words % (at, json.dumps("Mesurer")))
            self.page.attendre("!!%s.querySelector('.scale .next')" % at)
        self.assertEqual(self.js(at + ".querySelectorAll('.scale .held').length"), 2)
        self.picture("limits-running", at)
        trials = [*model_limits.PROGRESS["essais"], {"jetons": 16100, "trouves": 1, "s": 9.0}]
        thinking = {"questions": 8, "sans": 4, "avec": 7, "sans_s": 12.0, "avec_s": 95.0}
        entry = {"date": "2026-01-10", "essais": trials, "fenetre": 11776, "reflexion": thinking}
        model_limits._write(lambda entries: entries.update({"llamacpp|" + self.MODEL: entry}))
        model_limits.PROGRESS.update(termine=True)
        engine_metrics.STATE.update(en_cours=False)
        self.page.attendre("!!%s.querySelector('.scale .lost')" % at)
        said = self.js(at + ".innerText")
        self.assertIn("puis il oublie", said)
        self.assertIn("7 bonnes réponses sur 8 au lieu de 4", said)
        self.picture("limits-done", at)
        self.assertFalse(T.A.settings()["reflexion"], "nothing is switched before the click")
        self.click(words % (at, json.dumps("Allumer la réflexion")))
        self.page.attendre("!(%s)" % (words % (at, json.dumps("Allumer la réflexion"))))
        self.assertTrue(T.A.settings()["reflexion"])
        self.click(at + ".querySelector('input[type=checkbox]')")
        self.page.attendre("!!%s.querySelector('.scale.ignored')" % at)
        self.assertIsNone(model_limits.window_of("llamacpp", self.MODEL))
        self.assertEqual(self.page.erreurs, [])


if __name__ == "__main__":
    unittest.main()
