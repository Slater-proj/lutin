"""The brief of a request to an online model (roadmap D.5, ADR 0057): written by a model of this machine, edited by the person,
sent instead of the conversation. A real server, the fake engine of tests/test_engine.py for this machine, and the fake provider of
tests/test_online_providers.py: what leaves is what that provider received."""

import importlib
import json
import threading
import unittest
from http.server import ThreadingHTTPServer
from unittest import mock

import test_api_v1_turns as U  # its callers and the fake engine (imported as a module: its tests do not run here)

from lutin import engines, locality, offline, outbound_policy  # noqa: E402
from lutin.agent import brief  # noqa: E402
from lutin.providers import budget, prices  # noqa: E402
from test_online_providers import KEY, PATHS, PUBLIC, Provider, claude_events, text_block  # noqa: E402

scribe = importlib.import_module("lutin.agent.scribe")  # `lutin.agent.scribe` is the function
T, A, api = U.T, U.A, U.api
MODEL = "claude-opus-5-6"


class Brief(unittest.TestCase):
    def setUp(self):
        Provider.received, Provider.asked, Provider.whole, Provider.code = [], [], {}, 200
        Provider.events = list(claude_events(text_block("Une réponse de loin.")))
        server = ThreadingHTTPServer(("127.0.0.1", 0), Provider)
        threading.Thread(target=server.serve_forever, args=(0.02,), daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        port, real = str(server.server_address[1]), locality.of
        claude = engines.ENGINES["anthropic"]
        for patch in (
            mock.patch.object(offline, "is_active", lambda *a: False),
            mock.patch.object(locality, "of", lambda a, **k: locality.INTERNET if port in str(a) else real(a, **k)),
            mock.patch.object(prices, "refresh", lambda: None),
            mock.patch.object(type(claude), "base", f"http://127.0.0.1:{port}{PATHS['anthropic']}"),
        ):
            patch.start()
            self.addCleanup(patch.stop)
        path = A.DATA / "cache" / prices.LIST_FILE
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"data": PUBLIC}), encoding="utf-8")
        prices._READ["stamp"] = None
        claude.set_key(KEY)
        claude.choose([MODEL])
        budget.put(50)
        outbound_policy.put("", local_network=False, internet=True)
        self.addCleanup(T.SCENARIO.clear)
        self.addCleanup(claude.set_key, "")
        self.id = U.new_conversation()
        self.path = "/api/v1/conversations/%s" % self.id

    def turn(self, answer, **body):
        """A turn answered by the fake engine of this machine with `answer` (or by the provider, with an `engine`)."""
        return U.turn(self.id, body, [[{"content": answer}]] if answer else [])

    def said(self):
        return [(m["role"], m.get("content")) for m in A.conv_read(self.id)["messages"]]

    def test_the_model_of_this_machine_writes_it_and_nothing_leaves(self):
        self.turn("Le code secret est 4812.", message="Retiens ceci")
        self.turn("D'accord.", message="Compare deux bases de données")
        T.SCENARIO[:] = [[{"content": "<think>hmm</think>## But\nComparer deux bases."}]]
        status, answer = api("POST", self.path + "/brief", {})[:2]
        self.assertEqual((status, answer["brief"]), (200, "## But\nComparer deux bases."))
        self.assertEqual(answer["model"], A.settings()["modele"])
        asked = T.RECUES[-1]["messages"][-1]["content"]
        self.assertIn("Compare deux bases de données", asked.split("<demande>")[1])
        self.assertIn("4812", asked.split("<demande>")[0], "the writer reads what came before")
        self.assertEqual(Provider.received, [])

    def test_without_a_model_the_parts_hold_what_was_said(self):
        self.turn("Bonjour !", message="Explique les index")
        with mock.patch.object(brief, "near_chat", side_effect=OSError("stopped")):
            _status, answer = api("POST", self.path + "/brief", {})[:2]
        self.assertEqual(answer["model"], "")
        self.assertIn("## But\nExplique les index", answer["brief"])

    def test_only_the_brief_leaves_and_the_answer_comes_back(self):
        self.turn("Le code secret est 4812.", message="Compare deux bases de données")
        text = "## But\nComparer deux bases, pour a@example.org."
        self.turn(
            "", message="Compare deux bases de données", replace_from=0, engine="anthropic", model=MODEL, brief=text
        )
        ((_path, body, _headers),) = Provider.received
        sent = json.dumps(body, ensure_ascii=False)
        self.assertNotIn("4812", sent)
        self.assertNotIn("tools", body)
        self.assertEqual(len(body["messages"]), 1)
        self.assertIn("Comparer deux bases, pour [EMAIL_1]", sent, "the privacy filter still applies")
        self.assertIn(brief.SYSTEM, sent)
        self.assertEqual(
            self.said(), [("user", "Compare deux bases de données"), ("assistant", "Une réponse de loin.")]
        )
        self.turn("Suite.", message="Et ensuite ?")
        self.assertIn("Une réponse de loin.", json.dumps(T.RECUES[-1]["messages"], ensure_ascii=False))

    def test_the_progress_sheet_of_a_long_conversation_does_not_leave_after_a_brief(self):
        conv = A.conv_read(self.id)
        for number in range(8):
            conv["messages"] += [
                {"role": "user", "content": f"Question {number}, le code secret est 4812. " + "mot " * 900},
                {"role": "assistant", "content": f"Réponse {number}. " + "mot " * 900},
            ]
        A.conv_write(conv)
        self.turn("", message="Compare deux bases", engine="anthropic", model=MODEL, brief="## But\nComparer.")
        scribe.wait_scribe(self.id, 20)
        self.assertEqual(len(Provider.received), 1, "the brief, and nothing after it")
        self.assertNotIn("4812", json.dumps(Provider.received[0][1], ensure_ascii=False))

    def test_the_routes_refuse_what_makes_no_sense(self):
        self.assertEqual(api("POST", self.path + "/brief", {})[0], 400, "no request yet")
        for more in ({"brief": "x"}, {"engine": "anthropic", "brief": " "}, {"engine": "anthropic", "brief": 3}):
            self.assertEqual(api("POST", self.path + "/turns", {"message": "a", **more})[0], 400, more)
        too_long = {"message": "a", "engine": "anthropic", "brief": "x" * (brief.LIMIT + 1)}
        self.assertEqual(api("POST", self.path + "/turns", too_long)[0], 400)
        self.assertEqual(Provider.received, [])


if __name__ == "__main__":
    unittest.main()
