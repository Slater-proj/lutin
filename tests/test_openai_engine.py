"""OpenAI-compatible engine: translation of the requests and of the streams (Ollama's format inside), against a fake server that speaks /v1."""

import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import ClassVar

import context  # noqa: F401
from redirecting_servers import redirecting
from lutin import openai_engine as openai_engine

RECEIVED = []


class FakeServer(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        if self.path == "/v1/models":
            body = json.dumps(
                {"data": [{"id": "qwen-test", "meta": {"size": 2_000_000_000}}, {"id": "autre"}]}
            ).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        else:
            self.send_response(404)
            self.end_headers()

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)))
        RECEIVED.append((self.path, body, self.headers.get("Authorization")))
        if not body.get("stream"):
            reply = json.dumps(
                {
                    "choices": [
                        {
                            "message": {
                                "content": "Bonjour",
                                "tool_calls": [{"function": {"name": "lire", "arguments": '{"chemin": "a.txt"}'}}],
                            },
                            "finish_reason": "tool_calls",
                        }
                    ],
                    "usage": {"prompt_tokens": 7, "completion_tokens": 3},
                }
            ).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(reply)))
            self.end_headers()
            self.wfile.write(reply)
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        chunks = [
            {"choices": [{"delta": {"reasoning_content": "je réfléchis"}}]},
            {"choices": [{"delta": {"content": "Sal"}}]},
            {"choices": [{"delta": {"content": "ut"}}]},
            {
                "choices": [
                    {
                        "delta": {
                            "tool_calls": [
                                {"index": 0, "id": "c1", "function": {"name": "lire", "arguments": '{"chem'}}
                            ]
                        }
                    }
                ]
            },
            {
                "choices": [
                    {
                        "delta": {"tool_calls": [{"index": 0, "function": {"arguments": 'in": "b.txt"}'}}]},
                        "finish_reason": "tool_calls",
                    }
                ]
            },
            {
                "choices": [],
                "usage": {"prompt_tokens": 20, "completion_tokens": 9},
                "timings": {"predicted_ms": 900.0, "predicted_n": 9, "prompt_ms": 100.0},
            },
        ]
        for m in chunks:
            self.wfile.write(("data: " + json.dumps(m) + "\n\n").encode())
            self.wfile.flush()
        self.wfile.write(b"data: [DONE]\n\n")


class Chunked(BaseHTTPRequestHandler):
    """A server that sends `events` in chunks, then the last chunk when `ends`, and closes."""

    protocol_version = "HTTP/1.1"
    events: ClassVar[list] = []
    ends = True

    def log_message(self, *a):
        pass

    def do_POST(self):
        self.rfile.read(int(self.headers.get("Content-Length") or 0))
        self.send_response(200)
        self.send_header("Transfer-Encoding", "chunked")
        self.end_headers()
        for event in self.events:
            data = b"data: " + (event if isinstance(event, bytes) else json.dumps(event).encode()) + b"\n\n"
            self.wfile.write(b"%x\r\n%s\r\n" % (len(data), data))
        if self.ends:
            self.wfile.write(b"0\r\n\r\n")
        self.close_connection = True


SERVER = ThreadingHTTPServer(("127.0.0.1", 0), FakeServer)
threading.Thread(target=SERVER.serve_forever, daemon=True).start()
ADDRESS = "http://127.0.0.1:%d/v1" % SERVER.server_address[1]


class Trial(openai_engine.OpenAIEngine):
    id, name = "essai", "Essai"

    def address(self):
        return ADDRESS

    def api_key(self):
        return "secret"


class Translation(unittest.TestCase):
    def test_messages_tools_images_and_options(self):
        body = {
            "model": "m",
            "stream": True,
            "options": {"temperature": 0.3, "top_p": 0.9, "top_k": 40, "num_predict": 200, "num_ctx": 8192},
            "tools": [{"type": "function", "function": {"name": "lire"}}],
            "messages": [
                {"role": "system", "content": "S"},
                {"role": "user", "content": "Lis a", "images": ["iVBORw0KGgo="]},
                {
                    "role": "assistant",
                    "content": "",
                    "tool_calls": [{"function": {"name": "lire", "arguments": {"chemin": "a"}}}],
                },
                {"role": "tool", "tool_name": "lire", "content": "contenu"},
                {"role": "tool", "tool_name": "orphelin", "content": "reste"},
            ],
        }
        s = openai_engine.to_openai(body)
        self.assertEqual(
            (s["model"], s["temperature"], s["top_p"], s["top_k"], s["max_tokens"]), ("m", 0.3, 0.9, 40, 200)
        )
        self.assertNotIn("num_ctx", s)
        self.assertEqual(s["stream_options"], {"include_usage": True})
        self.assertEqual(s["tools"], body["tools"])
        u = s["messages"][1]["content"]
        self.assertEqual(u[1]["image_url"]["url"], "data:image/png;base64,iVBORw0KGgo=")
        call = s["messages"][2]["tool_calls"][0]
        self.assertEqual(
            (call["id"], call["function"]["arguments"]), ("call_1", '{"chemin": "a"}'), "arguments en texte JSON"
        )
        self.assertEqual(
            s["messages"][3],
            {"role": "tool", "tool_call_id": "call_1", "content": "contenu"},
            "le résultat reprend l'identifiant de l'appel",
        )
        self.assertEqual(
            s["messages"][4]["role"], "user", "un résultat sans appel devient du texte (le serveur le refuserait)"
        )

    def test_what_a_model_thought_goes_back_to_a_local_server_only(self):
        call = {"function": {"name": "lire", "arguments": {}}}
        body = {
            "model": "m",
            "messages": [
                {"role": "user", "content": "Read a"},
                {"role": "assistant", "content": "", "thinking": "I read it first.", "tool_calls": [call, call]},
                {"role": "tool", "content": "x"},
                {"role": "tool", "content": "x"},
            ],
        }
        local = openai_engine.to_openai(body, gabarit=True)["messages"]
        self.assertEqual(local[1]["reasoning_content"], "I read it first.")
        apart = openai_engine.to_openai(body, gabarit=True, one_call=True)["messages"]
        self.assertEqual(next(m for m in apart if m["role"] == "assistant")["reasoning_content"], "I read it first.")
        self.assertEqual(str(apart).count("I read it first."), 1, "said once, not at each call")
        self.assertNotIn("I read it first.", str(openai_engine.to_openai(body)["messages"]))

    def test_badly_closed_arguments_and_formats(self):
        self.assertEqual(openai_engine.arguments_json('{"a": 1'), {"a": 1})
        self.assertEqual(openai_engine.arguments_json('{"a": 1,}'), {"a": 1})
        self.assertEqual(openai_engine.arguments_json(""), {})
        self.assertEqual(openai_engine.arguments_json("n'importe quoi"), {})
        s = openai_engine.to_openai({"model": "m", "stream": False, "format": "json", "messages": []})
        self.assertEqual(s["response_format"], {"type": "json_object"})
        self.assertNotIn("stream_options", s)


class WithAServer(unittest.TestCase):
    def setUp(self):
        RECEIVED.clear()
        self.engine = Trial()

    def test_active_and_models(self):
        self.assertTrue(self.engine.is_active())
        r = self.engine.models()
        self.assertEqual(
            (r["actif"], r["installes"], r["tailles"]), (True, ["qwen-test", "autre"], {"qwen-test": 2_000_000_000})
        )
        self.assertEqual(
            self.engine.in_memory("qwen-test"), {"taille": 0, "vram": 0}, "prêt : pas de « chargement » annoncé"
        )

    def test_a_redirect_does_not_carry_the_key_away(self):
        with redirecting(b'{"data": []}') as (address, first, second):

            class Moved(Trial):
                def address(self):
                    return address + "/v1"

            Moved()._request("/models").close()
            Moved()._get_json(address + "/props")
        self.assertEqual([seen.get("authorization") for seen in first], ["Bearer secret"] * 2)
        self.assertEqual([seen.get("authorization") for seen in second], [None, None])

    def test_an_absent_server_is_inactive_without_error(self):
        class Missing(Trial):
            def address(self):
                return "http://127.0.0.1:9/v1"

        self.assertFalse(Missing().is_active())
        self.assertEqual(Missing().models(), {"actif": False, "installes": [], "tailles": {}})
        self.assertIsNone(Missing().in_memory("x"))

    def test_a_local_stopped_server_is_said_inactive_at_once(self):
        """Windows CI, 2026-11-21: `/api/moteurs` took over 15 s. On Windows, reaching a closed port of this machine waits about
        2 s before the refusal, and each card (ExLlamaV3, LM Studio, Colibri) asks its server several times. A local server that
        does not listen is seen at once."""
        import socket
        import time

        free = socket.socket()
        free.bind(("127.0.0.1", 0))
        port = free.getsockname()[1]
        free.close()  # a port just released: nobody listens on it

        class Stopped(Trial):
            def address(self):
                return "http://127.0.0.1:%d/v1" % port

        start = time.monotonic()
        self.assertFalse(Stopped().is_active())
        self.assertFalse(Stopped().models()["actif"])
        self.assertLess(time.monotonic() - start, 1.0)

    def test_chat_in_one_go(self):
        r = self.engine.chat(
            {"model": "qwen-test", "messages": [{"role": "user", "content": "Salut"}], "options": {"temperature": 0.1}},
            10,
        )
        self.assertEqual(r["message"]["content"], "Bonjour")
        self.assertEqual(r["message"]["tool_calls"], [{"function": {"name": "lire", "arguments": {"chemin": "a.txt"}}}])
        self.assertEqual((r["prompt_eval_count"], r["eval_count"], r["done"]), (7, 3, True))
        path, body, authorization = RECEIVED[0]
        self.assertEqual((path, body["stream"], authorization), ("/v1/chat/completions", False, "Bearer secret"))

    def test_without_reasoning_the_local_server_gets_it_and_a_remote_one_nothing_more(self):
        """Maintainer, 2026-11-21: "Propose a commit message" timed out with ExLlamaV3: `think: False` stayed in Lutin, the Qwen3
        model thought for minutes before a one-line answer. The servers of this machine read `chat_template_kwargs`; a distant
        one is sent nothing it might refuse."""
        RECEIVED.clear()
        self.engine.chat({"model": "qwen-test", "messages": [{"role": "user", "content": "Salut"}], "think": False}, 10)
        self.assertEqual(RECEIVED[-1][1]["chat_template_kwargs"], {"enable_thinking": False})
        self.engine.chat({"model": "qwen-test", "messages": [{"role": "user", "content": "Salut"}]}, 10)
        self.assertNotIn(
            "chat_template_kwargs", RECEIVED[-1][1], "reflection is the model's own choice unless Lutin says no"
        )
        remote = openai_engine.to_openai({"model": "m", "messages": [], "think": False}, gabarit=False)
        self.assertNotIn("chat_template_kwargs", remote)

    def test_streamed_chat_translated_to_the_ollama_format(self):
        with self.engine.chat_stream(
            {"model": "qwen-test", "messages": [{"role": "user", "content": "Salut"}]}, 10
        ) as stream:
            events = list(stream)
        self.assertEqual("".join(e["message"].get("content", "") for e in events if e.get("message")), "Salut")
        self.assertEqual(
            [e["message"]["thinking"] for e in events if e.get("message", {}).get("thinking")], ["je réfléchis"]
        )
        calls = [a for e in events for a in e.get("message", {}).get("tool_calls", [])]
        self.assertEqual(
            calls,
            [{"function": {"name": "lire", "arguments": {"chemin": "b.txt"}}}],
            "l'appel d'outil est reconstitué morceau par morceau",
        )
        end = events[-1]
        self.assertTrue(end["done"])
        self.assertEqual((end["prompt_eval_count"], end["eval_count"], end["eval_duration"]), (20, 9, 900_000_000))
        self.assertEqual(end["done_reason"], "stop")
        self.assertTrue(RECEIVED[0][1]["stream"])


class TheEndOfAStream(unittest.TestCase):
    TEXT: ClassVar[dict] = {"choices": [{"delta": {"content": "Je supprime"}}]}
    HALF: ClassVar[dict] = {
        "choices": [
            {"delta": {"tool_calls": [{"index": 0, "function": {"name": "run", "arguments": '{"c": "rm -r build"'}}]}}
        ]
    }

    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), Chunked)
        threading.Thread(target=cls.server.serve_forever, args=(0.02,), daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def read(self, *events, ends=True):
        """(the text, the calls, the last event) of a stream made of these events."""
        Chunked.events, Chunked.ends = list(events), ends
        engine = Trial()
        engine.address = lambda: "http://127.0.0.1:%d/v1" % self.server.server_address[1]
        with engine.chat_stream({"model": "m", "messages": []}, 10) as stream:
            got = list(stream)
        messages = [event.get("message") or {} for event in got]
        text = "".join(message.get("content") or "" for message in messages)
        return text, [call for message in messages for call in message.get("tool_calls") or []], got[-1]

    def test_a_stream_cut_in_the_middle_is_an_error_and_its_half_call_is_dropped(self):
        text, calls, last = self.read(self.TEXT, self.HALF, ends=False)
        self.assertEqual((text, calls), ("Je supprime", []))
        self.assertTrue(last.get("cut") and last.get("error"), last)
        self.assertNotIn("done", last)

    def test_a_server_that_forgets_one_of_the_marks_of_the_end_has_ended_all_the_same(self):
        reason = {"choices": [{"delta": {}, "finish_reason": "stop"}]}
        figures = {"choices": [], "usage": {"prompt_tokens": 3, "completion_tokens": 2}}
        for name, events, ends in (
            ("no reason", (self.TEXT, b"[DONE]"), True),
            ("no [DONE]", (self.TEXT, reason), False),
            ("the figures only", (self.TEXT, figures), False),
            ("no mark, but the last chunk came", (self.TEXT,), True),
        ):
            with self.subTest(name):
                text, _calls, last = self.read(*events, ends=ends)
                self.assertEqual((text, last.get("done"), last.get("done_reason")), ("Je supprime", True, "stop"))

    def test_figures_sent_with_every_piece_are_not_the_end(self):
        piece = dict(self.TEXT, usage={"prompt_tokens": 3, "completion_tokens": 1})
        self.assertTrue(self.read(piece, ends=False)[2].get("cut"))

    def test_a_call_cut_by_the_longest_answer_is_not_run(self):
        _text, calls, last = self.read(self.HALF, {"choices": [{"delta": {}, "finish_reason": "length"}]}, b"[DONE]")
        self.assertEqual((calls, last["done_reason"], last.get("cut_calls")), ([], "length", True))


if __name__ == "__main__":
    unittest.main()
