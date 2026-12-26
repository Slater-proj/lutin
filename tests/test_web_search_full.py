"""Full web search: SearXNG and Brave (fake local servers), options (period, site, news, language), cleaning of the results, a very
narrow host exception, reading of PDFs, links, cache, resumption, charset, configuration without leaking the key. No access to
the Internet; LUTIN_WEB_LOCAL is NOT set: local addresses stay refused, except the one of SearXNG."""

import http.client
import json
import os
import stat
import tempfile
import threading
import time
import unittest
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import context  # noqa: F401

_TEMP = Path(tempfile.mkdtemp(prefix="lutin-recherche-"))
for key, value in {
    "LUTIN_RACINE": str(_TEMP / "projet"),
    "LUTIN_DONNEES": str(_TEMP / "donnees"),
    "LUTIN_MEMOIRE": str(_TEMP / "memoire"),
    "LUTIN_SANS_DEMARRAGE": "1",
    "LUTIN_SANS_GARDE": "1",
    "OLLAMA_URL": "http://127.0.0.1:9",
}.items():
    os.environ.setdefault(key, value)
for d in ("projet", "donnees", "memoire"):
    (_TEMP / d).mkdir(exist_ok=True)
os.environ.pop("LUTIN_WEB_LOCAL", None)
os.environ.pop("LUTIN_RECHERCHE_URL", None)

RECU = []  # (server, path, headers) of the requests received
STATE = {"searxng": "json", "page503": 1}


def launch(klass):
    s = ThreadingHTTPServer(("127.0.0.1", 0), klass)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    return s


class FakeSearxng(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        RECU.append(("searxng", self.path, dict(self.headers)))
        if STATE["searxng"] == "html":
            body, content_type = b"<html>pas de json</html>", "text/html"
        else:
            body = json.dumps(
                {
                    "results": [
                        {
                            "title": "Docs officielles",
                            "url": "https://docs.exemple.org/guide?utm_source=x&id=3#haut",
                            "content": "Le guide <b>complet</b>",
                            "publishedDate": "2026-10-30T08:00:00",
                        },
                        {"title": "Doublon", "url": "https://www.docs.exemple.org/guide/?id=3", "content": "même page"},
                        {"title": "Blog", "url": "https://blog.exemple.net/a", "content": "un billet"},
                        {"title": "Blog 2", "url": "https://blog.exemple.net/b", "content": "un autre"},
                        {"title": "Blog 3", "url": "https://blog.exemple.net/c", "content": "encore un"},
                        {"title": "Dangereux", "url": "javascript:alert(1)", "content": "x"},
                    ]
                }
            ).encode()
            content_type = "application/json"
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class FakeBrave(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        RECU.append(("brave", self.path, dict(self.headers)))
        if self.headers.get("X-Subscription-Token") != "cle-brave-123456":
            self.send_response(401)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if "/news/" in self.path:
            donnees = {
                "results": [
                    {
                        "title": "Une dépêche",
                        "url": "https://presse.exemple.fr/n1",
                        "description": "<strong>Dernière</strong> minute",
                        "age": "2 hours ago",
                    }
                ]
            }
        else:
            donnees = {
                "web": {
                    "results": [
                        {
                            "title": "Résultat Brave",
                            "url": "https://brave-site.exemple.org/x",
                            "description": "un <strong>extrait</strong>",
                            "age": "3 days ago",
                        }
                    ]
                }
            }
        body = json.dumps(donnees).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


PAGE_ARTICLE = (
    "<html><head><title>Article</title><meta charset='iso-8859-1'></head><body><nav><a href='/menu'>Menu du site</a></nav>"
    "<article><h1>Le titre</h1><p>Un long paragraphe de contenu utile, écrit pour dépasser le seuil de page vide et pour prouver que le menu est ignoré : "
    + "mot "
    * 60
    + "</p>"
    "<a href='/suite'>La suite</a> <a href='https://autre.exemple.org/x'>Ailleurs</a> <a href='#haut'>haut</a></article><footer>Mentions légales du pied</footer></body></html>"
)
PAGE_NAV_SEULE = (
    "<html><body><nav>Un contenu qui n'existe que dans une balise nav, assez long pour compter : "
    + "texte " * 50
    + "</nav></body></html>"
)


class FakePages(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _rep(self, content_type, body, code=200):
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        RECU.append(("pages", self.path, {}))
        if self.path == "/article":
            return self._rep("text/html", PAGE_ARTICLE.encode("iso-8859-1", "replace"))
        if self.path == "/navseule":
            return self._rep("text/html; charset=utf-8", PAGE_NAV_SEULE.encode("utf-8"))
        if self.path == "/fragile":
            if STATE["page503"] > 0:
                STATE["page503"] -= 1
                return self._rep("text/plain", b"occupe", 503)
            return self._rep("text/plain; charset=utf-8", b"Enfin disponible, voici le texte.")
        if self.path == "/doc.pdf":
            from test_extraction import pdf_simple

            return self._rep("application/pdf", pdf_simple())
        if self.path == "/sansextension":
            from test_extraction import pdf_simple

            return self._rep("application/pdf", pdf_simple(True))
        if self.path == "/long":
            return self._rep("text/plain; charset=utf-8", "".join("ligne %04d\n" % i for i in range(1500)).encode())
        self._rep("text/plain", b"", 404)
        return None


S_SX, S_BR, S_PG = launch(FakeSearxng), launch(FakeBrave), launch(FakePages)
URL_SX = "http://127.0.0.1:%d" % S_SX.server_address[1]
URL_BR = "http://127.0.0.1:%d/res/v1/" % S_BR.server_address[1]
URL_PG = "http://127.0.0.1:%d" % S_PG.server_address[1]
os.environ["LUTIN_BRAVE_URL"] = URL_BR  # avant l'import de lutin.web_search

from lutin import core as A  # noqa: E402
from lutin import web_search, web  # noqa: E402
from lutin.serving import LutinServer  # noqa: E402


def last(name):
    return [r for r in RECU if r[0] == name][-1]


def request_of(path):
    return urllib.parse.parse_qs(urllib.parse.urlsplit(path).query)


class Base(unittest.TestCase):
    def setUp(self):
        del RECU[:]
        STATE.update(searxng="json", page503=1)
        web_search.save("", "")
        web.SEARCH_CACHE.clear()
        web.CACHE_PAGES.clear()
        web.BLOCKED.clear()

    def tearDown(self):
        web_search.save("", "")
        web_search.CURRENT.v = {}


class Configuration(Base):
    def test_searxng_address_validated_and_normalised(self):
        self.assertEqual(web_search.normalize_address("127.0.0.1:8080/"), "http://127.0.0.1:8080")
        self.assertEqual(
            web_search.normalize_address("https://sx.exemple.org/moteur/"), "https://sx.exemple.org/moteur"
        )
        self.assertEqual(web_search.normalize_address(""), "")
        for bad in (
            "ftp://x",
            "http://u:p@x",
            "http://x/?a=b",
            "http://x:99999",
            "http://x/#f",
            "pas une adresse /",
        ):
            with self.subTest(mauvaise=bad), self.assertRaises(ValueError):
                web_search.normalize_address(bad)

    def test_the_key_is_never_in_the_view_and_the_file_is_private(self):
        vue = web_search.save(URL_SX, "cle-brave-123456")
        self.assertEqual((vue["searxng"], vue["brave"], vue["brave_fin"]), (URL_SX, True, "3456"))
        self.assertNotIn("cle-brave-123456", json.dumps(vue))
        if os.name != "nt":
            self.assertEqual(stat.S_IMODE(os.stat(web_search._path()).st_mode), 0o600)
        self.assertEqual(web_search.save(brave_cle="")["brave"], False, "retirer la clé")
        self.assertEqual(web_search.view()["searxng"], URL_SX, "ne pas toucher à SearXNG en retirant la clé")
        for bad in ("trop court", "avec espace dedans!!", "x" * 300):
            with self.subTest(mauvaise=bad), self.assertRaises(ValueError):
                web_search.save(brave_cle=bad)

    def test_a_damaged_configuration_file_does_not_crash(self):
        web_search._path().write_text("[1, 2", encoding="utf-8")
        self.assertEqual(
            web_search.config(), {"searxng": "", "brave_cle": "", "tavily_cle": "", "exa_cle": "", "perplexity_cle": ""}
        )
        web_search._path().write_text('"texte"', encoding="utf-8")
        self.assertEqual(web_search.config()["searxng"], "")

    def test_options_validated_and_specific_to_each_thread(self):
        self.assertEqual(
            web_search.set_options("Semaine", "https://www.Docs.Python.org/3/", True, "en"),
            {"periode": "semaine", "site": "docs.python.org", "actualites": True, "langue": "en"},
        )
        for periode, site in (("hier", None), (None, "pas un domaine"), (None, "x.y;rm")):
            with self.subTest(periode=periode, site=site), self.assertRaises(ValueError):
                web_search.set_options(periode, site)
        web_search.set_options("jour")
        vu = []
        t = threading.Thread(target=lambda: vu.append(web_search.options()))
        t.start()
        t.join()
        self.assertEqual(vu, [{}], "un autre fil ne voit pas les options de celui-ci")


class Cleaning(Base):
    def test_tracking_anchors_and_duplicates(self):
        res = web_search.clean(
            [
                {"titre": "A", "url": "https://exemple.org/p?utm_source=a&fbclid=1&id=7#ancre"},
                {"titre": "A bis", "url": "https://www.exemple.org/p/?id=7"},
                {"titre": "Faux", "url": "javascript:alert(1)"},
                {"titre": "Vide", "url": ""},
                {"titre": "Mail", "url": "mailto:x@y.z"},
            ],
            10,
        )
        self.assertEqual([x["url"] for x in res], ["https://exemple.org/p?id=7"])

    def test_at_most_two_per_site_unless_a_site_is_asked(self):
        entry = [{"titre": str(i), "url": "https://meme.exemple.org/%d" % i} for i in range(5)] + [
            {"titre": "autre", "url": "https://autre.exemple.net/"}
        ]
        self.assertEqual(len(web_search.clean(entry, 10)), 3)
        self.assertEqual(len(web_search.clean(entry, 10, par_site=0)), 6)
        self.assertEqual(len(web_search.clean(entry, 2)), 2, "et jamais plus que demandé")

    def test_texts_cleaned_and_bounded(self):
        r = web_search.clean(
            [
                {
                    "titre": "  Un   titre \n long ",
                    "url": "https://exemple.org/",
                    "extrait": "x" * 900,
                    "date": "2026-10-30 08:00:00 +0200 et beaucoup trop long pour une date",
                }
            ],
            5,
        )[0]
        self.assertEqual(r["titre"], "Un titre long")
        self.assertEqual((len(r["extrait"]), len(r["date"])), (300, 40))


class Searxng(Base):
    def test_host_exception_limited_to_searxng(self):
        web_search.save(URL_SX)
        res = web_search.results_searxng("requete")
        self.assertTrue(res)
        other = URL_PG + "/article"
        with self.assertRaises(A.ToolError) as e:
            web.web_download(other)
        self.assertIn(
            "Adresse locale refusée",
            str(e.exception),
            "la lecture d'une page locale reste interdite, même à côté de SearXNG",
        )
        with self.assertRaises(A.ToolError):
            A.tool_web_read(URL_SX + "/search?q=x", 0, {"web": True})
        with self.assertRaises(A.ToolError):
            web.web_download(URL_PG + "/article", hote_autorise="un.autre.hote")

    def test_query_sent_and_results_cleaned(self):
        web_search.save(URL_SX)
        web_search.set_options("semaine", "docs.exemple.org", True, "en")
        web_search.results_searxng("guide installation")
        q = request_of(last("searxng")[1])
        self.assertEqual(
            (q["format"], q["language"], q["time_range"], q["categories"]), (["json"], ["en"], ["week"], ["news"])
        )
        self.assertEqual(q["q"], ["site:docs.exemple.org guide installation"])
        web_search.set_options()
        res, _ = web.search_results("guide", 10, options=web_search.options())
        self.assertEqual([x["source"] for x in res], ["searxng"] * 3)
        urls = [x["url"] for x in res]
        self.assertIn("https://docs.exemple.org/guide?id=3", urls, "suivi et ancre retirés")
        self.assertEqual(sum("blog.exemple.net" in u for u in urls), 2, "deux résultats au plus par site")
        self.assertFalse(any("javascript" in u for u in urls))
        self.assertEqual(res[0]["date"], "2026-10-30")

    def test_non_json_answer_says_how_to_correct(self):
        web_search.save(URL_SX)
        STATE["searxng"] = "html"
        with self.assertRaises(A.ToolError) as e:
            web_search.results_searxng("x")
        self.assertIn("settings.yml", str(e.exception))

    def test_it_goes_before_duckduckgo_and_bing(self):
        self.assertEqual([n for n, _ in web.engines_of_search()], ["duckduckgo", "bing"])
        web_search.save(URL_SX, "cle-brave-123456")
        self.assertEqual([n for n, _ in web.engines_of_search()], ["searxng", "brave", "duckduckgo", "bing"])

    def test_full_tool_citations_date_and_engine(self):
        web_search.save(URL_SX)
        text = A.tool_web_search("guide d'installation", 6, {"web": True}, 0, "mois", "docs.exemple.org")
        for expected in (
            "CONTENU WEB NON FIABLE",
            "[1] Docs officielles",
            "https://docs.exemple.org/guide?id=3",
            "Date : 2026-10-30",
            "Moteur : searxng",
            "période : mois",
            "site : docs.exemple.org",
        ):
            self.assertIn(expected, text)
        self.assertNotIn("utm_source", text)
        for wrong in ({"periode": "hier"}, {"site": "pas un site"}):
            with self.assertRaises(A.ToolError):
                A.tool_web_search("x", 3, {"web": True}, 0, wrong.get("periode"), wrong.get("site"))

    def test_a_stopped_instance_lets_the_other_engines_take_over(self):
        web_search.save("http://127.0.0.1:9")  # nobody answers there
        calls = []
        real = web.engines_of_search
        web.engines_of_search = lambda: (
            [
                *web_search.configured_providers(),
                (
                    "secours",
                    lambda q: calls.append(q) or [{"titre": "S", "url": "https://secours.exemple.org/", "extrait": ""}],
                ),
            ]
        )
        try:
            res, raisons = web.search_results("x", 3, options={})
        finally:
            web.engines_of_search = real
        self.assertEqual([x["source"] for x in res], ["secours"])
        self.assertTrue(any("searxng" in r for r in raisons), "la panne de SearXNG est expliquée")


class Brave(Base):
    def test_key_in_header_freshness_and_description_cleaned(self):
        web_search.save(brave_cle="cle-brave-123456")
        web_search.set_options("jour", None, False, "fr")
        res = web_search.results_brave("python 3.14")
        self.assertEqual(res[0]["extrait"], "un extrait")
        path, en_tetes = last("brave")[1], last("brave")[2]
        self.assertTrue(path.startswith("/res/v1/web/search?"))
        self.assertEqual(request_of(path)["freshness"], ["pd"])
        self.assertEqual(en_tetes.get("X-Subscription-Token"), "cle-brave-123456")

    def test_news_use_the_news_endpoint(self):
        web_search.save(brave_cle="cle-brave-123456")
        web_search.set_options(None, None, True)
        res = web_search.results_brave("élections")
        self.assertEqual((res[0]["titre"], res[0]["extrait"]), ("Une dépêche", "Dernière minute"))
        self.assertIn("/news/search", last("brave")[1])

    def test_wrong_key_is_a_clear_error(self):
        web_search.save(brave_cle="mauvaise-cle-000000")
        with self.assertRaises(A.ToolError) as e:
            web_search.results_brave("x")
        self.assertIn("401", str(e.exception))


class ReadingPages(Base):
    def setUp(self):
        super().setUp()
        os.environ["LUTIN_WEB_LOCAL"] = (
            "1"  # the test pages are on the local loopback (forbidden otherwise, which is exactly what the Searxng class checks)
        )

    def tearDown(self):
        os.environ.pop("LUTIN_WEB_LOCAL", None)
        super().tearDown()

    def test_menus_and_footers_ignored_and_absolute_links(self):
        t = A.tool_web_read(URL_PG + "/article", 0, {"web": True})
        self.assertIn("Un long paragraphe de contenu utile", t)
        self.assertNotIn("Menu du site", t)
        self.assertNotIn("Mentions légales", t)
        liens = A.tool_web_read(URL_PG + "/article", 0, {"web": True}, True)
        self.assertIn("- La suite : " + URL_PG + "/suite", liens)
        self.assertIn("https://autre.exemple.org/x", liens)
        self.assertNotIn("#haut", liens)

    def test_page_whose_whole_content_is_in_nav_is_still_read(self):
        self.assertIn("n'existe que dans une balise nav", A.tool_web_read(URL_PG + "/navseule", 0, {"web": True}))

    def test_character_set_announced_by_the_page(self):
        self.assertIn("écrit pour dépasser", A.tool_web_read(URL_PG + "/article", 0, {"web": True}))

    def test_the_rest_of_a_long_page_is_not_downloaded_again(self):
        A.tool_web_read(URL_PG + "/long", 0, {"web": True})
        suite = A.tool_web_read(URL_PG + "/long", web.WEB_PAGE, {"web": True})
        self.assertIn("ligne 0600", suite)
        self.assertEqual(len([r for r in RECU if r[1] == "/long"]), 1, "une seule requête pour les deux morceaux")

    def test_a_passing_outage_is_retried_once(self):
        real, web.time.sleep = web.time.sleep, lambda s: None
        try:
            t = A.tool_web_read(URL_PG + "/fragile", 0, {"web": True})
        finally:
            web.time.sleep = real
        self.assertIn("Enfin disponible", t)
        self.assertEqual(len([r for r in RECU if r[1] == "/fragile"]), 2)

    def test_pdf_with_or_without_extension(self):
        for path in ("/doc.pdf", "/sansextension"):
            with self.subTest(chemin=path):
                t = A.tool_web_read(URL_PG + path, 0, {"web": True})
                self.assertIn("Bonjour le monde, création d'un déploiement", t)
                self.assertIn("CONTENU WEB NON FIABLE", t)

    def test_links_of_a_plain_text_refused(self):
        with self.assertRaises(A.ToolError):
            A.tool_web_read(URL_PG + "/long", 0, {"web": True}, True)

    def test_offline_wins_over_the_cache(self):
        from lutin import offline

        A.tool_web_read(URL_PG + "/long", 0, {"web": True})
        real = offline.guard

        def refused(url):
            raise offline.OfflineError("mode hors ligne")

        offline.guard = refused
        try:
            with self.assertRaises(A.ToolError):
                A.tool_web_read(URL_PG + "/long", 0, {"web": True})
        finally:
            offline.guard = real


class Lightness(Base):
    """Smooth and light: one engine per search, bounded memory, previews that download only the start of the pages."""

    def test_only_one_engine_is_queried_when_the_first_answers(self):
        calls = []
        ok = [{"titre": "T", "url": "https://exemple.org/%d" % i, "extrait": ""} for i in range(3)]
        real = web.engines_of_search
        web.engines_of_search = lambda: [
            (n, (lambda q, n=n: calls.append(n) or ok)) for n in ("searxng", "brave", "duckduckgo", "bing")
        ]
        try:
            web.search_results("une requête", 5, options={})
            web.search_results("une requête", 5, options={})  # the same: the cache answers
        finally:
            web.engines_of_search = real
        self.assertEqual(calls, ["searxng"], "un moteur, une fois : pas quatre en même temps")

    def test_the_page_cache_stays_bounded_in_number_and_weight(self):
        real = web.web_download
        web.web_download = lambda url, data=None, **_: (url, "text/plain", "x" * 1_400_000)
        try:
            for i in range(40):
                web.cached_page("https://exemple.org/%d" % i, now=lambda i=i: 1000 + i)
            poids = sum(len(v[1][2]) for v in web.CACHE_PAGES.values())
            self.assertLessEqual(len(web.CACHE_PAGES), web.CACHE_PAGES_MAX)
            self.assertLessEqual(poids, web.CACHE_PAGES_BYTES)
            self.assertIn("https://exemple.org/39", web.CACHE_PAGES, "le plus récent est gardé")
            self.assertNotIn("https://exemple.org/0", web.CACHE_PAGES, "le plus ancien est parti")
            web.CACHE_PAGES.clear()
            web.web_download = lambda url, data=None, **_: (url, "text/plain", "x" * 12_000_000)
            web.cached_page("https://exemple.org/enorme")
            self.assertEqual(len(web.CACHE_PAGES), 0, "une page énorme n'entre pas dans le cache")
        finally:
            web.web_download = real

    def test_a_preview_downloads_only_the_start_of_the_page(self):
        vues = []
        real = web.web_download
        web.web_download = lambda url, data=None, **kw: (
            vues.append(kw),
            (url, "text/html", "<p>" + "un texte assez long pour faire un extrait lisible " * 5 + "</p>"),
        )[1]
        try:
            self.assertTrue(web.page_excerpt("https://exemple.org/x"))
        finally:
            web.web_download = real
        self.assertEqual(vues, [{"max_octets": web.EXCERPT_BYTES}])
        self.assertLessEqual(web.EXCERPT_BYTES, 600_000)

    def test_no_background_thread_is_added(self):
        avant = threading.active_count()
        web_search.save(URL_SX)
        for _ in range(3):
            web_search.results_searxng("x")
        web_search.save("", "")
        time.sleep(0.2)
        self.assertLessEqual(threading.active_count(), avant, "la recherche ne laisse aucun fil derrière elle")


class EachEngine(Base):
    def test_each_engine_is_queried_separately(self):
        web_search.save(URL_SX, "cle-brave-123456")
        real = web.engines_of_search
        web.engines_of_search = lambda: [*web_search.configured_providers(), ("muet", lambda q: [])]
        try:
            res = web.check_engines("x")
            state = web.state_engines()
        finally:
            web.engines_of_search = real
        by_name = {r["nom"]: r for r in res}
        self.assertTrue(by_name["searxng"]["ok"] and by_name["searxng"]["nombre"] == 3)
        self.assertTrue(by_name["brave"]["ok"])
        self.assertFalse(by_name["muet"]["ok"])
        self.assertEqual(by_name["muet"]["erreur"], "aucun résultat")
        self.assertEqual([e["nom"] for e in state], ["searxng", "brave", "muet"])
        self.assertTrue(state[0]["configure"] and not state[2]["configure"])


class Api(Base):
    @classmethod
    def setUpClass(cls):
        from lutin import security as S

        cls.server = LutinServer(("127.0.0.1", 0), A.Handler)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.port = cls.server.server_address[1]
        cls.avant = A.SECURITY
        A.SECURITY = S.Security(niveau=S.LOCAL)

    @classmethod
    def tearDownClass(cls):
        A.SECURITY = cls.avant
        cls.server.shutdown()
        cls.server.server_close()

    def call(self, methode, path, body=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=60)
        h = {"Host": "127.0.0.1:%d" % self.port, "X-Token": A.TOKEN}
        donnees = json.dumps(body).encode() if body is not None else None
        if donnees:
            h["Content-Type"] = "application/json"
        c.request(methode, path, body=donnees, headers=h)
        r = c.getresponse()
        text = r.read().decode("utf-8")
        c.close()
        return r.status, json.loads(text) if text else {}

    def test_read_save_test_without_ever_returning_the_key(self):
        statut, v = self.call("GET", "/api/v1/web-search")
        keys = {k["provider"]: k for k in v["keys"]}
        self.assertEqual(statut, 200)
        self.assertTrue(v["can_configure"] and not keys["brave"]["kept"])
        self.assertEqual([m["id"] for m in v["engines"]], ["duckduckgo", "bing"])
        statut, v = self.call("PATCH", "/api/v1/web-search", {"searxng": URL_SX, "keys": {"brave": "cle-brave-123456"}})
        self.assertEqual(statut, 200)
        keys = {k["provider"]: k for k in v["keys"]}
        self.assertEqual((v["searxng"], keys["brave"]["kept"], keys["brave"]["ends_with"]), (URL_SX, True, "3456"))
        statut, v2 = self.call("GET", "/api/v1/web-search")
        self.assertNotIn("cle-brave-123456", json.dumps(v) + json.dumps(v2))
        self.assertNotIn(
            "cle-brave-123456",
            json.dumps(self.call("GET", "/api/v1/status")[1]) + json.dumps(self.call("GET", "/api/v1/settings")[1]),
            "l'état général ne la contient pas non plus",
        )
        statut, t = self.call("POST", "/api/v1/web-search/test", {})
        self.assertEqual(statut, 200)
        self.assertTrue({r["id"]: r["ok"] for r in t["results"]}["searxng"])

    def test_search_in_conversations_is_not_hidden(self):
        """The search in the conversations (GET /conversations?q=) and the web one (/web-search…): never the same address."""
        statut, v = self.call("GET", "/api/v1/conversations?q=quelquechose")
        self.assertEqual(statut, 200)
        self.assertIn("conversations", v)
        self.assertNotIn("engines", v)
        self.assertIn("engines", self.call("GET", "/api/v1/web-search")[1])

    def test_invalid_inputs_refused(self):
        self.assertEqual(self.call("PATCH", "/api/v1/web-search", {"searxng": "ftp://x"})[0], 400)
        self.assertEqual(self.call("PATCH", "/api/v1/web-search", {"keys": {"brave": "x y"}})[0], 400)
        self.assertEqual(self.call("PATCH", "/api/v1/web-search", {"keys": {"inconnu": "x"}})[0], 400)

    def test_another_device_cannot_set(self):
        real = self.server.RequestHandlerClass._configurator
        self.server.RequestHandlerClass._configurator = lambda self_: False  # a paired device does not configure Lutin
        try:
            statut, _v = self.call(
                "PATCH", "/api/v1/web-search", {"searxng": URL_SX, "keys": {"brave": "cle-brave-123456"}}
            )
            self.assertEqual(statut, 403)
            self.assertEqual(
                (web_search.view()["searxng"], web_search.view()["brave"]), ("", False), "rien n'a été enregistré"
            )
            self.assertFalse(self.call("GET", "/api/v1/web-search")[1]["can_configure"])
        finally:
            self.server.RequestHandlerClass._configurator = real


if __name__ == "__main__":
    unittest.main()
