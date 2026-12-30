"""The ASGI server (ADR 0054): the same answers as the server of 2.x, one door in front of every handler, a body always read,
streams that stream, and a caller that leaves stops the generation within a second.

The other server tests (`test_server_routes`, `test_api_v1*`, `test_openai_endpoint`, `test_machines`…) also run on it, since
`serving.LutinServer` chooses it; `LUTIN_OLD_SERVER=1` runs them on the old one."""

import http.client
import json
import os
import re
import socket
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

import context

os.environ.setdefault("LUTIN_DONNEES", tempfile.mkdtemp(prefix="lutin-asgi-"))
os.environ.setdefault("LUTIN_MEMOIRE", tempfile.mkdtemp(prefix="lutin-asgi-memoire-"))

from lutin import agent, api_v1, cut_calls, engines, machines, openai_endpoint, serving  # noqa: E402
from lutin import core as A  # noqa: E402
from lutin import security as S  # noqa: E402
from lutin.asgi import app as asgi_app  # noqa: E402
from lutin.asgi import server as asgi_server  # noqa: E402
from lutin.server import admission  # noqa: E402

FOREIGN = {"X-Forwarded-For": "192.168.1.9"}  # the page is seen as another device
WITHIN_A_SECOND = 1.0


def start(server_class, handler=None):
    server = server_class(("127.0.0.1", 0), handler or A.Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def stop(server):
    server.shutdown()
    server.server_close()


def ask(port, method, path, headers=None, body=None, host=None):
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=20)
    sent = {"Host": host or f"127.0.0.1:{port}", **(headers or {})}
    try:
        connection.request(method, path, body=body, headers=sent)
        answer = connection.getresponse()
        return answer.status, {k.lower(): v for k, v in answer.getheaders()}, answer.read()
    finally:
        connection.close()


def raw(port, data, timeout=10):
    """Everything the server says to `data` until it closes the connection."""
    with socket.create_connection(("127.0.0.1", port), timeout=timeout) as s:
        s.sendall(data)
        said = b""
        while True:
            piece = s.recv(65536)
            if not piece:
                return said
            said += piece


def wait_for(condition, seconds=10):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if condition():
            return True
        time.sleep(0.01)
    return False


class Level(unittest.TestCase):
    """At the network level, with one paired device and the page token."""

    level = S.RESEAU

    @classmethod
    def setUpClass(cls):
        for patch in (
            mock.patch.object(A, "SECURITY", S.Security(niveau=cls.level)),
            mock.patch.object(A, "DEVICES", S.Devices()),
            mock.patch.object(A, "PIN_LIMITER", S.RateLimiter(10_000, 60)),
        ):
            patch.start()
            cls.addClassCleanup(patch.stop)
        cookie = "{}={}".format(S.NAME_COOKIE, A.DEVICES.appairer(A.DEVICES.nouveau_pin(write=True), "browser"))
        cls.owner = {"Cookie": cookie, "X-Token": A.TOKEN}


class SameAnswers(Level):
    """Asked the same thing, both servers say the same thing."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.old, cls.new = start(serving.OldServer), start(asgi_server.AsgiServer)
        cls.addClassCleanup(stop, cls.old)
        cls.addClassCleanup(stop, cls.new)

    def both(self, method, path, headers=None, body=None, host=None):
        answers = []
        for server in (self.old, self.new):
            port = server.server_address[1]
            status, got, text = ask(port, method, path, headers, body, host)
            for name in ("date", "connection"):  # an open connection is what the new one adds
                got.pop(name, None)
            answers.append((status, got, text.replace(b"127.0.0.1:%d" % port, b"HERE")))
        self.assertEqual(answers[0], answers[1], (method, path))
        return answers[1]

    def test_every_family_of_addresses(self):
        owner = self.owner
        cookie = {"Cookie": owner["Cookie"]}
        asked = [
            *[("GET", p, h) for p in ("/", "/index.html", "/app/", "/app/index.html") for h in ({}, owner)],
            *[
                ("GET", p, h)
                for p in (
                    "/app/diagram.html", "/app/assets/none.js", "/app/none", "/image/none.png", "/piece/none?nom=a",
                    "/fichier/01234567/x", "/fichier/x", "/api/conversation?id=01234567", "/api/none", "/none", "/v1/models",
                    "/api/noeud/etat", "/api/noeud/relais/api/conversation?id=01234567", "/api/v1/none", "//api/v1/status",
                )
                for h in ({}, cookie, owner)
            ],
            *[
                ("GET", p, {})
                for p in ("/manifest.webmanifest", "/service-worker.js", "/icone.svg", "/logo.svg", "/icone-192.png")
            ],
            *[
                (m, p, h)
                for m in ("POST", "PATCH", "PUT", "DELETE", "OPTIONS", "HEAD", "BREW")
                for p in ("/", "/api/chat", "/api/none", "/api/v1/projects/x/none", "/api/v1/status", "/api/noeud/chat")
                for h in ({}, owner)
            ],
            *[("POST", p, owner) for p in ("/api/noeud/partage", "/api/noeud/maj", "/api/noeud/relais/api/chat")],
        ]  # fmt: skip
        for method, path, headers in asked:
            with self.subTest(method=method, path=path, session="Cookie" in headers):
                self.both(method, path, headers)
        self.assertGreater(len(asked), 130)

    def test_a_name_that_is_not_lutins_and_another_site_are_refused_everywhere(self):
        for path in ("/", "/api/v1/status", "/v1/models", "/api/none", "/image/x"):
            self.assertEqual(self.both("GET", path, self.owner, host="evil.example")[0], 403, path)
        for path in ("/api/v1/conversations", "/v1/chat/completions", "/api/appairer", "/none"):
            headers = {**self.owner, "Origin": "http://evil.example"}
            self.assertEqual(self.both("POST", path, headers, b"{}")[0], 403, path)

    def test_bodies(self):
        for path in ("/api/v1/conversations", "/api/appairer", "/api/noeud/appairer", "/api/none"):
            for body in (b"{not json", b"[1]", b'{"pin": "000000"}', b"a" * 2_100_000):  # 413, unknown address or not
                with self.subTest(path=path, body=body[:20]):
                    self.both("POST", path, self.owner, body)

    def test_a_long_page_is_compressed_the_same_way(self):
        _status, headers, _text = self.both("GET", "/", {**self.owner, "Accept-Encoding": "gzip"})
        self.assertEqual(headers["content-encoding"], "gzip")

    def test_the_settings_and_the_status_of_the_api(self):
        for path in ("/api/v1/access", "/api/v1/conversations", "/api/v1/projects"):
            self.assertEqual(self.both("GET", path, self.owner)[0], 200, path)


class Door(Level):
    """`admission.decide`, applied by the middleware: nothing reaches a handler without it."""

    def setUp(self):
        self.reached = reached = []

        class Spy(A.Handler):
            def _answer(self, method, admitted):
                reached.append((method, self.path))
                self._send(200, {"reached": True})

        self.server = start(asgi_server.AsgiServer, Spy)
        self.addCleanup(stop, self.server)
        self.port = self.server.server_address[1]

    def test_every_address_asks_the_right_it_declares(self):
        samples = {
            admission.PAGE: ("/", "/app/"),
            admission.SESSION: (
                "/app/assets/a.js",
                "/app/diagram.html",
                "/image/a",
                "/piece/a",
                "/fichier/a/b",
                "/open/01234567?path=a",
            ),
            admission.NODE: ("/api/noeud/etat", "/api/noeud/chat", "/api/noeud/partage", "/api/noeud/maj"),
            admission.LEAD: ("/api/noeud/relais/api/chat",),
            admission.ENDPOINT: ("/v1/models", "/v1/chat/completions"),
            admission.PUBLIC: (
                "/api/appairer",
                "/api/noeud/appairer",
                "/logo.svg",
                "/icone-512.png",
                "/shown/" + "k" * 24 + "/a.html",
            ),
        }
        self.assertEqual(set(samples), set(admission.RIGHTS))
        seen = set()
        for right, paths in samples.items():
            for path in paths:
                found = [a for a in admission.ADDRESSES if a.pattern.match(path)]
                self.assertTrue(found and all(a.right == right for a in found), path)
                seen.update(found)
                method = found[0].method
                status, _h, _t = ask(self.port, method, path, FOREIGN, b"{}" if method == "POST" else None)
                if right == admission.PUBLIC:
                    self.assertEqual((status, self.reached.pop()), (200, (method, path)))
                elif right == admission.PAGE:
                    self.assertEqual((status, self.reached), (200, []), "the sign-in page, never the handler")
                elif right == admission.ENDPOINT:
                    self.assertEqual((status, self.reached), (404, []), "off: it does not exist")
                else:
                    self.assertEqual((status, self.reached), (401, []), path)
        self.assertEqual([a for a in admission.ADDRESSES if a not in seen and a.right != admission.PUBLIC
                          and a.right != admission.ENDPOINT and a.right != admission.LEAD and "app" not in a.pattern.pattern], [])  # fmt: skip

    def test_an_address_nobody_declared_never_reaches_a_handler_even_for_the_owner(self):
        for method in ("GET", "POST", "PATCH", "PUT", "DELETE", "OPTIONS"):
            for path in ("/secret", "/api/secret", "/api/chat", "/api/v1/secret"):
                status, _h, _t = ask(self.port, method, path, self.owner)
                self.assertIn(status, (404, 405), (method, path))
        self.assertEqual(self.reached, [])

    def test_a_right_nobody_checks_is_refused_when_the_table_is_written(self):
        with self.assertRaises(AssertionError):
            admission._address("GET", r"/x", "anyone")

    def test_every_route_of_the_api_refuses_before_its_body_is_kept(self):
        kept = []
        real = asgi_app.adapted(self.server.RequestHandlerClass).read_ahead

        async def read_ahead(exchange, limit):
            kept.append(exchange.path)
            await real(exchange, limit)

        with mock.patch.object(asgi_app.adapted(self.server.RequestHandlerClass), "read_ahead", read_ahead):
            for route in api_v1.ROUTES:
                if route.right == api_v1.PUBLIC or route.method not in api_v1.WITH_BODY:
                    continue
                path = api_v1.PREFIX + re.sub(r"\{\w+\}", "x", route.template)
                status, _h, _t = ask(self.port, route.method, path, FOREIGN, b"a" * 5000)
                self.assertEqual(status, 401, path)
        self.assertEqual((kept, self.reached), ([], []))

    def test_the_handlers_cannot_be_reached_around_the_middleware(self):
        import asyncio

        async def nothing(*_):
            raise AssertionError("nothing is read or sent")

        with self.assertRaises(KeyError):
            asyncio.run(asgi_app.handlers({"type": "http"}, nothing, nothing))


class LocalOnly(Level):
    level = S.LOCAL

    def test_a_forwarded_address_is_not_believed(self):
        """uvicorn would take the caller for the address a header names; only the connection says who calls."""
        seen = []

        class Spy(A.Handler):
            def _answer(self, method, admitted):
                seen.append(self.client_address[0])
                self._send(200, {})

        server = start(asgi_server.AsgiServer, Spy)
        self.addCleanup(stop, server)
        ask(server.server_address[1], "GET", "/logo.svg", {"X-Forwarded-For": "8.8.8.8", "X-Forwarded-Proto": "https"})
        self.assertEqual(seen, ["127.0.0.1"])


class Connection(Level):
    """What happens on the wire."""

    def setUp(self):
        self.server = start(asgi_server.AsgiServer)
        self.addCleanup(stop, self.server)
        self.port = self.server.server_address[1]
        self.head = f"Host: 127.0.0.1:{self.port}\r\nCookie: {self.owner['Cookie']}\r\nX-Token: {A.TOKEN}\r\n"

    def test_a_connection_serves_several_requests(self):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        for path in ("/logo.svg", "/api/none", "/api/v1/none", "/logo.svg"):
            connection.request("GET", path, headers={"Host": f"127.0.0.1:{self.port}"})
            answer = connection.getresponse()
            answer.read()
            first = connection.sock if path == "/logo.svg" else first  # noqa: F821
            self.assertIs(connection.sock, first, "the same connection")
        connection.close()

    def test_a_refusal_reads_the_body_first_and_the_connection_goes_on(self):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=20)
        for path in ("/api/v1/conversations", "/api/none", "/v1/chat/completions", "/api/noeud/chat", "/none"):
            connection.request(
                "POST", path, body=b"a" * 3_000_000, headers={"Host": f"127.0.0.1:{self.port}", **FOREIGN}
            )
            answer = connection.getresponse()
            answer.read()
            self.assertIn(answer.status, (401, 404), path)
        connection.close()

    def test_a_body_that_comes_in_chunks_is_read_like_another(self):
        def chunked(path, *pieces):
            sent = b"".join(b"%x\r\n%s\r\n" % (len(p), p) for p in pieces) + b"0\r\n\r\n"
            head = f"POST {path} HTTP/1.1\r\n{self.head}Transfer-Encoding: chunked\r\nConnection: close\r\n\r\n"
            return raw(self.port, head.encode() + sent)

        said = chunked("/api/v1/conversations", b'{"tempo', b'rary": true}')
        self.assertTrue(said.startswith(b"HTTP/1.1 20"), said[:300])
        said = chunked("/api/v1/conversations", *[b"a" * 60_000] * 40)
        self.assertTrue(said.startswith(b"HTTP/1.1 413"), said[:300])
        self.assertIn(b"too_large", said)

    def test_what_is_not_http_is_refused_in_the_shape_of_the_api(self):
        said = raw(self.port, f"POST /api/v1/conversations HTTP/1.1\r\n{self.head}Content-Length: abc\r\n\r\n".encode())
        self.assertTrue(said.startswith(b"HTTP/1.1 413"), said[:200])
        self.assertEqual(json.loads(said.split(b"\r\n\r\n")[1])["error"]["code"], "too_large")
        said = raw(self.port, b"\x16\x03\x01 hello\r\n\r\n")
        self.assertTrue(said.startswith(b"HTTP/1.1 400"), said[:200])
        self.assertIn("erreur", json.loads(said.split(b"\r\n\r\n")[1]))

    def test_a_connection_that_sends_nothing_or_trickles_its_header_is_closed(self):
        with mock.patch.object(asgi_server, "HEAD_TIMEOUT", 0.6):
            for opening in (b"", b"GET / HT"):
                started = time.monotonic()
                with socket.create_connection(("127.0.0.1", self.port), timeout=10) as s:
                    s.sendall(opening)
                    try:
                        for _ in range(8):
                            time.sleep(0.2)
                            s.sendall(b"T")
                        said = s.recv(100)
                    except OSError:
                        said = b""
                self.assertEqual(said, b"")
                self.assertLess(time.monotonic() - started, 5)

    def test_a_body_that_never_ends_does_not_wait_for_ever(self):
        with mock.patch.object(A.Handler, "timeout", 0.5):
            started = time.monotonic()
            head = f"POST /api/v1/conversations HTTP/1.1\r\n{self.head}Content-Length: 1000\r\n\r\n"
            with self.assertRaises((OSError, AssertionError)):
                said = raw(self.port, head.encode() + b"{", timeout=5)
                self.assertFalse(said.startswith(b"HTTP/1.1 2"), said)
                raise OSError("closed, as it should")
            self.assertLess(time.monotonic() - started, 4.5)

    def test_a_second_server_cannot_take_the_same_port_on_windows(self):
        if os.name != "nt":
            self.skipTest("the option is Windows's")
        with self.assertRaises(OSError):
            asgi_server.AsgiServer(("127.0.0.1", self.port), A.Handler)

    def test_a_port_that_asyncio_closed_is_opened_again(self):
        """Windows before Python 3.14: a caller that hangs up too early makes asyncio give up listening."""
        said = []
        self.assertTrue(wait_for(lambda: getattr(self.server._server, "servers", None)))
        loop = self.server._server.servers[0].get_loop()

        def fail():
            if os.name == "nt":
                self.server.socket.close()  # as asyncio does there, behind the back of its own server
            else:
                self.server._server.servers[0].close()  # elsewhere the loop must forget the port before it is closed
            self.server._loop_failure(loop, {"message": "Accept failed on a socket", "exception": OSError(64, "gone")})

        with mock.patch.object(A, "log_event", said.append):
            loop.call_soon_threadsafe(fail)
            self.assertTrue(wait_for(lambda: len(self.server._server.servers) == 2))
        self.assertEqual(ask(self.port, "GET", "/logo.svg")[0], 200)
        self.assertIn("rouvert", said[0])

    def test_a_failure_of_a_handler_is_an_answer_and_is_logged(self):
        said = []
        with (
            mock.patch.object(A.Handler, "_pwa_static", side_effect=RuntimeError("boom")),
            mock.patch.object(A, "log_event", said.append),
        ):
            status, _h, text = ask(self.port, "GET", "/logo.svg")
        self.assertEqual(status, 500)
        self.assertIn("boom", json.loads(text)["erreur"])
        self.assertIn("boom", said[0])


class FakeOllama(BaseHTTPRequestHandler):
    """An engine that never ends its answer, and notes when its caller hangs up."""

    mode = "stream"  # stream: two tokens then silence; loading: not even a header; endless: tokens without end
    asked = threading.Event()
    hung_up: list = []  # noqa: RUF012  (moments)

    def log_message(self, *a):
        pass

    def do_GET(self):
        body = json.dumps({"models": [{"name": "tiny:1b", "size": 1}]}).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        cls = type(self)
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if self.path != "/api/chat":
            return self.do_GET()
        token = json.dumps({"message": {"role": "assistant", "content": "a"}, "done": False}).encode() + b"\n"
        if cls.mode != "loading" and body.get("stream"):
            self.send_response(200)
            self.end_headers()
            self.wfile.write(token + token)
        cls.asked.set()
        self.connection.settimeout(0.05 if cls.mode == "endless" else 15)
        while True:
            try:
                if not self.connection.recv(1):
                    break
            except TimeoutError:
                if cls.mode != "endless":
                    return None
                try:
                    self.wfile.write(token)
                except OSError:
                    break
            except OSError:
                break
        cls.hung_up.append(time.monotonic())
        return None


class CallerLeaves(Level):
    level = S.LOCAL

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.ollama = ThreadingHTTPServer(("127.0.0.1", 0), FakeOllama)
        threading.Thread(target=cls.ollama.serve_forever, daemon=True).start()
        cls.addClassCleanup(stop, cls.ollama)
        cls.server = start(asgi_server.AsgiServer)
        cls.addClassCleanup(stop, cls.server)
        cls.port = cls.server.server_address[1]
        tokens = openai_endpoint.Tokens(Path(tempfile.mkdtemp(prefix="lutin-tokens-")) / "api_tokens.json")
        settings = {**A.settings(), "modele": "tiny:1b", "num_ctx": 4096, "moteur": engines.OLLAMA, "machine": ""}
        for patch in (
            mock.patch.object(A, "OLLAMA", "http://127.0.0.1:%d" % cls.ollama.server_address[1]),
            mock.patch.object(A, "API_TOKENS", tokens),
            mock.patch.object(A, "settings", lambda: dict(settings)),
            mock.patch.object(agent, "current_engine", lambda r=None: engines.by_id(engines.OLLAMA)),
        ):
            patch.start()
            cls.addClassCleanup(patch.stop)
        machines.node_enable(True)
        cls.addClassCleanup(machines.node_enable, False)
        cls.node = machines.node_exchange(machines.node_new_code()["code"], "Mini PC")["jeton"]
        body = {"enabled": True, "understood": True}
        status, _h, text = ask(cls.port, "PATCH", "/api/v1/openai-endpoint", {"X-Token": A.TOKEN}, json.dumps(body))
        assert status == 200, text

    def leave(self, mode, path, headers, body, wait_for_text):
        """Ask, wait until the engine works, hang up; seconds until the engine saw its own caller hang up."""
        FakeOllama.mode = mode
        FakeOllama.asked.clear()
        FakeOllama.hung_up.clear()
        with socket.create_connection(("127.0.0.1", self.port), timeout=10) as s:
            payload = json.dumps(body).encode()
            head = [f"POST {path} HTTP/1.1", f"Host: 127.0.0.1:{self.port}", f"Content-Length: {len(payload)}"]
            head += [f"{k}: {v}" for k, v in headers.items()]
            s.sendall("\r\n".join(head).encode() + b"\r\n\r\n" + payload)
            self.assertTrue(FakeOllama.asked.wait(10), "the engine was asked")
            said = b""
            while wait_for_text and wait_for_text not in said:
                said += s.recv(65536)
            time.sleep(0.1)
            left = time.monotonic()
        self.assertTrue(wait_for(lambda: FakeOllama.hung_up, 10), "the engine still works for no one")
        return FakeOllama.hung_up[0] - left

    def test_the_openai_endpoint(self):
        body = {"model": "tiny:1b", "messages": [{"role": "user", "content": "Salut"}]}
        for mode, stream, text in (
            ("stream", True, b"data: "),  # the model thinks between two tokens: nothing is written, nothing fails
            ("endless", True, b"data: "),
            ("loading", True, None),
            ("loading", False, None),
        ):
            with self.subTest(mode=mode, stream=stream):
                took = self.leave(mode, "/v1/chat/completions", {"X-Token": A.TOKEN}, dict(body, stream=stream), text)
                self.assertLess(took, WITHIN_A_SECOND)

    def test_a_paired_machine(self):
        for mode, stream, text in (
            ("stream", True, b'"content"'),
            ("loading", True, b"200 OK"),
            ("loading", False, None),
        ):
            with self.subTest(mode=mode, stream=stream):
                corps = {"model": "tiny:1b", "messages": [{"role": "user", "content": "Salut"}], "stream": stream}
                took = self.leave(mode, "/api/noeud/chat", {"X-Noeud": self.node}, {"corps": corps}, text)
                self.assertLess(took, WITHIN_A_SECOND)
                self.assertTrue(wait_for(lambda: A.Handler.NOEUD_ACTIFS["n"] == 0), "its place is given back")

    def test_a_page_that_leaves_does_not_stop_its_conversation_and_stop_does_within_a_second(self):
        """A closed or reloaded page finds its answer again (`events?since=`): only « Stop » ends the turn."""
        FakeOllama.mode = "endless"
        FakeOllama.hung_up.clear()
        token = {"X-Token": A.TOKEN}
        status, _h, text = ask(self.port, "POST", "/api/v1/conversations", token, b"{}")
        self.assertIn(status, (200, 201), text)
        identifier = json.loads(text)["id"]
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=20)
        path = f"/api/v1/conversations/{identifier}/turns"
        connection.request(
            "POST", path, json.dumps({"message": "Bonjour"}), {"Host": f"127.0.0.1:{self.port}", **token}
        )
        answer = connection.getresponse()
        said = []
        while not said or b'"text"' not in said[-1]:
            said.append(answer.readline())
            self.assertTrue(said[-1], f"the stream ended without a word of the model: {said}")
        answer.close()
        connection.close()
        time.sleep(1.2)
        self.assertIn(identifier, A.ACTIVE_TURNS, "the turn goes on without its page")
        self.assertEqual(FakeOllama.hung_up, [])
        stopped = time.monotonic()
        self.assertEqual(ask(self.port, "POST", f"/api/v1/conversations/{identifier}/stop", token, b"{}")[0], 200)
        self.assertTrue(wait_for(lambda: FakeOllama.hung_up, 10))
        self.assertLess(FakeOllama.hung_up[0] - stopped, WITHIN_A_SECOND)
        self.assertTrue(wait_for(lambda: identifier not in A.ACTIVE_TURNS))


class Streams(Level):
    level = S.LOCAL

    def serve(self, work):
        class Streaming(A.Handler):
            def _pwa_static(self, path):
                work(self)

        server = start(asgi_server.AsgiServer, Streaming)
        self.addCleanup(server.server_close)
        return server

    @staticmethod
    def begin(handler):
        handler.send_response(200)
        handler.send_header("Content-Type", "application/x-ndjson")
        handler.end_headers()

    def test_each_line_leaves_at_once(self):
        go_on = threading.Event()

        def work(handler):
            self.begin(handler)
            handler.wfile.write(b"one\n")
            go_on.wait(10)
            handler.wfile.write(b"two\n")

        server = self.serve(work)
        connection = http.client.HTTPConnection("127.0.0.1", server.server_address[1], timeout=10)
        connection.request("GET", "/logo.svg")
        answer = connection.getresponse()
        self.assertEqual(answer.readline(), b"one\n", "read while the handler still works")
        go_on.set()
        self.assertEqual(answer.read(), b"two\n")
        connection.close()
        stop(server)

    def test_a_reader_that_stops_reading_ends_the_writes(self):
        ended = []

        def work(handler):
            self.begin(handler)
            handler.connection.settimeout(0.5)
            try:
                while True:
                    handler.wfile.write(b"x" * 100_000)
            except OSError as error:
                ended.append((type(error), handler._caller_left()))

        server = self.serve(work)
        with socket.create_connection(("127.0.0.1", server.server_address[1]), timeout=20) as s:
            s.sendall(b"GET /logo.svg HTTP/1.1\r\nHost: localhost\r\n\r\n")
            self.assertTrue(wait_for(lambda: ended, 15))
        self.assertEqual(ended, [(TimeoutError, True)])
        stop(server)

    def test_an_answer_cut_by_a_failure_does_not_look_whole(self):
        def work(handler):
            self.begin(handler)
            handler.wfile.write(b"half")
            raise RuntimeError("boom")

        server = self.serve(work)
        with mock.patch.object(A, "log_event"), self.assertRaises(http.client.IncompleteRead):
            ask(server.server_address[1], "GET", "/logo.svg")
        stop(server)

    def test_the_server_stops_while_a_stream_runs(self):
        ended = threading.Event()

        def work(handler):
            self.begin(handler)
            try:
                while True:
                    handler.wfile.write(b"tick\n")
                    time.sleep(0.02)
            except OSError:
                ended.set()

        server = self.serve(work)
        with socket.create_connection(("127.0.0.1", server.server_address[1]), timeout=20) as s:
            s.sendall(b"GET /logo.svg HTTP/1.1\r\nHost: localhost\r\n\r\n")
            s.recv(100)
            started = time.monotonic()
            server.shutdown()
            self.assertLess(time.monotonic() - started, 5)
            self.assertTrue(ended.wait(5), "the thread of the stream has ended")


class CutCalls(unittest.TestCase):
    def test_a_call_after_the_cut_is_refused_and_no_except_clause_takes_it_for_a_failure(self):
        import urllib.request

        calls = cut_calls.Calls()
        calls.cut()
        with self.assertRaises(cut_calls.Cut), calls:
            try:
                urllib.request.urlopen("http://127.0.0.1:9/", timeout=5)
            except Exception:  # noqa: BLE001
                self.fail("taken for a failure of the engine: another one would have been asked")
        with self.assertRaises(OSError):  # outside the block, a refused connection is what it always was
            urllib.request.urlopen("http://127.0.0.1:9/", timeout=5)


class Choice(unittest.TestCase):
    def test_the_asgi_server_answers_unless_told_otherwise(self):
        with mock.patch.dict(os.environ):
            os.environ.pop("LUTIN_OLD_SERVER", None)
            self.assertIs(serving.server_class(), asgi_server.AsgiServer)
            os.environ["LUTIN_OLD_SERVER"] = "1"
            self.assertIs(serving.server_class(), serving.OldServer)

    def test_a_missing_or_broken_package_starts_the_old_server(self):
        with mock.patch.dict(os.environ), mock.patch.object(A, "log_event"):
            os.environ.pop("LUTIN_OLD_SERVER", None)
            for name in serving.ASGI_PACKAGES:
                real = serving.importlib.util.find_spec
                with mock.patch.object(
                    serving.importlib.util, "find_spec", lambda n, real=real, name=name: None if n == name else real(n)
                ):
                    self.assertIs(serving.server_class(), serving.OldServer, name)
            with mock.patch.dict(sys.modules, {"lutin.asgi.server": None}):
                self.assertIs(serving.server_class(), serving.OldServer)

    def test_the_packages_are_used_in_one_place(self):
        """ADR 0053, rule 8: another ASGI server can replace them without touching the rest."""
        used = set()
        for file in (context.SRC / "lutin").rglob("*.py"):
            if re.search(r"^\s*(from|import) (starlette|uvicorn|anyio|h11)\b", file.read_text(encoding="utf-8"), re.M):
                used.add(file.parent.name)
        self.assertEqual(used, {"asgi"})


if __name__ == "__main__":
    unittest.main()
