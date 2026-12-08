"""A real turn on a temporary chat, through the server and its fake engine: the model answers, the conversation holds both messages while the
server runs, and the data and memory folders hold no word of it, whatever the traces level is. The memory tool is not offered to the model."""

import json
import unittest
from pathlib import Path

import test_engine as T  # the fake engine, its temporary folders and a server (imported as a module: its tests do not run here)

from lutin import storage, traces

A = T.A
MARKER = "quuxtemporaryturnword"


def disk_holds(text):
    needle = text.encode("utf-8")
    for folder in (Path(A.DATA), Path(A.MEMORY)):
        for f in folder.rglob("*"):
            if f.is_file() and needle in f.read_bytes():
                return str(f)
    return None


class TemporaryTurn(unittest.TestCase):
    def tearDown(self):
        for ident in list(storage.TEMPORARY):
            A.conv_delete(ident)
        T.appel("PATCH", "/settings/tool-safety", {"traces": "metadata"})

    def test_a_turn_leaves_nothing_on_disk_even_with_content_traces(self):
        T.appel("PATCH", "/settings/tool-safety", {"traces": "content"})
        ident = T.appel("POST", "/conversations", {"temporary": True}, attendu=201)["id"]
        T.chat("Remember " + MARKER, ident, reponses=[[{"content": "Noted: " + MARKER}]])
        traces.flush()
        stored = T.appel("GET", "/conversations/" + ident)
        self.assertEqual([m["role"] for m in stored["messages"]], ["user", "assistant"])
        self.assertIn(MARKER, json.dumps(stored))
        self.assertTrue(stored["temporary"])
        self.assertIsNone(disk_holds(MARKER), "nothing of a temporary chat is on disk")
        self.assertNotIn(ident, [entry["id"] for entry in T.appel("GET", "/conversations")["conversations"]])

    def test_the_memory_tool_is_not_offered_and_an_ordinary_chat_still_has_it(self):
        ident = T.appel("POST", "/conversations", {"temporary": True}, attendu=201)["id"]
        T.chat("Hello", ident, reponses=[[{"content": "ok"}]])
        offered = {t["function"]["name"] for t in (T.RECUES[-1].get("tools") or [])}
        self.assertTrue(offered, "the engine was offered tools")
        self.assertFalse(offered & {"memoriser", "suivi", "taches"}, offered)
        T.chat("Hello again", "", reponses=[[{"content": "ok"}]])
        self.assertIn("memoriser", {t["function"]["name"] for t in (T.RECUES[-1].get("tools") or [])})


if __name__ == "__main__":
    unittest.main()
