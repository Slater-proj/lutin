"""MEMORY-008, the search of past conversations without any model call (scenarios S3-5, S4-6).

Fixed here: a hit is the exact original message (never a summary or the thinking of the model) with its date, its place
(conversation, position, machine) and its type; the words are found accents and case ignored, every word is needed, at the
start of a word; the filters by date (the message's own date, or its conversation's when it has none, and it says so), by
project and by message type are combined and each one narrows the result; a filter that is not known, a type that does
not exist or a date that is not one is refused; a conversation without the words is never listed; no network and no model
are used; the longest messages are cut with a flag and their length.
"""

import re
import socket
import unittest
from pathlib import Path
from unittest import mock

# first: it sets the import path, then starts the environment of the tests (temporary folders, offline)
from test_memory_store import Base

from lutin import session_search, store  # noqa: E402

SRC = Path(__file__).resolve().parent.parent / "src" / "lutin"
LONG = "Le port est 8080. " + "x" * 9000


def write(ident, title, maj, messages, project="", **fields):
    conversation = {"id": ident, "titre": title, "date": maj, "maj": maj, "messages": messages, "travail": project}
    store.write(dict(conversation, **fields))


class Fixture(Base):
    def setUp(self):
        super().setUp()
        store.connection().execute("INSERT INTO projects (id, name, created) VALUES ('site', 'Site', '2026-01-01')")
        write(
            "aaaa0001",
            "Le serveur de test",
            "2026-11-10T09:10:00",
            [
                {
                    "role": "user",
                    "content": "Quel est le port du serveur de test ?\nMerci.",
                    "ts": "2026-11-10T09:00:00",
                },
                {"role": "assistant", "content": "Le port du serveur de test est 8080.", "ts": "2026-11-10T09:00:05"},
                {
                    "role": "assistant",
                    "content": "",
                    "tool_calls": [{"function": {"name": "commande", "arguments": {"commande": "netstat"}}}],
                    "ts": "2026-11-10T09:00:06",
                },
                {"role": "tool", "content": "résultat : le port 8080 est ouvert", "ts": "2026-11-10T09:00:09"},
                {
                    "role": "assistant",
                    "content": "Voilà.",
                    "thinking": "pensée privée : motcache",
                    "ts": "2026-11-10T09:00:12",
                },
            ],
            project="site",
        )
        write(
            "aaaa0002",
            "Le blog",
            "2026-12-01T18:00:00",
            [{"role": "user", "content": "Le port du blog est 4000"}],
            resume="résumé : motresume",
        )
        write(
            "aaaa0003",
            "Autre site",
            "2026-12-03T08:00:00",
            [
                {
                    "role": "user",
                    "content": "Peux-tu changer le port ? Le PORT actuel est trop connu.",
                    "ts": "2026-12-03T08:00:00",
                },
                {"role": "assistant", "content": LONG, "ts": "2026-12-03T08:00:30"},
            ],
            project="site",
        )

    def hits(self, query="", **filters):
        return session_search.search(query, **filters)["hits"]

    def ids(self, query="", **filters):
        return [(h["conversation"], h["position"]) for h in self.hits(query, **filters)]


class Search(Fixture):
    def test_a_hit_is_the_original_message_with_its_date_and_its_source(self):
        (hit,) = self.hits("quel est le port du serveur")
        self.assertEqual(hit["text"], "Quel est le port du serveur de test ?\nMerci.", "the words, as written")
        self.assertEqual((hit["date"], hit["date_source"]), ("2026-11-10T09:00:00", "message"))
        self.assertEqual((hit["conversation"], hit["position"], hit["type"]), ("aaaa0001", 0, "user"))
        self.assertEqual(hit["title"], "Le serveur de test")
        self.assertEqual(hit["source"], {"conversation": "aaaa0001", "position": 0, "machine": ""})
        self.assertEqual((hit["project"], hit["exact"], hit["truncated"]), ("site", True, False))

    def test_a_message_without_a_date_takes_its_conversation_date_and_says_so(self):
        (hit,) = self.hits("blog")
        self.assertEqual((hit["date"], hit["date_source"]), ("2026-12-01T18:00:00", "conversation"))

    def test_accents_case_and_the_start_of_a_word_do_not_matter_and_every_word_is_needed(self):
        self.assertEqual(self.ids("resultat OUVERT"), [("aaaa0001", 3)])
        self.assertEqual(sorted(self.ids("serv")), [("aaaa0001", 0), ("aaaa0001", 1)])
        self.assertEqual(self.ids("serveur blog"), [])
        self.assertEqual(self.ids("erveur"), [], "the start of a word, not any part")

    def test_the_thinking_and_the_summary_are_never_a_quote(self):
        self.assertEqual(self.hits("motcache"), [])
        self.assertEqual(self.hits("motresume"), [])
        self.assertEqual(self.hits("Voilà")[0]["text"], "Voilà.")

    def test_the_type_filter(self):
        self.assertEqual(self.ids("port", type="user"), [("aaaa0003", 0), ("aaaa0002", 0), ("aaaa0001", 0)])
        self.assertEqual(self.ids("port", type="tool_result"), [("aaaa0001", 3)])
        self.assertEqual(self.ids("", type="tool_call"), [("aaaa0001", 2)])
        (call,) = self.hits("netstat", type="tool_call")
        self.assertEqual(self.hits("netstat"), [], "the calls are searched with their type only")
        self.assertEqual((call["type"], call["text"]), ("tool_call", ""))
        self.assertEqual(call["tool_calls"][0]["function"]["name"], "commande", "the call as it was made")
        self.assertEqual(self.ids("port", type="assistant"), [("aaaa0003", 1), ("aaaa0001", 1)])

    def test_the_calls_of_a_tool_are_searched_only_with_their_type(self):
        write(
            "aaaa0007",
            "Appel",
            "2026-12-04T10:00:00",
            [
                {
                    "role": "assistant",
                    "content": "je regarde",
                    "tool_calls": [{"function": {"name": "listeport", "arguments": {}}}],
                    "ts": "2026-12-04T10:00:00",
                }
            ],
        )
        self.assertEqual(self.ids("regarde listeport"), [])
        self.assertEqual(self.ids("regarde listeport", type="tool_call"), [("aaaa0007", 0)])
        self.assertEqual(self.ids("regarde"), [("aaaa0007", 0)], "its words are found whatever the type")

    def test_the_project_filter(self):
        self.assertEqual({c for c, _ in self.ids("port", project="site")}, {"aaaa0001", "aaaa0003"})
        self.assertEqual(
            {c for c, _ in self.ids("port", project="none")}, {"aaaa0002"}, "the conversations of no project"
        )
        self.assertEqual(self.ids("port", project="elsewhere"), [])

    def test_the_date_filters_use_the_message_date_or_the_conversation_date(self):
        self.assertEqual({c for c, _ in self.ids("port", since="2026-12-01")}, {"aaaa0002", "aaaa0003"})
        self.assertEqual({c for c, _ in self.ids("port", until="2026-11-30")}, {"aaaa0001"})
        self.assertEqual(
            sorted(self.ids("", since="2026-11-10", until="2026-11-10", type="assistant")),
            [("aaaa0001", 1), ("aaaa0001", 4)],
        )
        self.assertEqual(
            sorted(self.ids("port", since="2026-12-03", until="2026-12-03")), [("aaaa0003", 0), ("aaaa0003", 1)]
        )

    def test_the_filters_combine(self):
        self.assertEqual(self.ids("port", project="site", since="2026-12-01", type="user"), [("aaaa0003", 0)])

    def test_without_words_the_filters_alone_list_messages_newest_first(self):
        self.assertEqual(self.ids("", project="site", type="user"), [("aaaa0003", 0), ("aaaa0001", 0)])

    def test_the_best_match_comes_first_then_the_newest(self):
        write(
            "aaaa0006",
            "Vieux fil",
            "2026-01-05T10:00:00",
            [{"role": "user", "content": "port port port", "ts": "2026-01-05T10:00:00"}],
        )
        self.assertEqual(self.hits("port")[0]["conversation"], "aaaa0006", "the most repeated word, though the oldest")
        self.assertEqual(self.hits("port")[1]["conversation"], "aaaa0003", "then two words, then the newest")
        dates = [h["date"] for h in self.hits("port", type="assistant")]
        self.assertEqual(dates, sorted(dates, reverse=True), "same score: the newest first")

    def test_a_long_message_is_cut_with_a_flag_and_its_length(self):
        (hit,) = self.hits("port", type="assistant", since="2026-12-03")
        self.assertTrue(hit["truncated"])
        self.assertEqual((len(hit["text"]), hit["length"]), (session_search.TEXT_MAX, len(LONG)))
        self.assertEqual(hit["text"], LONG[: session_search.TEXT_MAX])

    def test_the_limit_and_the_total(self):
        answer = session_search.search("port", limit=2)
        self.assertEqual((len(answer["hits"]), answer["total"]), (2, 6))
        self.assertEqual(session_search.search("port", limit=5000)["limit"], session_search.LIMIT_MAX)

    def test_what_is_not_known_is_refused(self):
        for filters in (
            {"type": "dream"},
            {"since": "yesterday"},
            {"until": "2026-13-45"},
            {"since": "2026-12-05", "until": "2026-12-01"},
            {"project": "x" * 300},
        ):
            with self.assertRaises(ValueError, msg=filters):
                session_search.search("port", **filters)
        with self.assertRaises(TypeError):
            session_search.search("port", agent="a1")
        with self.assertRaises(ValueError):
            session_search.search("x" * 300)

    def test_nothing_goes_out_and_no_model_is_called(self):
        with mock.patch.object(socket, "socket", side_effect=AssertionError("network")):
            self.assertTrue(self.hits("port"))
        source = (SRC / "session_search.py").read_text(encoding="utf-8")
        self.assertIsNone(re.search(r"embeddings|ollama|urllib|http\.client|requests|llama", source, re.I))

    def test_it_reads_and_writes_nothing(self):
        before = [tuple(r) for r in store.connection().execute("SELECT * FROM messages ORDER BY 1, 2")]
        self.hits("port")
        after = [tuple(r) for r in store.connection().execute("SELECT * FROM messages ORDER BY 1, 2")]
        self.assertEqual(before, after)

    def test_what_lutin_added_for_the_model_is_not_a_message_of_the_person(self):
        from lutin.agent import context

        self.assertEqual(session_search.ADDED, context.ADDED)
        write(
            "aaaa0005",
            "Rappel",
            "2026-12-04T10:00:00",
            [
                {
                    "role": "user",
                    "content": "rappel motajoute",
                    "ts": "2026-12-04T10:00:00",
                    session_search.ADDED: True,
                },
                {"role": "user", "content": "rappel motperso", "ts": "2026-12-04T10:00:01"},
            ],
        )
        self.assertEqual(self.ids("motajoute"), [])
        self.assertEqual(self.ids("motperso"), [("aaaa0005", 1)])

    def test_the_result_is_the_same_without_the_word_index(self):
        with_index = self.ids("port", since="2026-11-01")
        with mock.patch.dict(store._STATE, {"fts": False}):
            self.assertEqual(self.ids("port", since="2026-11-01"), with_index)

    def test_the_conversations_filter_keeps_those_with_activity_in_the_dates_and_of_the_project(self):
        self.assertEqual(session_search.conversation_ids(), {"aaaa0001", "aaaa0002", "aaaa0003"})
        self.assertEqual(session_search.conversation_ids(project="site"), {"aaaa0001", "aaaa0003"})
        self.assertEqual(session_search.conversation_ids(since="2026-12-01"), {"aaaa0002", "aaaa0003"})
        self.assertEqual(session_search.conversation_ids(until="2026-11-30"), {"aaaa0001"})
        self.assertEqual(session_search.conversation_ids(project="none", since="2026-11-01"), {"aaaa0002"})
        with self.assertRaises(ValueError):
            session_search.conversation_ids(since="soon")

    def test_the_machine_of_an_imported_conversation_is_named(self):
        write(
            "aaaa0004",
            "Venue d'ailleurs",
            "2026-12-04T10:00:00",
            [{"role": "user", "content": "port 9000", "ts": "2026-12-04T10:00:00"}],
            origine={"machine": "poste-2"},
        )
        (hit,) = self.hits("9000")
        self.assertEqual(hit["source"]["machine"], "poste-2")


if __name__ == "__main__":
    unittest.main()
