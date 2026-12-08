"""A temporary chat: a conversation that is not kept. It lives in the memory of the running server only: it is not written to the store, not
listed, not searched, not exported, leaves nothing in the progress sheet, the archive, the traces or the memory, and is gone when it is closed or
when Lutin restarts.

Hermetic: the temporary data folder and the real server of tests/test_api_v1.py; no engine is started."""

import json
import unittest
from datetime import datetime
from pathlib import Path

import test_api_v1 as V  # its temporary folders, its server and its callers (imported as a module: its tests do not run here)

from lutin import archive, events, progress_sheet, storage, store, trajectory, traces

A = V.A
MARKER = "zqxjtemporarymarker"


def setUpModule():
    V.setUpModule()


def make(who=None):
    status, answer = V.call("POST", "/api/v1/conversations", who or V.DEVICE, {"temporary": True})
    return status, answer


def disk_holds(text):
    """Every file under the data and memory folders (the SQLite files too), read as bytes: does any of them hold the text?"""
    needle = text.encode("utf-8")
    for folder in (Path(A.DATA), Path(A.MEMORY)):
        for f in folder.rglob("*"):
            if f.is_file() and needle in f.read_bytes():
                return str(f)
    return None


class Temporary(unittest.TestCase):
    def tearDown(self):
        for ident in list(storage.TEMPORARY):
            A.conv_delete(ident)

    def talk(self, ident, text=MARKER):
        conversation = A.conv_read(ident)
        conversation["messages"] += [
            {"role": "user", "content": text},
            {"role": "assistant", "content": "Réponse " + text},
        ]
        A.conv_write(conversation)

    def test_it_is_made_on_request_and_says_so(self):
        status, answer = make()
        self.assertEqual((status, answer["temporary"]), (201, True), answer)
        status, plain = V.call("POST", "/api/v1/conversations", V.DEVICE, {})
        self.assertEqual((status, plain["temporary"]), (201, False))
        A.conv_delete(plain["id"])
        for body in ({"temporary": "yes"}, {"temporary": 1}, {"other": True}):
            self.assertEqual(V.call("POST", "/api/v1/conversations", V.DEVICE, body)[0], 400, body)

    def test_it_is_read_renamed_and_has_options_like_any_conversation(self):
        ident = make()[1]["id"]
        self.talk(ident)
        status, read = V.call("GET", "/api/v1/conversations/" + ident, V.DEVICE)
        self.assertEqual((status, len(read["messages"]), read["temporary"]), (200, 2, True), read)
        status, renamed = V.call("PATCH", "/api/v1/conversations/" + ident, V.DEVICE, {"title": "Brouillon"})
        self.assertEqual((status, renamed["title"]), (200, "Brouillon"), renamed)
        status, options = V.call("PATCH", "/api/v1/conversations/" + ident + "/options", V.DEVICE, {"web": False})
        self.assertEqual(status, 200, options)
        self.assertFalse(V.call("GET", "/api/v1/conversations/" + ident + "/options", V.DEVICE)[1]["web"])

    def test_it_is_not_listed_not_in_the_store_and_not_found_by_the_search(self):
        ident = make()[1]["id"]
        self.talk(ident)
        listed = V.call("GET", "/api/v1/conversations", V.DEVICE)[1]
        self.assertNotIn(ident, [entry["id"] for entry in listed["conversations"]])
        self.assertNotIn(ident, [entry["id"] for entry in A.conv_list()])
        self.assertFalse(store.exists(ident))
        self.assertNotIn(ident, store.ids())
        self.assertEqual(store.search(MARKER, 10), [])
        status, found = V.call("GET", "/api/v1/message-search?q=" + MARKER, V.DEVICE)
        self.assertEqual(status, 200, found)
        self.assertEqual(found["hits"], [])
        status, found = V.call("GET", "/api/v1/conversations?q=" + MARKER, V.DEVICE)
        self.assertNotIn(ident, json.dumps(found))

    def test_nothing_of_it_is_written_to_disk(self):
        ident = make()[1]["id"]
        self.talk(ident)
        progress_sheet.write(ident, {"objectif": [MARKER + " objectif"]})
        archive.add(ident, [{"role": "user", "content": MARKER + " archive"}])
        traces.record(
            events.Envelope(
                id="t-" + ident,
                type="texte",
                version=events.VERSION,
                time=datetime.now().isoformat(timespec="milliseconds"),
                conversation=ident,
                seq=1,
                payload={"texte": MARKER},
            ),
            {"traces": "contenu"},
        )
        traces.flush()
        self.assertIsNone(disk_holds(MARKER), "no file of the data or memory folder holds a word of the conversation")
        self.assertEqual(traces.read(ident), [])
        self.assertFalse(progress_sheet.path(ident).exists())

    def test_the_work_folder_copy_is_never_made(self):
        ident = make()[1]["id"]
        original = A.settings
        try:
            A.settings = lambda: dict(original(), copie_conversations=True)
            self.talk(ident)
        finally:
            A.settings = original
        self.assertIsNone(storage.copy_to_work_folder(A.conv_read(ident)))
        self.assertIsNone(disk_holds(MARKER))

    def test_it_cannot_be_exported_for_evaluation(self):
        ident = make()[1]["id"]
        self.talk(ident)
        status, answer = V.call(
            "POST", "/api/v1/learning/trajectories", V.OWNER, {"conversation": ident, "consent": True}
        )
        self.assertEqual((status, answer["error"]["code"]), (404, "not_found"), answer)
        with self.assertRaises(LookupError):
            trajectory.export(ident, consent=True)

    def test_the_model_is_not_offered_the_tools_that_keep_something(self):
        ident = make()[1]["id"]
        settings = storage.apply_options({"outils_desactives": ["web_lire"]}, ident)
        self.assertTrue({"memoriser", "suivi", "taches"} <= set(settings["outils_desactives"]), settings)
        self.assertIn("web_lire", settings["outils_desactives"], "what the person switched off stays off")
        names = {t["function"]["name"] for t in A.mode_tools(dict(settings, mode="general"))}
        self.assertFalse(names & {"memoriser", "suivi", "taches"}, names)
        plain = A.conv_new()
        self.addCleanup(A.conv_delete, plain["id"])
        self.assertNotIn("memoriser", storage.apply_options({}, plain["id"]).get("outils_desactives", []))

    def test_closing_it_deletes_it_and_a_restart_forgets_it(self):
        ident = make()[1]["id"]
        self.talk(ident)
        status, answer = V.call("DELETE", "/api/v1/conversations/" + ident, V.DEVICE)
        self.assertEqual(status, 200, answer)
        self.assertEqual(V.call("GET", "/api/v1/conversations/" + ident, V.DEVICE)[0], 404)
        self.assertNotIn(ident, storage.TEMPORARY)
        ident = make()[1]["id"]
        self.talk(ident)
        storage.TEMPORARY.clear()  # what a new process starts with
        self.assertEqual(V.call("GET", "/api/v1/conversations/" + ident, V.DEVICE)[0], 404)
        self.assertIsNone(disk_holds(MARKER))

    def test_a_conversation_read_is_a_copy_so_a_failed_write_changes_nothing(self):
        ident = make()[1]["id"]
        self.talk(ident)
        copy = A.conv_read(ident)
        copy["messages"].append({"role": "user", "content": "never written"})
        self.assertEqual(len(A.conv_read(ident)["messages"]), 2)

    def test_a_write_as_is_stays_in_memory_too(self):
        ident = make()[1]["id"]
        conversation = A.conv_read(ident)
        conversation["messages"].append({"role": "user", "content": MARKER})
        A.conv_write_as_is(conversation)
        self.assertEqual(len(A.conv_read(ident)["messages"]), 1)
        self.assertFalse(store.exists(ident))
        self.assertIsNone(disk_holds(MARKER))

    def test_a_write_that_comes_after_it_was_closed_is_dropped_never_stored(self):
        """An answer still being written when the chat is closed ends with a write: it must not bring the chat back in the store."""
        ident = make()[1]["id"]
        late = A.conv_read(ident)
        late["messages"].append({"role": "assistant", "content": MARKER})
        A.conv_delete(ident)
        A.conv_write(late)
        A.conv_write_as_is(late)
        self.assertFalse(store.exists(ident))
        self.assertFalse(A.conv_exists(ident))
        self.assertIsNone(disk_holds(MARKER))

    def test_the_number_of_temporary_chats_is_bounded(self):
        made = [make()[1]["id"] for _ in range(storage.MAX_TEMPORARY)]
        status, answer = make()
        self.assertEqual((status, answer["error"]["code"]), (400, "invalid_request"), answer)
        self.assertEqual(V.call("DELETE", "/api/v1/conversations/" + made[0], V.DEVICE)[0], 200)
        self.assertEqual(make()[0], 201, "closing one makes room")


if __name__ == "__main__":
    unittest.main()
