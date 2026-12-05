"""`GET /api/v1/message-search` and the filters of `GET /api/v1/conversations` (MEMORY-008), on a real server.

Fixed here: the original message comes back with its date, its type and its source; each filter (dates, project, type)
narrows the answer; the list of conversations takes the project and the dates, with or without words; an unknown
parameter (the agent), a bad date, a bad type and a bad limit are refused (400).
"""

import unittest
import urllib.parse

import test_api_v1_turns as U  # its callers and the fake engine of tests/test_engine.py (imported as a module: its tests do not run here)

from lutin import store  # noqa: E402

A, api = U.A, U.api


def search(**params):
    return api("GET", "/api/v1/message-search?" + urllib.parse.urlencode(params))


class MessageSearch(unittest.TestCase):
    def setUp(self):
        self.ids = []
        store.connection().execute(
            "INSERT OR IGNORE INTO projects (id, name, created) VALUES ('p1', 'P1', '2026-01-01')"
        )
        for title, date, project, messages in (
            (
                "Le port du serveur",
                "2026-11-10T09:00:00",
                "p1",
                [
                    {"role": "user", "content": "Quel port pour le serveur ?", "ts": "2026-11-10T09:00:00"},
                    {"role": "assistant", "content": "Le port 8080.", "ts": "2026-11-10T09:00:05"},
                ],
            ),
            ("Autre sujet", "2026-12-02T09:00:00", "", [{"role": "user", "content": "Un port de plaisance"}]),
        ):
            c = A.conv_new()
            c["titre"], c["date"], c["maj"], c["messages"], c["travail"] = title, date, date, messages, project
            store.write(c)  # as it is: conv_write would set the date of the update to now
            self.ids.append(c["id"])
        self.addCleanup(lambda: [A.conv_delete(i) for i in self.ids])

    def test_the_original_message_comes_back_with_its_date_type_and_source(self):
        status, answer = search(q="quel port", type="user")
        self.assertEqual((status, answer["total"]), (200, 1))
        (hit,) = answer["hits"]
        self.assertEqual(hit["text"], "Quel port pour le serveur ?")
        self.assertEqual((hit["date"], hit["date_source"], hit["type"]), ("2026-11-10T09:00:00", "message", "user"))
        self.assertEqual(hit["source"], {"conversation": self.ids[0], "position": 0, "machine": ""})

    def test_the_filters_narrow_the_answer(self):
        self.assertEqual(search(q="port")[1]["total"], 3)
        self.assertEqual(search(q="port", project="p1")[1]["total"], 2)
        self.assertEqual(search(q="port", project="none")[1]["total"], 1)
        self.assertEqual(search(q="port", since="2026-12-01")[1]["total"], 1)
        self.assertEqual(search(q="port", until="2026-11-30", type="assistant")[1]["total"], 1)
        self.assertEqual(len(search(q="port", limit="1")[1]["hits"]), 1)

    def test_what_is_refused(self):
        for params in ({"agent": "a1"}, {"since": "soon"}, {"type": "dream"}, {"limit": "many"}, {"q": "x" * 300}):
            status, answer = search(**params)
            self.assertEqual((status, answer["error"]["code"]), (400, "invalid_request"), params)

    def test_the_list_of_conversations_takes_the_project_and_the_dates(self):
        def listed(**params):
            status, answer = api("GET", "/api/v1/conversations?" + urllib.parse.urlencode(params))
            self.assertEqual(status, 200)
            return {c["id"] for c in answer["conversations"]} & set(self.ids)

        self.assertEqual(listed(), set(self.ids))
        self.assertEqual(listed(project="p1"), {self.ids[0]})
        self.assertEqual(listed(since="2026-12-01"), {self.ids[1]})
        self.assertEqual(listed(project="none", q="port"), {self.ids[1]})
        self.assertEqual(listed(until="2026-11-30", q="port"), {self.ids[0]})
        self.assertEqual(api("GET", "/api/v1/conversations?since=soon")[0], 400)


if __name__ == "__main__":
    unittest.main()
