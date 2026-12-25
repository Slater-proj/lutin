"""The numbered web sources of an answer (3.0), in a real Chrome against a real server: a number opens the exact passage, the closest sentence
is marked, a page that was not opened says so. The results come from the real tool, the network is not touched. Skipped without a build of
the interface or without a browser. SHOTS=<folder> keeps a picture of each state."""

import base64
import os
import shutil
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import test_engine as T

import cdp  # noqa: E402
from lutin import store, web, web_app  # noqa: E402
from test_web_app_chat import AXE, CHROME, WATCH  # noqa: E402
from test_web_app_online import SETTLED  # noqa: E402

FOUND = [
    {"titre": "The town of Orle", "url": "https://www.town.example/orle", "extrait": "A small town on a river."},
    {"titre": "The bridges of the valley, from 1850 to today", "url": "https://bridges.example/history", "extrait": ""},
    {"titre": "Weather", "url": "https://weather.example/", "extrait": "Rain on Tuesday."},
]
PAGES = {
    "https://www.town.example/orle": "The town of Orle has four thousand people. Its market is held on Tuesdays in front of the church.",
    "https://bridges.example/history": "Every town of the valley wanted its bridge, and most were built by the same company.\n"
    "The bridge over the Orle was opened in 1931. It was closed to lorries in 2004, after an inspection found rust.\n"
    + "The other bridges of the valley are older and narrower than this one. "
    * 12,
}
ANSWER = (
    "The bridge over the Orle was opened in **1931** [2]. It has been closed to lorries since 2004 [2].\n\n"
    "- The town has about four thousand people [1]\n- Elephants cross it every winter [1, 3]\n\nNot a source: [9]."
)


class Sources(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not web_app.built():
            raise unittest.SkipTest("no build of the interface in this copy (frontend/: npm ci, npm run build)")
        if not CHROME:
            raise unittest.SkipTest("no browser found (variable CHROME to name one)")
        profile = tempfile.mkdtemp(prefix="lutin-chrome-")
        cls.addClassCleanup(shutil.rmtree, profile, True)
        cls.page = cdp.Page(CHROME, profile, "1280,900")
        cls.addClassCleanup(cls.page.fermer)
        cls.page.commande("Page.addScriptToEvaluateOnNewDocument", source=WATCH)

    def shot(self, name):
        if os.environ.get("SHOTS"):
            self.page.attendre(SETTLED)
            data = self.page.commande("Page.captureScreenshot", format="png")["data"]
            Path(os.environ["SHOTS"]).mkdir(parents=True, exist_ok=True)
            Path(os.environ["SHOTS"], name + ".png").write_bytes(base64.b64decode(data))

    def open(self, answer):
        with (
            mock.patch.object(web, "search_results", return_value=(FOUND, [])),
            mock.patch.object(web, "web_download", side_effect=lambda url, *a, **k: (url, "text/plain", PAGES[url])),
        ):
            result = web.tool_web_search("bridge Orle opened people", 5, {"web": True}, 2)
        c = T.A.conv_new()
        c["titre"] = "The bridge"
        call = {"function": {"name": "web_chercher", "arguments": {"requete": "bridge Orle opened people"}}}
        c["messages"] = [
            {"role": "user", "content": "When was the bridge of Orle opened?"},
            {"role": "assistant", "content": "", "tool_calls": [call]},
            {"role": "tool", "tool_name": "web_chercher", "content": result},
            {"role": "assistant", "content": answer},
        ]
        store.write(c)
        self.addCleanup(T.A.conv_delete, c["id"])
        self.page.aller(T.BASE + "/app/?again=%s#/chat/%s" % (time.time(), c["id"]))
        self.page.attendre("!!document.querySelector('.web-sources')")

    def text(self, where):
        return self.page.evaluer("(document.querySelector('%s') || {innerText: ''}).innerText" % where)

    def test_a_number_opens_the_passage_it_rests_on(self):
        p = self.page
        self.open(ANSWER)
        self.assertEqual(
            p.evaluer("[...document.querySelectorAll('.cite')].map(b => b.innerText)"), ["2", "2", "1", "1", "3"]
        )
        written = p.evaluer(
            "[...document.querySelectorAll('.thread *')].flatMap(e => [...e.childNodes].map(n => n.data || '')).join('')"
        )  # as they are, its no-break space with them
        self.assertIn("Not a source:\xa0[9].", written, "an unknown number stays a text")
        self.assertEqual(
            p.evaluer("[...document.querySelectorAll('.web-sources .n')].map(b => b.innerText)"), ["2", "1", "3"]
        )
        self.shot("sources-answer")
        p.evaluer("document.querySelectorAll('.cite')[0].click()")
        p.attendre("!!document.querySelector('mark')")
        self.assertEqual(self.text("mark"), "The bridge over the Orle was opened in 1931.")
        self.assertIn("was opened in 1931", self.text(".claim"))
        self.shot("sources-panel")
        p.attendre(SETTLED)
        self.assertLessEqual(p.evaluer("document.documentElement.scrollWidth - innerWidth"), 0)
        if AXE.is_file():
            p.evaluer(AXE.read_text("utf-8"))
            found = p.evaluer(
                "axe.run(document, {runOnly: ['wcag2a', 'wcag2aa', 'wcag21aa', 'wcag22aa']}).then(r => r.violations.map(v => v.id + ' ' + v.nodes[0].html.slice(0, 200)))"
            )
            self.assertEqual(found, [])
        p.evaluer("document.querySelectorAll('.cite')[1].click()")
        p.attendre("document.querySelector('mark')?.innerText.includes('2004')")
        p.evaluer("document.querySelectorAll('.cite')[3].click()")
        p.attendre(
            "!document.querySelector('mark') && document.querySelector('.claim').innerText.includes('Elephants')"
        )
        self.assertIn("Aucune phrase", self.page.evaluer("document.body.innerText"))
        p.evaluer("document.querySelectorAll('.cite')[4].click()")
        p.attendre('document.body.innerText.includes("n\'a pas ouvert cette page")')
        self.assertEqual(p.erreurs, [])

    def test_an_answer_that_cites_nothing_says_so(self):
        self.open("The bridge is old.")
        self.assertIn("ne cite pas", self.text(".web-sources"))
        self.assertEqual(
            self.page.evaluer("document.querySelectorAll('.web-sources .page').length"), 2, "the pages read"
        )

    def test_the_figures_no_page_holds_are_named(self):
        self.open("The bridge was opened in 1931 [2] and is **48 metres** long. It was painted by 77 people in 1987.")
        self.assertIn("dans aucune des pages lues : 48 metres · 77 people · 1987", self.text(".web-sources .unread"))
        self.shot("sources-figures")
        self.open(ANSWER)
        self.assertEqual(self.text(".web-sources .unread"), "", "every figure was read")

    def test_on_a_phone_nothing_is_wider_than_the_screen(self):
        p = self.page
        p.commande("Emulation.setDeviceMetricsOverride", width=390, height=844, deviceScaleFactor=1, mobile=True)
        self.addCleanup(p.commande, "Emulation.clearDeviceMetricsOverride")
        self.open(ANSWER)
        self.assertLessEqual(p.evaluer("document.documentElement.scrollWidth"), 390)
        self.shot("sources-phone")


if __name__ == "__main__":
    unittest.main()
