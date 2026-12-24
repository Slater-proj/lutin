"""What leaves the machine: queries cleaned before an external service, log of the sends, /web preview, a SearXNG at home not concerned."""

import http.client
import json
import os
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

import context  # noqa: F401

_TEMP = Path(tempfile.mkdtemp(prefix="lutin-sorties-"))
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

from lutin import core as A  # noqa: E402
from lutin import web_search, outbound, trajectory, web  # noqa: E402
from lutin.serving import LutinServer  # noqa: E402


class Cleaning(unittest.TestCase):
    def test_what_must_never_leave_is_removed(self):
        cases = [
            ("contacter jean.dupont@example.com pour devis", "adresse e-mail", "jean.dupont"),
            ("appeler 06 12 34 56 78 demain", "numéro de téléphone", "06 12"),
            ("appeler +33 6 12 34 56 78 demain", "numéro de téléphone", "+33"),
            ("clé sk-abcdefghijklmnop1234 ne marche pas", "clé ou jeton secret", "sk-abc"),
            ("carte 4111 1111 1111 1111 refusée", "numéro de carte bancaire", "4111"),
            ("virement FR76 3000 6000 0112 3456 7890 189 erreur", "IBAN", "FR76"),
            ("pourquoi 192.168.1.20 ne répond pas", "adresse du réseau local", "192.168"),
            ("erreur dans C:\\Users\\marie\\Documents\\x.txt", "chemin contenant un nom d'utilisateur", "marie"),
            ("fichier /home/marie/projet/app.py introuvable", "chemin contenant un nom d'utilisateur", "marie"),
            ("token 9f8e7d6c5b4a39281706f5e4d3c2b1a0aa bloqué", "clé ou jeton secret", "9f8e7d6c"),
            # the shared detector (V2 F-8): a password in an address is a secret, not an e-mail address
            ("erreur postgres://app:" + "Hu8sk" + "2Lq0x@db.local/app", "clé ou jeton secret", "Hu8sk"),
            ("Authorization: Bearer " + "eyQ7" + "x" * 30 + " refusé", "clé ou jeton secret", "eyQ7"),
        ]
        for text, category, vanished in cases:
            clean, removed = outbound.clean_query(text)
            self.assertIn(category, removed, text)
            self.assertNotIn(vanished, clean, text)

    def test_a_normal_question_is_not_touched(self):
        for text in (
            "prix du kWh en France en 2026",
            "python 3.12.4 asyncio timeout",
            "version 10.2.1 de node",
            "date 12 03 2024 rapport",
            "numéro 4111 1111 1111 1112 invalide luhn",
            "iPhone 15 Pro Max 256 Go",
            "résultats du match 3-2 hier soir",
        ):
            clean, removed = outbound.clean_query(text)
            self.assertEqual((clean, removed), (text, []), text)

    def test_glued_addresses_are_all_found(self):
        found = [match.group() for match in outbound._EMAIL.finditer("a@b.fr+c.d@e.fr, x+y@z.org..w@v.net")]
        self.assertEqual(found, ["a@b.fr", "+c.d@e.fr", "x+y@z.org", "..w@v.net"])
        self.assertEqual(trajectory._EMAIL.pattern, outbound._EMAIL.pattern, "the export looks for the same addresses")

    def test_a_very_long_word_does_not_take_minutes(self):
        started = time.perf_counter()
        for piece in ("x", "a@", "a."):
            self.assertIsNone(outbound._EMAIL.search(piece * 100_000))
        self.assertLess(time.perf_counter() - started, 20)  # 0.4 s here, against several minutes before

    def test_a_wholly_personal_query_becomes_empty(self):
        self.assertEqual(outbound.clean_query("jean@example.com")[0], "")


class Log(unittest.TestCase):
    def setUp(self):
        outbound.clear()

    def test_record_read_clear_and_bound(self):
        outbound.record("tavily", "une requête", ["adresse e-mail"], True)
        outbound.record("exa", "autre", [], False)
        e = outbound.read()
        self.assertEqual(
            [(x["service"], x["ok"]) for x in e], [("exa", False), ("tavily", True)], "le plus récent d'abord"
        )
        self.assertEqual(e[1]["retire"], ["adresse e-mail"])
        for i in range(outbound.MAX_ENTRIES + 80):
            outbound.record("duckduckgo", "q%d" % i, [], True)
        assert len(outbound.read(1000)) <= outbound.MAX_ENTRIES
        outbound.clear()
        self.assertEqual(outbound.read(), [])

    def test_an_unreadable_log_does_not_crash(self):
        outbound._path().write_text('pas du json\n{"service": "x"}\n', encoding="utf-8")
        self.assertEqual([x["service"] for x in outbound.read()], ["x"])

    def test_a_very_long_query_is_cut(self):
        outbound.record("bing", "x" * 5000)
        self.assertLessEqual(len(outbound.read()[0]["requete"]), 300)


class AtHome(unittest.TestCase):
    def test_local_searxng_is_not_external_the_others_are(self):
        for address, expected in (
            ("http://127.0.0.1:8080", True),
            ("http://192.168.1.20:8080", True),
            ("http://searxng:8080", True),
            ("http://nas.local:8080", True),
            ("https://searx.exemple.org", False),
            ("http://8.8.8.8:8080", False),
        ):
            with mock.patch.object(
                web_search, "allowed_host", lambda a=address: web_search.urllib.parse.urlparse(a).hostname
            ):
                self.assertEqual(web_search.is_at_home("searxng"), expected, address)
        for name in ("brave", "tavily", "exa", "perplexity", "duckduckgo", "bing"):
            self.assertFalse(web_search.is_at_home(name))


class SearchAndLog(unittest.TestCase):
    def setUp(self):
        outbound.clear()
        web.SEARCH_CACHE.clear()
        web.BLOCKED.clear()

    def test_the_external_service_gets_the_cleaned_query_and_the_send_is_noted(self):
        received = []

        def fake(requete):
            received.append(requete)
            return [{"titre": "T", "url": "https://exemple.org/a", "extrait": "e", "date": ""}]

        with mock.patch.object(web, "engines_of_search", lambda: [("tavily", fake)]):
            found, _raisons = web.search_results("aide pour jean@example.com sur le kWh", 5)
        self.assertEqual(received, ["aide pour sur le kWh"])
        self.assertTrue(found)
        e = outbound.read()[0]
        self.assertEqual(
            (e["service"], e["requete"], e["retire"], e["ok"]),
            ("tavily", "aide pour sur le kWh", ["adresse e-mail"], True),
        )
        self.assertNotIn("jean@example.com", json.dumps(outbound.read()), "l'adresse n'est même pas dans le journal")

    def test_a_searxng_at_home_gets_the_query_as_it_is_without_log(self):
        received = []
        with (
            mock.patch.object(
                web,
                "engines_of_search",
                lambda: [
                    (
                        "searxng",
                        lambda q: (
                            received.append(q)
                            or [{"titre": "T", "url": "https://exemple.org/b", "extrait": "e", "date": ""}]
                        ),
                    )
                ],
            ),
            mock.patch.object(web_search, "is_at_home", lambda name: name == "searxng"),
        ):
            web.search_results("contacter jean@example.com", 5)
        self.assertEqual(received, ["contacter jean@example.com"])
        self.assertEqual(outbound.read(), [])

    def test_a_wholly_personal_query_is_sent_nowhere(self):
        calls = []
        with mock.patch.object(web, "engines_of_search", lambda: [("exa", lambda q: calls.append(q) or [])]):
            found, reasons = web.search_results("jean@example.com", 5)
        self.assertEqual((calls, found), ([], []))
        self.assertIn("données personnelles", " ".join(reasons))
        self.assertEqual(outbound.read(), [])

    def test_a_failure_is_noted_too(self):
        def broke(requete):
            raise A.ToolError("HTTP 500")

        with mock.patch.object(web, "engines_of_search", lambda: [("perplexity", broke)]):
            web.search_results("question simple", 5)
        self.assertFalse(outbound.read()[0]["ok"])


class Api(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from lutin import security as S

        cls.serveur = LutinServer(("127.0.0.1", 0), A.Handler)
        threading.Thread(target=cls.serveur.serve_forever, daemon=True).start()
        cls.port = cls.serveur.server_address[1]
        cls.avant = A.SECURITY
        A.SECURITY = S.Security(niveau=S.LOCAL)

    @classmethod
    def tearDownClass(cls):
        A.SECURITY = cls.avant
        cls.serveur.shutdown()

    def call(self, method, path, body=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        h = {"Host": "127.0.0.1:%d" % self.port, "X-Token": A.TOKEN}
        data = json.dumps(body).encode() if body is not None else None
        if data:
            h["Content-Type"] = "application/json"
        c.request(method, path, body=data, headers=h)
        r = c.getresponse()
        text = r.read().decode("utf-8")
        c.close()
        return r.status, json.loads(text) if text else {}

    def test_web_preview_cleans_and_returns_only_results(self):
        outbound.clear()
        web.SEARCH_CACHE.clear()
        web.BLOCKED.clear()
        with mock.patch.object(
            web,
            "engines_of_search",
            lambda: [
                (
                    "tavily",
                    lambda q: [
                        {
                            "titre": "T1",
                            "url": "https://exemple.org/a?utm_source=x",
                            "extrait": "e" * 500,
                            "date": "2026-05-01",
                        }
                    ],
                )
            ],
        ):
            status, r = self.call(
                "POST", "/api/v1/web-search/preview", {"q": "tarif électricité écrire à marie@example.com"}
            )
        self.assertEqual(status, 200)
        self.assertEqual(r["removed"], ["adresse e-mail"])
        self.assertEqual(r["query"], "tarif électricité écrire à")
        self.assertEqual(
            (r["results"][0]["domain"], r["results"][0]["source"], len(r["results"][0]["extract"])),
            ("exemple.org", "tavily", 300),
        )
        self.assertEqual(r["results"][0]["url"], "https://exemple.org/a")
        self.assertEqual(self.call("POST", "/api/v1/web-search/preview", {"q": "x"})[0], 400)

    def test_log_and_clearing_through_the_api(self):
        outbound.clear()
        outbound.record("bing", "une question", [], True)
        status, r = self.call("GET", "/api/v1/health/outbound")
        self.assertEqual((status, r["entries"][0]["service"]), (200, "bing"))
        self.assertEqual(self.call("DELETE", "/api/v1/health/outbound")[0], 200)
        self.assertEqual(self.call("GET", "/api/v1/health/outbound")[1]["entries"], [])


if __name__ == "__main__":
    unittest.main()
