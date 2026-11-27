"""Recherche web complète : SearXNG et Brave (faux serveurs locaux), options (période, site, actualités, langue), nettoyage des résultats, exception d'hôte très étroite, lecture des PDF, liens, cache, reprise, charset,
configuration sans fuite de la clé. Aucun accès à Internet ; LUTIN_WEB_LOCAL n'est PAS posé : les adresses locales restent refusées, sauf celle de SearXNG."""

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
for cle, valeur in {
    "LUTIN_RACINE": str(_TEMP / "projet"),
    "LUTIN_DONNEES": str(_TEMP / "donnees"),
    "LUTIN_MEMOIRE": str(_TEMP / "memoire"),
    "LUTIN_SANS_DEMARRAGE": "1",
    "LUTIN_SANS_GARDE": "1",
    "OLLAMA_URL": "http://127.0.0.1:9",
}.items():
    os.environ.setdefault(cle, valeur)
for d in ("projet", "donnees", "memoire"):
    (_TEMP / d).mkdir(exist_ok=True)
os.environ.pop("LUTIN_WEB_LOCAL", None)
os.environ.pop("LUTIN_RECHERCHE_URL", None)

RECU = []  # (serveur, chemin, en-têtes) des demandes reçues
ETAT = {"searxng": "json", "page503": 1}


def lancer(classe):
    s = ThreadingHTTPServer(("127.0.0.1", 0), classe)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    return s


class FauxSearxng(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        RECU.append(("searxng", self.path, dict(self.headers)))
        if ETAT["searxng"] == "html":
            corps, type_ = b"<html>pas de json</html>", "text/html"
        else:
            corps = json.dumps(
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
            type_ = "application/json"
        self.send_response(200)
        self.send_header("Content-Type", type_)
        self.send_header("Content-Length", str(len(corps)))
        self.end_headers()
        self.wfile.write(corps)


class FauxBrave(BaseHTTPRequestHandler):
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
        corps = json.dumps(donnees).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(corps)))
        self.end_headers()
        self.wfile.write(corps)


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


class FauxPages(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _rep(self, type_, corps, code=200):
        self.send_response(code)
        self.send_header("Content-Type", type_)
        self.send_header("Content-Length", str(len(corps)))
        self.end_headers()
        self.wfile.write(corps)

    def do_GET(self):
        RECU.append(("pages", self.path, {}))
        if self.path == "/article":
            return self._rep("text/html", PAGE_ARTICLE.encode("iso-8859-1", "replace"))
        if self.path == "/navseule":
            return self._rep("text/html; charset=utf-8", PAGE_NAV_SEULE.encode("utf-8"))
        if self.path == "/fragile":
            if ETAT["page503"] > 0:
                ETAT["page503"] -= 1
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


S_SX, S_BR, S_PG = lancer(FauxSearxng), lancer(FauxBrave), lancer(FauxPages)
URL_SX = "http://127.0.0.1:%d" % S_SX.server_address[1]
URL_BR = "http://127.0.0.1:%d/res/v1/" % S_BR.server_address[1]
URL_PG = "http://127.0.0.1:%d" % S_PG.server_address[1]
os.environ["LUTIN_BRAVE_URL"] = URL_BR  # avant l'import de lutin.web_search

from lutin import core as A  # noqa: E402
from lutin import web_search, web  # noqa: E402


def derniere(nom):
    return [r for r in RECU if r[0] == nom][-1]


def requete_de(chemin):
    return urllib.parse.parse_qs(urllib.parse.urlsplit(chemin).query)


class Base(unittest.TestCase):
    def setUp(self):
        del RECU[:]
        ETAT.update(searxng="json", page503=1)
        web_search.save("", "")
        web.SEARCH_CACHE.clear()
        web.CACHE_PAGES.clear()
        web.BLOCKED.clear()

    def tearDown(self):
        web_search.save("", "")
        web_search.CURRENT.v = {}


class Configuration(Base):
    def test_adresse_de_searxng_validee_et_normalisee(self):
        self.assertEqual(web_search.normalize_address("127.0.0.1:8080/"), "http://127.0.0.1:8080")
        self.assertEqual(
            web_search.normalize_address("https://sx.exemple.org/moteur/"), "https://sx.exemple.org/moteur"
        )
        self.assertEqual(web_search.normalize_address(""), "")
        for mauvaise in (
            "ftp://x",
            "http://u:p@x",
            "http://x/?a=b",
            "http://x:99999",
            "http://x/#f",
            "pas une adresse /",
        ):
            with self.subTest(mauvaise=mauvaise), self.assertRaises(ValueError):
                web_search.normalize_address(mauvaise)

    def test_la_cle_n_est_jamais_dans_la_vue_et_le_fichier_est_prive(self):
        vue = web_search.save(URL_SX, "cle-brave-123456")
        self.assertEqual((vue["searxng"], vue["brave"], vue["brave_fin"]), (URL_SX, True, "3456"))
        self.assertNotIn("cle-brave-123456", json.dumps(vue))
        if os.name != "nt":
            self.assertEqual(stat.S_IMODE(os.stat(web_search._path()).st_mode), 0o600)
        self.assertEqual(web_search.save(brave_cle="")["brave"], False, "retirer la clé")
        self.assertEqual(web_search.view()["searxng"], URL_SX, "ne pas toucher à SearXNG en retirant la clé")
        for mauvaise in ("trop court", "avec espace dedans!!", "x" * 300):
            with self.subTest(mauvaise=mauvaise), self.assertRaises(ValueError):
                web_search.save(brave_cle=mauvaise)

    def test_un_fichier_de_configuration_abime_ne_plante_pas(self):
        web_search._path().write_text("[1, 2", encoding="utf-8")
        self.assertEqual(
            web_search.config(), {"searxng": "", "brave_cle": "", "tavily_cle": "", "exa_cle": "", "perplexity_cle": ""}
        )
        web_search._path().write_text('"texte"', encoding="utf-8")
        self.assertEqual(web_search.config()["searxng"], "")

    def test_options_validees_et_propres_a_chaque_fil(self):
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


class Nettoyage(Base):
    def test_suivi_ancres_et_doublons(self):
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

    def test_au_plus_deux_par_site_sauf_si_un_site_est_demande(self):
        entree = [{"titre": str(i), "url": "https://meme.exemple.org/%d" % i} for i in range(5)] + [
            {"titre": "autre", "url": "https://autre.exemple.net/"}
        ]
        self.assertEqual(len(web_search.clean(entree, 10)), 3)
        self.assertEqual(len(web_search.clean(entree, 10, par_site=0)), 6)
        self.assertEqual(len(web_search.clean(entree, 2)), 2, "et jamais plus que demandé")

    def test_textes_nettoyes_et_bornes(self):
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
    def test_exception_d_hote_limitee_a_searxng(self):
        web_search.save(URL_SX)
        res = web_search.results_searxng("requete")
        self.assertTrue(res)
        autre = URL_PG + "/article"
        with self.assertRaises(A.ToolError) as e:
            web.web_download(autre)
        self.assertIn(
            "Adresse locale refusée",
            str(e.exception),
            "la lecture d'une page locale reste interdite, même à côté de SearXNG",
        )
        with self.assertRaises(A.ToolError):
            A.tool_web_read(URL_SX + "/search?q=x", 0, {"web": True})
        with self.assertRaises(A.ToolError):
            web.web_download(URL_PG + "/article", hote_autorise="un.autre.hote")

    def test_requete_envoyee_et_resultats_nettoyes(self):
        web_search.save(URL_SX)
        web_search.set_options("semaine", "docs.exemple.org", True, "en")
        web_search.results_searxng("guide installation")
        q = requete_de(derniere("searxng")[1])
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

    def test_reponse_non_json_dit_comment_corriger(self):
        web_search.save(URL_SX)
        ETAT["searxng"] = "html"
        with self.assertRaises(A.ToolError) as e:
            web_search.results_searxng("x")
        self.assertIn("settings.yml", str(e.exception))

    def test_il_passe_avant_duckduckgo_et_bing(self):
        self.assertEqual([n for n, _ in web.engines_of_search()], ["duckduckgo", "bing"])
        web_search.save(URL_SX, "cle-brave-123456")
        self.assertEqual([n for n, _ in web.engines_of_search()], ["searxng", "brave", "duckduckgo", "bing"])

    def test_outil_complet_citations_date_et_moteur(self):
        web_search.save(URL_SX)
        texte = A.tool_web_search("guide d'installation", 6, {"web": True}, 0, "mois", "docs.exemple.org")
        for attendu in (
            "CONTENU WEB NON FIABLE",
            "1. Docs officielles",
            "https://docs.exemple.org/guide?id=3",
            "Date : 2026-10-30",
            "Moteur : searxng",
            "période : mois",
            "site : docs.exemple.org",
        ):
            self.assertIn(attendu, texte)
        self.assertNotIn("utm_source", texte)
        for mauvais in ({"periode": "hier"}, {"site": "pas un site"}):
            with self.assertRaises(A.ToolError):
                A.tool_web_search("x", 3, {"web": True}, 0, mauvais.get("periode"), mauvais.get("site"))

    def test_une_instance_arretee_laisse_les_autres_moteurs_prendre_le_relais(self):
        web_search.save("http://127.0.0.1:9")  # personne n'y répond
        appels = []
        vrai = web.engines_of_search
        web.engines_of_search = lambda: (
            [
                *web_search.configured_providers(),
                (
                    "secours",
                    lambda q: (
                        appels.append(q) or [{"titre": "S", "url": "https://secours.exemple.org/", "extrait": ""}]
                    ),
                ),
            ]
        )
        try:
            res, raisons = web.search_results("x", 3, options={})
        finally:
            web.engines_of_search = vrai
        self.assertEqual([x["source"] for x in res], ["secours"])
        self.assertTrue(any("searxng" in r for r in raisons), "la panne de SearXNG est expliquée")


class Brave(Base):
    def test_cle_en_en_tete_fraicheur_et_description_nettoyee(self):
        web_search.save(brave_cle="cle-brave-123456")
        web_search.set_options("jour", None, False, "fr")
        res = web_search.results_brave("python 3.14")
        self.assertEqual(res[0]["extrait"], "un extrait")
        chemin, en_tetes = derniere("brave")[1], derniere("brave")[2]
        self.assertTrue(chemin.startswith("/res/v1/web/search?"))
        self.assertEqual(requete_de(chemin)["freshness"], ["pd"])
        self.assertEqual(en_tetes.get("X-Subscription-Token"), "cle-brave-123456")

    def test_actualites_utilisent_le_point_d_acces_des_nouvelles(self):
        web_search.save(brave_cle="cle-brave-123456")
        web_search.set_options(None, None, True)
        res = web_search.results_brave("élections")
        self.assertEqual((res[0]["titre"], res[0]["extrait"]), ("Une dépêche", "Dernière minute"))
        self.assertIn("/news/search", derniere("brave")[1])

    def test_mauvaise_cle_est_une_erreur_claire(self):
        web_search.save(brave_cle="mauvaise-cle-000000")
        with self.assertRaises(A.ToolError) as e:
            web_search.results_brave("x")
        self.assertIn("401", str(e.exception))


class LecturePages(Base):
    def setUp(self):
        super().setUp()
        os.environ["LUTIN_WEB_LOCAL"] = (
            "1"  # les pages de test sont sur la boucle locale (interdite sinon, c'est justement ce que vérifie la classe Searxng)
        )

    def tearDown(self):
        os.environ.pop("LUTIN_WEB_LOCAL", None)
        super().tearDown()

    def test_menus_et_pieds_de_page_ignores_et_liens_absolus(self):
        t = A.tool_web_read(URL_PG + "/article", 0, {"web": True})
        self.assertIn("Un long paragraphe de contenu utile", t)
        self.assertNotIn("Menu du site", t)
        self.assertNotIn("Mentions légales", t)
        liens = A.tool_web_read(URL_PG + "/article", 0, {"web": True}, True)
        self.assertIn("- La suite : " + URL_PG + "/suite", liens)
        self.assertIn("https://autre.exemple.org/x", liens)
        self.assertNotIn("#haut", liens)

    def test_page_dont_tout_le_contenu_est_dans_nav_est_quand_meme_lue(self):
        self.assertIn("n'existe que dans une balise nav", A.tool_web_read(URL_PG + "/navseule", 0, {"web": True}))

    def test_jeu_de_caracteres_annonce_par_la_page(self):
        self.assertIn("écrit pour dépasser", A.tool_web_read(URL_PG + "/article", 0, {"web": True}))

    def test_suite_d_une_page_longue_ne_retelecharge_pas(self):
        A.tool_web_read(URL_PG + "/long", 0, {"web": True})
        suite = A.tool_web_read(URL_PG + "/long", web.WEB_PAGE, {"web": True})
        self.assertIn("ligne 0600", suite)
        self.assertEqual(len([r for r in RECU if r[1] == "/long"]), 1, "une seule requête pour les deux morceaux")

    def test_une_panne_passagere_est_retentee_une_fois(self):
        vrai, web.time.sleep = web.time.sleep, lambda s: None
        try:
            t = A.tool_web_read(URL_PG + "/fragile", 0, {"web": True})
        finally:
            web.time.sleep = vrai
        self.assertIn("Enfin disponible", t)
        self.assertEqual(len([r for r in RECU if r[1] == "/fragile"]), 2)

    def test_pdf_avec_ou_sans_extension(self):
        for chemin in ("/doc.pdf", "/sansextension"):
            with self.subTest(chemin=chemin):
                t = A.tool_web_read(URL_PG + chemin, 0, {"web": True})
                self.assertIn("Bonjour le monde, création d'un déploiement", t)
                self.assertIn("CONTENU WEB NON FIABLE", t)

    def test_liens_d_un_texte_brut_refuses(self):
        with self.assertRaises(A.ToolError):
            A.tool_web_read(URL_PG + "/long", 0, {"web": True}, True)

    def test_hors_ligne_l_emporte_sur_le_cache(self):
        from lutin import offline

        A.tool_web_read(URL_PG + "/long", 0, {"web": True})
        vrai = offline.guard

        def refuse(url):
            raise offline.OfflineError("mode hors ligne")

        offline.guard = refuse
        try:
            with self.assertRaises(A.ToolError):
                A.tool_web_read(URL_PG + "/long", 0, {"web": True})
        finally:
            offline.guard = vrai


class Legerete(Base):
    """Fluide et léger : un seul moteur par recherche, mémoire bornée, aperçus qui ne téléchargent que le début des pages."""

    def test_un_seul_moteur_est_interroge_quand_le_premier_repond(self):
        appels = []
        ok = [{"titre": "T", "url": "https://exemple.org/%d" % i, "extrait": ""} for i in range(3)]
        vrai = web.engines_of_search
        web.engines_of_search = lambda: [
            (n, (lambda q, n=n: appels.append(n) or ok)) for n in ("searxng", "brave", "duckduckgo", "bing")
        ]
        try:
            web.search_results("une requête", 5, options={})
            web.search_results("une requête", 5, options={})  # la même : le cache répond
        finally:
            web.engines_of_search = vrai
        self.assertEqual(appels, ["searxng"], "un moteur, une fois : pas quatre en même temps")

    def test_le_cache_de_pages_reste_borne_en_nombre_et_en_poids(self):
        vrai = web.web_download
        web.web_download = lambda url, donnees=None, **_: (url, "text/plain", "x" * 1_400_000)
        try:
            for i in range(40):
                web.cached_page("https://exemple.org/%d" % i, maintenant=lambda i=i: 1000 + i)
            poids = sum(len(v[1][2]) for v in web.CACHE_PAGES.values())
            self.assertLessEqual(len(web.CACHE_PAGES), web.CACHE_PAGES_MAX)
            self.assertLessEqual(poids, web.CACHE_PAGES_BYTES)
            self.assertIn("https://exemple.org/39", web.CACHE_PAGES, "le plus récent est gardé")
            self.assertNotIn("https://exemple.org/0", web.CACHE_PAGES, "le plus ancien est parti")
            web.CACHE_PAGES.clear()
            web.web_download = lambda url, donnees=None, **_: (url, "text/plain", "x" * 12_000_000)
            web.cached_page("https://exemple.org/enorme")
            self.assertEqual(len(web.CACHE_PAGES), 0, "une page énorme n'entre pas dans le cache")
        finally:
            web.web_download = vrai

    def test_un_apercu_ne_telecharge_que_le_debut_de_la_page(self):
        vues = []
        vrai = web.web_download
        web.web_download = lambda url, donnees=None, **kw: (
            vues.append(kw),
            (url, "text/html", "<p>" + "un texte assez long pour faire un extrait lisible " * 5 + "</p>"),
        )[1]
        try:
            self.assertTrue(web.page_excerpt("https://exemple.org/x"))
        finally:
            web.web_download = vrai
        self.assertEqual(vues, [{"max_octets": web.EXCERPT_BYTES}])
        self.assertLessEqual(web.EXCERPT_BYTES, 600_000)

    def test_aucun_fil_de_fond_n_est_ajoute(self):
        avant = threading.active_count()
        web_search.save(URL_SX)
        for _ in range(3):
            web_search.results_searxng("x")
        web_search.save("", "")
        time.sleep(0.2)
        self.assertLessEqual(threading.active_count(), avant, "la recherche ne laisse aucun fil derrière elle")


class Test(Base):
    def test_chaque_moteur_est_interroge_separement(self):
        web_search.save(URL_SX, "cle-brave-123456")
        vrai = web.engines_of_search
        web.engines_of_search = lambda: [*web_search.configured_providers(), ("muet", lambda q: [])]
        try:
            res = web.check_engines("x")
            etat = web.state_engines()
        finally:
            web.engines_of_search = vrai
        par_nom = {r["nom"]: r for r in res}
        self.assertTrue(par_nom["searxng"]["ok"] and par_nom["searxng"]["nombre"] == 3)
        self.assertTrue(par_nom["brave"]["ok"])
        self.assertFalse(par_nom["muet"]["ok"])
        self.assertEqual(par_nom["muet"]["erreur"], "aucun résultat")
        self.assertEqual([e["nom"] for e in etat], ["searxng", "brave", "muet"])
        self.assertTrue(etat[0]["configure"] and not etat[2]["configure"])


class Api(Base):
    @classmethod
    def setUpClass(cls):
        from lutin import security as S

        cls.serveur = ThreadingHTTPServer(("127.0.0.1", 0), A.Handler)
        threading.Thread(target=cls.serveur.serve_forever, daemon=True).start()
        cls.port = cls.serveur.server_address[1]
        cls.avant = A.SECURITY
        A.SECURITY = S.Security(niveau=S.LOCAL)

    @classmethod
    def tearDownClass(cls):
        A.SECURITY = cls.avant
        cls.serveur.shutdown()

    def appel(self, methode, chemin, corps=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=60)
        h = {"Host": "127.0.0.1:%d" % self.port, "X-Token": A.TOKEN}
        donnees = json.dumps(corps).encode() if corps is not None else None
        if donnees:
            h["Content-Type"] = "application/json"
        c.request(methode, chemin, body=donnees, headers=h)
        r = c.getresponse()
        texte = r.read().decode("utf-8")
        c.close()
        return r.status, json.loads(texte) if texte else {}

    def test_lire_enregistrer_tester_sans_jamais_renvoyer_la_cle(self):
        statut, v = self.appel("GET", "/api/v1/web-search")
        cles = {k["provider"]: k for k in v["keys"]}
        self.assertEqual(statut, 200)
        self.assertTrue(v["can_configure"] and not cles["brave"]["kept"])
        self.assertEqual([m["id"] for m in v["engines"]], ["duckduckgo", "bing"])
        statut, v = self.appel(
            "PATCH", "/api/v1/web-search", {"searxng": URL_SX, "keys": {"brave": "cle-brave-123456"}}
        )
        self.assertEqual(statut, 200)
        cles = {k["provider"]: k for k in v["keys"]}
        self.assertEqual((v["searxng"], cles["brave"]["kept"], cles["brave"]["ends_with"]), (URL_SX, True, "3456"))
        statut, v2 = self.appel("GET", "/api/v1/web-search")
        self.assertNotIn("cle-brave-123456", json.dumps(v) + json.dumps(v2))
        self.assertNotIn(
            "cle-brave-123456",
            json.dumps(self.appel("GET", "/api/v1/status")[1]) + json.dumps(self.appel("GET", "/api/v1/settings")[1]),
            "l'état général ne la contient pas non plus",
        )
        statut, t = self.appel("POST", "/api/v1/web-search/test", {})
        self.assertEqual(statut, 200)
        self.assertTrue({r["id"]: r["ok"] for r in t["results"]}["searxng"])

    def test_la_recherche_dans_les_conversations_n_est_pas_masquee(self):
        """La recherche dans les conversations (GET /conversations?q=) et celle du web (/web-search…) : jamais la même adresse."""
        statut, v = self.appel("GET", "/api/v1/conversations?q=quelquechose")
        self.assertEqual(statut, 200)
        self.assertIn("conversations", v)
        self.assertNotIn("engines", v)
        self.assertIn("engines", self.appel("GET", "/api/v1/web-search")[1])

    def test_entrees_invalides_refusees(self):
        self.assertEqual(self.appel("PATCH", "/api/v1/web-search", {"searxng": "ftp://x"})[0], 400)
        self.assertEqual(self.appel("PATCH", "/api/v1/web-search", {"keys": {"brave": "x y"}})[0], 400)
        self.assertEqual(self.appel("PATCH", "/api/v1/web-search", {"keys": {"inconnu": "x"}})[0], 400)

    def test_un_autre_appareil_ne_peut_pas_regler(self):
        vrai = self.serveur.RequestHandlerClass._configurateur
        self.serveur.RequestHandlerClass._configurateur = lambda self_: (
            False
        )  # un appareil appairé ne configure pas Lutin
        try:
            statut, _v = self.appel(
                "PATCH", "/api/v1/web-search", {"searxng": URL_SX, "keys": {"brave": "cle-brave-123456"}}
            )
            self.assertEqual(statut, 403)
            self.assertEqual(
                (web_search.view()["searxng"], web_search.view()["brave"]), ("", False), "rien n'a été enregistré"
            )
            self.assertFalse(self.appel("GET", "/api/v1/web-search")[1]["can_configure"])
        finally:
            self.serveur.RequestHandlerClass._configurateur = vrai


if __name__ == "__main__":
    unittest.main()
