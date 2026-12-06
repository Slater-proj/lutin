"""The traces of the conversations in the store (lutin.traces, ADR 0027 item 5), through the real server and its fake engine.

What is fixed here: at the default level no text of the person, the model or a tool is stored, only lengths and counts;
at the content level the text is kept with its secrets removed; « off » writes nothing; the seq of a conversation goes on
after what the store holds; a duplicate is refused; a conversation keeps its last events; the content older than the
retention becomes metadata; a damaged row is a stand-in at its place; deleting a conversation deletes its events; and
the route of the trace answers under the v1 names. Every secret here is built at run time.
"""

import json
import time
import unittest
from datetime import datetime, timedelta
from unittest import mock

import test_engine as T  # the fake engine, its temporary folders and a server (imported as a module: its tests do not run here)

from lutin import events, store, traces  # noqa: E402

TOKEN = "ghp_" + "Ab3x" * 9  # the shape of a GitHub key, never a real one


def stored_payloads(conversation):
    traces.flush()
    with store.LOCK:
        rows = store.connection().execute("SELECT level, payload FROM events WHERE conversation = ?", (conversation,))
        return [(level, payload) for level, payload in rows.fetchall()]


class Levels(unittest.TestCase):
    def set_level(self, word):
        T.appel("PATCH", "/settings/tool-safety", {"traces": word})
        self.addCleanup(lambda: T.appel("PATCH", "/settings/tool-safety", {"traces": "metadata"}))

    def new_conversation(self):
        return T.appel("POST", "/conversations", {}, attendu=201)["id"]

    def test_by_default_no_text_is_stored(self):
        conv = self.new_conversation()
        T.chat("Zanzibar-7731 is my secret word", conv, reponses=[[{"content": "Okapi-5512, noted."}]])
        rows = stored_payloads(conv)
        self.assertTrue(rows, "the events are kept")
        self.assertEqual({level for level, _ in rows}, {"metadata"})
        everything = " ".join(payload for _, payload in rows)
        for text in ("Zanzibar", "Okapi", "noted"):
            self.assertNotIn(text, everything)
        texts = [json.loads(p) for _, p in rows if '"texte"' in p]
        self.assertTrue(any(isinstance(t.get("texte"), dict) and t["texte"].get("chars") for t in texts), texts)

    def test_at_the_content_level_the_text_is_kept_without_its_secrets(self):
        self.set_level("content")
        conv = self.new_conversation()
        T.chat("Remember Zanzibar-7731", conv, reponses=[[{"content": f"Your key {TOKEN} is noted."}]])
        everything = " ".join(payload for _, payload in stored_payloads(conv))
        self.assertIn("noted", everything)
        self.assertNotIn(TOKEN, everything, "a key never reaches the store")
        self.assertIn("[secret removed", everything)
        self.assertEqual({level for level, _ in stored_payloads(conv)}, {"content"})

    def test_off_writes_nothing(self):
        self.set_level("off")
        conv = self.new_conversation()
        T.chat("Hello", conv, reponses=[[{"content": "Hi."}]])
        self.assertEqual(stored_payloads(conv), [])

    def test_an_unknown_level_is_refused(self):
        self.assertEqual(
            T.appel("PATCH", "/settings/tool-safety", {"traces": "loud"}, attendu=400)["code"], "invalid_request"
        )


class Store(unittest.TestCase):
    def envelope(self, conversation, seq, text="Bonjour", ident=None, when=None):
        return events.Envelope(
            id=ident or f"{conversation}-{seq}-{time.monotonic_ns()}",
            type="texte",
            version=events.VERSION,
            time=when or datetime.now().isoformat(timespec="milliseconds"),
            conversation=conversation,
            seq=seq,
            payload={"texte": text},
        )

    def test_the_seq_goes_on_after_what_the_store_holds(self):
        conv = T.appel("POST", "/conversations", {}, attendu=201)["id"]
        T.chat("Hello", conv, reponses=[[{"content": "Hi."}]])
        head = T.A.EVENT_LOG.head(conv)
        restarted = events.Log(first_seq=traces.first_seq)  # a new process: its memory is empty
        self.assertEqual(restarted.append(conv, {"type": "debut"}).seq, head + 1, "a seq is never reused")

    def test_a_duplicate_is_refused(self):
        conv = "dup00001"
        first = self.envelope(conv, 1, ident="same-id")
        traces.record(first, {"traces": "metadonnees"})
        traces.record(self.envelope(conv, 2, ident="same-id"), {"traces": "metadonnees"})
        traces.record(self.envelope(conv, 1), {"traces": "metadonnees"})
        self.assertEqual([e["seq"] for e in traces.read(conv)], [1], "the same id or the same seq is kept once")

    def test_a_conversation_keeps_its_last_events(self):
        conv = "bound001"
        with mock.patch.object(traces, "BOUND", 5):
            for seq in range(1, 13):
                traces.record(self.envelope(conv, seq), {"traces": "metadonnees"})
            traces.flush()
        self.assertEqual([e["seq"] for e in traces.read(conv)], [8, 9, 10, 11, 12])

    def test_content_older_than_the_retention_becomes_metadata(self):
        conv = T.appel("POST", "/conversations", {}, attendu=201)["id"]  # a real one: the sweep removes orphans
        old = (datetime.now() - timedelta(days=40)).isoformat(timespec="milliseconds")
        traces.record(self.envelope(conv, 1, "old words", when=old), {"traces": "contenu"})
        traces.record(self.envelope(conv, 2, "new words"), {"traces": "contenu"})
        traces.flush()
        self.assertEqual(traces.sweep({"traces_jours": 30})["reduced"], 1)
        kept = traces.read(conv)
        self.assertEqual(
            [(e["level"], e["payload"]) for e in kept],
            [("metadata", {"texte": {"chars": 9}}), ("content", {"texte": "new words"})],
        )

    def test_a_damaged_row_is_a_stand_in_at_its_place(self):
        conv = "damage01"
        for seq in (1, 2, 3):
            traces.record(self.envelope(conv, seq), {"traces": "metadonnees"})
        traces.flush()
        with store.LOCK:
            store.connection().execute(
                "UPDATE events SET payload = '{broken' WHERE conversation = ? AND seq = 2", (conv,)
            )
        self.assertEqual(
            [(e["seq"], e["type"]) for e in traces.read(conv)], [(1, "texte"), (2, "damaged"), (3, "texte")]
        )

    def test_a_trace_that_cannot_be_written_never_stops_the_turn(self):
        with mock.patch.object(traces, "_payload", side_effect=RuntimeError("boom")):
            traces.record(self.envelope("boom0001", 1), {"traces": "metadonnees"})  # no exception


class Routes(unittest.TestCase):
    def test_the_trace_of_a_conversation_under_v1_names_and_its_deletion(self):
        conv = T.appel("POST", "/conversations", {}, attendu=201)["id"]
        T.chat("Hello", conv, reponses=[[{"content": "Hi."}]])
        trace = T.appel("GET", f"/conversations/{conv}/trace")
        self.assertEqual((trace["level"], trace["stored"], trace["notice"]), ("metadata", True, ""))
        kinds = [e["type"] for e in trace["events"]]
        self.assertEqual((kinds[0], kinds[-1]), ("start", "end"))
        self.assertIn("text", kinds)
        self.assertEqual([e["seq"] for e in trace["events"]], sorted(e["seq"] for e in trace["events"]))
        T.appel("DELETE", f"/conversations/{conv}", attendu=200)
        self.assertEqual(traces.read(conv), [], "a deleted conversation leaves no event behind")

    def test_auto_migrate_needs_the_right_to_configure(self):
        refused = T.appel("PATCH", "/settings", {"auto_migrate": True}, attendu=400)
        self.assertIn("tool-safety", refused["message"])


if __name__ == "__main__":
    unittest.main()
