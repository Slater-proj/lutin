"""Forms the model puts to the person (lutin.forms, 2.1), on a real server with the fake engine of tests/test_engine.py.

The model calls `demander` with a few questions: the turn stops there (the model does not guess the answers), the form
waits in the conversation, the page reads it, the person answers, and the answers come back as the text of the next
message. Wrong forms are told to the model so that it calls again; wrong answers are refused before any effect; a form
is never offered where nobody can answer it (a mission) or where the window is tiny."""

import json
import unittest

import test_api_v1_turns as U  # its callers and the fake engine of tests/test_engine.py (imported as a module: its tests do not run here)

from lutin import forms, plan_step, tool_table  # noqa: E402
from lutin.agent import tool_calls  # noqa: E402

T, A, api = U.T, U.A, U.api

ADR_FORM = {
    "titre": "Valider les ADR",
    "intro": "Trois décisions attendent.",
    "questions": [
        {"question": "ADR 0040 : garder SQLite ?", "type": "oui_non", "defaut": True},
        {
            "question": "Moteur par défaut",
            "type": "choix",
            "options": ["llama.cpp", "Ollama", "llama.cpp"],
            "defaut": "Ollama",
        },
        {"question": "Quelles plateformes ?", "type": "choix_multiple", "options": ["Windows", "Linux", "macOS"]},
        {"question": "Remarques", "type": "texte_long", "requis": False},
    ],
}


class Error(Exception):
    pass


def of_type(events, name):
    return [event for event in events if event["type"] == name]


class Normalise(unittest.TestCase):
    def test_a_form_is_checked_and_bounded(self):
        form = forms.normalise(ADR_FORM, Error)
        self.assertEqual(form["titre"], "Valider les ADR")
        self.assertEqual(
            [q["id"] for q in form["questions"]], ["q1", "q2", "q3", "q4"], "ids are Lutin's, not the model's"
        )
        self.assertEqual(form["questions"][1]["options"], ["llama.cpp", "Ollama"], "a repeated option is kept once")
        self.assertEqual(form["questions"][1]["defaut"], "Ollama")
        self.assertIs(form["questions"][0]["defaut"], True)
        self.assertFalse(form["questions"][3]["requis"])
        self.assertTrue(form["questions"][0]["requis"], "a question is required unless the model says otherwise")

    def test_what_small_models_write_is_understood(self):
        form = forms.normalise(
            {
                "questions": [
                    "Ton nom ?",
                    {"label": "Couleur", "type": "radio", "options": ["a", "b"]},
                    {"question": "Ok ?", "type": "Yes-No"},
                ]
            },
            Error,
        )
        self.assertEqual([q["type"] for q in form["questions"]], [forms.LINE, forms.SINGLE, forms.YES_NO])
        self.assertTrue(form["titre"], "a title is given when the model forgets it")
        self.assertEqual(
            forms.normalise({"questions": [{"question": "x", "options": ["a", "b"]}]}, Error)["questions"][0]["type"],
            forms.SINGLE,
        )

    def test_flags_written_as_text_and_options_written_as_objects_are_read_as_meant(self):
        form = forms.normalise(
            {
                "titre": "t",
                "questions": [
                    {"question": "a", "type": "texte", "requis": "false"},
                    {"question": "b", "type": "texte", "requis": "0"},
                    {"question": "c", "type": "texte", "requis": "true"},
                    {
                        "question": "d",
                        "type": "choix",
                        "options": [{"label": "un"}, {"value": "deux"}, {"text": "trois"}, {"x": 1}, ["quatre"]],
                    },
                ],
            },
            Error,
        )
        self.assertEqual([q["requis"] for q in form["questions"]], [False, False, True, True])
        self.assertEqual(form["questions"][3]["options"], ["un", "deux", "trois"], "an option is a text, not its repr")

    def test_a_wrong_form_tells_the_model_what_to_fix(self):
        for args, said in (
            ({"titre": "t"}, "au moins une question"),
            ({"questions": [{"question": "q", "type": "slider"}]}, "type inconnu"),
            ({"questions": [{"question": "q", "type": "choix", "options": ["seule"]}]}, "2 à 8"),
            ({"questions": [{"question": "q", "type": "choix", "options": "a, b"}]}, "liste"),
            ({"questions": [{"type": "texte"}]}, "texte de la question manque"),
            ({"questions": ["q"] * (forms.MAX_QUESTIONS + 1)}, "Au plus"),
        ):
            with self.assertRaises(Error) as raised:
                forms.normalise(args, Error)
            self.assertIn(said, str(raised.exception), args)

    def test_long_texts_are_cut_and_folded(self):
        form = forms.normalise(
            {"titre": "x" * 500, "questions": [{"question": "a\n\nb  " + "y" * 900, "type": "texte"}]}, Error
        )
        self.assertEqual(len(form["titre"]), forms.MAX_TITLE)
        self.assertTrue(form["questions"][0]["question"].startswith("a b "))
        self.assertEqual(len(form["questions"][0]["question"]), forms.MAX_QUESTION)


class Answer(unittest.TestCase):
    def setUp(self):
        self.conv = {}
        forms.ask(ADR_FORM, {"conv": self.conv}, Error)
        self.form = self.conv[forms.KEY]

    def test_the_answers_become_one_plain_message(self):
        message = forms.answer(
            self.conv,
            self.form["id"],
            {"q1": True, "q2": "llama.cpp", "q3": ["Linux", "Windows", "Linux"], "q4": "Ligne 1\nLigne 2"},
        )
        self.assertEqual(
            message,
            "Réponses au formulaire « Valider les ADR » :\n"
            "- ADR 0040 : garder SQLite ? : oui\n"
            "- Moteur par défaut : llama.cpp\n"
            "- Quelles plateformes ? : Linux, Windows\n"
            "- Remarques : \n  Ligne 1\n  Ligne 2",
        )
        self.assertNotIn(forms.KEY, self.conv, "an answered form no longer waits")

    def test_a_choice_takes_an_answer_of_the_persons_own(self):
        message = forms.answer(
            self.conv, self.form["id"], {"q1": False, "q2": "vLLM sur le serveur", "q3": ["Linux", "BSD"]}
        )
        self.assertIn("- Moteur par défaut : vLLM sur le serveur", message)
        self.assertIn("- Quelles plateformes ? : Linux, BSD", message)
        self.assertIn("- Remarques : (sans réponse)", message, "an optional question left empty is said")

    def test_wrong_answers_are_refused_and_the_form_still_waits(self):
        for answers in (
            {"q2": "Ollama", "q3": ["Linux"]},  # q1 required
            {"q1": "yes", "q2": "Ollama", "q3": ["Linux"]},
            {"q1": True, "q2": ["Ollama"], "q3": ["Linux"]},
            {"q1": True, "q2": "Ollama", "q3": "Linux"},
            {"q1": True, "q2": "Ollama", "q3": ["Linux"], "q9": "?"},
            {"q1": True, "q2": "x" * (forms.MAX_LINE + 1), "q3": ["Linux"]},
        ):
            with self.assertRaises(forms.AnswerError, msg=answers):
                forms.answer(self.conv, self.form["id"], answers)
        self.assertIn(forms.KEY, self.conv)
        with self.assertRaises(LookupError):
            forms.answer(self.conv, "another", {"q1": True})

    def test_no_form_asked_where_nobody_answers(self):
        with self.assertRaises(Error):
            forms.ask(ADR_FORM, {"sans_personne": True, "conv": {}}, Error)

    def test_one_form_per_turn_and_none_in_a_mission(self):
        ctx = {"conv": {}}
        forms.ask(ADR_FORM, ctx, Error)
        self.assertIn("déjà", forms.ask(ADR_FORM, ctx, Error))
        with self.assertRaises(Error):
            forms.ask(ADR_FORM, {"conv": {}, "mission": "m1"}, Error)


class Offered(unittest.TestCase):
    def names(self, **r):
        return {tool["function"]["name"] for tool in tool_calls.mode_tools(dict({"mode": "polyvalent"}, **r))}

    def test_offered_in_a_chat_and_in_research_not_in_a_mission_nor_on_a_tiny_window(self):
        self.assertIn(forms.TOOL, self.names())
        self.assertIn(forms.TOOL, self.names(num_ctx=tool_table.SMALL_WINDOW), "a small window keeps it")
        self.assertIn(forms.TOOL, tool_table.research_tools())
        self.assertNotIn(forms.TOOL, self.names(_mission="m1"), "nobody answers a form during a mission")
        self.assertNotIn(forms.TOOL, self.names(_sans_personne=True), "nor in a scheduled task or an automatic reply")
        self.assertTrue(plan_step.allowed(forms.TOOL), "a plan step may ask its questions first")
        self.assertNotIn(forms.TOOL, self.names(num_ctx=tool_table.TINY_WINDOW))
        self.assertNotIn(forms.TOOL, tool_table.batchable(), "it ends the turn: not run alongside other calls")


class OnTheServer(unittest.TestCase):
    def setUp(self):
        self.conversation = U.new_conversation()

    def ask(self):
        T.SCENARIO[:] = []
        scenario = [[T.appel_outil(forms.TOOL, **ADR_FORM)], [{"content": "I guessed the answers"}]]
        status, _, events = U.turn(
            self.conversation, {"message": "Pose-moi les questions pour valider les ADR"}, scenario
        )
        self.assertEqual((status, events[-1]["type"]), (200, "end"), events[-3:])
        return events

    def form(self):
        status, body = api("GET", "/api/v1/conversations/%s/form" % self.conversation)
        self.assertEqual(status, 200, body)
        return body["form"]

    def test_the_turn_stops_at_the_form_and_the_answers_come_back_as_the_next_message(self):
        events = self.ask()
        self.assertEqual(len(T.SCENARIO), 1, "the model was not called again after the form: it does not guess")
        shown = of_type(events, "form_request")
        self.assertEqual([(e["title"], e["questions"]) for e in shown], [("Valider les ADR", 4)], events)
        self.assertFalse(of_type(events, "error"), "a form is an answer: no « no answer was written »")
        form = self.form()
        self.assertEqual((form["id"], len(form["questions"])), (shown[0]["id"], 4))
        self.assertEqual(form["questions"][2]["options"], ["Windows", "Linux", "macOS"])

        status, body = api(
            "POST",
            "/api/v1/conversations/%s/form" % self.conversation,
            {"id": form["id"], "answers": {"q1": True, "q2": "Ollama", "q3": ["macOS"]}},
        )
        self.assertEqual(status, 200, body)
        self.assertIsNone(body["form"])
        self.assertTrue(body["message"].startswith("Réponses au formulaire « Valider les ADR » :"), body)
        self.assertIsNone(self.form(), "answered: it no longer waits")

        status, _, events = U.turn(
            self.conversation, {"message": body["message"]}, [[{"content": "Merci, je valide."}]]
        )
        self.assertEqual(status, 200)
        sent = json.dumps(T.RECUES[-1]["messages"], ensure_ascii=False)
        self.assertIn("- Quelles plateformes ? : macOS", sent, "the model reads the answers")

    def test_wrong_bodies_and_stale_forms_are_refused_before_any_effect(self):
        self.ask()
        form = self.form()
        path = "/api/v1/conversations/%s/form" % self.conversation
        for body in (
            {},
            {"answers": {}},
            {"id": form["id"]},
            {"id": form["id"], "answers": []},
            {"id": form["id"], "dismiss": False},
            {"id": form["id"], "answers": {}, "dismiss": True},
            {"id": form["id"], "answers": {"q1": True}},  # q2 and q3 are required
        ):
            status, answer = api("POST", path, body)
            self.assertEqual((status, answer["error"]["code"]), (400, "invalid_request"), body)
        status, answer = api("POST", path, {"id": "stale", "dismiss": True})
        self.assertEqual((status, answer["error"]["code"]), (409, "no_form"))
        self.assertEqual(self.form()["id"], form["id"], "nothing changed")

    def test_closing_the_form_or_writing_something_else_drops_it(self):
        self.ask()
        status, body = api(
            "POST", "/api/v1/conversations/%s/form" % self.conversation, {"id": self.form()["id"], "dismiss": True}
        )
        self.assertEqual((status, body), (200, {"form": None}))
        self.assertIsNone(self.form())
        self.ask()
        self.assertIsNotNone(self.form())
        status, _, _ = U.turn(
            self.conversation, {"message": "Laisse tomber, fais au mieux"}, [[{"content": "D'accord."}]]
        )
        self.assertEqual(status, 200)
        self.assertIsNone(self.form(), "a message typed instead of answering drops the form")

    def test_a_wrong_form_is_told_to_the_model_which_calls_again(self):
        scenario = [
            [T.appel_outil(forms.TOOL, titre="t", questions=[{"question": "q", "type": "slider"}])],
            [T.appel_outil(forms.TOOL, titre="t", questions=[{"question": "q", "type": "texte"}])],
            [{"content": "never asked"}],
        ]
        status, _, events = U.turn(self.conversation, {"message": "go"}, scenario)
        self.assertEqual(status, 200)
        results = [e["text"] for e in of_type(events, "tool_result")]
        self.assertIn("type inconnu", results[0])
        self.assertIn("montré", results[1])
        self.assertEqual(len(T.SCENARIO), 1)
        self.assertEqual(self.form()["questions"][0]["type"], "texte")


QUIZ = """Très bien, voici un petit test pour situer ton niveau d'anglais.

1. Which sentence is correct?
a) She don't like coffee.
b) She doesn't like coffee.
c) She not like coffee.

2. **What is the past tense of « go »?**
A. goed
B. went
C. gone

Réponds quand tu veux, je corrigerai ensuite !"""

DOCKER = """Pour adapter mes explications, j'ai besoin de mieux te connaître.

**Question 1 :** Depuis combien de temps utilises-tu Docker ?
**Question 2 :** Quels outils as-tu déjà utilisés ? (plusieurs réponses possibles)
- [ ] docker run
- [ ] docker compose
- [ ] Kubernetes
"""

FAQ = """Voici les réponses aux questions fréquentes.

1. Qu'est-ce qu'un conteneur ?
Un conteneur isole un programme et ses dépendances.

2. Qu'est-ce qu'une image ?
Le modèle à partir duquel un conteneur démarre."""


class FromText(unittest.TestCase):
    """Questions written in the answer (a model that does not call the tool, or the discussion mode, which sends none)."""

    def test_a_quiz_with_options_becomes_a_form_of_choices(self):
        found = forms.questions_in(QUIZ)
        self.assertEqual(
            found["questions"],
            [
                {
                    "question": "Which sentence is correct?",
                    "type": forms.SINGLE,
                    "options": ["She don't like coffee.", "She doesn't like coffee.", "She not like coffee."],
                },
                {
                    "question": "What is the past tense of « go »?",
                    "type": forms.SINGLE,
                    "options": ["goed", "went", "gone"],
                },
            ],
        )

    def test_open_questions_become_lines_and_several_answers_become_boxes(self):
        found = forms.questions_in(DOCKER)
        self.assertEqual(
            [(q["question"], q["type"], q.get("options")) for q in found["questions"]],
            [
                ("Depuis combien de temps utilises-tu Docker ?", forms.LINE, None),
                (
                    "Quels outils as-tu déjà utilisés ? (plusieurs réponses possibles)",
                    forms.MULTIPLE,
                    ["docker run", "docker compose", "Kubernetes"],
                ),
            ],
        )

    def test_a_single_question_needs_its_choices(self):
        self.assertIsNone(forms.questions_in("Voilà le fichier corrigé.\n\nVeux-tu que je continue ?"))
        found = forms.questions_in(
            "Je peux faire deux choses.\n\nQue préfères-tu ?\n1) Un résumé\n2) Une fiche complète"
        )
        self.assertEqual(
            found["questions"],
            [{"question": "Que préfères-tu ?", "type": forms.SINGLE, "options": ["Un résumé", "Une fiche complète"]}],
        )

    def test_questions_answered_in_the_text_or_followed_by_more_text_are_not_a_form(self):
        self.assertIsNone(forms.questions_in(FAQ), "a FAQ asks nothing")
        self.assertIsNone(
            forms.questions_in(QUIZ + "\n\n" + "Ensuite, " * 30 + "nous verrons la grammaire en détail et les temps."),
            "the questions must end the answer",
        )
        self.assertIsNone(forms.questions_in(""))
        self.assertIsNone(forms.questions_in("a) une option\nb) une autre"), "options without a question")
        found = forms.questions_in(
            "Ce que j'ai retenu :\n- tu débutes\n- tu vises le B2\n\n" + QUIZ.split("\n\n", 1)[1]
        )
        self.assertEqual(len(found["questions"]), 2, "a list above the questions stays part of the text")

    def test_the_form_found_is_kept_with_its_origin_and_every_question_may_be_left_empty(self):
        conv, ctx, events = (
            {"messages": [{"role": "user", "content": "teste-moi"}, {"role": "assistant", "content": QUIZ}]},
            {},
            [],
        )
        self.assertTrue(forms.from_answer(conv, ctx, events.append))
        form = conv[forms.KEY]
        self.assertEqual((form["origine"], len(form["questions"])), ("texte", 2))
        self.assertEqual({q["requis"] for q in form["questions"]}, {False}, "guessed from the text: nothing is forced")
        self.assertEqual([(e["type"], e["id"], e["questions"]) for e in events], [("formulaire", form["id"], 2)])
        message = forms.answer(conv, form["id"], {"q1": "She doesn't like coffee."})
        self.assertIn("- Which sentence is correct? : She doesn't like coffee.", message)

    def test_long_runs_of_blanks_are_read_at_once(self):
        # The patterns had several optional blanks in a row: a line of 400 spaces took 12 s at the end of every answer.
        import time

        short = (" " * 590 + "x", "#" + " " * 400 + "x", "-" + " " * 400 + "x", "1." + " " * 400 + "x?")
        for line in (*short, " " * 100_000 + "x", "#" + " " * 5_000 + "x", "1." + " " * 5_000 + "x?"):
            for text in (line, "Intro.\n\n" + line + "\n" + line, "1. Q ?\n" + line + "\n2. R ?"):
                start = time.perf_counter()
                forms.questions_in(text)
                self.assertLess(time.perf_counter() - start, 0.5, repr(text[:20]))
        spaced = "1.    Quel   est ton   niveau ?\n2.\tDepuis quand   ?"
        self.assertEqual(
            [q["question"] for q in forms.questions_in(spaced)["questions"]],
            ["Quel est ton niveau ?", "Depuis quand ?"],
        )

    def test_code_or_quotes_at_the_end_are_not_questions(self):
        sql = "Voici la requête :\n\n```sql\nUPDATE users SET name = ?\nWHERE id = ?\n```\n\nRemplace les ? par tes valeurs."
        regex = "Deux motifs :\n\n```\n^https?\n^colou?r?\n```"
        cut = "Voici le début :\n\n```sql\nSELECT * FROM t WHERE a = ?\nAND b = ?"
        quoted = "Tu m'as écrit :\n\n> Tu viens ce soir ?\n> On mange où ?"
        for text in (sql, regex, cut, quoted):
            self.assertIsNone(forms.questions_in(text), text)
        after_code = "```\nprint(1)\n```\n\n" + QUIZ.split("\n\n", 1)[1]
        self.assertEqual(len(forms.questions_in(after_code)["questions"]), 2, "questions after a closed block are read")

    def test_questions_already_answered_do_not_come_back(self):
        # The person answered; the next turn failed or was stopped before any text: the questions stay answered.
        conv = {"messages": [{"role": "user", "content": "teste-moi"}, {"role": "assistant", "content": QUIZ}]}
        conv["messages"].append({"role": "user", "content": "Réponses au formulaire « Quelques questions » :\n- a : b"})
        self.assertFalse(forms.from_answer(conv, {}, lambda event: self.fail(event)))
        self.assertNotIn(forms.KEY, conv)

    def test_no_form_from_the_text_when_one_was_asked_or_in_a_mission(self):
        conv = {"messages": [{"role": "assistant", "content": QUIZ}]}
        for ctx in ({forms.ASKED: True}, {"mission": "m1"}, {"sans_personne": True}):
            self.assertFalse(forms.from_answer(conv, ctx, lambda event: self.fail(event)), ctx)
        self.assertNotIn(forms.KEY, conv)


class Told(unittest.TestCase):
    """The model is told to ask with a form; without the tool, to write its questions the way the page reads them."""

    def instructions(self, **r):
        return A.system_instructions(dict(A.settings(), **r))

    def test_the_prompt_says_how_to_ask(self):
        with_tool = self.instructions(mode="polyvalent")
        self.assertIn("# QUESTIONS À L'UTILISATEUR", with_tool)
        self.assertIn("« demander »", with_tool)
        for r in ({"mode": "discussion"}, {"mode": "polyvalent", "num_ctx": tool_table.TINY_WINDOW}):
            without = self.instructions(**r)
            self.assertIn("# QUESTIONS À L'UTILISATEUR", without, r)
            self.assertNotIn("« demander »", without, r)
            self.assertIn("une question par ligne, numérotée", without, r)
            self.assertNotIn("a), b)", without, "a sample of the form is copied where nothing had to be asked")
        for model, given in (("granite4:tiny-h", False), ("qwen3:1.7b", False), ("qwen3:8b", True), ("inconnu", True)):
            told = self.instructions(mode="polyvalent", modele=model)
            self.assertEqual(
                "« demander »" in told, given, "a small model opened a form instead of answering: " + model
            )
        self.assertNotIn("# QUESTIONS À L'UTILISATEUR", self.instructions(mode="polyvalent", _mission="m1"))
        self.assertNotIn("# QUESTIONS À L'UTILISATEUR", self.instructions(mode="polyvalent", _sans_personne=True))
        self.assertNotIn("# QUESTIONS À L'UTILISATEUR", self.instructions(mode="discussion", _sans_personne=True))


class FromTextOnTheServer(unittest.TestCase):
    def test_questions_written_in_the_answer_wait_as_a_form_the_person_can_answer(self):
        conversation = U.new_conversation()
        status, _, events = U.turn(conversation, {"message": "Teste mon niveau d'anglais"}, [[{"content": QUIZ}]])
        self.assertEqual((status, events[-1]["type"]), (200, "end"), events[-3:])
        shown = of_type(events, "form_request")
        self.assertEqual([(e["title"], e["questions"]) for e in shown], [("Quelques questions", 2)], events)
        status, body = api("GET", "/api/v1/conversations/%s/form" % conversation)
        form = body["form"]
        self.assertEqual((form["id"], form["origine"]), (shown[0]["id"], "texte"))
        status, body = api(
            "POST", "/api/v1/conversations/%s/form" % conversation, {"id": form["id"], "answers": {"q2": "went"}}
        )
        self.assertEqual(status, 200, body)
        self.assertIn("- What is the past tense of « go »? : went", body["message"])
        status, _, events = U.turn(conversation, {"message": body["message"]}, [[{"content": ""}]])
        self.assertEqual(status, 200)
        status, body = api("GET", "/api/v1/conversations/%s/form" % conversation)
        self.assertIsNone(body["form"], "a turn without an answer does not bring the answered questions back")

    def test_a_plan_step_asks_its_questions_first_and_proposes_no_plan_made_of_them(self):
        conversation = U.new_conversation()
        status, _ = api("PATCH", "/api/v1/conversations/%s/options" % conversation, {"plan_first": True})
        self.assertEqual(status, 200)
        plan = "Plan :\n\n1. Lire les notes\n2. Écrire out.txt"
        status, _, events = U.turn(conversation, {"message": "Range le dossier"}, [[{"content": plan}]])
        self.assertEqual([len(e["steps"]) for e in of_type(events, "plan_proposal")], [2], events)
        written = "Avant de planifier :\n\n1. Quel OS utilises-tu ?\n2. Quelle version de Python ?\n3. Faut-il garder les données ?"
        status, _, events = U.turn(conversation, {"message": "Migre mon projet"}, [[{"content": written}]])
        self.assertEqual(status, 200)
        self.assertEqual([e["questions"] for e in of_type(events, "form_request")], [3])
        self.assertEqual(of_type(events, "plan_proposal"), [], "questions are not the steps of a plan")
        status, body = api("GET", "/api/v1/conversations/%s/plan" % conversation)
        self.assertEqual(status, 200, body)
        self.assertIsNone(body["proposal"], "and none waits")
        status, _, events = U.turn(
            conversation, {"message": "Migre mon projet"}, [[T.appel_outil(forms.TOOL, **ADR_FORM)]]
        )
        self.assertEqual(status, 200)
        self.assertEqual(
            [e["questions"] for e in of_type(events, "form_request")], [4], "the tool works in a plan step"
        )


if __name__ == "__main__":
    unittest.main()
