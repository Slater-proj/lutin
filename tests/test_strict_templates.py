"""Models whose chat template is strict (Mistral, Devstral, Llama 3...) keep their tools, and nobody sees a raw tool call.

Mistral Small 4 answered « I start » for ten messages without doing anything (seen with 3.0.0rc3): a form left
unanswered puts the person's message right after a tool result, its template refuses that order, and Lutin concluded that
the model takes no tools, for good. `strict` below holds the rules read in the templates published by their makers."""

import re
import unittest

import context  # noqa: F401  (own folders, no network)
from lutin import false_claims, message_order, model_info, openai_engine, thinking
from lutin.agent import prompts, tool_calls
from lutin.api_v1 import events


class Refused(Exception):
    pass


def strict(messages, one_call=False):
    """What the templates of Mistral Small 3.2 and 4, Devstral 2 and Ministral 3 check, and Llama 3's one call each."""
    if messages and messages[0]["role"] == "system":
        messages = messages[1:]
    turn, before = 0, None
    for message in messages:
        role, calls = message["role"], message.get("tool_calls")
        if role not in ("user", "assistant", "tool"):
            raise Refused("Only user, assistant and tool roles are supported")
        if role == "user" or (role == "assistant" and not calls):
            if (role == "user") != (turn % 2 == 0):
                raise Refused("conversation roles must alternate user and assistant")
            turn += 1
        if role == "assistant" and not message.get("content") and not calls:
            raise Refused("Assistant message must have a string or a list of tool calls")
        if before == "tool" and role == "user":
            raise Refused("Unexpected role 'user' after role 'tool'")
        for call in calls or ():
            if not re.fullmatch(r"[A-Za-z0-9]{9}", call["id"]):
                raise Refused("Tool call IDs should be alphanumeric strings with length 9")
        if one_call and len(calls or ()) > 1:
            raise Refused("This model only supports single tool-calls at once!")
        before = role


SYSTEM = {"role": "system", "content": "sys"}


def user(text="q"):
    return {"role": "user", "content": text}


def answer(text="a"):
    return {"role": "assistant", "content": text}


def calls(count=1, text=""):
    call = {"function": {"name": "lire", "arguments": {"chemin": "a"}}}
    return {"role": "assistant", "content": text, "tool_calls": [dict(call) for _ in range(count)]}


RESULT = {"role": "tool", "tool_name": "lire", "content": "r"}
CONVERSATIONS = {
    "a form left unanswered": [SYSTEM, user(), calls(), RESULT, user("are you there?"), answer(), user()],
    "notes before the question": [SYSTEM, user(), answer(), user("notes"), user()],
    "a reminder after a result": [SYSTEM, user(), calls(), RESULT, user("conclude")],
    "an answer stopped before its first word": [SYSTEM, user(), answer(""), user("again")],
    "the start removed": [SYSTEM, answer(), user()],
    "the start removed at a call": [SYSTEM, calls(), RESULT, answer(), user()],
    "an instruction later on": [SYSTEM, user(), answer(), SYSTEM, user()],
    "a result without its call": [SYSTEM, RESULT, answer(), user()],
    "several calls": [SYSTEM, user(), calls(2, "x"), RESULT, RESULT, answer(), user()],
    "calls in turn": [SYSTEM, user(), calls(), RESULT, calls(), RESULT],
}


class Order(unittest.TestCase):
    def sent(self, messages, local=True, **more):
        return openai_engine.to_openai({"model": "m", "messages": messages}, local, **more)["messages"]

    def test_every_conversation_of_lutin_is_accepted_by_a_strict_template(self):
        for name, messages in CONVERSATIONS.items():
            with self.subTest(name):
                strict(self.sent(messages))
                strict(self.sent(messages, one_call=True), one_call=True)

    def test_the_words_are_all_there(self):
        for name, messages in CONVERSATIONS.items():
            with self.subTest(name):
                said = " ".join(str(message["content"]) for message in self.sent(messages))
                for message in messages:
                    self.assertIn(message["content"], said)

    def test_a_conversation_already_in_order_is_left_as_it_is(self):
        messages = [SYSTEM, user(), calls(), RESULT, answer(), user()]
        ordered = message_order.in_order(messages)
        self.assertEqual(len(ordered), len(messages))
        self.assertTrue(all(one is other for one, other in zip(ordered, messages, strict=True)))

    def test_pictures_follow_their_message(self):
        first, second = dict(user("one"), images=["aaaa"]), dict(user("two"), images=["bbbb"])
        merged = message_order.in_order([SYSTEM, first, second])[1]
        self.assertEqual((merged["content"], merged["images"]), ("one\n\ntwo", ["aaaa", "bbbb"]))
        parts = self.sent([SYSTEM, first, second])[1]["content"]
        self.assertEqual([part["type"] for part in parts], ["text", "image_url", "text", "image_url"])

    def test_each_result_stays_with_its_call_when_they_are_taken_one_by_one(self):
        results = [dict(RESULT, content="first"), dict(RESULT, content="second")]
        sent = self.sent([SYSTEM, user(), calls(2), *results], one_call=True)
        self.assertEqual([message["role"] for message in sent[2:]], ["assistant", "tool", "assistant", "tool"])
        for call, result in ((sent[2], sent[3]), (sent[4], sent[5])):
            self.assertEqual(call["tool_calls"][0]["id"], result["tool_call_id"])
        self.assertEqual((sent[3]["content"], sent[5]["content"]), ("first", "second"))

    def test_a_server_of_the_network_and_mistral_online_get_the_same_order(self):
        from lutin.providers.openai_like import MistralEngine

        body = {"model": "m", "messages": CONVERSATIONS["a form left unanswered"]}
        other = openai_engine.OpenAIEngine.__new__(openai_engine.OpenAIEngine)
        other.address = lambda: "http://192.0.2.7:8080/v1"
        strict(other.wire("chat", body)["messages"])
        online = MistralEngine.__new__(MistralEngine)
        online.longest_answer = lambda body: 100
        strict(online.wire("chat", body)["messages"])

    def test_an_online_provider_is_sent_what_it_was(self):
        messages = [SYSTEM, user("notes"), user()]
        self.assertEqual(len(self.sent(messages, local=False)), 3)


class Effort(unittest.TestCase):
    MISTRAL = "{%- if reasoning_effort not in ['none', 'high'] %}{{- raise_exception('x') }}{%- endif %}"

    def test_the_efforts_a_template_accepts(self):
        self.assertEqual(model_info.accepted_efforts(self.MISTRAL), ("none", "high"))
        self.assertEqual(model_info.accepted_efforts("{{ reasoning_effort }}"), ())
        self.assertEqual(model_info.accepted_efforts(None), ())

    def test_mistral_marks_of_reflection_are_set_apart(self):
        splitter, seen = thinking.Splitter(), []
        for piece in ("[THI", "NK]I weigh", " it[/TH", "INK]", "Yes."):
            seen += splitter.alimenter(piece)
        seen += splitter.fin()
        self.assertEqual("".join(text for kind, text in seen if kind == "pensee"), "I weigh it")
        self.assertEqual("".join(text for kind, text in seen if kind == "texte"), "Yes.")
        self.assertEqual(thinking.split("[THINK]a[/THINK]b"), ("a", "b"))


class RawCalls(unittest.TestCase):
    NAMES = ("lister", "ecrire")

    def test_what_the_model_wrote_on_the_machine_of_the_maintainer_is_read(self):
        text = (
            '[TOOL_CALLS]lister{"chemin": "assistant/", "suffixes": [".md"]}'
            '[TOOL_CALLS]lister**{"chemin": "jeu/", "suffixes": [".html", "*.js"]}'
        )
        found, rest = tool_calls.extract_text_calls(text, self.NAMES)
        self.assertEqual([call["function"]["arguments"]["chemin"] for call in found], ["assistant/", "jeu/"])
        self.assertEqual(rest, "")
        found, rest = tool_calls.extract_text_calls('[TOOL_CALLS]ecrire{"contenu": "a\nb"}', self.NAMES)
        self.assertEqual(found[0]["function"]["arguments"], {"contenu": "a\nb"})

    def test_a_call_that_cannot_be_read_is_cut_out(self):
        broken = 'I start. [TOOL_CALLS]ecrire{"contenu": "<html lang="fr">'
        self.assertEqual(tool_calls.extract_text_calls(broken, self.NAMES)[0], [])
        self.assertEqual(tool_calls.without_raw_calls(broken), "I start.")
        for text in (
            "Mistral writes [TOOL_CALLS] before a call.",
            'The form is `[TOOL_CALLS]lire{"a": 1}`.',
            '```\n<tool_call>{"name": "lire"}</tool_call>\n```',
            "",
        ):
            self.assertEqual(tool_calls.without_raw_calls(text), text)

    def shown(self, text, size):
        veil = tool_calls.CallVeil()
        seen = "".join(veil.feed(text[at : at + size]) for at in range(0, len(text), size))
        self.assertEqual(seen + veil.held, text, "nothing is lost")
        return seen

    def test_a_call_never_shows_while_it_is_written(self):
        for size in (1, 3, 7, 200):
            for text, expected in (
                ('Hello. [TOOL_CALLS]lire{"a": 1}', "Hello. "),
                ('<tool_call>{"name": "lire"}</tool_call>', ""),
                ('{"name": "lire", "arguments": {}}', ""),
                ('```json\n{"name": "lire", "arguments": {}}\n```', ""),
                ("<function=lire>", ""),
            ):
                self.assertEqual(self.shown(text, size), expected, (size, text))

    def test_an_ordinary_answer_is_shown_whole(self):
        for size in (1, 3, 200):
            for text in (
                "A list [1] and a < b, then <b>bold</b>. " * 3,
                "```python\nprint('a long enough block of code')\n```\nDone.",
                '{"colour": "red", "size": 12, "note": "a JSON answer, not a call"}',
            ):
                self.assertEqual(self.shown(text, size), text, size)


class Announcements(unittest.TestCase):
    TOOLS = frozenset({"ecrire", "lire"})

    def test_a_plan_that_ends_with_i_start_is_an_announcement(self):
        for text in (
            "Je vais créer un jeu.\n\nÉtape 1 : la structure.\nÉtape 2 : le script.\n\nJe commence.",
            "Voici ce que je fais :\n\n- flipper.html\n- flipper.js\n- flipper.css\n\nJe commence par écrire flipper.html.",
            "Le plan est prêt, il compte quatre fichiers et un prompt d'image.\n\nJe vais maintenant écrire ces fichiers.",
        ):
            self.assertTrue(false_claims.announces_without_acting(text, [], self.TOOLS), text)
            self.assertEqual(false_claims.announces_without_acting(text, [{}], self.TOOLS), "", "it acts")

    def test_an_answer_or_a_question_is_not(self):
        for text in (
            "Le fichier contient trois fonctions. La première lit la configuration, la deuxième la vérifie et la troisième l'écrit.",
            "Il y a deux façons de faire, chacune avec ses avantages. Je commence par laquelle ?",
            "Tout est prêt pour la suite du projet, il ne manque plus rien. Dis-moi ce que tu choisis et je vais créer le fichier.",
        ):
            self.assertEqual(false_claims.announces_without_acting(text, [], self.TOOLS), "", text)


class Notices(unittest.TestCase):
    def test_what_lutin_puts_right_itself_is_a_short_status(self):
        seen = events.event({"type": "info", "texte": "HTTP 400: jinja…", "quiet": "Je relance le modèle…", "seq": 4})
        self.assertEqual(
            seen, {"type": "status", "text": "Je relance le modèle…", "detail": "HTTP 400: jinja…", "seq": 4}
        )
        self.assertEqual(events.event({"type": "info", "texte": "à lire"})["type"], "notice")


class Remembered(unittest.TestCase):
    def setUp(self):
        self.forget()
        self.addCleanup(self.forget)

    def forget(self):
        prompts.TEMPLATE_WITHOUT_TOOLS.clear()
        prompts.TEMPLATE_IN_ORDER.clear()
        prompts._templates_file().unlink(missing_ok=True)

    def test_a_model_judged_wrongly_by_an_earlier_version_gets_its_tools_back(self):
        prompts._templates_file().parent.mkdir(parents=True, exist_ok=True)
        prompts._templates_file().write_text('["Mistral-Small-4"]', encoding="utf-8")
        self.assertNotIn("Mistral-Small-4", prompts.known_templates())

    def test_the_two_kinds_of_strictness_are_kept_apart(self):
        prompts.record_template("no-tools")
        prompts.record_template("in-turn", order=True)
        for models in (prompts.TEMPLATE_WITHOUT_TOOLS, prompts.TEMPLATE_IN_ORDER):
            models.clear()
        self.assertEqual(prompts.known_templates(), {"no-tools"})
        self.assertTrue(prompts.needs_order("in-turn"))
        self.assertFalse(prompts.needs_order("no-tools"))

    def test_ollama_puts_the_messages_in_order_for_the_models_that_ask_for_it(self):
        from lutin.agent import ollama

        body = {"model": "in-turn", "messages": [SYSTEM, user("notes"), user()]}
        self.assertEqual(len(ollama.as_it_thinks(body)["messages"]), 3)
        prompts.record_template("in-turn", order=True)
        self.assertEqual(len(ollama.as_it_thinks(body)["messages"]), 2)


if __name__ == "__main__":
    unittest.main()
