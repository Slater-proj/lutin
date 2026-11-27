"""Web search no longer depends on one engine: if DuckDuckGo rate-limits the requests, Bing takes over; a silent engine is left
alone; the model knows what to do when nothing answers any more."""

import base64
import os
import tempfile
import unittest
from pathlib import Path

import context  # noqa: F401

_TEMP = Path(tempfile.mkdtemp(prefix="lutin-recherche-"))
for key, value in {
    "LUTIN_RACINE": str(_TEMP / "projet"),
    "LUTIN_DONNEES": str(_TEMP / "donnees"),
    "LUTIN_MEMOIRE": str(_TEMP / "memoire"),
    "LUTIN_SANS_DEMARRAGE": "1",
}.items():
    os.environ.setdefault(key, value)
for d in ("projet", "donnees", "memoire"):
    (_TEMP / d).mkdir(exist_ok=True)

from lutin import core as A  # noqa: E402
from lutin import web  # noqa: E402


def link_bing(address):
    u = "a1" + base64.urlsafe_b64encode(address.encode()).decode().rstrip("=")
    return "https://www.bing.com/ck/a?!&amp;&amp;p=abc&amp;ptn=3&amp;u=" + u + "&amp;ntb=1"


PAGE_BING = (
    '<ol id="b_results"><li class="b_algo" data-id><h2><a target="_blank" href="%s" h="ID=SERP">Docker <strong>Compose</strong> et SWAG</a></h2><div class="b_caption"><p class="b_lineclamp2">Un exemple de docker-compose pour le proxy SWAG &amp; OVH.</p></div></li>'
    '<li class="b_algo"><h2><a href="https://exemple.org/direct">Page directe</a></h2><p>Sans suivi.</p></li><li class="b_ad"><h2><a href="https://pub.example/">Publicité</a></h2></li></ol>'
) % link_bing("https://docs.linuxserver.io/swag?a=1&b=2")


class Bing(unittest.TestCase):
    def test_the_real_address_is_found_behind_the_tracking_link(self):
        self.assertEqual(web.address_bing(link_bing("https://www.docker.com/")), "https://www.docker.com/")
        self.assertEqual(web.address_bing("https://exemple.org/x"), "https://exemple.org/x")
        self.assertEqual(
            web.address_bing("https://www.bing.com/ck/a?u=zzz"), "", "un lien de suivi illisible est écarté"
        )

    def test_results_page(self):
        real_engines = web.web_download
        web.web_download = lambda url, donnees=None: (url, "text/html", PAGE_BING)
        try:
            r = web.results_bing("docker swag")
        finally:
            web.web_download = real_engines
        self.assertEqual(
            [x["url"] for x in r],
            ["https://docs.linuxserver.io/swag?a=1&b=2", "https://exemple.org/direct"],
            "les publicités ne sont pas des résultats",
        )
        self.assertEqual(r[0]["titre"], "Docker Compose et SWAG")
        self.assertIn("SWAG & OVH", r[0]["extrait"])


class Relay(unittest.TestCase):
    def setUp(self):
        web.BLOCKED.clear()
        web.SEARCH_CACHE.clear()
        self.real_engines = web.engines_of_search
        self.calls = []

    def tearDown(self):
        web.engines_of_search = self.real_engines
        web.BLOCKED.clear()
        web.SEARCH_CACHE.clear()

    def engines(self, **behaviours):
        def make(nom, f):
            def call(requete):
                self.calls.append(nom)
                return f(requete)

            return nom, call

        web.engines_of_search = lambda: [make(n, f) for n, f in behaviours.items()]

    def test_duckduckgo_rate_limited_bing_takes_over_then_duckduckgo_is_left_alone(self):
        res = [{"titre": "T", "url": "https://exemple.org/", "extrait": "E"}]
        self.engines(duckduckgo=lambda q: [], bing=lambda q: res)
        r, _raisons = web.search_results("une requête", 5, maintenant=lambda: 1000)
        self.assertEqual(
            ([{k: x[k] for k in ("titre", "url", "extrait")} for x in r], self.calls), (res, ["duckduckgo", "bing"])
        )
        self.assertEqual([x["source"] for x in r], ["bing"], "chaque résultat dit quel moteur l'a donné")
        self.calls.clear()
        r, _ = web.search_results("une autre requête", 5, maintenant=lambda: 1100)
        self.assertEqual((len(r), self.calls), (1, ["bing"]), "DuckDuckGo est en pause : on ne l'interroge plus")
        self.calls.clear()
        web.search_results("une autre requête", 5, maintenant=lambda: 1200)
        self.assertEqual(self.calls, [], "la même recherche vient du cache")
        self.calls.clear()
        web.search_results("encore une autre", 5, maintenant=lambda: 1000 + web.BLOCKED_PAUSE_S + 1)
        self.assertEqual(self.calls[0], "duckduckgo", "la pause finie, DuckDuckGo est retenté en premier")

    def test_a_network_error_of_one_engine_does_not_block_the_others(self):
        def breaks(q):
            raise A.ToolError("HTTP 429")

        self.engines(duckduckgo=breaks, bing=lambda q: [{"titre": "T", "url": "https://exemple.org/", "extrait": ""}])
        r, _ = web.search_results("x", 3)
        self.assertEqual(len(r), 1)

    def test_all_silent_message_says_what_to_do_and_no_loop(self):
        self.engines(duckduckgo=lambda q: [], bing=lambda q: [])
        text = web.tool_web_search("quelque chose", 5, {"web": True}, 0)
        self.assertIn("NE RÉESSAIE PAS", text)
        self.assertIn("duckduckgo", text)
        self.assertIn("bing", text)
        self.calls.clear()
        web.tool_web_search("autre chose", 5, {"web": True}, 0)
        self.assertEqual(sorted(self.calls), ["bing", "duckduckgo"], "même en pause, on retente quand tout est muet")

    def test_a_forced_search_address_replaces_the_engines(self):
        web.engines_of_search = self.real_engines
        os.environ["LUTIN_RECHERCHE_URL"] = "http://127.0.0.1:9/x"
        try:
            self.assertEqual([n for n, _ in web.engines_of_search()], ["duckduckgo"])
        finally:
            os.environ.pop("LUTIN_RECHERCHE_URL", None)
        self.assertEqual([n for n, _ in web.engines_of_search()], ["duckduckgo", "bing"])


if __name__ == "__main__":
    unittest.main()
