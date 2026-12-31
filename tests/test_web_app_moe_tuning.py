"""« Trouver le meilleur réglage » of llama.cpp (lutin.llamacpp_tuning, 2.1) in the page, in a real Chrome against a real server.

What is fixed here: under the advanced settings of llama.cpp, when its server can keep experts on the processor, the card
explains the search; a finished search shows each setting tried with its speed (or that it did not start), the proposed
one marked, and « Appliquer » saves that setting like the field above (nothing before the click); the card passes the
automatic accessibility checks. The search itself is tested in tests/test_llamacpp_tuning.py.
Skipped without a build of the interface (frontend/: npm ci, npm run build) or without a browser (variable CHROME to name one)."""

import json
import shutil
from pathlib import Path
import tempfile
import time
import unittest
from unittest import mock

import test_engine as T  # the fake engine and a server at the " this machine " level (imported as a module: its tests do not run here)

import cdp  # noqa: E402
from lutin import llamacpp_engine, llamacpp_tuning, web_app  # noqa: E402
from test_web_app_chat import AXE, CHROME, SETTLED, WATCH  # noqa: E402  # the browser lookup and the policy watcher of the Chat page test

DONE = {
    "etat": "fini",
    "genre": "experts",
    "modele": "qwen3-30b-a3b",
    "couches": 40,
    "actuel": 40,
    "essais": [
        {"n_cpu_moe": 0, "vitesse": 11.0, "erreur": ""},
        {"n_cpu_moe": 40, "vitesse": 10.0, "erreur": ""},
        {"n_cpu_moe": 20, "vitesse": 16.5, "erreur": ""},
        {"n_cpu_moe": 10, "vitesse": None, "erreur": "cudaMalloc failed: out of memory"},
    ],
    "meilleur": 20,
    "conseil": "Le plus rapide : les experts de 20 couches sur le processeur (16.5 jetons/s).",
    "erreur": "",
    "debut": 0.0,
    "fin": 0.0,
    "arret": False,
}


class MoeTuningCard(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not web_app.built():
            raise unittest.SkipTest("no build of the interface in this copy (frontend/: npm ci, npm run build)")
        if not CHROME:
            raise unittest.SkipTest("no browser found (variable CHROME to name one)")
        profile = tempfile.mkdtemp(prefix="lutin-chrome-")
        cls.addClassCleanup(shutil.rmtree, profile, True)
        cls.page = cdp.Page(CHROME, profile, "1280,1400")
        cls.addClassCleanup(cls.page.fermer)
        cls.page.commande("Page.addScriptToEvaluateOnNewDocument", source=WATCH)

    def setUp(self):
        self.saved = []
        engine = llamacpp_engine.LlamaCppEngine
        for patch in (
            mock.patch.object(engine, "option_available", lambda self, option: True),
            mock.patch.object(llamacpp_tuning, "view", lambda: json.loads(json.dumps(DONE))),
            # what « Appliquer » saves, without touching the settings of this machine
            mock.patch.object(llamacpp_engine, "apply_settings", lambda engine, changes: self.saved.append(changes)),
        ):
            patch.start()
            self.addCleanup(patch.stop)

    def click(self, expression):
        self.page.attendre("!!(%s)" % expression)
        self.page.evaluer("(%s).click()" % expression)

    def open_llamacpp(self):
        p = self.page
        p.aller(T.BASE + "/app/?again=%s#/models" % time.time())
        self.click("[...document.querySelectorAll('.models .sections a')].find(b => b.innerText === 'Moteurs')")
        card = "[...document.querySelectorAll('.engines .card')].find(c => c.querySelector('strong').innerText.includes('llama.cpp'))"
        self.click("%s.querySelector('button[aria-expanded]')" % card)
        p.attendre("!!document.querySelector('.engine-settings .moe-tuning table')")

    def axe(self, where):
        if not AXE.is_file():
            return
        p = self.page
        if not p.evaluer("typeof axe === 'object'"):
            p.evaluer(AXE.read_text(encoding="utf-8"))
        p.attendre(SETTLED)  # half-way through a fade, the colours are not those of the design
        found = json.loads(
            p.evaluer(
                "axe.run(document.querySelector('.moe-tuning'), {runOnly: {type: 'tag', values: ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa']}}).then(r => JSON.stringify(r.violations.map(v => ({id: v.id, help: v.help, nodes: v.nodes.slice(0, 3).map(n => n.target.join(' '))}))))"
            )
        )
        self.assertEqual(found, [], "accessibility violations %s: %s" % (where, json.dumps(found, ensure_ascii=False)))

    def test_only_the_models_with_experts_can_be_picked(self):
        # 2.1.0rc3 (maintainer): a dense model could be picked, then the search said there was nothing to look for.
        p = self.page
        with mock.patch.object(
            llamacpp_tuning, "candidates", lambda engine: [("qwen3-4b", False), ("qwen3-30b-a3b", True)]
        ):
            self.open_llamacpp()
            p.attendre("!!document.querySelector('.moe-tuning select option')")
            self.assertEqual(
                json.loads(
                    p.evaluer("JSON.stringify([...document.querySelectorAll('.moe-tuning option')].map(o => o.value))")
                ),
                ["qwen3-30b-a3b"],
            )
        with mock.patch.object(llamacpp_tuning, "candidates", lambda engine: [("qwen3-4b", False)]):
            self.open_llamacpp()
            p.attendre("document.querySelector('.moe-tuning').innerText.includes('à experts')")
            card = p.evaluer("document.querySelector('.moe-tuning').innerText")
            self.assertIn("Aucun de tes modèles llama.cpp n'est « à experts »", card)
            self.assertFalse(p.evaluer("!!document.querySelector('.moe-tuning select')"), "nothing to pick")
        self.assertEqual(p.evaluer("window.__violations"), [], "the content security policy blocked something")

    def test_the_ngram_speculation_is_shown_on_and_can_be_turned_off(self):
        p = self.page
        engine = llamacpp_engine.LlamaCppEngine
        listed = "--n-cpu-moe --spec-type [none|ngram-cache]"
        with (
            mock.patch.object(engine, "server_ready", lambda self: Path("llama-server")),
            mock.patch.object(llamacpp_engine.command_line, "server_help", lambda exe: listed),
        ):
            self.open_llamacpp()
            box = "[...document.querySelectorAll('.engine-settings label.check')].find(l => l.innerText.includes('n-gram'))"
            p.attendre("!!(%s)" % box)
            self.assertTrue(p.evaluer("%s.querySelector('input').checked" % box), "on by default")
            p.evaluer("%s.querySelector('input').click()" % box)
            # the « Enregistrer » of the advanced settings: the first actions after the pinned version
            self.click(
                "(() => { let e = document.querySelector('.engine-settings input[placeholder=\"b6500\"]').closest('label'); while (e && !e.classList.contains('actions')) e = e.nextElementSibling; return e && e.querySelector('button'); })()"
            )
            end = time.time() + 10
            while time.time() < end and not any("speculation_ngram" in k for k in self.saved):
                time.sleep(0.1)
        self.assertIn(False, [k.get("speculation_ngram") for k in self.saved if "speculation_ngram" in k], self.saved)
        self.assertEqual(p.evaluer("window.__violations"), [], "the content security policy blocked something")

    def test_a_finished_search_shows_each_setting_and_applies_the_proposed_one_on_click(self):
        p = self.page
        self.open_llamacpp()
        card = p.evaluer("document.querySelector('.moe-tuning').innerText")
        self.assertIn("Trouver le meilleur réglage", card)
        self.assertIn("16.5 jetons/s", card)
        self.assertIn("n'a pas démarré", card)
        self.assertNotIn("cudaMalloc", card, "the raw log stays out of the table")
        self.assertIn("(actuel)", p.evaluer("document.querySelectorAll('.moe-tuning tbody tr')[1].innerText"))
        self.assertEqual(
            p.evaluer(
                "[...document.querySelectorAll('.moe-tuning tbody tr')].findIndex(r => r.classList.contains('best'))"
            ),
            2,
        )
        self.assertEqual(self.saved, [], "nothing is applied before the click")
        self.axe("on the search for the best experts placement")
        self.click(
            "[...document.querySelectorAll('.moe-tuning button')].find(b => b.innerText.startsWith('Appliquer'))"
        )
        end = time.time() + 10
        while time.time() < end and not any(k.get("n_cpu_moe") == 20 for k in self.saved):
            time.sleep(0.1)
        self.assertTrue(any(k.get("n_cpu_moe") == 20 for k in self.saved), self.saved)
        self.assertEqual(p.evaluer("window.__violations"), [], "the content security policy blocked something")


if __name__ == "__main__":
    unittest.main()
