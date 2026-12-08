"""The optional OTLP export of the traces (lutin.otlp_export, OBS-006, ADR 0027 item 7), against a fake collector on this
machine (no real network).

Fixed here: nothing is sent unless the export is on and an address is typed (a collector sees no request otherwise);
strict offline mode refuses it, whatever the address; an address that is not this machine is refused unless a remote one
is allowed (and the check does not connect); an address with credentials or another scheme is refused; the body is the
OTLP/HTTP JSON form (resource, scope, spans with 32 and 16 hex ids, nanosecond times as strings, a parent for each child,
an error status for a failed turn); the same turn gives the same ids; the text of messages is not in the body unless the
content setting is on, and then only when the trace level kept it; a redirection is not followed; a collector that is down
or answers an error is reported and never raises into a turn; a turn that ends is sent in the background when the export
is on, and only then; the route is for whoever can configure Lutin.
"""

import json
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

import test_engine as T  # the fake engine, its temporary folders and a server (imported as a module: its tests do not run here)

from lutin import offline, otlp_export, replay, traces  # noqa: E402

FIXTURES = Path(__file__).resolve().parent / "fixtures"
ON = {"export_otlp": True, "otlp_adresse": "http://127.0.0.1:1"}


def stored(name="replay_stored_events.json"):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


class Collector:
    """A fake OTLP collector: records every request, answers with `status`, or redirects to `redirect`."""

    def __init__(self, status=200, redirect=None):
        self.requests, self.status, self.redirect = [], status, redirect
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                length = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(length)
                outer.requests.append(
                    {
                        "path": self.path,
                        "type": self.headers.get("Content-Type"),
                        "headers": dict(self.headers),
                        "body": body,
                    }
                )
                if outer.redirect:
                    self.send_response(307)
                    self.send_header("Location", outer.redirect)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                self.send_response(outer.status)
                self.send_header("Content-Length", "2")
                self.end_headers()
                self.wfile.write(b"{}")

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = "http://127.0.0.1:%d" % self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def settings(self, **extra):
        return {"export_otlp": True, "otlp_adresse": self.url, **extra}

    def bodies(self):
        return [json.loads(r["body"]) for r in self.requests]

    def spans(self):
        return [
            s for body in self.bodies() for rs in body["resourceSpans"] for ss in rs["scopeSpans"] for s in ss["spans"]
        ]

    def close(self):
        self.server.shutdown()
        self.server.server_close()


class Base(unittest.TestCase):
    def collector(self, **kw):
        found = Collector(**kw)
        self.addCleanup(found.close)
        return found


class Gate(Base):
    def test_off_by_default_and_nothing_is_sent(self):
        collector = self.collector()
        with self.assertRaises(otlp_export.Refused) as caught:
            otlp_export.export("c1", settings={"otlp_adresse": collector.url}, events=stored())
        self.assertEqual(caught.exception.code, "off")
        self.assertEqual(collector.requests, [])

    def test_an_address_is_needed(self):
        for endpoint in ("", "   ", "not a url", "ftp://127.0.0.1/x", "http://", "http://user:pass@127.0.0.1:4318"):
            with self.assertRaises(otlp_export.Refused) as caught:
                otlp_export.check({"export_otlp": True, "otlp_adresse": endpoint})
            self.assertEqual(caught.exception.code, "bad_endpoint", endpoint)

    def test_strict_offline_mode_refuses_whatever_the_address(self):
        collector = self.collector()
        with mock.patch.object(offline, "is_active", return_value=True):
            for extra in ({}, {"otlp_distant": True}):
                with self.assertRaises(otlp_export.Refused) as caught:
                    otlp_export.export("c1", settings=collector.settings(**extra), events=stored())
                self.assertEqual(caught.exception.code, "offline")
        self.assertEqual(collector.requests, [])

    def test_this_machine_is_allowed_by_default(self):
        for endpoint in ("http://127.0.0.1:4318", "http://localhost:4318", "http://[::1]:4318", "https://127.0.0.2"):
            self.assertTrue(
                otlp_export.check({"export_otlp": True, "otlp_adresse": endpoint}).endswith("/v1/traces"), endpoint
            )

    def test_another_machine_needs_an_explicit_permission_and_the_check_does_not_connect(self):
        for endpoint in ("http://203.0.113.5:4318", "http://192.168.1.20:4318", "https://collector.example.org"):
            settings = {"export_otlp": True, "otlp_adresse": endpoint}
            with mock.patch("socket.getaddrinfo", return_value=[(0, 0, 0, "", ("203.0.113.9", 0))]):
                with self.assertRaises(otlp_export.Refused) as caught:
                    otlp_export.check(settings)
                self.assertEqual(caught.exception.code, "remote_not_allowed", endpoint)
                self.assertTrue(otlp_export.check(dict(settings, otlp_distant=True)).startswith(endpoint))

    def test_a_name_is_this_machine_only_if_every_address_it_gives_is(self):
        settings = {"export_otlp": True, "otlp_adresse": "http://collector.test:4318"}
        mixed = [(0, 0, 0, "", ("127.0.0.1", 0)), (0, 0, 0, "", ("203.0.113.9", 0))]
        with mock.patch("socket.getaddrinfo", return_value=mixed), self.assertRaises(otlp_export.Refused):
            otlp_export.check(settings)
        with mock.patch("socket.getaddrinfo", return_value=mixed[:1]):
            self.assertTrue(otlp_export.check(settings))
        with (
            mock.patch("socket.getaddrinfo", side_effect=OSError("no such name")),
            self.assertRaises(otlp_export.Refused),
        ):
            otlp_export.check(settings)


class Body(Base):
    def sent(self, events=None, turn=None, **extra):
        collector = self.collector()
        result = otlp_export.export("c1", turn, collector.settings(**extra), events or stored())
        return collector, result

    def test_the_request_is_otlp_http_json(self):
        collector, result = self.sent()
        (request,) = collector.requests
        self.assertEqual((request["path"], request["type"]), ("/v1/traces", "application/json"))
        (rs,) = collector.bodies()[0]["resourceSpans"]
        names = {a["key"]: a["value"] for a in rs["resource"]["attributes"]}
        self.assertEqual(names["service.name"], {"stringValue": "lutin"})
        (scope,) = rs["scopeSpans"]
        self.assertEqual(scope["scope"]["name"], "lutin.traces")
        self.assertEqual(result, {"spans": len(scope["spans"]), "requests": 1, "turns": 3})

    def test_ids_times_and_parents(self):
        collector, _ = self.sent()
        spans = collector.spans()
        for span in spans:
            self.assertRegex(span["traceId"], r"^[0-9a-f]{32}$")
            self.assertRegex(span["spanId"], r"^[0-9a-f]{16}$")
            self.assertRegex(span["startTimeUnixNano"], r"^\d{19}$")
            self.assertRegex(span["endTimeUnixNano"], r"^\d{19}$")
            self.assertLessEqual(int(span["startTimeUnixNano"]), int(span["endTimeUnixNano"]), span["name"])
            self.assertEqual(span["kind"], 1)
        roots = [s for s in spans if s["name"] == "lutin.turn"]
        self.assertEqual(len(roots), 3)
        self.assertEqual(len({s["traceId"] for s in roots}), 3, "a trace per turn")
        for span in spans:
            if span["name"] != "lutin.turn":
                parent = next(r for r in roots if r["traceId"] == span["traceId"])
                self.assertEqual(span["parentSpanId"], parent["spanId"])
        self.assertEqual(len({s["spanId"] for s in spans}), len(spans), "no span id twice")

    def test_the_status_says_failed_and_the_attributes_say_why(self):
        collector, _ = self.sent()
        roots = [s for s in collector.spans() if s["name"] == "lutin.turn"]
        attributes = [{a["key"]: a["value"] for a in r["attributes"]} for r in roots]
        self.assertEqual([r["status"]["code"] for r in roots], [1, 2, 1])
        self.assertEqual([a["lutin.outcome"]["stringValue"] for a in attributes], ["completed", "failed", "unfinished"])
        self.assertEqual(attributes[1]["lutin.failure.category"], {"stringValue": "provider"})
        self.assertEqual(attributes[0]["lutin.stages"]["stringValue"], "accept,prepare,tool,model,close")

    def test_a_tool_call_is_a_span_with_its_duration(self):
        collector, _ = self.sent()
        tools = [s for s in collector.spans() if s["name"].startswith("lutin.tool.")]
        self.assertEqual([t["name"] for t in tools], ["lutin.tool.lire", "lutin.tool.executer"])
        first = tools[0]
        self.assertEqual(int(first["endTimeUnixNano"]) - int(first["startTimeUnixNano"]), 750_000_000)
        self.assertEqual(tools[1]["status"]["code"], 2, "a call that never completed is an error")

    def test_one_turn_by_its_number(self):
        collector, result = self.sent(turn=2)
        self.assertEqual(result["turns"], 1)
        roots = [s for s in collector.spans() if s["name"] == "lutin.turn"]
        self.assertEqual(len(roots), 1)

    def test_the_same_turn_gives_the_same_ids(self):
        first, _ = self.sent()
        second, _ = self.sent()
        ids = lambda c: sorted((s["traceId"], s["spanId"]) for s in c.spans())  # noqa: E731
        self.assertEqual(ids(first), ids(second))

    def test_many_spans_go_in_several_requests(self):
        with mock.patch.object(otlp_export, "BATCH", 2):
            collector, result = self.sent()
        self.assertGreater(result["requests"], 1)
        self.assertEqual(len(collector.requests), result["requests"])
        self.assertEqual(len(collector.spans()), result["spans"])

    def test_no_header_but_the_content_type_is_added(self):
        collector, _ = self.sent()
        names = {k.lower() for k in collector.requests[0]["headers"]}
        self.assertFalse(names & {"authorization", "cookie", "x-token", "x-api-key"})


class Content(Base):
    TEXT = "The engine answered with an error."

    def everything(self, collector):
        return json.dumps(collector.bodies())

    def test_the_text_is_not_sent_by_default(self):
        collector = self.collector()
        events = stored()
        events.append(
            {
                "type": "texte",
                "seq": 14,
                "time": "2026-12-01T10:00:21.000",
                "level": "content",
                "payload": {"texte": "Secret reply text"},
            }
        )
        otlp_export.export("c1", None, collector.settings(), events)
        body = self.everything(collector)
        for text in (self.TEXT, "Secret reply text", "echo hi"):
            self.assertNotIn(text, body)

    def test_the_text_the_trace_kept_is_sent_only_when_the_content_setting_is_on(self):
        collector = self.collector()
        events = stored()
        events.append(
            {
                "type": "texte",
                "seq": 14,
                "time": "2026-12-01T10:00:21.000",
                "level": "content",
                "payload": {"texte": "Visible reply"},
            }
        )
        otlp_export.export("c1", None, collector.settings(otlp_contenu=True), events)
        body = self.everything(collector)
        self.assertIn("Visible reply", body)
        self.assertIn("echo hi", body, "the arguments the trace kept")

    def test_at_the_metadata_level_there_is_no_text_to_send_even_with_the_content_setting(self):
        collector = self.collector()
        metadata = [e for e in stored() if e["level"] == "metadata"]
        otlp_export.export("c1", None, collector.settings(otlp_contenu=True), metadata)
        self.assertNotIn("chars", self.everything(collector), "lengths are not text attributes")
        texts = [
            a for s in collector.spans() for a in s["attributes"] if a["key"] in ("lutin.text", "lutin.tool.result")
        ]
        self.assertEqual(texts, [])

    def test_a_long_text_is_cut(self):
        collector = self.collector()
        events = [
            {"type": "debut", "seq": 1, "time": "2026-12-01T10:00:00.000", "payload": {}},
            {"type": "texte", "seq": 2, "time": "2026-12-01T10:00:01.000", "payload": {"texte": "x" * 10_000}},
            {"type": "fin", "seq": 3, "time": "2026-12-01T10:00:02.000", "payload": {}},
        ]
        otlp_export.export("c1", None, collector.settings(otlp_contenu=True), events)
        (text,) = [a for s in collector.spans() for a in s["attributes"] if a["key"] == "lutin.text"]
        self.assertEqual(len(text["value"]["stringValue"]), otlp_export.TEXT_MAX)


class Sending(Base):
    def test_a_redirection_is_not_followed(self):
        other = self.collector()
        collector = self.collector(redirect=other.url + "/v1/traces")
        with self.assertRaises(OSError):
            otlp_export.export("c1", None, collector.settings(), stored())
        self.assertEqual(len(collector.requests), 1)
        self.assertEqual(other.requests, [], "the export did not go where the collector sent it")

    def test_an_error_answer_is_reported(self):
        collector = self.collector(status=500)
        with self.assertRaises(OSError):
            otlp_export.export("c1", None, collector.settings(), stored())

    def test_a_collector_that_is_down_is_reported(self):
        collector = self.collector()
        settings = collector.settings()
        collector.close()
        with self.assertRaises(OSError):
            otlp_export.export("c1", None, settings, stored())

    def test_a_system_proxy_is_not_used(self):
        collector = self.collector()
        with mock.patch.dict("os.environ", {"HTTP_PROXY": "http://127.0.0.1:9", "http_proxy": "http://127.0.0.1:9"}):
            otlp_export.export("c1", None, collector.settings(), stored())
        self.assertEqual(len(collector.requests), 1)


class AfterATurn(Base):
    def setUp(self):
        otlp_export._STATE["sending"] = False
        self.addCleanup(lambda: otlp_export._STATE.update(sending=False))

    def wait_for(self, collector, count=1, seconds=10):
        end = time.time() + seconds
        while time.time() < end and len(collector.requests) < count:
            time.sleep(0.05)

    def test_off_nothing_is_sent_no_thread_starts_and_nothing_is_logged(self):
        collector = self.collector()
        with (
            mock.patch.object(otlp_export.threading, "Thread") as thread,
            mock.patch.object(otlp_export, "_log") as log,
        ):
            self.assertFalse(otlp_export.turn_ended("c1", {"otlp_adresse": collector.url}))
        thread.assert_not_called()
        log.assert_not_called()

    def test_a_refused_address_starts_nothing(self):
        with mock.patch.object(otlp_export.threading, "Thread") as thread:
            self.assertFalse(
                otlp_export.turn_ended("c1", {"export_otlp": True, "otlp_adresse": "http://203.0.113.5:4318"})
            )
        thread.assert_not_called()

    def test_one_export_at_a_time(self):
        collector = self.collector()
        otlp_export._STATE["sending"] = True
        with mock.patch.object(otlp_export.threading, "Thread") as thread:
            self.assertFalse(otlp_export.turn_ended("c1", collector.settings()))
        thread.assert_not_called()

    def test_a_turn_that_ends_is_sent_in_the_background(self):
        collector = self.collector()
        conversation = T.appel("POST", "/conversations", {}, attendu=201)["id"]
        T.chat("Hello", conversation, reponses=[[{"content": "Hi."}]])
        traces.flush()
        self.assertTrue(otlp_export.turn_ended(conversation, collector.settings()))
        self.wait_for(collector)
        roots = [s for s in collector.spans() if s["name"] == "lutin.turn"]
        self.assertEqual(len(roots), 1, "the last turn only")

    def test_through_a_real_turn_when_the_setting_is_on_and_only_then(self):
        collector = self.collector()
        conversation = T.appel("POST", "/conversations", {}, attendu=201)["id"]
        T.chat("Hello", conversation, reponses=[[{"content": "Hi."}]])
        time.sleep(0.5)
        self.assertEqual(collector.requests, [], "off by default: not a request")
        T.appel("PATCH", "/settings/tool-safety", {"otlp_export": True, "otlp_endpoint": collector.url})
        self.addCleanup(lambda: T.appel("PATCH", "/settings/tool-safety", {"otlp_export": False, "otlp_endpoint": ""}))
        T.chat("Again", conversation, reponses=[[{"content": "Yes."}]])
        self.wait_for(collector)
        roots = [s for s in collector.spans() if s["name"] == "lutin.turn"]
        self.assertEqual(len(roots), 1)
        attributes = {a["key"]: a["value"] for a in roots[0]["attributes"]}
        self.assertEqual(attributes["lutin.turn"], {"intValue": "2"})
        self.assertNotIn("Yes.", json.dumps(collector.bodies()))


class Route(Base):
    def setUp(self):
        self.conv = T.appel("POST", "/conversations", {}, attendu=201)["id"]
        T.chat("Hello", self.conv, reponses=[[{"content": "Hi."}]])
        traces.flush()
        self.addCleanup(
            lambda: T.appel(
                "PATCH",
                "/settings/tool-safety",
                {"otlp_export": False, "otlp_endpoint": "", "otlp_allow_remote": False},
            )
        )

    def settings(self, **values):
        T.appel("PATCH", "/settings/tool-safety", values)

    def test_the_settings_are_off_by_default_and_for_whoever_configures(self):
        found = T.appel("GET", "/settings")
        self.assertEqual(
            (found["otlp_export"], found["otlp_endpoint"], found["otlp_allow_remote"], found["otlp_content"]),
            (False, "", False, False),
        )
        refused = T.appel("PATCH", "/settings", {"otlp_export": True}, attendu=400)
        self.assertIn("tool-safety", refused["message"])

    def test_the_export_is_refused_while_off(self):
        self.assertEqual(
            T.appel("POST", f"/conversations/{self.conv}/otlp-export", {}, attendu=409)["code"], "otlp_off"
        )

    def test_the_export_goes_to_the_collector(self):
        collector = self.collector()
        self.settings(otlp_export=True, otlp_endpoint=collector.url)
        result = T.appel("POST", f"/conversations/{self.conv}/otlp-export", {})
        self.assertEqual((result["turns"], result["requests"]), (1, 1))
        self.assertEqual(len(collector.requests), 1)

    def test_a_remote_address_is_refused_until_allowed(self):
        self.settings(otlp_export=True, otlp_endpoint="http://203.0.113.5:4318")
        refused = T.appel("POST", f"/conversations/{self.conv}/otlp-export", {}, attendu=409)
        self.assertEqual(refused["code"], "otlp_remote_not_allowed")

    def test_a_collector_that_is_down_is_a_502(self):
        collector = self.collector()
        url = collector.url
        collector.close()
        self.settings(otlp_export=True, otlp_endpoint=url)
        self.assertEqual(
            T.appel("POST", f"/conversations/{self.conv}/otlp-export", {}, attendu=502)["code"], "otlp_unreachable"
        )

    def test_bad_bodies_and_unknown_conversations(self):
        for body in ({"turn": 0}, {"turn": "1"}, {"other": 1}, {"turn": True}):
            self.assertEqual(
                T.appel("POST", f"/conversations/{self.conv}/otlp-export", body, attendu=400)["code"],
                "invalid_request",
                body,
            )
        self.assertEqual(T.appel("POST", "/conversations/nope0000/otlp-export", {}, attendu=404)["code"], "not_found")

    def test_a_replayed_conversation_and_its_export_have_the_same_turns(self):
        collector = self.collector()
        self.settings(otlp_export=True, otlp_endpoint=collector.url)
        T.appel("POST", f"/conversations/{self.conv}/otlp-export", {})
        replayed = replay.build(traces.read(self.conv), self.conv)["turns"]
        roots = [s for s in collector.spans() if s["name"] == "lutin.turn"]
        self.assertEqual(len(roots), len(replayed))


if __name__ == "__main__":
    unittest.main()
