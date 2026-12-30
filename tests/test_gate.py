"""The outbound gate (lutin.gate, ADR 0048): what may leave, what is written, and that nothing else leaves.

A fake provider answers on a loopback port; `locality` is told that this port is on the Internet, on the local network or
a paired machine. It keeps the bytes it receives: « nothing left » is read there, not in the gate's own words."""

import hashlib
import json
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import ClassVar
from unittest import mock

import context  # noqa: F401
from outbound_rules import allowing

from lutin import core as _m  # noqa: E402
from lutin import engines, gate, locality, machines, offline, outbound_log, outbound_policy  # noqa: E402
from lutin.agent.ollama import OllamaEngine  # noqa: E402
from lutin.machines import probing, routing  # noqa: E402
from lutin.openai_engine import OpenAIEngine  # noqa: E402
from lutin.providers import budget

KEY = "sk-ant-" + "a1B2" * 8  # made up, in the shape of a key
FAR, LAN = locality.INTERNET, locality.LOCAL_NETWORK


class Provider(BaseHTTPRequestHandler):
    """Speaks enough of /v1 and of Ollama; keeps every body."""

    received: ClassVar[list] = []
    fail = 0

    def log_message(self, *args):
        pass

    def do_POST(self):
        raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        type(self).received.append((self.path, raw))
        body = json.loads(raw)
        if self.fail:
            self.send_response(self.fail)
            self.end_headers()
            return
        self.send_response(200)
        self.end_headers()
        if self.path.endswith("/embeddings"):
            answer = {"data": [{"index": i, "embedding": [1.0]} for i, _ in enumerate(body["input"])]}
        elif self.path == "/api/embed":
            answer = {"embeddings": [[1.0] for _ in body["input"]]}
        elif self.path == "/api/chat" and not body.get("stream"):
            answer = {"message": {"content": "hi"}, "done": True, "prompt_eval_count": 7, "eval_count": 3}
        elif self.path == "/api/chat":
            for event in ({"message": {"content": "hi"}}, {"done": True, "prompt_eval_count": 7, "eval_count": 3}):
                self.wfile.write(json.dumps(event).encode() + b"\n")
            return
        elif body.get("stream"):
            usage = {"prompt_tokens": 7, "completion_tokens": 3}
            for event in ({"choices": [{"delta": {"content": "hi"}}]}, {"choices": [], "usage": usage}):
                self.wfile.write(b"data: " + json.dumps(event).encode() + b"\n\n")
            self.wfile.write(b"data: [DONE]\n\n")
            return
        else:
            answer = {
                "choices": [{"message": {"content": "hi"}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 7, "completion_tokens": 3},
            }
        self.wfile.write(json.dumps(answer).encode())


class Remote(OpenAIEngine):
    id, name = "gate-remote", "Remote"
    bills = True

    def __init__(self, port):
        self.port = port

    def address(self):
        return f"http://127.0.0.1:{self.port}/v1"

    def price(self, model):
        return {"input": 1.0, "output": 2.0, "cached": 0.1, "tiers": [], "source": "person", "date": ""}


def origin(project="open", **more):
    return gate.Origin(project, gate.CONVERSATION, "abc12345", **more)


BODY = {"model": "big", "messages": [{"role": "user", "content": "hello"}]}


class Base(unittest.TestCase):
    def setUp(self):
        Provider.received, Provider.fail = [], 0
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Provider)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.port = self.server.server_address[1]
        self.engine = Remote(self.port)
        self.place = FAR
        self.offline = False
        budget.put(10.0)
        real = locality.of
        for patch in (
            mock.patch.object(
                locality, "of", lambda address, **k: self.place if str(self.port) in address else real(address, **k)
            ),
            mock.patch.dict(engines.CONTEXT, {"hors_ligne": lambda: self.offline}),
        ):
            patch.start()
            self.addCleanup(patch.stop)

    @property
    def received(self):
        return Provider.received


class WhatMayLeave(Base):
    def every_call(self, engine, project):
        """The three ways to ask a model, each refused or not: the messages of the refusals."""
        said = []
        for call in (
            lambda: gate.chat(engine, dict(BODY), 10, origin(project)),
            lambda: list(self.streamed(engine, project)),
            lambda: gate.embeddings(engine, "e", ["text"], 10, origin(project)),
        ):
            try:
                call()
            except gate.Refused as error:
                said.append(error)
        return said

    def streamed(self, engine, project):
        with gate.chat_stream(engine, dict(BODY, stream=True), 10, origin(project)) as stream:
            yield from stream

    def test_nothing_leaves_by_default(self):
        folder = allowing(self)
        for self.place in (FAR, LAN):
            for project in ("mine", "", None):
                with self.subTest(place=self.place, project=project):
                    said = self.every_call(self.engine, project)
                    self.assertEqual(
                        [(e.rule, e.place, e.project) for e in said], [(gate.POLICY, self.place, project)] * 3
                    )
        self.assertEqual(self.received, [])
        self.assertEqual(list(folder.iterdir()), [], "nothing was sent: nothing in the log")

    def test_a_project_opens_a_place_for_itself_only(self):
        allowing(self, "open", internet=True)
        self.assertEqual(self.every_call(self.engine, "open"), [])
        self.assertEqual(len(self.received), 3)
        for other in ("mine", "", None):
            self.assertEqual(len(self.every_call(self.engine, other)), 3, other)
        self.place = LAN
        self.assertEqual(len(self.every_call(self.engine, "open")), 3, "the Internet does not open the local network")
        self.assertEqual(len(self.received), 3)

    def test_an_engine_here_is_called_as_it_is_and_leaves_no_trace(self):
        folder = allowing(self)
        self.place = locality.THIS_MACHINE
        body = {"model": "m", "messages": [{"role": "user", "content": "my key is " + KEY}]}
        gate.chat(self.engine, body, 10, origin(None))
        self.assertIn(KEY.encode(), self.received[0][1], "a model of this machine gets the text as it is")
        self.assertEqual(list(folder.iterdir()), [])

    def test_the_strict_offline_mode_wins_over_every_permission(self):
        allowing(self, "open", internet=True, local_network=True)
        self.offline = True
        with mock.patch.object(offline, "allowed_hosts", set):
            for self.place in (FAR, LAN):
                self.assertEqual([e.rule for e in self.every_call(self.engine, "open")], [gate.OFFLINE] * 3, self.place)
        self.assertEqual(self.received, [])
        # the services the person set (OLLAMA_URL) answer on the local network, if the project allows it; never farther
        with mock.patch.object(offline, "allowed_hosts", lambda: {"127.0.0.1"}):
            self.place = FAR
            self.assertEqual([e.rule for e in self.every_call(self.engine, "open")], [gate.OFFLINE] * 3)
            self.place = LAN
            self.assertEqual([e.rule for e in self.every_call(self.engine, "mine")], [gate.POLICY] * 3)
            self.assertEqual(self.received, [])
            self.assertEqual(self.every_call(self.engine, "open"), [])

    def test_in_strict_mode_the_name_server_is_not_asked(self):
        class Named(Remote):
            def address(self):
                return "https://api.example.com/v1"

        self.offline = True
        with mock.patch.object(locality, "_resolve", side_effect=AssertionError("a question left the machine")):
            self.assertEqual(gate.refused(Named(1), "open").rule, gate.OFFLINE)

    def test_the_refusal_says_where_and_how_to_allow(self):
        allowing(self)
        self.assertIn("Projets › un projet › Permissions", str(gate.refused(self.engine, "mine")))
        self.assertIn("aucun projet", str(gate.refused(self.engine, "")))
        self.assertIn("127.0.0.1", str(gate.refused(self.engine, None)))

    def test_ollama_somewhere_else_is_somewhere_else(self):
        allowing(self)
        with mock.patch.object(_m, "OLLAMA", f"http://127.0.0.1:{self.port}"):
            self.assertEqual(len(self.every_call(OllamaEngine(), "mine")), 3)
        self.assertEqual(self.received, [])

    def test_the_bench_client_of_ollama_goes_through_the_gate_too(self):
        from lutin.ollama_client import Ollama, OllamaError

        allowing(self)
        with self.assertRaisesRegex(OllamaError, "aucun projet"):
            Ollama(f"http://127.0.0.1:{self.port}").json("/api/chat", dict(BODY))
        self.assertEqual(self.received, [])
        allowing(self, "", internet=True)
        Ollama(f"http://127.0.0.1:{self.port}").json("/api/chat", dict(BODY, stream=False))
        self.assertEqual(len(self.received), 1)


class TheLog(Base):
    def setUp(self):
        super().setUp()
        self.folder = allowing(self, "open", internet=True)

    def only(self):
        (entry,) = [e for e in outbound_log.entries() if e["kind"] == outbound_log.MODEL]
        return entry

    def test_the_fingerprint_is_the_one_of_the_bytes_received(self):
        ollama = OllamaEngine()
        with mock.patch.object(_m, "OLLAMA", f"http://127.0.0.1:{self.port}"):
            for engine in (self.engine, ollama):
                gate.chat(engine, dict(BODY, stream=False), 10, origin())
                with gate.chat_stream(engine, dict(BODY, stream=True), 10, origin()) as stream:
                    list(stream)
                gate.embeddings(engine, "e", ["text"], 10, origin())
        sent = sorted((hashlib.sha256(raw).hexdigest(), len(raw)) for _path, raw in self.received)
        self.assertEqual(sorted((e["sha256"], e["bytes"]) for e in outbound_log.entries()), sent)
        self.assertEqual(len(sent), 6)

    def test_one_entry_says_who_where_why_and_how_it_ended(self):
        told = []
        gate.chat(self.engine, dict(BODY), 10, origin(on_send=told.append))
        entry = self.only()
        expected = {
            "project": "open",
            "conversation": "abc12345",
            "purpose": gate.CONVERSATION,
            "service": "Remote",
            "model": "big",
            "place": FAR,
            "host": "127.0.0.1",
            "consent": "project",
            "masked": 0,
            "status": outbound_log.DONE,
            "tokens_in": 7,
            "tokens_out": 3,
            "text": True,
        }
        self.assertEqual({key: entry[key] for key in expected}, expected)
        self.assertEqual(
            told, [{"id": entry["id"], "place": FAR, "service": "Remote", "model": "big", "host": "127.0.0.1"}]
        )
        self.assertIn("hello", outbound_log.payload(entry["id"]))

    def test_a_secret_never_leaves_nor_stays_in_the_log(self):
        body = {
            "model": "big",
            "messages": [
                {"role": "user", "content": "my key is " + KEY},
                {"role": "assistant", "tool_calls": [{"function": {"name": "t", "arguments": {"k": KEY}}}]},
                {"role": "tool", "content": "read: " + KEY},
            ],
        }
        gate.chat(self.engine, body, 10, origin())
        self.assertNotIn(KEY.encode(), self.received[0][1])
        self.assertEqual(self.only()["masked"], 3)
        self.assertNotIn(KEY, outbound_log.payload(self.only()["id"]))
        self.assertIn(KEY, body["messages"][0]["content"], "the conversation itself is not changed")

    def test_a_picture_leaves_whole_and_is_kept_as_its_fingerprint(self):
        picture = "iVBOR" + "A" * 4000
        gate.chat(
            self.engine,
            {"model": "m", "messages": [{"role": "user", "content": "?", "images": [picture]}]},
            10,
            origin(),
        )
        self.assertIn(picture.encode(), self.received[0][1])
        self.assertNotIn("AAAA", outbound_log.payload(self.only()["id"]))

    def test_each_way_to_end(self):
        def stream():
            return gate.chat_stream(self.engine, dict(BODY, stream=True), 10, origin())

        with stream() as events:
            next(iter(events))  # the person stops
        self.assertEqual(self.only()["status"], outbound_log.STOPPED)
        outbound_log.clear()
        Provider.fail = 500
        for call in (stream, lambda: gate.chat(self.engine, dict(BODY), 10, origin())):
            with self.assertRaises(OSError):
                call()
        self.assertEqual([e["status"] for e in outbound_log.entries()], [outbound_log.FAILED] * 2)

    def test_what_cannot_be_logged_is_not_sent(self):
        full = mock.patch.object(outbound_log, "_append", side_effect=OSError("disk full"))
        with full, self.assertRaises(gate.Refused) as caught:
            gate.chat(self.engine, dict(BODY), 10, origin())
        self.assertEqual((caught.exception.rule, self.received), (gate.LOG, []))

    def test_the_line_is_there_before_the_answer(self):
        seen = []
        real = Remote.chat

        def slow(engine, body, timeout):
            seen.append(self.only()["status"])
            return real(engine, body, timeout)

        with mock.patch.object(Remote, "chat", slow):
            gate.chat(self.engine, dict(BODY), 10, origin())
        self.assertEqual(seen, [outbound_log.UNFINISHED])

    def test_the_stop_button_reaches_the_connection(self):
        with gate.chat_stream(self.engine, dict(BODY, stream=True), 10, origin()) as stream:
            self.assertIsNotNone(stream.reponse)


class ThePairedMachine(Base):
    """The routing chooses between the machine and the engine here; the gate sees both."""

    def setUp(self):
        super().setUp()
        self.machine = {"id": "m1", "nom": "Office", "adresse": "http://192.168.1.9:8777", "jeton": "t"}
        self.asked = []
        self.state = "operationnel"
        for patch in (
            mock.patch.object(probing, "probe", lambda *a, **k: {"etat": self.state}),
            mock.patch.object(machines.client, "request", self.answer),
        ):
            patch.start()
            self.addCleanup(patch.stop)
        self.routed = routing.Routing(self.engine, self.machine)

    def answer(self, machine, path, body, **_):
        self.asked.append(body)
        reply = json.dumps({"message": {"content": "hi"}, "done": True, "eval_count": 2}).encode()
        return _Reply(reply)

    def test_no_project_has_to_allow_it_and_the_send_is_logged(self):
        allowing(self)
        body = {"model": "m", "messages": [{"role": "user", "content": KEY}]}
        gate.chat(self.routed, body, 10, origin("mine"))
        self.assertEqual(self.asked[0]["corps"]["messages"][0]["content"], KEY, "its tools may need it")
        (entry,) = outbound_log.entries()
        self.assertEqual(
            (entry["place"], entry["service"], entry["consent"], entry["status"], entry["project"]),
            (locality.PAIRED_MACHINE, "Office", "paired", outbound_log.DONE, "mine"),
        )

    def test_the_engine_here_answers_in_its_place_only_if_it_may(self):
        # the machine is off and the engine « here » answers on the Internet: a silent fallback would leak
        self.state = "eteint"
        allowing(self)
        with mock.patch.object(Remote, "models", lambda self: {"installes": ["big"]}):
            for method in (gate.chat, gate.chat_stream):
                with self.assertRaises(gate.Refused):
                    method(self.routed, dict(BODY), 10, origin("mine"))
        self.assertEqual((self.received, self.asked), ([], []))

    def test_a_machine_on_the_internet_is_not_reached_in_strict_mode(self):
        allowing(self)
        self.offline = True
        self.machine["adresse"] = "http://203.0.113.7:8777"
        with self.assertRaises(gate.Refused):
            gate.chat(self.routed, dict(BODY), 10, origin("mine"))
        self.assertEqual(self.asked, [])


class _Reply:
    def __init__(self, raw):
        self.raw = raw

    def read(self, *_):
        return self.raw

    def close(self):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False


class ThePolicyFile(unittest.TestCase):
    def setUp(self):
        self.data = Path(tempfile.mkdtemp(prefix="lutin-policy-"))
        patch = mock.patch.object(_m, "DATA", self.data)
        patch.start()
        self.addCleanup(patch.stop)

    def test_written_read_and_forgotten(self):
        self.assertEqual(outbound_policy.get("p")["internet"], False)
        outbound_policy.put("p", local_network=False, internet=True)
        self.assertTrue(outbound_policy.allows("p", FAR))
        self.assertFalse(outbound_policy.allows("p", LAN))
        self.assertFalse(outbound_policy.allows("q", FAR))
        outbound_policy.forget("p")
        self.assertFalse(outbound_policy.allows("p", FAR))

    def test_a_damaged_file_opens_nothing(self):
        for text in ("{", "[]", '{"p": 1}', '{"p": {"internet": "true", "local_network": 1}}'):
            (self.data / outbound_policy.FILE).write_text(text, encoding="utf-8")
            with self.subTest(text):
                self.assertFalse(outbound_policy.allows("p", FAR) or outbound_policy.allows("p", LAN))

    def test_a_value_that_is_not_yes_or_no_is_refused(self):
        with self.assertRaises(ValueError):
            outbound_policy.put("p", local_network=1, internet=True)

    def test_the_strictest_of_several_projects(self):
        outbound_policy.put("both", local_network=True, internet=True)
        outbound_policy.put("far", local_network=False, internet=True)
        self.assertEqual(outbound_policy.strictest(["both", "far"]), "far")
        self.assertEqual(outbound_policy.strictest(["both", "closed", "far"]), "closed")


if __name__ == "__main__":
    unittest.main()
