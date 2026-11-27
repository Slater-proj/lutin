"""Web search: Tavily, Exa and Perplexity (personal key). Only the RESULTS are taken (Lutin's own model answers itself), the key is
never returned, the order of trial is respected."""

import json
import os
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import context  # noqa: F401

_TEMP = Path(tempfile.mkdtemp(prefix="lutin-fournisseurs-"))
for key, value in {
    "LUTIN_RACINE": str(_TEMP / "projet"),
    "LUTIN_DONNEES": str(_TEMP / "donnees"),
    "LUTIN_MEMOIRE": str(_TEMP / "memoire"),
    "LUTIN_SANS_DEMARRAGE": "1",
    "LUTIN_SANS_GARDE": "1",
}.items():
    os.environ.setdefault(key, value)
for d in ("projet", "donnees", "memoire"):
    (_TEMP / d).mkdir(exist_ok=True)

RECEIVED = []
REPLIES = {
    "/tavily/search": {
        "answer": "RÉPONSE TOUTE FAITE À IGNORER",
        "results": [
            {
                "title": "T1",
                "url": "https://exemple.org/a?utm_source=x",
                "content": "extrait tavily",
                "published_date": "2026-05-02",
            },
            {"title": "sans adresse"},
        ],
    },
    "/exa/search": {
        "results": [
            {
                "title": "E1",
                "url": "https://exemple.net/b",
                "text": "  extrait   exa\n sur deux lignes ",
                "publishedDate": "2026-04-30T10:00:00.000Z",
            }
        ]
    },
    "/perplexity/search": {
        "results": [
            {"title": "P1", "url": "https://exemple.com/c", "snippet": "extrait perplexity", "date": "2026-05-01"}
        ],
        "id": "x",
    },
}


class FakeServer(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        RECEIVED.append((self.path, {k.lower(): v for k, v in self.headers.items()}, body))
        d = json.dumps(REPLIES.get(self.path, {})).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(d)))
        self.end_headers()
        self.wfile.write(d)


SERVER = ThreadingHTTPServer(("127.0.0.1", 0), FakeServer)
threading.Thread(target=SERVER.serve_forever, daemon=True).start()
BASE = "http://127.0.0.1:%d" % SERVER.server_address[1]
os.environ["LUTIN_TAVILY_URL"] = BASE + "/tavily"  # before importing lutin.web_search
os.environ["LUTIN_EXA_URL"] = BASE + "/exa"
os.environ["LUTIN_PERPLEXITY_URL"] = BASE + "/perplexity"

from lutin import core as _m  # noqa: E402,F401  (before the others: otherwise a circular import)
from lutin import web_search, web  # noqa: E402


class Providers(unittest.TestCase):
    def setUp(self):
        RECEIVED.clear()
        c = _m.DATA / "recherche.json"
        c.unlink(missing_ok=True)
        web_search.CURRENT.v = {}
        self.addCleanup(setattr, web_search.CURRENT, "v", {})

    def test_keys_are_never_returned(self):
        v = web_search.save(
            tavily_cle="tvly-abcdefghij1234", exa_cle="exa-key-1234567890", perplexity_cle="pplx-abcdefghij5678"
        )
        self.assertTrue(v["tavily"] and v["exa"] and v["perplexity"])
        self.assertEqual((v["tavily_fin"], v["exa_fin"], v["perplexity_fin"]), ("1234", "7890", "5678"))
        self.assertNotIn("tvly-abcdefghij1234", json.dumps(v))
        v = web_search.save(exa_cle="")
        self.assertFalse(v["exa"])
        self.assertTrue(v["tavily"], "retirer une clé ne touche pas les autres")

    def test_invalid_key_refused(self):
        for name in ("tavily_cle", "exa_cle", "perplexity_cle"):
            with self.assertRaises(ValueError):
                web_search.save(**{name: "pas de espaces ni é"})

    def test_order_of_trial(self):
        web_search.save(
            tavily_cle="tvly-abcdefghij1234",
            exa_cle="exa-key-1234567890",
            perplexity_cle="pplx-abcdefghij5678",
            brave_cle="BSAbravekey12345",
        )
        self.assertEqual([n for n, _ in web_search.configured_providers()], ["brave", "tavily", "exa", "perplexity"])
        self.assertEqual(
            [n for n, _ in web.engines_of_search()][-2:],
            ["duckduckgo", "bing"],
            "les moteurs sans clé restent le dernier recours",
        )
        state = {e["nom"]: e["configure"] for e in web.state_engines()}
        self.assertTrue(state["tavily"] and state["exa"] and state["perplexity"] and not state["duckduckgo"])

    def test_tavily_keeps_the_results_and_ignores_the_ready_made_answer(self):
        web_search.save(tavily_cle="tvly-abcdefghij1234")
        web_search.CURRENT.v = {"periode": "semaine", "actualites": True}
        r = web_search.results_tavily("lutin assistant")
        self.assertEqual(
            r,
            [
                {
                    "titre": "T1",
                    "url": "https://exemple.org/a?utm_source=x",
                    "extrait": "extrait tavily",
                    "date": "2026-05-02",
                }
            ],
        )
        path, heads, body = RECEIVED[0]
        self.assertEqual(path, "/tavily/search")
        self.assertEqual(heads["authorization"], "Bearer tvly-abcdefghij1234")
        self.assertEqual((body["time_range"], body["topic"], body["include_answer"]), ("week", "news", False))
        self.assertNotIn("RÉPONSE TOUTE FAITE", json.dumps(r))

    def test_exa(self):
        web_search.save(exa_cle="exa-key-1234567890")
        web_search.CURRENT.v = {"periode": "jour"}
        r = web_search.results_exa("question précise")
        self.assertEqual(
            (r[0]["titre"], r[0]["extrait"], r[0]["date"]), ("E1", "extrait exa sur deux lignes", "2026-04-30")
        )
        _path, heads, body = RECEIVED[0]
        self.assertEqual(heads["x-api-key"], "exa-key-1234567890")
        self.assertIn("startPublishedDate", body)
        self.assertEqual(body["contents"]["text"]["maxCharacters"], 600)

    def test_perplexity_search_api_no_written_answer(self):
        web_search.save(perplexity_cle="pplx-abcdefghij5678")
        web_search.CURRENT.v = {"periode": "mois", "site": "exemple.com"}
        r = web_search.results_perplexity("actualité")
        self.assertEqual((r[0]["titre"], r[0]["extrait"]), ("P1", "extrait perplexity"))
        path, heads, body = RECEIVED[0]
        self.assertEqual(path, "/perplexity/search")
        self.assertEqual(heads["authorization"], "Bearer pplx-abcdefghij5678")
        self.assertEqual(body["search_recency_filter"], "month")
        self.assertIn("site:exemple.com", body["query"])
        self.assertNotIn("messages", body, "aucun modèle de chat n'est appelé : seulement la recherche")

    def test_without_key_a_clear_error(self):
        for f in (web_search.results_tavily, web_search.results_exa, web_search.results_perplexity):
            with self.assertRaises(_m.ToolError) as e:
                f("x")
            self.assertIn("clé", str(e.exception).lower())

    def test_full_search_goes_through_the_provider_and_cleans_it(self):
        web_search.save(tavily_cle="tvly-abcdefghij1234")
        web.SEARCH_CACHE.clear()
        web.BLOCKED.clear()
        found, _raisons = web.search_results("lutin assistant local", 5)
        self.assertEqual(found[0]["source"], "tavily")
        self.assertEqual(found[0]["url"], "https://exemple.org/a", "l'adresse est nettoyée de son suivi")


if __name__ == "__main__":
    unittest.main()
