"""`/api/v1/outbound/*` (ADR 0048, ADR 0057): what each project lets leave and the outbound log, on the real server of
tests/test_api_v1.py; and what a turn shows when the gate refuses or lets a request go. Hermetic: nothing leaves."""

import json
import os
import unittest
from unittest import mock

import test_agent_model_call as MC  # a scripted engine and one model call (imported as a module: its tests do not run here)
import test_api_v1 as V  # its temporary folders, its server and its callers (idem)
from outbound_rules import allowing

from lutin import core as _m  # noqa: E402
from lutin import engines, failures, gate, locality, mcp, notifications, offline  # noqa: E402
from lutin import outbound, outbound_log, outbound_policy, storage, web  # noqa: E402
from lutin.agent import model_call  # noqa: E402
from lutin.api_v1 import events  # noqa: E402

LOG = "/api/v1/outbound/log"
POLICIES = "/api/v1/outbound/policies"


def setUpModule():
    V.setUpModule()


def sent(project="", place=locality.INTERNET, status=outbound_log.DONE, text="hello"):
    ident = outbound_log.begin({"project": project, "place": place, "service": "Cloud"}, {"messages": [text]})
    if status:
        outbound_log.end(ident, status, 1.5, 7, 3)
    return ident


class TheLog(unittest.TestCase):
    def setUp(self):
        outbound_log.clear()
        self.addCleanup(outbound_log.clear)

    def entries(self, query=""):
        status, answer = V.call("GET", LOG + query, V.DEVICE)
        self.assertEqual(status, 200, answer)
        return answer["entries"]

    def test_the_sends_of_every_kind_the_latest_first(self):
        sent()
        outbound.record("tavily", "a question", ["e-mail"], True)
        outbound_log.note(outbound_log.CONNECTOR, service="Notes", address="203.0.113.7", detail="search {}")
        outbound_log.note(outbound_log.CONNECTOR, service="Local", address="http://127.0.0.1:9", detail="search {}")
        self.assertEqual({e["kind"] for e in self.entries()}, {"model", "search", "connector"})
        self.assertEqual(len(self.entries()), 3, "what stays on this machine is not a send")
        self.assertEqual([e["service"] for e in self.entries("?kind=search")], ["tavily"])

    def test_filters_and_the_limit(self):
        for project, place in (("a", locality.INTERNET), ("a", locality.LOCAL_NETWORK), ("", locality.INTERNET)):
            sent(project, place)
        self.assertEqual(len(self.entries("?project=a")), 2)
        self.assertEqual(len(self.entries("?project=-")), 1)
        self.assertEqual(len(self.entries("?project=a&place=internet")), 1)
        self.assertTrue(V.call("GET", LOG + "?limit=2", V.DEVICE)[1]["more"])
        self.assertFalse(V.call("GET", LOG + "?limit=3", V.DEVICE)[1]["more"])
        for bad in ("?limit=x", "?kind=other", "?place=moon"):
            self.assertEqual(V.call("GET", LOG + bad, V.DEVICE)[0], 400, bad)

    def test_the_text_is_read_then_deleted_and_the_line_stays(self):
        ident = sent(text="the exact text")
        self.assertIn("the exact text", V.call("GET", f"{LOG}/{ident}/text", V.DEVICE)[1]["text"])
        self.assertEqual(V.call("DELETE", "/api/v1/outbound/texts", V.OWNER), (200, {"deleted": 1}))
        self.assertEqual(V.call("GET", f"{LOG}/{ident}/text", V.DEVICE)[0], 404)
        (entry,) = self.entries()
        self.assertEqual((entry["id"], entry["text"], entry["status"]), (ident, False, "done"))
        self.assertEqual(V.call("DELETE", LOG, V.OWNER)[0], 200)
        self.assertEqual(self.entries(), [])

    def test_a_temporary_chat_leaves_a_line_without_its_text(self):
        with mock.patch.dict(storage.TEMPORARY, {"0000beef": {}}):
            ident = outbound_log.begin({"conversation": "0000beef", "service": "Cloud"}, {"messages": ["said once"]})
        self.assertIsNone(outbound_log.payload(ident))
        (entry,) = [one for one in outbound_log.entries() if one["id"] == ident]
        self.assertEqual((entry["service"], entry["text"], entry["bytes"] > 0), ("Cloud", False, True))
        self.assertNotIn("said once", json.dumps(entry))

    def test_an_identifier_is_never_a_path(self):
        for ident in ("..%2F..%2Freglages", "20260101-000000-zzzzzzzz", "x"):
            self.assertEqual(V.call("GET", f"{LOG}/{ident}/text", V.DEVICE)[0], 404, ident)

    def test_a_send_cut_by_a_crash_says_so_and_a_damaged_line_is_skipped(self):
        sent(status="")
        with open(next(outbound_log.folder().glob("*.jsonl")), "a", encoding="utf-8") as f:
            f.write('{"id": "half\n[1]\n')
        self.assertEqual([e["status"] for e in self.entries()], ["unfinished"])

    def test_the_oldest_texts_go_first(self):
        first, last = sent(text="a" * 50), sent(text="b" * 50)
        files = {f.name.split(".")[0]: f for f in (outbound_log.folder() / "payloads").iterdir()}
        os.utime(files[first], (1, 1))
        outbound_log._prune()
        self.assertIsNone(outbound_log.payload(first))
        self.assertIsNotNone(outbound_log.payload(last))


class WhatIsNotAModel(unittest.TestCase):
    """A connector, a notification and a page read have their line; what the offline mode refused did not leave."""

    TOKEN = "123456789:" + "A" * 35

    def setUp(self):
        outbound_log.clear()
        self.addCleanup(outbound_log.clear)
        for change in (
            mock.patch.object(offline, "is_active", lambda *a: False),
            mock.patch.object(locality, "_resolve", lambda host: ["203.0.113.7"]),
        ):
            change.start()
            self.addCleanup(change.stop)

    def one(self):
        (entry,) = outbound_log.entries()
        return entry

    def test_a_notification_without_its_token(self):
        channel = {"id": "c", "nom": "Phone", "type": "telegram"}
        address = f"https://api.telegram.org/bot{self.TOKEN}/sendMessage"
        with (
            mock.patch.object(notifications, "_request", return_value=(address, {}, {})),
            mock.patch.object(notifications, "_post"),
            mock.patch.object(notifications, "find", return_value=channel),
        ):
            notifications.send("c", "Title", "Message")
        entry = self.one()
        self.assertEqual((entry["kind"], entry["host"], entry["status"]), ("notification", "api.telegram.org", "done"))
        self.assertNotIn(self.TOKEN, json.dumps(entry))

    def test_a_connector_reached_over_the_network_and_not_one_of_this_machine(self):
        opened = mock.Mock(requete=lambda *a: {"content": []})
        ctx = {"conv": {"id": "20260101-000000-abcd", "travail": "p1"}}
        mcp._logged_call({"type": "stdio", "nom": "Here"}, "read", {}, ctx, opened)
        mcp._logged_call({"type": "http", "url": "https://notes.example/mcp?key=k1"}, "find", {"q": "tea"}, ctx, opened)
        entry = self.one()
        self.assertEqual((entry["service"], entry["project"], entry["kind"]), ("notes.example", "p1", "connector"))
        self.assertIn("tea", entry["detail"])
        self.assertNotIn("k1", json.dumps(entry))

    def test_a_page_and_a_page_that_fails(self):
        with mock.patch.object(web, "web_download", return_value=("u", "text/html", "x")):
            web._page_download("https://site.example/a")
        self.assertEqual((self.one()["kind"], self.one()["status"]), ("page", "done"))
        with mock.patch.object(web, "web_download", side_effect=OSError()), self.assertRaises(OSError):
            web._page_download("https://site.example/b")
        self.assertEqual(outbound_log.entries()[0]["status"], "failed")

    def test_what_the_offline_mode_refused_is_not_a_send_and_asks_no_name_server(self):
        with (
            mock.patch.object(offline, "is_active", lambda *a: True),
            mock.patch.object(locality, "_resolve", side_effect=AssertionError("a name was asked")),
        ):
            outbound_log.note(outbound_log.PAGE, service="s", address="https://site.example/", ok=False)
        self.assertEqual(outbound_log.entries(), [])


class ThePolicies(unittest.TestCase):
    def setUp(self):
        self.addCleanup(lambda: (_m.DATA / outbound_policy.FILE).unlink(missing_ok=True))

    def test_everything_is_closed_then_opened_for_one(self):
        status, answer = V.call("GET", POLICIES, V.DEVICE)
        self.assertEqual(status, 200, answer)
        self.assertEqual(answer["policies"][0]["project"], "-", "what belongs to no project comes first")
        self.assertFalse(any(p["internet"] or p["local_network"] for p in answer["policies"]))
        self.assertEqual(answer["engine"]["place"], locality.THIS_MACHINE)
        body = {"local_network": False, "internet": True}
        status, answer = V.call("PUT", POLICIES + "/-", V.OWNER, body)
        self.assertEqual((status, answer["internet"], answer["local_network"]), (200, True, False))
        self.assertTrue(outbound_policy.allows("", locality.INTERNET))

    def test_what_is_refused(self):
        good = {"local_network": False, "internet": True}
        self.assertEqual(V.call("PUT", POLICIES + "/nobody", V.OWNER, good)[0], 404)
        self.assertEqual(V.call("PUT", POLICIES + "/-", V.DEVICE, good)[0], 403, "a paired device opens nothing")
        for bad in ({"internet": True}, dict(good, more=1), dict(good, internet="yes")):
            self.assertEqual(V.call("PUT", POLICIES + "/-", V.OWNER, bad)[0], 400, bad)
        self.assertFalse(outbound_policy.allows("", locality.INTERNET))


class Away(MC.Scripted):
    id, name = "away", "Away"

    def address(self):
        return "https://203.0.113.7/v1"


class ATurn(MC.Base):
    def ask(self, engine):
        online = mock.patch.dict(engines.CONTEXT, {"hors_ligne": lambda: False})
        with online, mock.patch.dict("os.environ", {"LUTIN_HORS_LIGNE": ""}):
            return self.call(engine)

    def test_a_refusal_ends_the_turn_without_a_retry_and_names_the_rule(self):
        engine = Away([[MC.chunk("ok"), MC.done()]])
        result, said, *_ = self.ask(engine)
        self.assertEqual((result[0], engine.bodies), (False, []), "nothing left")
        (error,) = [e for e in said if e["type"] == "erreur"]
        self.assertEqual(error["category"], failures.SECURITY)
        shown = events.event(error)["error"]
        self.assertEqual((shown["code"], shown["details"]["rule"]), ("outbound_refused", gate.POLICY))

    def test_an_answer_from_elsewhere_is_stamped(self):
        allowing(self, "", internet=True)
        _result, said, _conv, _r, ctx = self.ask(Away([[MC.chunk("ok"), MC.done()]]))
        (event,) = [e for e in said if e["type"] == "envoi"]
        stamp = model_call.stamped({"role": "assistant"}, ctx)["sent_to"]
        self.assertEqual((stamp["service"], stamp["place"], stamp["id"]), ("Away", locality.INTERNET, event["id"]))
        self.assertEqual(events.event(event)["type"], "sent")
        json.dumps(stamp)

    def test_an_answer_from_here_is_not(self):
        _result, said, _conv, _r, ctx = self.ask(MC.Scripted([[MC.chunk("ok"), MC.done()]]))
        self.assertEqual([e for e in said if e["type"] == "envoi"], [])
        self.assertNotIn("sent_to", model_call.stamped({"role": "assistant"}, ctx))


if __name__ == "__main__":
    unittest.main()
