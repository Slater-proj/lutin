"""The OpenAI-compatible endpoint (V2 API-006, ADR 0035): `POST /v1/chat/completions` and `GET /v1/models`.

On the real server of tests/test_api_v1.py (level « network »), with a scripted engine: no model, no network, nothing started.
What is checked: the endpoint is off until a configurator turns it on and then answers only to a token made for it (not
expired, not revoked) or to an authenticated session with the page token (never a device paired for reading); it runs no tool
and reads no file; the body is read before every answer (even a refusal); the answers have OpenAI's shape, whole and
streamed; the tokens are kept as fingerprints, with an expiry, and revoked at once.

What this does not prove: that a given client library (an editor, an SDK) accepts every field of an answer.
"""

import base64
import http.client
import json
import socket
import tempfile
import threading
import unittest
import urllib.error
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

import test_api_v1 as V  # its temporary folders, its server and its callers (imported as a module: its tests do not run here)

from lutin import agent, api_v1
from lutin import openai_endpoint as endpoint
from lutin.server import openai_api

A = V.A


def setUpModule():
    V.setUpModule()


class FakeEngine:
    """An engine that answers what it is told and remembers what it was asked."""

    id = "fake"

    def __init__(self, installed=("tiny:1b", "big:7b")):
        self.installed = list(installed)
        self.requests, self.fail, self.stream_fail = [], None, None
        self.caps = {}  # model -> its capabilities; a model not named: the engine cannot say (None)
        self.asked_caps = []
        self.reply = {
            "message": {"role": "assistant", "content": "Bonjour !"},
            "done": True,
            "done_reason": "stop",
            "prompt_eval_count": 12,
            "eval_count": 3,
        }
        self.events = [
            {"message": {"role": "assistant", "content": "Bon"}, "done": False},
            {"message": {"role": "assistant", "thinking": "hm", "content": ""}, "done": False},
            {"message": {"role": "assistant", "content": "jour"}, "done": False},
            {"message": {"content": ""}, "done": True, "done_reason": "stop", "prompt_eval_count": 12, "eval_count": 3},
        ]

    def models(self):
        return {"actif": self.installed[0], "installes": list(self.installed), "tailles": {}}

    def model_capabilities(self, model):
        self.asked_caps.append(model)
        caps = self.caps.get(model)
        if isinstance(caps, Exception):
            raise caps
        return caps

    def chat(self, body, timeout=60):
        self.requests.append(body)
        if self.fail:
            raise self.fail
        return dict(self.reply)

    def chat_stream(self, body, timeout=900):
        self.requests.append(body)
        if self.fail:
            raise self.fail
        events, error = list(self.events), self.stream_fail

        class Stream:
            def __enter__(self):
                return self

            def __exit__(self, *_):
                return False

            def __iter__(self):
                for event in events:
                    yield event
                    if error and event is events[1]:
                        raise error

        return Stream()


def talk(method, path, headers=None, body=None, raw=None, port=None):
    """(status, headers, text) of one request, the way a program that is not a browser makes it."""
    connection = http.client.HTTPConnection("127.0.0.1", port or V.PORT, timeout=20)
    port = port or V.PORT
    sent = {"Host": "127.0.0.1:%d" % port}
    sent.update(headers or {})
    data = raw
    if body is not None:
        data = json.dumps(body).encode("utf-8")
    if data is not None:
        sent["Content-Type"] = "application/json"
    connection.request(method, path, body=data, headers=sent)
    response = connection.getresponse()
    text = response.read().decode("utf-8", "replace")
    answer = response.status, dict(response.getheaders()), text
    connection.close()
    return answer


def talk_json(*args, **kwargs):
    status, _headers, text = talk(*args, **kwargs)
    return status, json.loads(text)


def error_of(answer):
    status, body = answer
    return status, body["error"]["code"]


class Endpoint(unittest.TestCase):
    """A switch, a store of tokens (in a temporary file) and an engine, new for each test."""

    def setUp(self):
        self.clock = [1_700_000_000.0]
        self.file = Path(tempfile.mkdtemp(prefix="lutin-tokens-")) / "api_tokens.json"
        self.tokens = endpoint.Tokens(self.file, clock=lambda: self.clock[0])
        self.engine = FakeEngine()
        for patch in (
            mock.patch.object(A, "API_TOKENS", self.tokens),
            mock.patch.object(agent, "current_engine", lambda r=None: self.engine),
            mock.patch.object(
                A,
                "settings",
                lambda: {"modele": "tiny:1b", "num_ctx": 4096, "moteur": "fake", "num_thread": 0},
            ),
        ):
            patch.start()
            self.addCleanup(patch.stop)

    # -- helpers
    def turn_on(self):
        status, answer = V.call("PATCH", "/api/v1/openai-endpoint", V.OWNER, {"enabled": True, "understood": True})
        self.assertEqual((status, answer["enabled"]), (200, True), answer)

    def make_token(self, name="editor", days=30):
        status, answer = V.call("POST", "/api/v1/openai-endpoint/tokens", V.OWNER, {"name": name, "days": days})
        self.assertEqual(status, 201, answer)
        return answer["secret"], answer["id"]

    def bearer(self, secret):
        return {"Authorization": "Bearer " + secret}

    def chat(self, headers, body=None, **extra):
        body = {"model": "tiny:1b", "messages": [{"role": "user", "content": "Salut"}]} if body is None else body
        return talk_json("POST", "/v1/chat/completions", headers, dict(body, **extra))

    def ready(self):
        """On, with a token: its headers."""
        self.turn_on()
        return self.bearer(self.make_token()[0])


class Off(Endpoint):
    def test_it_is_off_by_default_for_everyone(self):
        self.assertFalse(endpoint.Tokens().enabled)
        for who in (V.OWNER, V.DEVICE, {}):
            self.assertEqual(error_of(talk_json("GET", "/v1/models", who)), (404, "not_found"), who)
            self.assertEqual(error_of(self.chat(who)), (404, "not_found"), who)
        self.assertEqual(self.engine.requests, [], "nothing reached the engine")

    def test_it_is_off_again_when_turned_off_and_the_tokens_stay_but_serve_nothing(self):
        headers = self.ready()
        self.assertEqual(talk_json("GET", "/v1/models", headers)[0], 200)
        status, answer = V.call("PATCH", "/api/v1/openai-endpoint", V.OWNER, {"enabled": False})
        self.assertEqual((status, answer["enabled"]), (200, False))
        self.assertEqual(error_of(talk_json("GET", "/v1/models", headers)), (404, "not_found"))

    def test_only_the_configurator_turns_it_on_and_after_having_understood(self):
        state = V.call("GET", "/api/v1/openai-endpoint", V.DEVICE)
        self.assertEqual((state[0], state[1]["enabled"], state[1]["can_configure"]), (200, False, False))
        self.assertEqual(
            V.call("PATCH", "/api/v1/openai-endpoint", V.DEVICE, {"enabled": True, "understood": True})[0], 403
        )
        self.assertEqual(V.call("PATCH", "/api/v1/openai-endpoint", {}, {"enabled": True, "understood": True})[0], 401)
        status, answer = V.call("PATCH", "/api/v1/openai-endpoint", V.OWNER, {"enabled": True})
        self.assertEqual((status, answer["error"]["code"]), (400, "confirmation_required"))
        self.assertFalse(self.tokens.enabled)
        self.assertEqual(V.call("PATCH", "/api/v1/openai-endpoint", V.OWNER, {"enabled": "yes"})[0], 400)
        self.turn_on()
        self.assertTrue(endpoint.Tokens(self.file).enabled, "kept on disk: it stays on at the next start")

    def test_the_state_says_where_and_what(self):
        status, answer = V.call("GET", "/api/v1/openai-endpoint", V.OWNER)
        self.assertEqual(status, 200)
        self.assertEqual(answer["base_url"], "http://127.0.0.1:%d/v1" % V.PORT)
        self.assertEqual(
            [(r["method"], r["path"]) for r in answer["routes"]],
            [("POST", "/v1/chat/completions"), ("GET", "/v1/models")],
        )
        self.assertTrue(answer["can_configure"])


class Credentials(Endpoint):
    def test_nothing_known_is_refused(self):
        self.turn_on()
        self.assertEqual(error_of(talk_json("GET", "/v1/models", {})), (401, "no_session"))
        self.assertEqual(error_of(self.chat({})), (401, "no_session"))
        self.assertEqual(self.engine.requests, [])

    def test_a_wrong_token_is_refused_and_a_token_is_not_a_page_token(self):
        self.turn_on()
        secret, _ident = self.make_token()
        for header in ("Bearer lutin-not-a-token", "Bearer " + secret + "x", "Bearer", "Basic " + secret, secret):
            answer = talk_json("GET", "/v1/models", {"Authorization": header})
            self.assertEqual(error_of(answer), (401, "invalid_api_key"), header)
        # The token opens these two routes and nothing else.
        for path in ("/api/v1/status", "/api/v1/openai-endpoint/tokens", "/api/conversations"):
            self.assertEqual(talk("GET", path, self.bearer(secret))[0], 401, path)
        self.assertEqual(
            talk("PATCH", "/api/v1/openai-endpoint", self.bearer(secret), {"enabled": False})[0], 401, "no write either"
        )

    def test_an_expired_token_is_refused(self):
        self.turn_on()
        secret, _ident = self.make_token(days=1)
        self.assertEqual(talk_json("GET", "/v1/models", self.bearer(secret))[0], 200)
        self.clock[0] += 86400 + 1
        self.assertEqual(error_of(talk_json("GET", "/v1/models", self.bearer(secret))), (401, "invalid_api_key"))
        listed = V.call("GET", "/api/v1/openai-endpoint/tokens", V.OWNER)[1]["tokens"]
        self.assertTrue(listed[0]["expired"], "still listed, to be seen and revoked")

    def test_a_revoked_token_is_refused_at_once(self):
        self.turn_on()
        secret, ident = self.make_token()
        self.assertEqual(talk_json("GET", "/v1/models", self.bearer(secret))[0], 200)
        status, answer = V.call("DELETE", "/api/v1/openai-endpoint/tokens/" + ident, V.OWNER)
        self.assertEqual((status, answer), (200, {"revoked": ident}))
        self.assertEqual(error_of(talk_json("GET", "/v1/models", self.bearer(secret))), (401, "invalid_api_key"))
        self.assertEqual(V.call("DELETE", "/api/v1/openai-endpoint/tokens/" + ident, V.OWNER)[0], 404)

    def test_too_many_wrong_tokens_from_one_address_wait_a_minute(self):
        self.turn_on()
        secret, _ident = self.make_token()
        for _ in range(endpoint.FAILURES_PER_MINUTE):
            self.assertEqual(talk("GET", "/v1/models", {"Authorization": "Bearer lutin-wrong"})[0], 401)
        status, headers, _text = talk("GET", "/v1/models", self.bearer(secret))
        self.assertEqual((status, headers.get("Retry-After")), (429, "60"), "even the right one waits")
        self.clock[0] += 61
        self.assertEqual(talk("GET", "/v1/models", self.bearer(secret))[0], 200)

    def test_a_session_of_the_page_may_call_with_the_page_token(self):
        self.turn_on()
        self.assertEqual(talk_json("GET", "/v1/models", V.OWNER)[0], 200)
        self.assertEqual(talk_json("GET", "/v1/models", V.DEVICE)[0], 200, "a device paired for writing")
        no_page_token = {k: v for k, v in V.OWNER.items() if k != "X-Token"}
        self.assertEqual(error_of(talk_json("GET", "/v1/models", no_page_token)), (403, "page_token"))

    def test_a_device_paired_for_reading_is_refused(self):
        self.turn_on()
        token = A.DEVICES.appairer(A.DEVICES.nouveau_pin(write=False), "phone")
        reader = {"Cookie": f"{V.S.NAME_COOKIE}={token}", "X-Token": A.TOKEN, **V.ELSEWHERE}
        self.assertEqual(error_of(talk_json("GET", "/v1/models", reader)), (403, "read_only_device"))
        self.assertEqual(error_of(self.chat(reader)), (403, "read_only_device"))
        self.assertEqual(self.engine.requests, [])

    def test_another_site_cannot_make_the_browser_call_it(self):
        headers = dict(self.ready(), Origin="http://evil.example")
        status, _h, text = talk("POST", "/v1/chat/completions", headers, {"messages": []})
        self.assertEqual((status, json.loads(text)["error"]["code"]), (403, "origin_not_allowed"))
        self.assertEqual(talk("GET", "/v1/models", {"Host": "evil.example", **self.bearer("x")})[0], 403)


class Models(Endpoint):
    def test_the_models_of_the_engine_and_the_name_lutin(self):
        for who in (self.ready(), V.OWNER):
            status, answer = talk_json("GET", "/v1/models", who)
            self.assertEqual(status, 200)
            self.assertEqual(answer["object"], "list")
            self.assertEqual([m["id"] for m in answer["data"]], ["lutin", "tiny:1b", "big:7b"])
            self.assertTrue(all(m["object"] == "model" for m in answer["data"]))

    def test_an_engine_that_does_not_answer_is_a_502_in_the_same_shape(self):
        headers = self.ready()
        with mock.patch.object(self.engine, "models", side_effect=urllib.error.URLError("down")):
            self.assertEqual(error_of(talk_json("GET", "/v1/models", headers)), (502, "engine_unavailable"))

    def test_other_routes_and_methods(self):
        headers = self.ready()
        self.assertEqual(error_of(talk_json("GET", "/v1/embeddings", headers)), (404, "not_found"))
        self.assertEqual(error_of(talk_json("GET", "/v1/chat/completions", headers)), (405, "method_not_allowed"))
        self.assertEqual(error_of(talk_json("POST", "/v1/models", headers, {})), (405, "method_not_allowed"))


class Completions(Endpoint):
    def test_a_whole_answer_in_openai_shape(self):
        headers = self.ready()
        status, answer = self.chat(
            headers,
            {
                "model": "big:7b",
                "messages": [
                    {"role": "system", "content": "Sois bref."},
                    {"role": "user", "content": [{"type": "text", "text": "Sa"}, {"type": "text", "text": "lut"}]},
                ],
            },
            temperature=0.2,
            max_tokens=50,
            seed=7,
        )
        self.assertEqual(status, 200, answer)
        self.assertEqual((answer["object"], answer["model"]), ("chat.completion", "big:7b"))
        self.assertTrue(answer["id"].startswith("chatcmpl-"))
        self.assertEqual(
            answer["choices"],
            [{"index": 0, "message": {"role": "assistant", "content": "Bonjour !"}, "finish_reason": "stop"}],
        )
        self.assertEqual(answer["usage"], {"prompt_tokens": 12, "completion_tokens": 3, "total_tokens": 15})
        (request,) = self.engine.requests
        self.assertEqual(request["model"], "big:7b")
        self.assertEqual(
            request["messages"],
            [{"role": "system", "content": "Sois bref."}, {"role": "user", "content": "Salut"}],
            "the caller's messages are the whole prompt",
        )
        self.assertNotIn("tools", request)
        self.assertEqual((request["stream"], request["think"]), (False, False))
        self.assertEqual(
            (request["options"]["temperature"], request["options"]["num_predict"], request["options"]["seed"]),
            (0.2, 50, 7),
        )
        self.assertEqual(request["options"]["num_ctx"], 4096, "Lutin's own window")

    def test_the_default_model_and_a_length_cut(self):
        headers = self.ready()
        self.engine.reply = dict(self.engine.reply, done_reason="length")
        for named in ({}, {"model": "lutin"}):
            status, answer = self.chat(headers, dict({"messages": [{"role": "user", "content": "x"}]}, **named))
            self.assertEqual(
                (status, answer["model"], answer["choices"][0]["finish_reason"]), (200, "tiny:1b", "length")
            )

    def test_the_session_of_the_page_may_ask_too(self):
        self.turn_on()
        self.assertEqual(self.chat(V.OWNER)[0], 200)

    def test_json_mode_is_passed_on(self):
        headers = self.ready()
        self.chat(headers, response_format={"type": "json_object"})
        self.chat(headers, response_format={"type": "json_schema", "json_schema": {"schema": {"type": "object"}}})
        self.assertEqual([r["format"] for r in self.engine.requests], ["json", {"type": "object"}])

    def test_no_tool_is_offered_run_or_accepted(self):
        headers = self.ready()
        tool = {"type": "function", "function": {"name": "run_command", "parameters": {"type": "object"}}}
        for extra in (
            {"tools": [tool]},
            {"tool_choice": "auto"},
            {"functions": [tool["function"]]},
            {"parallel_tool_calls": True},
        ):
            self.assertEqual(error_of(self.chat(headers, **extra))[0], 400, extra)
            self.assertEqual(self.chat(headers, **extra)[1]["error"]["code"], "tools_not_supported", extra)
        messages = [{"role": "assistant", "content": None, "tool_calls": [{"id": "1", "type": "function"}]}]
        self.assertEqual(self.chat(headers, {"messages": messages})[1]["error"]["code"], "tools_not_supported")
        messages = [{"role": "tool", "content": "x", "tool_call_id": "1"}]
        self.assertEqual(self.chat(headers, {"messages": messages})[1]["error"]["code"], "unsupported_role")
        self.assertEqual(self.engine.requests, [], "nothing reached the engine")
        # `tools` empty and `tool_choice: none` say « no tool »: accepted.
        self.assertEqual(self.chat(headers, tools=[], tool_choice="none")[0], 200)

    def test_what_is_neither_text_nor_an_image_is_refused(self):
        headers = self.ready()
        audio = [{"type": "input_audio", "input_audio": {"data": "AAAA", "format": "wav"}}]
        status, answer = self.chat(headers, {"messages": [{"role": "user", "content": audio}]})
        self.assertEqual(
            (status, answer["error"]["code"], answer["error"]["param"]),
            (400, "unsupported_content", "messages[0].content"),
        )
        self.assertEqual(self.engine.requests, [])

    def test_a_request_that_cannot_be_read_is_a_400(self):
        headers = self.ready()
        cases = [
            ({"messages": []}, "invalid_value"),
            ({"messages": "hi"}, "invalid_value"),
            ({"messages": [{"role": "user", "content": "x"}], "n": 2}, "unsupported_parameter"),
            ({"messages": [{"role": "user", "content": "x"}], "temperature": 9}, "invalid_value"),
            ({"messages": [{"role": "user", "content": "x"}], "max_tokens": 0}, "invalid_value"),
            ({"messages": [{"role": "user", "content": "x"}], "stream": "yes"}, "invalid_type"),
            ({"messages": [{"role": "robot", "content": "x"}]}, "unsupported_role"),
            ({"messages": [{"role": "user", "content": 5}]}, "invalid_type"),
            ({"messages": [{"role": "user", "content": "x" * 400_001}]}, "context_length_exceeded"),
        ]
        for body, code in cases:
            status, answer = self.chat(headers, body)
            self.assertEqual((status, answer["error"]["code"]), (400, code), str(body)[:80])
        for raw in (b"{", b"[1]", b'"text"', b"[" * 100_000):
            status, _h, text = talk("POST", "/v1/chat/completions", headers, raw=raw)
            self.assertEqual((status, json.loads(text)["error"]["code"]), (400, "invalid_json"), raw[:10])
        self.assertEqual(self.engine.requests, [])

    def test_a_model_that_is_not_installed_is_never_fetched(self):
        headers = self.ready()
        status, answer = self.chat(headers, model="llama3:70b")
        self.assertEqual((status, answer["error"]["code"], answer["error"]["param"]), (404, "model_not_found", "model"))
        self.assertEqual(self.engine.requests, [])

    def test_an_engine_that_fails_is_a_502_without_a_path_or_a_header(self):
        headers = self.ready()
        self.engine.fail = OSError("connection refused")
        status, answer = self.chat(headers)
        self.assertEqual(
            (status, answer["error"]["code"], answer["error"]["type"]), (502, "engine_unavailable", "api_error")
        )
        refused = urllib.error.HTTPError("http://x/api/chat", 404, "no", {}, None)
        self.addCleanup(refused.close)  # its empty body is a temporary file: closed, not left to the garbage collector
        self.engine.fail = refused
        self.assertEqual(error_of(self.chat(headers)), (404, "model_not_found"))

    def test_two_answers_at_once_and_no_more(self):
        headers = self.ready()
        with mock.patch.object(openai_api, "SLOTS", threading.BoundedSemaphore(0)):
            status, h, text = talk(
                "POST", "/v1/chat/completions", headers, {"messages": [{"role": "user", "content": "x"}]}
            )
        self.assertEqual(
            (status, h.get("Retry-After"), json.loads(text)["error"]["code"]), (429, "2", "rate_limit_exceeded")
        )
        self.assertEqual(self.engine.requests, [])
        self.assertEqual(self.chat(headers)[0], 200, "the slot is given back after an answer")
        self.engine.fail = OSError("down")
        self.assertEqual(self.chat(headers)[0], 502)
        self.engine.fail = None
        for _ in range(3):
            self.assertEqual(self.chat(headers)[0], 200, "…and after a failure")


class Streaming(Endpoint):
    def stream(self, headers, **extra):
        body = {"model": "tiny:1b", "stream": True, "messages": [{"role": "user", "content": "Salut"}]}
        status, h, text = talk("POST", "/v1/chat/completions", headers, dict(body, **extra))
        events = [line[len("data: ") :] for line in text.split("\n") if line.startswith("data: ")]
        return status, h, events, text

    def test_server_sent_events_then_done(self):
        status, h, events, text = self.stream(self.ready())
        self.assertEqual(status, 200)
        self.assertTrue(h["Content-Type"].startswith("text/event-stream"))
        self.assertEqual(h.get("Cache-Control"), "no-store")
        self.assertEqual(events[-1], "[DONE]")
        self.assertTrue(text.endswith("\n\n"))
        chunks = [json.loads(e) for e in events[:-1]]
        self.assertTrue(all(c["object"] == "chat.completion.chunk" for c in chunks))
        self.assertEqual(len({c["id"] for c in chunks}), 1)
        self.assertEqual(chunks[0]["choices"][0]["delta"], {"role": "assistant", "content": ""})
        self.assertEqual("".join(c["choices"][0]["delta"].get("content", "") for c in chunks), "Bonjour")
        self.assertNotIn("hm", text, "the model's thinking is never sent")
        self.assertEqual(chunks[-1]["choices"][0]["finish_reason"], "stop")
        self.assertTrue(all(c["choices"][0]["finish_reason"] is None for c in chunks[:-1]))
        self.assertTrue(all("usage" not in c for c in chunks))
        self.assertTrue(self.engine.requests[0]["stream"])

    def test_the_usage_comes_last_when_asked_for(self):
        _status, _h, events, _text = self.stream(self.ready(), stream_options={"include_usage": True})
        chunks = [json.loads(e) for e in events[:-1]]
        self.assertEqual(chunks[-1]["choices"], [])
        self.assertEqual(chunks[-1]["usage"], {"prompt_tokens": 12, "completion_tokens": 3, "total_tokens": 15})

    def test_a_request_refused_before_the_stream_is_an_ordinary_error(self):
        headers = self.ready()
        status, h, text = talk(
            "POST",
            "/v1/chat/completions",
            headers,
            {"stream": True, "model": "nope", "messages": [{"role": "user", "content": "x"}]},
        )
        self.assertEqual(
            (status, h["Content-Type"].split(";")[0], json.loads(text)["error"]["code"]),
            (404, "application/json", "model_not_found"),
        )
        self.engine.fail = OSError("down")
        self.assertEqual(self.stream(headers)[0], 502)

    def test_a_failure_in_the_middle_is_a_last_event_then_the_end(self):
        self.engine.stream_fail = OSError("cut")
        status, _h, events, _text = self.stream(self.ready())
        self.assertEqual(status, 200)
        self.assertEqual(events[-1], "[DONE]")
        self.assertEqual(json.loads(events[-2])["error"]["code"], "engine_unavailable")

    def test_the_slot_is_given_back_after_a_stream(self):
        headers = self.ready()
        for _ in range(4):
            self.assertEqual(self.stream(headers)[0], 200)


class BodyDrained(Endpoint):
    """An answer given with the request's body unread resets the caller's connection: every refusal reads it first.

    A handler that counts the bytes it has read of the body at the moment it starts to answer."""

    @classmethod
    def setUpClass(cls):
        cls.unread = unread = []
        cls.largest = largest = []  # per answer: the largest single read of the body, in bytes asked for

        class Counting:
            def __init__(self, inner, spy):
                self.inner, self.spy = inner, spy

            def read(self, *args):
                if self.spy.header_end:
                    self.spy.largest = max(self.spy.largest, args[0] if args else 1 << 40)
                data = self.inner.read(*args)
                self.spy.consumed += len(data)
                return data

            def readline(self, *args):
                data = self.inner.readline(*args)
                self.spy.consumed += len(data)
                return data

            def __getattr__(self, name):
                return getattr(self.inner, name)

        class Spy(A.Handler):
            def setup(self):
                super().setup()
                self.consumed, self.header_end, self.largest = 0, 0, 0
                self.rfile = Counting(self.rfile, self)

            def parse_request(self):
                found = super().parse_request()
                self.header_end = self.consumed
                return found

            def send_response(self, *args, **kwargs):
                announced = int(self.headers.get("Content-Length") or 0)
                unread.append(announced - (self.consumed - self.header_end))
                largest.append(self.largest)
                super().send_response(*args, **kwargs)

        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), Spy)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.port = cls.server.server_address[1]

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def post(self, path="/v1/chat/completions", headers=None, size=60_000, method="POST"):
        """(status, text, bytes left unread) for a request whose body has `size` bytes. The whole body is sent before the
        answer is read, so a server that answers without reading it leaves bytes in its socket."""
        before = len(self.unread)
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=20)
        connection.putrequest(method, path, skip_host=True)
        connection.putheader("Host", "127.0.0.1:%d" % self.port)
        connection.putheader("Content-Type", "application/json")
        connection.putheader("Content-Length", str(size))
        for key, value in (headers or {}).items():
            connection.putheader(key, value)
        connection.endheaders()
        try:
            sent = 0
            while sent < size:
                piece = min(20_000, size - sent)
                connection.sock.sendall(b" " * piece)
                sent += piece
        except OSError:
            pass  # the server closed first: what it answered is read all the same
        answer = connection.getresponse()
        status, text = answer.status, answer.read().decode("utf-8", "replace")
        connection.close()
        self.assertEqual(len(self.unread), before + 1, "one answer")
        return status, text, self.unread[-1]

    def test_a_refusal_has_read_the_body(self):
        status, _text, unread = self.post()
        self.assertEqual((status, unread), (404, 0), "off")
        self.turn_on()
        status, _text, unread = self.post(headers={})
        self.assertEqual((status, unread), (401, 0), "no credentials")
        status, _text, unread = self.post(headers={"Authorization": "Bearer lutin-wrong"})
        self.assertEqual((status, unread), (401, 0), "a wrong token")
        good = self.bearer(self.make_token()[0])
        status, text, unread = self.post(headers=good)
        self.assertEqual((status, unread), (400, 0), "a body that is not JSON")
        self.assertEqual(json.loads(text)["error"]["code"], "invalid_json")
        status, _text, unread = self.post("/v1/embeddings", good)
        self.assertEqual((status, unread), (404, 0), "an unknown route")
        status, _text, unread = self.post("/v1/models", good, method="GET")
        self.assertEqual((status, unread), (200, 0), "a body on a GET")
        status, _text, unread = self.post(headers=dict(good, Origin="http://evil.example"))
        self.assertEqual((status, unread), (403, 0), "another site")

    def test_a_body_over_the_bound_is_refused_with_a_413(self):
        good = self.ready()
        status, text, unread = self.post(headers=good, size=endpoint.BODY_MAX + 1000)
        self.assertEqual((status, json.loads(text)["error"]["code"], unread), (413, "request_too_large", 0))

    def test_a_large_body_is_read_only_for_a_known_caller_and_drained_otherwise(self):
        """Over the bound of /api/v1 (images, ADR 0042): read once the caller is known; before that, thrown away."""
        size = api_v1.BODY_MAX + 1000
        status, _text, unread = self.post(size=size)
        self.assertEqual((status, unread), (404, 0), "off")
        self.turn_on()
        status, _text, unread = self.post(headers={}, size=size)
        self.assertEqual((status, unread), (401, 0), "no credentials")
        good = self.bearer(self.make_token()[0])
        status, text, unread = self.post(headers=good, size=size)
        self.assertEqual(
            (status, json.loads(text)["error"]["code"], unread), (400, "invalid_json", 0), "read, then parsed"
        )
        status, _text, unread = self.post("/v1/embeddings", good, size=size)
        self.assertEqual((status, unread), (404, 0), "an unknown route")
        status, _text, unread = self.post(headers={"Authorization": "Bearer lutin-wrong"}, size=size)
        self.assertEqual((status, unread), (401, 0), "a wrong token")
        self.assertLessEqual(self.largest[-1], 65536, "thrown away piece by piece, never held whole")
        self.post(headers=good, size=size)
        self.assertEqual(self.largest[-1], size, "read whole for a known caller")


PNG = b"\x89PNG\r\n\x1a\n" + bytes(40)
JPEG = b"\xff\xd8\xff\xe0" + bytes(40)
GIF = b"GIF89a" + bytes(40)
WEBP = b"RIFF\x10\x00\x00\x00WEBPVP8 " + bytes(40)


def data_url(raw, kind="image/png"):
    return "data:%s;base64,%s" % (kind, base64.b64encode(raw).decode("ascii"))


def image(url):
    return {"type": "image_url", "image_url": {"url": url}}


def asking(*parts, role="user"):
    return {"model": "tiny:1b", "messages": [{"role": role, "content": [{"type": "text", "text": "Décris"}, *parts]}]}


class Images(Endpoint):
    """Images carried by the request (ADR 0042): read, checked by their bytes, bounded, and only for a model that sees."""

    def test_an_image_reaches_a_model_that_sees_in_lutins_own_form(self):
        headers = self.ready()
        self.engine.caps["tiny:1b"] = {"completion", "vision"}
        status, answer = self.chat(headers, asking(image(data_url(PNG))))
        self.assertEqual(status, 200, answer)
        self.assertEqual(
            self.engine.requests[-1]["messages"],
            [{"role": "user", "content": "Décris", "images": [base64.b64encode(PNG).decode("ascii")]}],
        )
        # the url as the part's own string, `detail` ignored, a declared type that is not the real one
        part = {"type": "image_url", "image_url": data_url(JPEG, "image/png"), "detail": "low"}
        self.assertEqual(self.chat(headers, asking(part, image(data_url(GIF)), image(data_url(WEBP))))[0], 200)
        self.assertEqual(len(self.engine.requests[-1]["messages"][0]["images"]), 3)

    def test_a_text_without_image_asks_nothing_of_the_model(self):
        headers = self.ready()
        self.assertEqual(self.chat(headers)[0], 200)
        self.assertEqual(self.engine.asked_caps, [])
        self.assertNotIn("images", self.engine.requests[-1]["messages"][0])

    def test_an_engine_that_cannot_say_lets_the_image_through(self):
        headers = self.ready()
        self.assertEqual(self.chat(headers, asking(image(data_url(PNG))))[0], 200)
        self.engine.caps["tiny:1b"] = OSError("gone")
        self.assertEqual(self.chat(headers, asking(image(data_url(PNG))))[0], 200)
        self.assertEqual(len(self.engine.requests), 2)

    def test_a_blind_model_is_refused_and_the_models_that_see_are_named(self):
        headers = self.ready()
        self.engine.caps.update({"tiny:1b": {"completion", "tools"}, "big:7b": {"completion", "vision"}})
        status, answer = self.chat(headers, asking(image(data_url(PNG))))
        self.assertEqual(
            (status, answer["error"]["code"], answer["error"]["param"]), (400, "model_not_vision", "model")
        )
        self.assertIn("big:7b", answer["error"]["message"])
        self.assertNotIn("tiny:1b ", answer["error"]["message"].split(":")[-1])
        self.assertEqual(self.engine.requests, [], "never sent, never replaced by another model")
        self.engine.caps["big:7b"] = {"completion"}
        self.assertIn("aucun", self.chat(headers, asking(image(data_url(PNG))))[1]["error"]["message"])

    def test_nothing_is_fetched_from_an_address(self):
        headers = self.ready()
        for url in (
            "https://example.com/chat.png",
            "http://127.0.0.1/a.png",
            "file:///C:/Windows/win.ini",
            "data:image/png," + base64.b64encode(PNG).decode("ascii"),
            "https://example.com/image;base64," + base64.b64encode(PNG).decode("ascii"),
            "  ",
        ):
            status, answer = self.chat(headers, asking(image(url)))
            code = "invalid_value" if not url.strip() else "image_url_not_supported"
            self.assertEqual((status, answer["error"]["code"]), (400, code), url)
        self.assertEqual(self.chat(headers, asking({"type": "image_url"}))[1]["error"]["code"], "invalid_value")
        self.assertEqual(self.engine.requests, [])

    def test_an_image_is_recognised_by_its_bytes(self):
        headers = self.ready()
        for url in (
            data_url(b"MZ\x90\x00 not an image", "image/png"),
            "data:image/png;base64,@@@@",
            "data:image/png;base64,",
            data_url(b"\x89PN", "image/png"),
            data_url(b"RIFF\x10\x00\x00\x00WAVEfmt " + bytes(40), "image/webp"),
            "data:image/png;base64,!!" + base64.b64encode(PNG).decode("ascii"),
        ):
            status, answer = self.chat(headers, asking(image(url)))
            self.assertEqual((status, answer["error"]["code"]), (400, "invalid_image"), url[:40])
        self.assertEqual(self.engine.requests, [])
        # base64 cut over several lines is still read
        wrapped = base64.encodebytes(PNG * 4).decode("ascii")
        self.assertEqual(self.chat(headers, asking(image("data:image/png;base64," + wrapped)))[0], 200)

    def test_only_the_persons_messages_carry_an_image(self):
        headers = self.ready()
        for role in ("system", "assistant"):
            status, answer = self.chat(headers, asking(image(data_url(PNG)), role=role))
            self.assertEqual((status, answer["error"]["code"]), (400, "unsupported_content"), role)

    def test_eight_images_at_most_in_all_the_messages(self):
        headers = self.ready()
        four = [image(data_url(PNG))] * 4
        body = {"model": "tiny:1b", "messages": [asking(*four)["messages"][0], asking(*four)["messages"][0]]}
        self.assertEqual(self.chat(headers, body)[0], 200)
        body["messages"].append(asking(image(data_url(PNG)))["messages"][0])
        status, answer = self.chat(headers, body)
        self.assertEqual(
            (status, answer["error"]["code"], answer["error"]["param"]), (400, "too_many_images", "messages[2].content")
        )

    def test_the_bounds_are_the_maintainers(self):
        self.assertEqual((endpoint.MAX_IMAGES, endpoint.MAX_IMAGE_BYTES), (8, 20 * 1024 * 1024))

    def test_the_twenty_megabytes_count_every_message(self):
        big = PNG + bytes(endpoint.MAX_IMAGE_BYTES // 2 - len(PNG))
        body = {"model": "tiny:1b", "messages": [asking(image(data_url(big)))["messages"][0]] * 2}
        self.assertEqual(endpoint.parse(body, "tiny:1b", ["tiny:1b"]).images, 2)
        body["messages"].append(asking(image(data_url(PNG)))["messages"][0])
        with self.assertRaises(endpoint.Refused) as refused:
            endpoint.parse(body, "tiny:1b", ["tiny:1b"])
        self.assertEqual((refused.exception.code, refused.exception.param), ("images_too_large", "messages[2].content"))

    def test_twenty_megabytes_of_images_at_most(self):
        big = PNG + bytes(endpoint.MAX_IMAGE_BYTES // 2 - len(PNG))
        two = asking(image(data_url(big)), image(data_url(big)))
        self.assertEqual(endpoint.parse(two, "tiny:1b", ["tiny:1b"]).images, 2, "exactly the bound")
        three = asking(image(data_url(big)), image(data_url(big)), image(data_url(PNG)))
        with self.assertRaises(endpoint.Refused) as refused:
            endpoint.parse(three, "tiny:1b", ["tiny:1b"])
        self.assertEqual((refused.exception.code, refused.exception.param), ("images_too_large", "messages[0].content"))
        over = asking(image(data_url(big + bytes(endpoint.MAX_IMAGE_BYTES // 2 + 10))))
        with self.assertRaises(endpoint.Refused) as refused:
            endpoint.parse(over, "tiny:1b", ["tiny:1b"])
        self.assertEqual(refused.exception.code, "images_too_large")

    def test_a_request_with_images_larger_than_two_megabytes_goes_through(self):
        headers = self.ready()
        self.engine.caps["tiny:1b"] = {"vision"}
        large = PNG + bytes(3 * 1024 * 1024)
        status, answer = self.chat(headers, asking(image(data_url(large))))
        self.assertEqual(status, 200, answer)
        self.assertEqual(len(base64.b64decode(self.engine.requests[-1]["messages"][0]["images"][0])), len(large))


class Tokens(Endpoint):
    def test_a_token_is_shown_once_and_kept_as_a_fingerprint(self):
        self.turn_on()
        status, answer = V.call(
            "POST", "/api/v1/openai-endpoint/tokens", V.OWNER, {"name": "  my   editor ", "days": 7}
        )
        self.assertEqual(status, 201)
        secret = answer["secret"]
        self.assertTrue(secret.startswith("lutin-") and len(secret) > 30)
        self.assertEqual(answer["name"], "my editor")
        self.assertAlmostEqual(answer["expires"] - answer["created"], 7 * 86400)
        listed = V.call("GET", "/api/v1/openai-endpoint/tokens", V.OWNER)[1]["tokens"]
        self.assertEqual([t["name"] for t in listed], ["my editor"])
        self.assertNotIn("secret", listed[0])
        self.assertNotIn(secret, json.dumps(listed))
        self.assertNotIn(secret, self.file.read_text(encoding="utf-8"), "the file cannot be used to call")
        self.assertTrue(talk_json("GET", "/v1/models", self.bearer(secret))[0] == 200)
        self.assertEqual(
            V.call("GET", "/api/v1/openai-endpoint/tokens", V.OWNER)[1]["tokens"][0]["last_used"], self.clock[0]
        )
        # a new start of the server: the token is still good, the switch still on
        again = endpoint.Tokens(self.file, clock=lambda: self.clock[0])
        self.assertTrue(again.enabled and again.valid(secret))

    def test_the_last_use_is_kept_on_disk_now_and_then(self):
        secret, _view = self.tokens.create("a", 1)
        self.clock[0] += endpoint.SAVE_SEEN_EVERY_S + 1
        self.assertTrue(self.tokens.valid(secret))
        self.assertEqual(
            endpoint.Tokens(self.file, clock=lambda: self.clock[0]).listing()[0]["last_used"], self.clock[0]
        )

    def test_the_tokens_are_the_configurators(self):
        for who, status in ((V.DEVICE, 403), ({}, 401)):
            self.assertEqual(V.call("GET", "/api/v1/openai-endpoint/tokens", who)[0], status)
            self.assertEqual(V.call("POST", "/api/v1/openai-endpoint/tokens", who, {"name": "x"})[0], status)
            self.assertEqual(V.call("DELETE", "/api/v1/openai-endpoint/tokens/abcdef0123", who)[0], status)

    def test_a_name_and_a_duration_are_required_and_bounded(self):
        for body in (
            {},
            {"name": ""},
            {"name": 5},
            {"name": "x", "days": 0},
            {"name": "x", "days": 366},
            {"name": "x", "days": "7"},
            {"name": "x", "days": True},
        ):
            status, answer = V.call("POST", "/api/v1/openai-endpoint/tokens", V.OWNER, body)
            self.assertEqual((status, answer["error"]["code"]), (400, "invalid_request"), body)
        self.assertEqual(V.call("POST", "/api/v1/openai-endpoint/tokens", V.OWNER, {"name": "x"})[0], 201)
        default = V.call("GET", "/api/v1/openai-endpoint/tokens", V.OWNER)[1]["tokens"][0]
        self.assertAlmostEqual(default["expires"] - default["created"], endpoint.DEFAULT_DAYS * 86400)

    def test_the_number_of_tokens_is_bounded(self):
        for index in range(endpoint.MAX_TOKENS):
            self.tokens.create("t%d" % index, 1)
        status, answer = V.call("POST", "/api/v1/openai-endpoint/tokens", V.OWNER, {"name": "one more"})
        self.assertEqual((status, answer["error"]["code"]), (409, "conflict"))

    def test_an_old_expired_token_is_dropped_from_the_list(self):
        secret, _view = self.tokens.create("old", 1)
        self.clock[0] += 86400 + endpoint.EXPIRED_KEPT_S + 10
        self.assertEqual(self.tokens.listing(), [])
        self.assertIsNone(self.tokens.valid(secret))

    def test_a_short_id_never_revokes_anything(self):
        _secret, view = self.tokens.create("a", 1)
        self.assertFalse(self.tokens.revoke(""))
        self.assertFalse(self.tokens.revoke(view["id"][:3]))
        self.assertEqual(len(self.tokens.listing()), 1)
        self.assertTrue(self.tokens.revoke(view["id"]))

    def test_a_damaged_file_means_off_and_no_token(self):
        self.file.write_bytes(b"{not json")
        broken = endpoint.Tokens(self.file)
        self.assertEqual((broken.enabled, broken.listing()), (False, []))
        self.file.write_bytes(json.dumps({"enabled": "yes", "tokens": []}).encode("utf-8"))
        self.assertFalse(endpoint.Tokens(self.file).enabled, "only `true` turns it on")


class Reading(unittest.TestCase):
    """`parse` alone."""

    def test_a_system_prompt_in_the_developer_role_is_a_system_prompt(self):
        wish = endpoint.parse({"messages": [{"role": "developer", "content": "x"}]}, "m", ["m"])
        self.assertEqual(wish.messages, [{"role": "system", "content": "x"}])
        self.assertEqual((wish.model, wish.stream, wish.fmt, wish.include_usage), ("m", False, None, False))

    def test_the_answer_is_bounded(self):
        wish = endpoint.parse(
            {"messages": [{"role": "user", "content": "x"}], "max_completion_tokens": 10**9}, "m", ["m"]
        )
        self.assertEqual(wish.options["num_predict"], endpoint.MAX_ANSWER_TOKENS)

    def test_a_length_that_is_not_a_number_is_answered_all_the_same(self):
        with socket.create_connection(("127.0.0.1", V.PORT), timeout=5) as raw:
            raw.sendall(b"POST /v1/chat/completions HTTP/1.1\r\nHost: 127.0.0.1\r\nContent-Length: abc\r\n\r\n")
            data = raw.recv(4096)
        self.assertTrue(data.startswith(b"HTTP/1."), data[:40])  # answered (413 by the length guard), not reset
        self.assertNotIn(b"Traceback", data)


if __name__ == "__main__":
    unittest.main()
