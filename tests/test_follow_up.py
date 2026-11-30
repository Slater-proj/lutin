"""The tracking sheet: bounded, measured, deleted with the conversation; "yes" means order to run."""

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import context  # noqa: F401

_TEMP = Path(tempfile.mkdtemp(prefix="lutin-suivi-"))
for key, valeur in {
    "LUTIN_RACINE": str(_TEMP / "projet"),
    "LUTIN_DONNEES": str(_TEMP / "donnees"),
    "LUTIN_MEMOIRE": str(_TEMP / "memoire"),
    "LUTIN_SANS_DEMARRAGE": "1",
    "LUTIN_SANS_GARDE": "1",
}.items():
    os.environ.setdefault(key, valeur)
(_TEMP / "projet").mkdir(exist_ok=True)

from lutin import core as _m  # noqa: E402,F401
from lutin import progress_sheet  # noqa: E402

ID = "abcd1234"


class Fiche(unittest.TestCase):
    def setUp(self):
        progress_sheet.delete(ID)
        self.addCleanup(progress_sheet.delete, ID)

    def test_write_read_and_round_trip_of_file(self):
        progress_sheet.modify(ID, "objectif", "Finir la saison 1")
        progress_sheet.modify(ID, "Décisions", "Le héros reste en prison")
        progress_sheet.modify(ID, "decision", "Narration à la 3e personne")
        s = progress_sheet.read(ID)
        self.assertEqual(s["objectif"], ["Finir la saison 1"])
        self.assertEqual(len(s["decisions"]), 2)
        texte = progress_sheet.path(ID).read_text(encoding="utf-8")
        self.assertIn("## Objectif", texte)
        self.assertEqual(
            progress_sheet.parse(texte),
            s,
            "le fichier relu donne la même fiche (l'utilisateur peut le modifier à la main)",
        )

    def test_replace_add_remove(self):
        progress_sheet.modify(ID, "plan", "1. Écrire\n2. Relire")
        progress_sheet.modify(ID, "plan", "1. Écrire\n2. Relire\n3. Publier")
        self.assertEqual(len(progress_sheet.read(ID)["plan"]), 3, "le plan se remplace en entier")
        progress_sheet.modify(ID, "fait", "Chapitre 1")
        progress_sheet.modify(ID, "fait", "Chapitre 2")
        self.assertEqual(len(progress_sheet.read(ID)["fait"]), 2, "« fait » s'ajoute")
        progress_sheet.modify(ID, "fait", "chapitre 1", "retirer")
        self.assertEqual(progress_sheet.read(ID)["fait"], ["Chapitre 2"])
        with self.assertRaises(_m.ToolError):
            progress_sheet.modify(ID, "nimporte", "x")
        with self.assertRaises(_m.ToolError):
            progress_sheet.modify(ID, "fait", "")
        with self.assertRaises(_m.ToolError):
            progress_sheet.modify(ID, "fait", "x", "bizarre")

    def test_sheet_does_not_grow_endlessly(self):
        for i in range(200):
            progress_sheet.modify(ID, "fait", f"étape numéro {i} " + "x" * 600)
        s = progress_sheet.read(ID)
        self.assertLessEqual(len(s["fait"]), progress_sheet.MAX_LINES["fait"])
        self.assertTrue(all(len(line) <= progress_sheet.MAX_LINE for line in s["fait"]))
        self.assertIn("199", s["fait"][-1], "on garde les plus récentes")
        for i in range(100):
            progress_sheet.after_turn(ID, f"demande {i} " + "y" * 500, "réponse " + "z" * 500, [f"src/f{i}.py"])
        s = progress_sheet.read(ID)
        self.assertLessEqual(len(s["demandes"]), progress_sheet.MAX_LINES["demandes"])
        self.assertLessEqual(len(s["fichiers"]), progress_sheet.MAX_LINES["fichiers"])

    def test_text_given_to_model_respects_context_share(self):
        for key in ("decisions", "fait", "ouvert", "fichiers"):
            for i in range(30):
                progress_sheet.modify(ID, key, f"{key} ligne {i} " + "mot " * 40)
        progress_sheet.modify(ID, "objectif", "Mon objectif principal")
        progress_sheet.modify(ID, "etape", "Étape en cours importante")
        for num_ctx in (4096, 24576):
            texte = progress_sheet.text_for_model(ID, num_ctx)
            self.assertLessEqual(len(texte), progress_sheet.character_budget(num_ctx) + 400)
            self.assertIn("Mon objectif principal", texte, "l'objectif survit toujours")
            self.assertIn("Étape en cours importante", texte)
            self.assertTrue(texte.startswith("[Fiche de suivi]"))

    def test_measure_and_warning(self):
        self.assertEqual(progress_sheet.measure(ID, 24576)["niveau"], "vide")
        progress_sheet.modify(ID, "objectif", "court")
        m = progress_sheet.measure(ID, 24576)
        self.assertEqual(m["niveau"], "ok")
        self.assertGreater(m["jetons"], 0)
        for key in ("decisions", "fait", "ouvert", "fichiers", "plan"):
            for i in range(30):
                progress_sheet.modify(ID, key, f"{key} {i} " + "mot " * 40)
        gros = progress_sheet.measure(ID, 4096)
        self.assertEqual(gros["niveau"], "attention")
        self.assertIn("ralentit", gros["avertissement"])

    def test_invalid_identifier_refused(self):
        for bad in ("../x", "a/b", "", "a", "x" * 80):
            with self.assertRaises(ValueError):
                progress_sheet.path(bad)

    def test_orphans_cleaned_and_deletion(self):
        progress_sheet.modify(ID, "objectif", "x")
        progress_sheet.modify("zzzz9999", "objectif", "y")
        self.assertEqual(progress_sheet.clean_orphans({ID}), 1)
        self.assertTrue(progress_sheet.path(ID).is_file())
        self.assertFalse(progress_sheet.path("zzzz9999").exists())
        self.assertTrue(progress_sheet.delete(ID))
        self.assertFalse(progress_sheet.delete(ID))


class Validation(unittest.TestCase):
    def test_recognises_validations(self):
        for oui in (
            "oui",
            "Oui !",
            "ok vas-y",
            "On passe à l'action",
            "d'accord",
            "go",
            "yes",
            "c'est bon, lance",
            "parfait, fonce",
        ):
            self.assertTrue(progress_sheet.is_confirmation(oui), oui)
        for non in (
            "non",
            "oui mais change le titre",
            "",
            "Explique-moi le chapitre 3",
            "oui je veux que tu réécrives tout le premier acte avec plus de suspense",
        ):
            self.assertFalse(progress_sheet.is_confirmation(non), non)

    def test_directive_only_if_something_to_do(self):
        conv = {
            "taches": [
                {"texte": "Écrire le chapitre 1", "etat": "fait"},
                {"texte": "Écrire le chapitre 2", "etat": "en_cours"},
            ]
        }
        d = progress_sheet.execution_directive(conv, "oui", ID)
        self.assertIn("chapitre 2", d)
        self.assertIn("Ne refais pas le plan", d)
        self.assertEqual(progress_sheet.execution_directive(conv, "explique-moi", ID), "")
        self.assertEqual(
            progress_sheet.execution_directive({"taches": []}, "oui", ID), "", "rien à exécuter : pas de consigne"
        )
        progress_sheet.modify(ID, "etape", "Relire l'acte 2")
        try:
            self.assertIn(
                "Relire l'acte 2",
                progress_sheet.execution_directive({}, "ok", ID),
                "l'étape de la fiche sert quand il n'y a pas de liste de tâches",
            )
        finally:
            progress_sheet.delete(ID)


class PartDuContexte(unittest.TestCase):
    """The share of the context window the sheet may take is set (5 to 25%, 10 by default)."""

    def tearDown(self):
        _m.save_settings({"fiche_part": 10})
        progress_sheet.delete(ID)

    def test_cap_follows_setting_and_stays_bounded(self):
        self.assertEqual(_m.settings()["fiche_part"], 10)
        self.assertEqual(progress_sheet.character_budget(16384), int(16384 * 0.10 * 3))
        _m.save_settings({"fiche_part": 25})
        self.assertEqual(
            progress_sheet.character_budget(16384), int(16384 * 0.25 * 3), "25 % : la fiche peut garder plus de détails"
        )
        _m.save_settings({"fiche_part": 400})
        self.assertEqual(_m.settings()["fiche_part"], 25, "borné à 25 %")
        _m.save_settings({"fiche_part": 1})
        self.assertEqual(_m.settings()["fiche_part"], 5, "borné à 5 %")
        _m.save_settings({"fiche_part": "n'importe quoi"})
        self.assertEqual(_m.settings()["fiche_part"], 10, "valeur absurde : retour à 10 %")

    def test_sheet_keeps_more_lines_with_higher_cap_and_warning_follows(self):
        for i in range(25):
            progress_sheet.modify(ID, "decisions", "Décision numéro %d : " % i + "détail " * 25)
        petit = progress_sheet.text_for_model(ID, 4096)
        _m.save_settings({"fiche_part": 25})
        grand = progress_sheet.text_for_model(ID, 4096)
        self.assertGreater(len(grand), len(petit), "plus de place : plus de la fiche passe au modèle")
        self.assertLessEqual(len(grand), int(4096 * 0.25 * 3) + 400)
        m = progress_sheet.measure(ID, 4096)
        self.assertEqual(m["niveau"], "attention", "la fiche pèse beaucoup pour un petit contexte")
        self.assertIn("25 %", m["avertissement"], "l'avertissement cite le plafond réglé")


class Scribe(unittest.TestCase):
    """The scribe updates the sheet with a separate call; its instructions are checked."""

    def setUp(self):
        from lutin import agent

        self.dialogue = agent
        progress_sheet.delete(ID)
        self.addCleanup(progress_sheet.delete, ID)
        self.vrai = agent.ollama_json
        self.addCleanup(setattr, agent, "ollama_json", self.vrai)
        self.conv = {
            "id": ID,
            "messages": [
                {"role": "user" if i % 2 == 0 else "assistant", "content": "message %d sur le budget" % i}
                for i in range(8)
            ],
        }

    def avec(self, reponse):
        calls = []

        def faux(chemin, corps=None, delai=8):
            calls.append(corps)
            if isinstance(reponse, Exception):
                raise reponse
            return {"message": {"content": reponse}}

        self.dialogue.ollama_json = faux
        return calls

    def test_fills_replaces_adds_without_duplicate_and_removes_resolved_questions(self):
        progress_sheet.modify(ID, "ouvert", "Quel budget pour la salle ?")
        progress_sheet.modify(ID, "decisions", "Budget plafonné à 500 euros")
        calls = self.avec(
            json_ops(
                objectif=["Organiser la fête"],
                etape=["Réserver la salle"],
                decisions=["budget plafonné à 500 euros", "Salle réservée au 12 mai"],
                fait=["Devis reçu"],
                resolu=["Quel budget pour la salle ?"],
            )
        )
        n = self.dialogue.scribe(self.conv, {"modele": "m", "num_ctx": 8192, "temperature": 0.2})
        s = progress_sheet.read(ID)
        self.assertEqual(
            (s["objectif"], s["etape"], s["fait"]), (["Organiser la fête"], ["Réserver la salle"], ["Devis reçu"])
        )
        self.assertEqual(
            s["decisions"],
            ["Budget plafonné à 500 euros", "Salle réservée au 12 mai"],
            "la décision déjà présente n'est pas dupliquée",
        )
        self.assertEqual(s["ouvert"], [], "la question résolue (recopiée telle quelle) est retirée")
        self.assertGreater(n, 0)
        self.assertEqual(self.conv["scribe_a"], 8)
        self.assertEqual(
            calls[0]["format"],
            self.dialogue.SCHEMA_SCRIBE,
            "Ollama contraint la sortie : le scribe envoie son schéma (ADR 0019, décision 4)",
        )
        self.assertIn("FICHE ACTUELLE", calls[0]["messages"][1]["content"])
        self.assertEqual(
            self.dialogue.scribe(self.conv, {"modele": "m", "num_ctx": 8192, "temperature": 0.2}),
            0,
            "rien de nouveau depuis : aucun appel",
        )
        self.assertEqual(len(calls), 1)

    def test_scribe_schema_follows_engine_and_falls_back_to_free_json(self):
        """ADR 0019, decision 4: the scribe's answer is constrained by a schema when the engine knows it (Ollama "format", llama.cpp by
        response_format); an engine that refuses the schema gets free JSON on the second try, and an engine that says nothing gets it at once."""
        import urllib.error
        from unittest import mock
        from lutin import engines, openai_engine

        schema = self.dialogue.SCHEMA_SCRIBE
        self.assertEqual(
            set(schema["required"]),
            set(schema["properties"]),
            "chaque clé est demandée : une liste vide plutôt qu'une clé oubliée",
        )
        self.assertTrue(
            {"objectif", "plan", "etape", "decisions", "fait", "ouvert", "resolu"} <= set(schema["properties"])
        )
        refus = []

        def faux(chemin, corps=None, delai=8):
            refus.append(corps["format"])
            if isinstance(corps["format"], dict):
                raise urllib.error.HTTPError("http://x/api/chat", 400, "invalid format", {}, None)
            return {"message": {"content": json_ops(etape=["Choisir la salle"])}}

        self.dialogue.ollama_json = faux
        self.dialogue.scribe(self.conv, {"modele": "m", "num_ctx": 8192, "temperature": 0.2})
        self.assertEqual(refus, [schema, "json"], "le schéma refusé, puis du JSON libre")
        self.assertEqual(
            progress_sheet.read(ID)["etape"], ["Choisir la salle"], "la réponse du second essai est gardée"
        )

        class SansAptitudes(engines.Engine):
            id = "inconnu"

            def __init__(self):
                self.corps = []

            def chat(self, body, timeout=60):
                self.corps.append(body)
                return {"message": {"content": "{}"}}

        moteur = SansAptitudes()
        with mock.patch.object(self.dialogue, "current_engine", lambda r: moteur):
            self.dialogue._scribe_call({"modele": "m", "num_ctx": 8192, "temperature": 0.2}, ID, "[moi] bonjour")
        self.assertEqual(
            moteur.corps[0]["format"], "json", "un moteur qui ne dit pas savoir contraindre sa sortie : du JSON libre"
        )
        sortie = openai_engine.to_openai({"model": "m", "messages": [], "format": schema, "stream": False})
        self.assertEqual(
            sortie["response_format"],
            {"type": "json_schema", "json_schema": {"name": "reponse", "schema": schema}},
            "llama-server reçoit le schéma sous la forme d'OpenAI",
        )
        self.assertEqual(
            openai_engine.to_openai({"model": "m", "messages": [], "format": "json", "stream": False})[
                "response_format"
            ],
            {"type": "json_object"},
        )

    def test_long_plan_does_not_chase_step_or_first_decisions(self):
        """A small window (4,096 tokens): the plan is shortened from its end, the current step and open questions stay; beyond the cap of
        decisions, the first ones (those that found the project) stay with the most recent."""
        for i in range(20):
            progress_sheet.modify(ID, "plan", f"étape de plan numéro {i} " + "mot " * 50, "ajouter")
        for i in range(40):
            progress_sheet.modify(ID, "decisions", f"décision {i} " + "mot " * 30)
        progress_sheet.modify(ID, "objectif", "Réécrire la facturation")
        progress_sheet.modify(ID, "etape", "Écrire les tests de la TVA")
        progress_sheet.modify(ID, "ouvert", "Quel taux pour les DOM ?")
        decisions = progress_sheet.read(ID)["decisions"]
        self.assertEqual(len(decisions), progress_sheet.MAX_LINES["decisions"])
        self.assertTrue(
            decisions[0].startswith("décision 0 ") and decisions[-1].startswith("décision 39 "),
            "les premières et les plus récentes",
        )
        texte = progress_sheet.text_for_model(ID, 4096)
        for attendu in (
            "Réécrire la facturation",
            "Écrire les tests de la TVA",
            "Quel taux pour les DOM ?",
            "décision 0 ",
            "décision 39 ",
            "étape de plan numéro 0 ",
        ):
            self.assertIn(attendu, texte)
        self.assertNotIn("étape de plan numéro 19 ", texte, "la fin du plan part d'abord")
        self.assertLess(
            texte.index("Écrire les tests de la TVA"), texte.index("étape de plan numéro 0 "), "l'étape avant le plan"
        )

    def test_une_decision_n_est_jamais_retiree_et_les_excès_sont_bornes(self):
        progress_sheet.modify(ID, "decisions", "Ne jamais toucher à la production")
        self.avec(
            json_ops(
                decisions=["décision %d" % i for i in range(30)],
                resolu=["Ne jamais toucher à la production"],
                ouvert=["x" * 5000],
            )
        )
        self.dialogue.scribe(self.conv, {"modele": "m", "num_ctx": 8192, "temperature": 0.2})
        s = progress_sheet.read(ID)
        self.assertIn("Ne jamais toucher à la production", s["decisions"], "le scribe ne supprime jamais une décision")
        self.assertEqual(
            len(s["decisions"]), 1 + self.dialogue.SCRIBE_MAX_ADDITIONS, "au plus quatre lignes ajoutées par passage"
        )
        self.assertLessEqual(max(len(x) for x in s["ouvert"]), progress_sheet.MAX_LINE)

    def test_absurd_answer_or_failure_breaks_nothing(self):
        for reponse in (
            "pas du json",
            "[1, 2]",
            "null",
            '{"decisions": 5, "etape": {"a": 1}}',
            ValueError("boum"),
            OSError("réseau"),
        ):
            self.conv.pop("scribe_a", None)
            self.avec(reponse)
            self.dialogue.scribe(self.conv, {"modele": "m", "num_ctx": 8192, "temperature": 0.2})
        self.assertEqual(progress_sheet.read(ID)["objectif"], [])
        self.conv["messages"] = self.conv["messages"][:3]
        self.conv.pop("scribe_a", None)
        calls = self.avec("{}")
        self.assertEqual(self.dialogue.scribe(self.conv, {"modele": "m", "num_ctx": 8192, "temperature": 0.2}), 0)
        self.assertEqual(calls, [], "pas assez de nouveaux messages : pas d'appel")

    def test_removal_requested_reads_few_messages_and_keeps_them_if_sheet_fails(self):
        """/compact in sheet mode: the sheet reads EVERYTHING that is going out, even fewer than six messages; if it cannot, nothing is removed."""
        r = {"modele": "m", "num_ctx": 8192, "temperature": 0.2, "fiche_scribe": True}
        self.conv["messages"] = self.conv["messages"][
            :5
        ]  # five messages never read: under the normal passage threshold
        calls = self.avec(json_ops(decisions=["Budget fixé"]))
        self.assertEqual(self.dialogue.scribe(self.conv, r), 0, "passage normal : trop peu de messages")
        self.assertEqual(calls, [])
        self.conv["messages"] += [
            {"role": "user", "content": "dernière question"},
            {"role": "assistant", "content": "dernière réponse"},
        ]
        self.avec(OSError("modèle absent"))
        avant = list(self.conv["messages"])
        with self.assertRaises(ValueError):
            self.dialogue.prune(self.conv, r, lambda e: None, force=True)
        self.assertEqual(self.conv["messages"], avant, "la fiche n'a rien lu : rien n'est retiré")
        calls = self.avec(json_ops(decisions=["Budget fixé"]))
        self.assertTrue(self.dialogue.prune(self.conv, r, lambda e: None, force=True))
        self.assertIn("Budget fixé", progress_sheet.read(ID)["decisions"], "ce qui sort est passé dans la fiche")
        self.assertEqual(self.conv["messages"][-1]["content"], "dernière réponse")

    def test_many_messages_read_in_batches_without_skipping(self):
        self.conv["messages"] = [
            {"role": "user" if i % 2 == 0 else "assistant", "content": ("mot%d " % i) * 150} for i in range(30)
        ]
        calls = self.avec(json_ops(fait=["x"]))
        self.dialogue.scribe(self.conv, {"modele": "m", "num_ctx": 8192, "temperature": 0.2}, force=True)
        lus = " ".join(a["messages"][1]["content"] for a in calls)
        self.assertGreater(len(calls), 1, "plusieurs lots")
        self.assertIn("mot0 ", lus)
        self.assertIn("mot29 ", lus, "le début ET la fin sont lus")
        reste = self.dialogue.unread_messages(self.conv)
        self.assertEqual(len(reste), 30 - self.conv["scribe_a"] if self.conv["scribe_a"] < 30 else 0)


def json_ops(**kw):
    import json

    return json.dumps(kw)


class RappelDuFil(unittest.TestCase):
    """Old passages of the current conversation are found without the model asking for them."""

    def setUp(self):
        self.ident = "f1e2d3c4"
        self.addCleanup(lambda: _m.conv_path(self.ident).unlink(missing_ok=True))
        self.addCleanup(lambda: __import__("lutin.recall", fromlist=["FIL"]).THREAD.clear())

    def conv(self, messages):
        c = {"id": self.ident, "titre": "t", "messages": messages}
        _m.conv_write(
            dict(
                c,
                date="2026-01-01T00:00:00.000",
                maj="2026-01-01T00:00:00.000",
                resume="",
                travail="principal",
                taches=[],
            )
        )
        return c

    def test_finds_old_detail_and_ignores_what_is_already_in_front(self):
        from lutin import recall

        anciens = [
            {
                "role": "user" if i % 2 == 0 else "assistant",
                "content": ("Le code du coffre est 4711-ZEBRE. " if i == 0 else "")
                + "blabla de remplissage numéro %d " % i * 3,
            }
            for i in range(14)
        ]
        c = self.conv(anciens)
        c["messages"] = [*anciens, {"role": "user", "content": "Rappelle-moi le code du coffre ZEBRE s'il te plaît ?"}]
        texte, n = recall.thread_recall(c)
        self.assertEqual(n, 1)
        self.assertIn("4711-ZEBRE", texte)
        self.assertTrue(texte.startswith("[Extraits de la conversation]"))
        # the same passage still in the last six messages: it is already in front of the model
        recents = [
            {"role": "user", "content": "Le code du coffre est 4711-ZEBRE, noté."},
            {"role": "assistant", "content": "ok"},
        ]
        c2 = self.conv(recents)
        c2["messages"] = [*recents, {"role": "user", "content": "Rappelle-moi le code du coffre ZEBRE s'il te plaît ?"}]
        self.assertEqual(recall.thread_recall(c2), ("", 0))

    def test_a_yes_is_completed_by_last_answer_and_step(self):
        from lutin import recall

        msgs = [
            {"role": "user", "content": "Le tarif du traiteur est de 35 euros par personne, c'est acté."},
            {"role": "assistant", "content": "Noté."},
        ]
        msgs += [
            {
                "role": "user" if i % 2 == 0 else "assistant",
                "content": "autre sujet sans rapport %d et encore des mots" % i,
            }
            for i in range(10)
        ]
        c = self.conv(msgs)
        c["messages"] = [
            *msgs,
            {"role": "assistant", "content": "On passe au traiteur ?"},
            {"role": "user", "content": "oui"},
        ]
        texte, n = recall.thread_recall(c, "Contacter le traiteur")
        self.assertEqual(n, 1)
        self.assertIn(
            "35 euros",
            texte,
            "« oui » seul ne dit rien : la question précédente et l'étape en cours guident la recherche",
        )

    def test_recall_knows_what_the_request_really_sends(self):
        """ADR 0018: the recall assumed the last six messages were in front of the model, and only them. On a large window, the whole
        conversation goes to the model: giving back a passage it already sees takes room for nothing. On a small one, the adjustment removes much more
        than the start: what it removes is searched first."""
        from lutin import agent, recall

        msgs = [
            {
                "role": "user" if i % 2 == 0 else "assistant",
                "content": ("Le code du coffre est 4711-ZEBRE. " if i == 2 else "")
                + "blabla de remplissage numéro %d " % i * 40,
            }
            for i in range(20)
        ]
        c = self.conv(msgs)
        c["messages"] = [*msgs, {"role": "user", "content": "Rappelle-moi le code du coffre ZEBRE s'il te plaît ?"}]
        self.assertEqual(
            recall.thread_recall(c)[1],
            1,
            "sans savoir ce qui part : le message 3 sur 21 est hors des six derniers, il est remis",
        )
        grand = dict(_m.settings(), num_ctx=131072)
        outils = agent.mode_tools(grand)
        seen = agent.what_the_model_sees(c, grand, outils)
        self.assertTrue(
            any("4711-ZEBRE" in (m.get("content") or "") for m in seen),
            "sur 131 072 jetons, toute la conversation part",
        )
        self.assertEqual(recall.thread_recall(c, "", 1800, seen), ("", 0), "le modèle le voit déjà : rien n'est remis")
        petit = dict(_m.settings(), num_ctx=4096)
        seen = agent.what_the_model_sees(c, petit, agent.mode_tools(petit))
        self.assertFalse(
            any("4711-ZEBRE" in (m.get("content") or "") for m in seen), "sur 4 096 jetons, l'ajustement le retire"
        )
        texte, n = recall.thread_recall(c, "", 1800, seen)
        self.assertEqual(n, 1)
        self.assertIn("4711-ZEBRE", texte)

    def test_recall_first_searches_what_the_adjustment_just_removed(self):
        from lutin import archive, recall

        self.addCleanup(lambda: archive.remove(self.ident))
        archive.add(
            self.ident,
            [
                {
                    "role": "user",
                    "content": "Au tout début : le code du coffre ZEBRE est 1111 (code du coffre ZEBRE : 1111). "
                    + "début archivé " * 30,
                }
            ],
        )
        msgs = [
            {
                "role": "user" if i % 2 == 0 else "assistant",
                "content": ("Plus tard : le coffre rouge ZEBRE, 2222. " if i == 1 else "")
                + "suite de la conversation %d " % i * 30,
            }
            for i in range(10)
        ]
        c = self.conv(msgs)
        c["messages"] = [*msgs, {"role": "user", "content": "Quel est le code du coffre ZEBRE déjà ?"}]
        texte, n = recall.thread_recall(c, "", 1800, c["messages"][-2:])
        self.assertEqual(n, 2)
        self.assertIn(
            "1111",
            recall.thread_passages(self.ident, "Quel est le code du coffre ZEBRE déjà ?", 8, 2)[0]["m"]["texte"],
            "le classement seul met le début archivé en premier",
        )
        self.assertLess(
            texte.index("2222"), texte.index("1111"), "le message retiré de la requête passe avant le début archivé"
        )

    def test_unknown_or_empty_conversation(self):
        from lutin import recall

        self.assertEqual(
            recall.thread_recall(
                {"id": "e9d8c7b6", "messages": [{"role": "user", "content": "une longue question sans historique ici"}]}
            ),
            ("", 0),
        )
        self.assertEqual(recall.thread_recall({"id": "", "messages": []}), ("", 0))

    def test_unreadable_archive_for_a_moment_leaves_no_incomplete_cached_index(self):
        """On Windows, a file held for a moment by another program (antivirus, indexer) cannot be read. The archive then looked empty, and
        the recall indexes (the thread, the search in conversations, tool results) kept that incomplete index in cache under the conversation's
        signature: the archived start stayed unfindable until the next change. It is read again at the next call."""
        from lutin import archive, recall

        self.addCleanup(lambda: archive.remove(self.ident))
        self.addCleanup(recall.RESULTS.clear)
        archive.add(
            self.ident,
            [
                {
                    "role": "user",
                    "content": "Au tout début : le mot de passe du routeur est ORCHIDEE-42. " + "début archivé " * 30,
                }
            ],
        )
        archive.add_result(self.ident, "executer", "sortie de la commande : la clé du serveur est PIVOINE-77\n" * 3)
        self.conv([{"role": "user", "content": "Bonjour, on reprend."}, {"role": "assistant", "content": "Salut."}])
        vrai = Path.read_text

        def tenue(chemin, *a, **k):
            if chemin.suffix == ".jsonl":
                raise PermissionError(13, "Access is denied", str(chemin))
            return vrai(chemin, *a, **k)

        question = "mot de passe du routeur ORCHIDEE"
        with mock.patch.object(Path, "read_text", tenue):
            self.assertEqual(recall.thread_passages(self.ident, question, 3), [], "l'archive tenue : rien ce coup-ci")
            self.assertEqual(recall.recall_passages(question, 3, only_conv=self.ident), [])
            self.assertEqual(recall.result_passages(self.ident, "clé serveur PIVOINE"), [])
        self.assertIn(
            "ORCHIDEE-42", recall.thread_passages(self.ident, question, 3)[0]["m"]["texte"], "relue à l'appel suivant"
        )
        self.assertIn(
            "ORCHIDEE-42",
            recall.recall_passages(question, 3, only_conv=self.ident)[0]["m"]["texte"],
            "la recherche dans les conversations aussi",
        )
        self.assertIn(
            "PIVOINE-77",
            recall.result_passages(self.ident, "clé serveur PIVOINE")[0]["m"]["texte"],
            "et les résultats d'outils",
        )

    def test_previous_request_keeps_topic_of_a_follow_up_question(self):
        """ADR 0019, decision 6: "what's it called again?" does not say what it is about; the person's previous request does. Without it,
        a single shared word ("appelle") and nothing came back."""
        from lutin import recall

        msgs = [
            {
                "role": "user",
                "content": "Le fichier de configuration de production s'appelle reglages-prod-7.toml, garde-le en tête.",
            },
            {"role": "assistant", "content": "Noté."},
        ]
        msgs += [
            {
                "role": "user" if i % 2 == 0 else "assistant",
                "content": "autre sujet sans rapport %d et encore des mots " % i * 6,
            }
            for i in range(10)
        ]
        msgs += [
            {"role": "user", "content": "Il faudra renommer le fichier de configuration de production."},
            {"role": "assistant", "content": "D'accord, quand tu veux."},
        ]
        c = self.conv(msgs)
        c["messages"] = [*msgs, {"role": "user", "content": "Comment s'appelle-t-il exactement déjà ?"}]
        texte, n = recall.thread_recall(c)
        self.assertEqual(n, 1)
        self.assertIn("reglages-prod-7.toml", texte)

    def test_close_but_weak_passage_is_not_given_back(self):
        """ADR 0019, decision 6: a passage is given back only if it exceeds a score threshold. A shared word in a long message about something else
        brings the model nothing (a close but wrong passage hurts the answer); the passage that answers comes back."""
        from lutin import recall

        msgs = [
            {
                "role": "user",
                "content": "Pour la cuisine, on garde les placards blancs ; au passage le jardin est grand, mais parlons des poignées, du plan de travail en chêne, de l'évier, de la hotte, du carrelage et de la lumière au-dessus de la table. ",
            },
            {"role": "assistant", "content": "Noté pour la cuisine."},
        ]
        msgs += [
            {
                "role": "user" if i % 2 == 0 else "assistant",
                "content": "sujet numéro %d sur les factures, le budget et les devis des artisans " % i * 4,
            }
            for i in range(36)
        ]  # the size of a thread that overflows
        c = self.conv(msgs)
        c["messages"] = [
            *msgs,
            {"role": "user", "content": "Merci, c'est clair."},
            {"role": "assistant", "content": "Autre chose ?"},
            {"role": "user", "content": "et le jardin ?"},
        ]
        self.assertEqual(
            recall.thread_recall(c), ("", 0), "« jardin » en passant dans un message sur la cuisine : rien n'est remis"
        )
        msgs[0] = {
            "role": "user",
            "content": "Le jardin : tondre la pelouse du jardin chaque samedi, tailler la haie du jardin en mars, arroser le potager du jardin le soir.",
        }
        c = self.conv(msgs)
        c["messages"] = [
            *msgs,
            {"role": "user", "content": "Merci, c'est clair."},
            {"role": "assistant", "content": "Autre chose ?"},
            {"role": "user", "content": "et le jardin ?"},
        ]
        texte, n = recall.thread_recall(c)
        self.assertEqual(n, 1, "le passage qui parle du jardin revient")
        self.assertIn("haie", texte)

    def test_question_about_work_state_is_left_to_the_sheet(self):
        """ADR 0019, decision 6: "where are we?" is answered by the tracking sheet; keyword recall (thread and documents) does not search, it would
        only bring back passages sharing "où" or "reste". Another question, in the same conversation, triggers the recall."""
        from lutin import agent, recall

        self.addCleanup(progress_sheet.delete, self.ident)
        progress_sheet.modify(self.ident, "etape", "Ouvrir le coffre ZEBRE")
        msgs = [
            {
                "role": "user" if i % 2 == 0 else "assistant",
                "content": ("Le code du coffre ZEBRE est 4711, où en est la serrure du coffre ? " if i == 2 else "")
                + "blabla de remplissage numéro %d " % i * 40,
            }
            for i in range(20)
        ]
        c = self.conv(msgs)
        r = dict(
            _m.settings(), num_ctx=4096, rappel_ici=True, web=False
        )  # 4,096: the start is no longer in front of the model
        rappels = []
        with (
            mock.patch.object(_m, "thread_recall", lambda *a, **k: rappels.append(a) or recall.thread_recall(*a, **k)),
            mock.patch.object(_m, "automatic_recalls", lambda *a, **k: rappels.append(a) or ("", [])),
        ):
            c["messages"] = [*msgs, {"role": "user", "content": "Où en est-on ?"}]
            p = agent._prepare_loop(c, r, lambda e: None, {})
            self.assertEqual((p.excerpts, rappels), ("", []), "la fiche répond : aucun rappel cherché")
            c["messages"] = [*msgs, {"role": "user", "content": "Rappelle-moi le code du coffre ZEBRE"}]
            p = agent._prepare_loop(c, r, lambda e: None, {})
            self.assertIn("4711", p.excerpts, "une autre question : le rappel cherche")
        self.assertTrue(
            all(
                progress_sheet.is_state_question(t)
                for t in (
                    "Où en est-on ?",
                    "On en est où ?",
                    "Fais le point",
                    "qu'est-ce qui reste ?",
                    "Where are we?",
                    "état d'avancement ?",
                )
            )
        )
        self.assertFalse(
            any(
                progress_sheet.is_state_question(t)
                for t in (
                    "où est le fichier config ?",
                    "corrige l'état du bouton",
                    "oui",
                    "fix the status bar color",
                    "Lis le README et dis-moi où sont les tests, puis fais le point sur ce qui manque dans le dossier docs de ce projet",
                )
            )
        )


if __name__ == "__main__":
    unittest.main()
