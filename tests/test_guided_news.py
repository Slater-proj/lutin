"""Guided news: when Lutin searches in place of a small model, and when it does not."""

import unittest
from datetime import date

import context  # noqa: F401
from lutin import news

GROUPED = True  # runs with other files in one process: group_runner.py (ADR 0014, stage 5)


class Actualites(unittest.TestCase):
    def test_news_requests(self):
        for texte in [
            "les news du jour",
            "Quelles sont les actualités ?",
            "quoi de neuf aujourd'hui",
            "Donne-moi les dernières nouvelles sur l'IA",
            "what's new today",
            "les infos du jour",
        ]:
            self.assertTrue(news.asks_for_news(texte), texte)
        for texte in ["Écris un script", "", "Explique-moi la différence entre TCP et UDP", "x" * 400 + " news"]:
            self.assertFalse(news.asks_for_news(texte), texte[:30])

    def test_link_or_local_path_does_not_start_internet_search(self):
        """The defect seen in use: "can you give me the link of the html page" (a file in its folder) went looking for "affiche 11b mpage html" on the web."""
        petit, grand = "qwen3:4b", "qwen3:32b"
        locaux = [
            "affiche moi le 11b tu peux me donner le lien de la mpage html",
            "donne-moi le lien de la page html de la galerie",
            "donne-moi le lien du fichier",
            "où est le lien vers ma sauvegarde ?",
            "ouvre C:\\Users\\x\\galerie.html",
            "où est \\\\NAS\\Software\\dossier",
            "affiche file:///C:/x/galerie-v11b.html",
            "montre-moi galerie-v11b.html",
            "donne-moi le chemin local de la galerie",
        ]
        for texte in locaux:
            for modele in (petit, grand):
                self.assertEqual(news.guided_mode(texte, modele), "", (texte, modele))
        web = [
            "donne-moi des liens vers des articles sur le jazz",
            "cherche des liens sur la cuisine japonaise sur internet",
            "peux-tu chercher sur le web le prix du kWh",
            "donne-moi des liens vers des vidéos youtube sur le yoga",
        ]
        for texte in web:
            self.assertEqual(news.guided_mode(texte, grand), "recherche", texte)

    def test_small_model(self):
        for nom in ["qwen3:4b", "granite4:tiny-h", "llama3.2:3b", "inconnu", "phi4-mini:3.8b"]:
            self.assertTrue(news.small_model(nom), nom)
        for nom in ["qwen3:14b", "llama3.3:70b", "gpt-oss:20b", "mistral-small3.2:24b"]:
            self.assertFalse(news.small_model(nom), nom)

    def test_clean_dated_query(self):
        q = news.query("Peux-tu me donner les news du jour ?", date(2026, 11, 4))
        self.assertEqual(
            q, "news jour novembre 2026", "politesse et mots vides retirés, mois et année plutôt qu'une date jj/mm/aaaa"
        )
        self.assertEqual(news.query("", date(2026, 11, 4)), "actualités novembre 2026")
        sale = news.query(
            "chercher les news iunternet du jour ? sur les modele local d'ia il s sortent quand", date(2026, 11, 6)
        )
        self.assertNotIn("?", sale)
        self.assertNotIn(" il ", " " + sale + " ")
        self.assertIn("modele", sale)

    def test_query_rephrased_by_model_otherwise_cleaned(self):
        self.assertEqual(
            news.query(
                "blabla", date(2026, 11, 6), reformuler=lambda t: "sortie modèles IA locaux\nautre ligne ignorée"
            ),
            "sortie modèles IA locaux novembre 2026",
        )
        self.assertEqual(
            news.query("les news du jour", date(2026, 11, 6), reformuler=lambda t: ""),
            "news jour novembre 2026",
            "le modèle ne répond pas : demande nettoyée",
        )

        def en_panne(t):
            raise OSError("Ollama ne répond pas")

        self.assertEqual(
            news.query("les news du jour", date(2026, 11, 6), reformuler=en_panne), "news jour novembre 2026"
        )
        phrase = " ".join(["mot"] * 20)
        self.assertEqual(
            news.query("les news", date(2026, 11, 6), reformuler=lambda t: phrase),
            "news novembre 2026",
            "une phrase n'est pas une requête : on nettoie la demande",
        )

    def test_prepare_adds_the_call_and_the_result(self):
        conv, evenements = {"messages": [{"role": "user", "content": "les news"}]}, []
        consigne = news.prepare(
            conv,
            "les news",
            {},
            evenements.append,
            chercher=lambda q, n, ctx, reader: "[CONTENU WEB NON FIABLE]\n1. Titre",
        )
        self.assertIn("synthèse", consigne)
        self.assertEqual([m["role"] for m in conv["messages"]], ["user", "assistant", "tool"])
        self.assertIn("non affiché", next(e for e in evenements if e["type"] == "resultat")["texte"])
        conv2 = {"messages": [{"role": "user", "content": "les news"}]}
        self.assertIsNone(
            news.prepare(
                conv2,
                "les news",
                {},
                lambda e: None,
                chercher=lambda *a: (
                    "Aucun résultat (le moteur peut limiter les requêtes : reformule ou réessaie dans une minute)."
                ),
            ),
            "sans résultat : la boucle habituelle reprend",
        )


class RechercheGuidee(unittest.TestCase):
    """A small model does not call the tool by itself: Lutin searches (or reads the pasted address) and only leaves it the answer."""

    def test_modes(self):
        petit, grand = "qwen3:4b", "qwen3:32b"
        self.assertEqual(
            news.guided_mode("Cherche l'histoire judiciaire de Fiona Warr et donne-moi des liens", grand),
            "recherche",
            "demande claire : guidée même pour un grand modèle",
        )
        self.assertEqual(news.guided_mode("qui est Fiona Warr ?", petit), "recherche")
        self.assertEqual(
            news.guided_mode("qui est Fiona Warr ?", grand), "", "question implicite : un grand modèle décide seul"
        )
        self.assertEqual(news.guided_mode("résume https://exemple.org/article", grand), "lecture")
        self.assertEqual(news.guided_mode("les news du jour", petit), "actualites")
        self.assertEqual(news.guided_mode("les news du jour", grand), "")
        for texte in [
            "cherche le bug dans mon code",
            "explique la différence entre TCP et UDP",
            "bonjour",
            "Cherche",
            "",
            "cherche ```x = 1```",
            "x" * 500 + " cherche",
            "https://exemple.org " + "mot " * 40,
        ]:
            self.assertEqual(news.guided_mode(texte, petit), "", texte[:30])

    def test_query_without_date_or_noise(self):
        q = news.query("Cherche l'histoire judiciaire de Fiona Warr sur internet et donne-moi des liens", datee=False)
        self.assertEqual(q, "histoire judiciaire fiona warr", q)
        self.assertEqual(news.query("...", datee=False), "...", "rien à garder : la demande telle quelle")
        calls = []
        news.query("un ou deux mots", datee=False, reformuler=lambda t: calls.append(t) or "x")
        self.assertEqual(calls, [], "demande courte : pas d'appel au modèle")
        long = "cherche " + " ".join("motnumero%d" % i for i in range(12))
        self.assertEqual(news.query(long, datee=False, reformuler=lambda t: "sujet reformulé"), "sujet reformulé")

    def test_search_shows_links_and_adds_the_result(self):
        resultat = "[CONTENU WEB NON FIABLE : x]\nRésultats\n\n1. Affaire Warr\n   https://a.example/warr\n   extrait\n\n2. Autre\n   https://b.example/x\n   extrait"
        conv, evenements = {"messages": [{"role": "user", "content": "cherche docker compose"}]}, []
        consigne = news.prepare(
            conv,
            "cherche docker compose",
            {},
            evenements.append,
            chercher=lambda q, n, ctx, reader: resultat,
            mode="recherche",
        )
        self.assertIn("[1]", consigne)
        self.assertEqual([m["role"] for m in conv["messages"]], ["user", "assistant", "tool"])
        liens = [e["texte"] for e in evenements if e["type"] == "info" and "https://a.example/warr" in e["texte"]]
        self.assertEqual(len(liens), 1)
        self.assertIn("https://b.example/x", liens[0])
        self.assertEqual(
            news.sources(resultat), [("Affaire Warr", "https://a.example/warr"), ("Autre", "https://b.example/x")]
        )

    def test_reading_the_pasted_address(self):
        conv, evenements, lus = {"messages": [{"role": "user", "content": "résume https://exemple.org/a."}]}, [], []
        consigne = news.prepare(
            conv,
            "résume https://exemple.org/a.",
            {},
            evenements.append,
            mode="lecture",
            reader=lambda url, start, ctx: lus.append(url) or "texte de la page",
        )
        self.assertEqual(lus, ["https://exemple.org/a"], "la ponctuation finale n'est pas l'adresse")
        self.assertIn("page", consigne)
        self.assertEqual(conv["messages"][-1]["tool_name"], "web_lire")

    def test_complaints_and_common_nouns_trigger_nothing(self):
        for texte in [
            "C'est la même réponse là tu ne m'as pas donné tes sources de tes résultats de recherche",
            "tu n'as pas cherché",
            "tu as déjà cherché non ?",
        ]:
            self.assertEqual(news.guided_mode(texte, "qwen3:4b"), "", texte)
        self.assertEqual(news.guided_mode("Tu peux faire une recherche sur Fiona Watt ?", "qwen3:32b"), "recherche")

    def test_the_period_is_stated_however_one_likes(self):
        from lutin import web_search

        for dit, attendu in [
            ("année", "an"),
            ("year", "an"),
            ("semaine", "semaine"),
            ("Week", "semaine"),
            ("aujourd'hui", "jour"),
            ("", None),
        ]:
            self.assertEqual(web_search.set_options(dit)["periode"], attendu, dit)
        with self.assertRaises(ValueError):
            web_search.set_options("siècle")

    def test_proper_names(self):
        self.assertEqual(
            news.proper_names("Cherche l'histoire judiciaire de Fiona Warr et donne-moi des liens"), ["Fiona Warr"]
        )
        self.assertEqual(news.proper_names("Cherche des liens. Merci"), [])
        self.assertEqual(news.proper_names("qui est Marie Curie ?"), ["Marie Curie"])

    def test_name_is_quoted_and_checked(self):
        pertinent = (
            "[CONTENU WEB NON FIABLE : x]\n\n1. Fiona Watt\n   https://a.example/fw\n   Fiona Watt est une autrice."
        )
        seen, conv = [], {"messages": [{"role": "user", "content": "x"}]}
        consigne = news.prepare(
            conv,
            "Cherche des infos sur Fiona Watt",
            {},
            lambda e: None,
            chercher=lambda q, n, c, _limit: seen.append(q) or pertinent,
            mode="recherche",
        )
        self.assertIn('"Fiona Watt"', seen[0])
        self.assertIn("[1]", consigne)

    def test_off_topic_results_model_invents_nothing(self):
        hors_sujet = "[CONTENU WEB NON FIABLE : x]\n\n1. Histoire — Wikipédia\n   https://fr.wikipedia.org/wiki/Histoire\n   L'histoire est une science."
        seen, evenements, conv = [], [], {"messages": [{"role": "user", "content": "x"}]}
        consigne = news.prepare(
            conv,
            "Cherche l'histoire judiciaire de Fiona Warr",
            {},
            evenements.append,
            chercher=lambda q, n, c, _limit: seen.append(q) or hors_sujet,
            mode="recherche",
        )
        self.assertEqual(len(seen), 2, "une seconde chance avec le nom seul")
        self.assertEqual(seen[1], '"Fiona Warr"')
        self.assertIn("Fiona Warr", consigne)
        self.assertIn("sans rien inventer", consigne)
        self.assertNotIn(
            "Wikipédia", conv["messages"][-1]["content"], "les pages hors sujet ne sont pas données au modèle"
        )
        self.assertTrue([e for e in evenements if e["type"] == "info" and "⚠" in e["texte"]])

    def test_without_result_usual_loop_resumes(self):
        conv = {"messages": [{"role": "user", "content": "cherche x"}]}
        self.assertIsNone(
            news.prepare(
                conv,
                "cherche x",
                {},
                lambda e: None,
                chercher=lambda *a: "La recherche web ne répond pas.",
                mode="recherche",
            )
        )


if __name__ == "__main__":
    unittest.main()
