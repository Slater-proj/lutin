"""The Ollama library: tolerant reading of the search page, filters, cache, clear errors."""

import unittest
from pathlib import Path

import context  # noqa: F401
from lutin import model_discovery

PAGE = (Path(__file__).resolve().parent / "fixtures" / "ollama-recherche.html").read_text(encoding="utf-8")


def fixed_http(page, statut=200):
    calls = []

    def http(address, headers=None):
        calls.append(address)
        return statut, {}, page.encode("utf-8")

    http.calls = calls
    return http


class MacModels(unittest.TestCase):
    def test_models_for_mac_are_not_offered_elsewhere(self):
        from unittest import mock

        self.assertTrue(
            model_discovery.for_mac("qwen3-mlx")
            and model_discovery.for_mac("auteur/modele-mlx-bf16")
            and model_discovery.for_mac("mlx")
        )
        self.assertFalse(
            model_discovery.for_mac("mixtral") or model_discovery.for_mac("qwen3") or model_discovery.for_mac("xmlx2")
        )
        with mock.patch("platform.system", return_value="Windows"):
            self.assertFalse(model_discovery.compatible_with("qwen3-mlx"))
            self.assertTrue(model_discovery.compatible_with("qwen3"))
        with mock.patch("platform.system", return_value="Darwin"):
            self.assertTrue(model_discovery.compatible_with("qwen3-mlx"), "sur un Mac ils servent")


class Discovery(unittest.TestCase):
    def setUp(self):
        model_discovery.CACHE.clear()

    def test_parsing_the_page(self):
        models = model_discovery.parse(PAGE)
        self.assertEqual(len(models), 4)
        first = models[0]
        self.assertTrue(first["nom"] and first["description"])
        self.assertTrue(all(isinstance(m["tailles"], list) and isinstance(m["capacites"], list) for m in models))
        all_caps = [c for m in models for c in m["capacites"]]
        self.assertTrue({"tools"} <= set(all_caps), "les capacités sont reconnues")
        self.assertTrue(any(m["tailles"] for m in models), "les tailles sont reconnues")
        for m in models:
            for t in m["tailles"]:
                self.assertRegex(t, model_discovery.RE_SIZE.pattern, "l'âge (« 1d ») n'est pas une taille")

    def test_unreadable_page_gives_an_empty_list_not_an_error(self):
        self.assertEqual(model_discovery.parse("<html>rien</html>"), [])

    def test_the_models_of_the_community_only_for_the_ones_without_refusals(self):
        def card(address, name):
            return f'<li class="a"><a href="{address}" class="b"><h2>{name}</h2><p>x</p><span>8b</span></a></li>'

        page = (
            card("/library/qwen3", "qwen3")
            + card("/owner/qwen3-abliterated", "owner/qwen3-abliterated")
            + card("/owner/qwen3-tuned", "owner/qwen3-tuned")
        )
        self.assertEqual([m["nom"] for m in model_discovery.parse(page)], ["qwen3"])
        model_discovery.CACHE.clear()
        found = model_discovery.search("qwen", http=lambda *a: (200, {}, page.encode()), uncensored=True)["modeles"]
        self.assertEqual([(m["nom"], m["tailles"]) for m in found], [("owner/qwen3-abliterated", ["8b"])])
        self.assertEqual(found[0]["lien"], "https://ollama.com/owner/qwen3-abliterated")
        nothing = b'<div data-result-count="0" data-has-more="false"></div>'
        self.assertEqual(model_discovery.search("zz", http=lambda *a: (200, {}, nothing))["modeles"], [])
        with self.assertRaises(OSError):
            model_discovery.search("zy", http=lambda *a: (200, {}, b"<html>changed</html>"))
        self.assertEqual(model_discovery.parse(None), [])

    def test_search_filters_caches_and_parameters(self):
        http = fixed_http(PAGE)
        r = model_discovery.search("lfm", "popular", 2, http=http, now=lambda: 100)
        self.assertTrue(r["modeles"])
        self.assertIn("q=lfm", http.calls[0])
        self.assertIn("o=popular", http.calls[0])
        self.assertIn("page=2", http.calls[0])
        model_discovery.search("lfm", "popular", 2, http=http, now=lambda: 200)
        self.assertEqual(len(http.calls), 1, "la même demande, peu après : pas de nouvelle requête")
        model_discovery.search("lfm", "popular", 2, http=http, now=lambda: 100 + model_discovery.CACHE_DURATION + 1)
        self.assertEqual(len(http.calls), 2)

    def test_embeddings_and_the_cloud_only_are_set_aside(self):
        page = PAGE.replace(">tools<", ">embedding<", 1)
        names = [m["nom"] for m in model_discovery.search("", "newest", 1, http=fixed_http(page))["modeles"]]
        raw = [m["nom"] for m in model_discovery.parse(page) if "embedding" in m["capacites"]]
        self.assertTrue(raw)
        self.assertFalse(set(raw) & set(names))

    def test_term_cleaned_and_sort_refused(self):
        http = fixed_http(PAGE)
        model_discovery.search("a&b=c<script>", "newest", 1, http=http)
        self.assertNotIn("<", http.calls[0])
        self.assertNotIn("&b=c", http.calls[0])
        with self.assertRaises(ValueError):
            model_discovery.search("", "au-hasard", 1, http=http)

    def test_clear_errors(self):
        with self.assertRaises(OSError) as e:
            model_discovery.search("", "newest", 1, http=fixed_http("", 503))
        self.assertIn("503", str(e.exception))
        with self.assertRaises(OSError) as e:
            model_discovery.search("x", "newest", 1, http=fixed_http("<html>le site a changé</html>"))
        self.assertIn("nom", str(e.exception))
        self.assertFalse([k for k in model_discovery.CACHE if k[0] == "x"], "une page illisible n'est pas gardée")

    def test_category_light_link_and_estimate(self):
        http = fixed_http(PAGE)
        r = model_discovery.search("", "newest", 1, http=http, categorie="tools")
        self.assertIn("c=tools", http.calls[0], "le filtre de capacité d'ollama.com est transmis")
        self.assertTrue(
            all(m["lien"] == "https://ollama.com/library/" + m["nom"] for m in r["modeles"]),
            "un lien vers la page de chaque modèle",
        )
        with self.assertRaises(ValueError):
            model_discovery.search("", "newest", 1, http=http, categorie="n-importe-quoi")
        light = model_discovery.search("", "newest", 1, http=fixed_http(PAGE), leger=True)["modeles"]
        self.assertTrue(
            all(any(0 < model_discovery.billions(t) <= model_discovery.LIGHT_B for t in m["tailles"]) for m in light)
        )
        embeddings = model_discovery.search(
            "", "newest", 1, http=fixed_http(PAGE.replace(">tools<", ">embedding<", 1)), categorie="embedding"
        )["modeles"]
        self.assertTrue(
            any("embedding" in m["capacites"] for m in embeddings), "demandés expressément, les embeddings sont montrés"
        )

    def test_no_duplicate_and_no_false_size(self):
        block = PAGE.split("<li ", 2)[1]
        page = "<ul>" + ("<li " + block) * 2 + "</ul>"  # the same model twice on one page
        models = model_discovery.search("", "newest", 1, http=fixed_http(page))["modeles"]
        self.assertEqual(len(models), 1, "un modèle n'apparaît qu'une fois")
        with_tag = page.replace(">tools<", ">1m<", 1)
        self.assertNotIn(
            "1m", model_discovery.parse(with_tag)[0]["tailles"], "« 1m » (contexte) n'est pas une taille installable"
        )
        self.assertIn(
            "270m",
            model_discovery.parse(page.replace(">tools<", ">270m<", 1))[0]["tailles"],
            "un vrai petit modèle en millions reste proposé",
        )

    def test_sizes_and_judgement_of_the_machine(self):
        self.assertEqual(model_discovery.billions("8b"), 8)
        self.assertEqual(model_discovery.billions("8x7b"), 56)
        self.assertEqual(model_discovery.billions("e4b"), 4)
        self.assertAlmostEqual(model_discovery.billions("270m"), 0.27)
        self.assertEqual(model_discovery.billions("latest"), 0)
        self.assertAlmostEqual(model_discovery.estimated_gb("8b"), 5.0, delta=0.1)
        listing = [{"nom": "x", "tailles": ["1b", "70b", "latest"], "capacites": []}]
        evals = model_discovery.evaluate_sizes(
            listing, lambda go: {"niveau": "trop_gros" if go > 20 else "bien", "texte": "t"}
        )[0]["evaluations"]
        self.assertEqual(evals["70b"]["niveau"], "trop_gros")
        self.assertEqual(evals["1b"]["niveau"], "bien")
        self.assertNotIn("latest", evals, "une étiquette sans taille n'est pas jugée")
        self.assertNotIn("evaluations", listing[0], "la liste en cache n'est pas modifiée")


if __name__ == "__main__":
    unittest.main()
