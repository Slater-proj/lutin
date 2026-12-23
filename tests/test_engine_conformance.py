"""Common conformance suite: the SAME series of checks is played on each engine against a fake server: the five managed
engines (Ollama, llama.cpp, ExLlamaV3, LM Studio, Colibri) and a connected OpenAI-compatible server (V2 E-2, D-3).

Two parts. The contract (`engines.CONTRACT`, PROVIDER-001) holds for every engine whatever it declares: a server that
refuses gives an HTTP error whose body holds its message, a silent one times out, an unreachable one says it is off and
`models` does not raise. The grid: each engine declares its capabilities (native / adapted / no / not tested), and each
"native" or "adapted" box is checked, so that the grid cannot promise what the adapter cannot do. The boxes that cannot
be checked with a single fake server (several models, download, install) are listed in CHECKED_ELSEWHERE, with the test
that does it instead."""

import json
import os
import socket
import tempfile
import threading
import time
import unittest
import urllib.error
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

import context  # noqa: F401

_TEMP = Path(tempfile.mkdtemp(prefix="lutin-conformite-"))
for key, value in {
    "LUTIN_RACINE": str(_TEMP / "projet"),
    "LUTIN_DONNEES": str(_TEMP / "donnees"),
    "LUTIN_MEMOIRE": str(_TEMP / "memoire"),
    "LUTIN_SANS_DEMARRAGE": "1",
    "LUTIN_SANS_GARDE": "1",
}.items():
    os.environ.setdefault(key, value)
(_TEMP / "projet").mkdir(exist_ok=True)

from lutin import core as _m  # noqa: E402,F401  (imported first: otherwise import cycle)
from lutin import llamacpp_engine as ml  # noqa: E402
from lutin import engines  # noqa: E402
from lutin.providers import base as online  # noqa: E402

PNG = "iVBORw0KGgo="
EVENTS = {"ferme": threading.Event(), "dernier": {}}
USER = [{"role": "user", "content": "Salut"}]
TIMES = [
    {
        "type": "function",
        "function": {"name": "heure", "description": "L'heure", "parameters": {"type": "object", "properties": {}}},
    }
]
# What cannot be checked with a single fake server: the test that checks it instead.
CHECKED_ELSEWHERE = {
    "plusieurs_modeles": "test_llamacpp_engine.py (mode routeur)",
    "telechargement": "test_ollama_registry.py et test_ollama_sharing.py",
    "installation": "test_llamacpp_engine.py (installation)",
}
REFUSAL = "model exploded"  # what a fake server says when it refuses
SILENCE = 3.0  # seconds a fake server waits before answering « SLOW »


def refuse_or_wait(handler, last, payload):
    """« ERROR »: an HTTP 500 with the server's message; « SLOW »: an answer that comes too late. True when handled."""
    if last.get("content") == "SLOW":
        time.sleep(SILENCE)
    if last.get("content") not in ("ERROR", "SLOW"):
        return False
    data = json.dumps(payload).encode()
    try:
        handler.send_response(500)
        handler.send_header("Content-Length", str(len(data)))
        handler.end_headers()
        handler.wfile.write(data)
    except OSError:
        pass  # the client gave up waiting: that is the point
    return True


def closed_port():
    """A port nothing listens on."""
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


class FauxOpenAI(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def _json(self, o, code=200):
        d = json.dumps(o).encode()
        self.send_response(code)
        self.send_header("Content-Length", str(len(d)))
        self.end_headers()
        self.wfile.write(d)

    def do_GET(self):
        self._json({"status": "ok"} if self.path.endswith("/health") else {"data": [{"id": "modele-test"}]})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)))
        EVENTS["dernier"] = body
        if self.path.endswith("/embeddings"):
            return self._json(
                {"data": [{"index": i, "embedding": [float(len(t)), 1.0]} for i, t in enumerate(body["input"])]}
            )
        last = body["messages"][-1]
        if refuse_or_wait(self, last, {"error": {"message": REFUSAL, "type": "server_error"}}):
            return None
        if last.get("content") == "LONG":
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            try:
                for _ in range(200):
                    self.wfile.write(b'data: {"choices":[{"delta":{"content":"mot "}}]}\n\n')
                    self.wfile.flush()
                    time.sleep(0.05)
            except OSError:
                EVENTS["ferme"].set()
            return None
        call = bool(body.get("tools")) and last["role"] == "user"
        if not body.get("stream"):
            return self._json(
                {
                    "choices": [
                        {
                            "message": {"content": "réponse complète", "reasoning_content": "je réfléchis"},
                            "finish_reason": "stop",
                        }
                    ],
                    "usage": {"prompt_tokens": 3, "completion_tokens": 4},
                }
            )
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        if call:
            morceaux = [
                {
                    "choices": [
                        {
                            "delta": {
                                "tool_calls": [
                                    {"index": 0, "id": "c1", "function": {"name": "heure", "arguments": "{}"}}
                                ]
                            },
                            "finish_reason": "tool_calls",
                        }
                    ]
                }
            ]
        else:
            morceaux = [{"choices": [{"delta": {"reasoning_content": "je réfléchis"}}]}] + [
                {"choices": [{"delta": {"content": word + " "}}]} for word in ["réponse", "du", "flux"]
            ]
        for m in [*morceaux, {"choices": [], "usage": {"prompt_tokens": 5, "completion_tokens": 6}}]:
            self.wfile.write(("data: " + json.dumps(m) + "\n\n").encode())
            self.wfile.flush()
        self.wfile.write(b"data: [DONE]\n\n")
        self.wfile.flush()
        return None


class FakeAnthropic(FauxOpenAI):
    """The Messages API, for the same questions."""

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)))
        EVENTS["dernier"] = body
        blocks = body["messages"][-1]["content"]
        text = blocks[-1].get("text", "")
        if refuse_or_wait(self, {"content": text}, {"type": "error", "error": {"message": REFUSAL}}):
            return
        if not body.get("stream"):
            self._json({"content": [{"type": "text", "text": "réponse complète"}], "stop_reason": "end_turn"})
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()

        def delta(index, **fields):
            return {"type": "content_block_delta", "index": index, "delta": fields}

        def say(event):
            self.wfile.write(("data: " + json.dumps(event) + "\n\n").encode())
            self.wfile.flush()

        if text == "LONG":
            try:
                for _ in range(200):
                    say(delta(0, type="text_delta", text="mot "))
                    time.sleep(0.05)
            except OSError:
                EVENTS["ferme"].set()
            return
        if body.get("tools"):
            say({"type": "content_block_start", "index": 0, "content_block": {"type": "tool_use", "name": "heure"}})
            say(delta(0, type="input_json_delta", partial_json="{}"))
        else:
            say(delta(0, type="thinking_delta", thinking="je réfléchis"))
            for word in ("réponse", "du", "flux"):
                say(delta(1, type="text_delta", text=word + " "))
        say({"type": "message_delta", "delta": {"stop_reason": "end_turn"}, "usage": {"output_tokens": 6}})
        say({"type": "message_stop"})


class FakeOllama(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def _json(self, o, code=200):
        d = json.dumps(o).encode()
        self.send_response(code)
        self.send_header("Content-Length", str(len(d)))
        self.end_headers()
        self.wfile.write(d)

    def do_GET(self):
        if self.path.startswith("/api/tags"):
            return self._json({"models": [{"name": "modele-test", "size": 1000}]})
        if self.path.startswith("/api/ps"):
            return self._json({"models": []})
        self._json({"version": "0.0-test"})
        return None

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)))
        EVENTS["dernier"] = body
        if self.path == "/api/embed":
            return self._json({"embeddings": [[float(len(t)), 1.0] for t in body["input"]]})
        last = body["messages"][-1]
        if refuse_or_wait(self, last, {"error": REFUSAL}):
            return None
        if not body.get("stream", True):
            return self._json(
                {
                    "message": {"role": "assistant", "content": "réponse complète", "thinking": "je réfléchis"},
                    "done": True,
                }
            )
        self.send_response(200)
        self.send_header("Content-Type", "application/x-ndjson")
        self.end_headers()
        try:
            if last.get("content") == "LONG":
                for _ in range(200):
                    self.wfile.write(
                        (
                            json.dumps({"message": {"role": "assistant", "content": "mot "}, "done": False}) + "\n"
                        ).encode()
                    )
                    self.wfile.flush()
                    time.sleep(0.05)
                return None
            if body.get("tools") and last["role"] == "user":
                lines = [
                    {
                        "message": {
                            "role": "assistant",
                            "content": "",
                            "tool_calls": [{"function": {"name": "heure", "arguments": {}}}],
                        },
                        "done": False,
                    }
                ]
            else:
                lines = [{"message": {"role": "assistant", "thinking": "je réfléchis"}, "done": False}] + [
                    {"message": {"role": "assistant", "content": word + " "}, "done": False}
                    for word in ["réponse", "du", "flux"]
                ]
            for line in [*lines, {"done": True, "done_reason": "stop", "eval_count": 6, "prompt_eval_count": 5}]:
                self.wfile.write((json.dumps(line) + "\n").encode())
                self.wfile.flush()
        except OSError:
            EVENTS["ferme"].set()


def server(cls):
    s = ThreadingHTTPServer(("127.0.0.1", 0), cls)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    return s


class Conformance:
    """The common checks. Each subclass provides `engine` (the adapter) and `model`."""

    engine = None
    model = "modele-test"

    def body(self, messages=USER, **plus):
        return dict({"model": self.model, "messages": messages, "options": {}}, **plus)

    def flux(self, body, stop=None):
        with engines.InterruptibleStream(lambda: self.engine.chat_stream(body), stop or threading.Event()) as f:
            return list(f)

    def verifier_discuter(self):
        rep = self.engine.chat(self.body(stream=False))
        self.assertIn("réponse", rep["message"]["content"])

    def verifier_flux(self):
        evenements = self.flux(self.body())
        self.assertEqual(
            "".join((e.get("message") or {}).get("content", "") for e in evenements).strip(), "réponse du flux"
        )
        self.assertTrue(evenements[-1].get("done"), "le dernier évènement annonce la fin")

    def verifier_outils(self):
        evenements = self.flux(self.body(tools=TIMES))
        calls = [a for e in evenements for a in (e.get("message") or {}).get("tool_calls", [])]
        self.assertEqual([a["function"]["name"] for a in calls], ["heure"])
        self.assertIsInstance(calls[0]["function"]["arguments"], dict)
        self.assertIn("tools", EVENTS["dernier"])

    def verifier_reflexion(self):
        evenements = self.flux(self.body())
        self.assertIn("je réfléchis", "".join((e.get("message") or {}).get("thinking", "") for e in evenements))

    def verifier_vision(self):
        self.flux(self.body([{"role": "user", "content": "Décris", "images": [PNG]}]))
        envoye = json.dumps(EVENTS["dernier"])
        self.assertIn(PNG, envoye, "l'image est bien transmise au serveur")

    def verifier_embeddings(self):
        v = self.engine.embeddings(self.model, ["a", "bbb"])
        self.assertEqual(len(v), 2)
        self.assertEqual([x[0] for x in v], [1.0, 3.0])

    def verifier_arret(self):
        """As the conversation does: at each event we look at the Stop button, and leaving the stream cuts the connection."""
        EVENTS["ferme"].clear()
        stop = threading.Event()
        threading.Timer(0.4, stop.set).start()
        start = time.time()
        lus = 0
        with engines.InterruptibleStream(
            lambda: self.engine.chat_stream(self.body([{"role": "user", "content": "LONG"}])), stop
        ) as f:
            for _e in f:
                lus += 1
                if stop.is_set():
                    break
        self.assertGreater(lus, 0)
        self.assertLess(time.time() - start, 4)
        self.assertTrue(EVENTS["ferme"].wait(4), "le serveur voit la connexion se fermer : il arrête de générer")

    def verifier_liste(self):
        m = self.engine.models()
        self.assertTrue(m["actif"])
        self.assertIn(self.model, m["installes"])

    def test_grid_is_complete_and_honest(self):
        g = self.engine.grid()
        self.assertEqual(set(g), set(engines.FUNCTIONS))
        for f, (etat, _note) in g.items():
            self.assertIn(etat, engines.STATES, f)
        vue = {x["fonction"]: x for x in self.engine.view()["grille"]}
        self.assertEqual(list(vue), list(engines.FUNCTIONS))
        self.verifier_liste()
        for f, (etat, _note) in g.items():
            if etat not in ("natif", "adapte"):
                continue
            if f in CHECKED_ELSEWHERE:
                continue
            with self.subTest(fonction=f, etat=etat):
                verif = getattr(self, "verifier_" + f, None)
                self.assertIsNotNone(
                    verif,
                    f"{self.engine.id} : « {f} » est déclaré {etat} mais aucune vérification ne le couvre",
                )
                verif()

    # -- the contract (engines.CONTRACT): every engine, whatever its grid says
    def aim(self, port):
        """Points the engine at `port` on this machine (each adapter says how)."""
        raise NotImplementedError

    def test_the_contract_is_implemented(self):
        for name in engines.CONTRACT:
            with self.subTest(operation=name):
                self.assertTrue(callable(getattr(self.engine, name, None)), name)
                if name in engines.REQUIRED:
                    self.assertIsNot(
                        getattr(type(self.engine), name), getattr(engines.Engine, name), f"{name} is the engine's own"
                    )

    def test_a_refusal_is_an_http_error_that_holds_the_server_message(self):
        for how in ("chat", "stream"):
            with self.subTest(how=how), self.assertRaises(urllib.error.HTTPError) as caught:
                if how == "chat":
                    self.engine.chat(self.body([{"role": "user", "content": "ERROR"}], stream=False), timeout=5)
                else:
                    self.flux(self.body([{"role": "user", "content": "ERROR"}]))
            with caught.exception as error:
                self.assertEqual(error.code, 500)
                self.assertIn(REFUSAL, error.read().decode("utf-8"), "the loop shows the server's own words")

    def test_a_silent_engine_times_out(self):
        for how in ("chat", "stream"):
            began = time.time()
            with self.subTest(how=how), self.assertRaises((TimeoutError, urllib.error.URLError)):
                if how == "chat":
                    self.engine.chat(self.body([{"role": "user", "content": "SLOW"}], stream=False), timeout=1)
                else:
                    with self.engine.chat_stream(self.body([{"role": "user", "content": "SLOW"}]), timeout=1) as f:
                        list(f)
            self.assertLess(time.time() - began, SILENCE - 0.5, f"{how}: the timeout is the caller's")

    def test_an_unreachable_engine_says_it_is_off(self):
        self.aim(closed_port())
        try:
            self.assertFalse(self.engine.is_active())
            self.assertFalse(self.engine.models()["actif"])
            with self.assertRaises(urllib.error.URLError):
                self.engine.chat(self.body(stream=False), timeout=2)
            with self.assertRaises(urllib.error.URLError):
                self.flux(self.body())
        finally:
            self.aim(self.s.server_address[1])
        self.assertTrue(self.engine.is_active(), "pointed back at the fake server")

    def test_undeclared_function_does_not_lie(self):
        """A function marked "no" or "not_tested" is never presented as acquired: the note explains it or the state says so."""
        for f, (etat, note) in self.engine.grid().items():
            if etat in ("non", "non_teste"):
                self.assertTrue(note, f"{f} : {etat} sans explication")


class OllamaAdapter(Conformance, unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.s = server(FakeOllama)
        cls.ancien = _m.OLLAMA
        _m.OLLAMA = "http://127.0.0.1:%d" % cls.s.server_address[1]
        cls.engine = engines.ENGINES["ollama"]

    @classmethod
    def tearDownClass(cls):
        _m.OLLAMA = cls.ancien
        cls.s.shutdown()

    def aim(self, port):
        _m.OLLAMA = "http://127.0.0.1:%d" % port


class OpenAIBase(Conformance):
    id = ""
    server_class = FauxOpenAI

    @classmethod
    def setUpClass(cls):
        cls.s = server(cls.server_class)
        cls.ancien = dict(engines.CONTEXT)
        cls.dossier = Path(tempfile.mkdtemp(dir=_TEMP))
        engines.CONTEXT.update(donnees=lambda: cls.dossier, en_docker=lambda: False, hors_ligne=lambda: False)
        cls.engine = engines.ENGINES[cls.id]
        cls.aim(cls, cls.s.server_address[1])

    @classmethod
    def tearDownClass(cls):
        engines.CONTEXT.update(cls.ancien)
        cls.s.shutdown()

    def aim(self, port):
        ml.configure(self.id, adresse="http://127.0.0.1:%d" % port)


class LlamaCppAdapter(OpenAIBase, unittest.TestCase):
    id = "llamacpp"  # with an address: it is llama.cpp's OpenAI adapter, with no program to launch


class ExternalServerAdapter(OpenAIBase, unittest.TestCase):
    id = "openai"


class ManagedServerBase(OpenAIBase):
    """A server Lutin installs and starts itself: its address is 127.0.0.1 and the port of its settings."""

    def aim(self, port):
        ml.configure(self.id, **{f"port_{self.id}": port})


class ExLlamaV3Adapter(ManagedServerBase, unittest.TestCase):
    id = "exllamav3"


class LMStudioAdapter(ManagedServerBase, unittest.TestCase):
    id = "lmstudio"


class ColibriAdapter(ManagedServerBase, unittest.TestCase):
    id = "colibri"


class OnlineBase(OpenAIBase):
    """An online provider (ADR 0047), pointed at the fake server, with a made-up key and the model chosen."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        found = [online.model("modele-test", capabilities=("tools", "thinking", "vision"))]
        cls.patches = [
            mock.patch.object(engines.ENGINES[cls.id], "_read_list", lambda: cls.engine._json("/models") and found)
        ]
        for patch in cls.patches:
            patch.start()
        cls.engine.set_key("made-up")
        cls.engine.choose(["modele-test"])

    @classmethod
    def tearDownClass(cls):
        for patch in cls.patches:
            patch.stop()
        cls.engine.__dict__.pop("base", None)
        super().tearDownClass()

    def aim(self, port):
        engines.ENGINES[self.id].base = "http://127.0.0.1:%d/v1" % port
        engines.ENGINES[self.id].forget_list()


class OpenAIOnlineAdapter(OnlineBase, unittest.TestCase):
    id = "openai_online"


class OpenRouterAdapter(OnlineBase, unittest.TestCase):
    id = "openrouter"


class MistralAdapter(OnlineBase, unittest.TestCase):
    id = "mistral"


class GeminiAdapter(OnlineBase, unittest.TestCase):
    id = "gemini"


class AnthropicAdapter(OnlineBase, unittest.TestCase):
    id = "anthropic"
    server_class = FakeAnthropic


ONLINE = (OpenAIOnlineAdapter, OpenRouterAdapter, MistralAdapter, GeminiAdapter, AnthropicAdapter)
ADAPTERS = (
    OllamaAdapter,
    LlamaCppAdapter,
    ExternalServerAdapter,
    ExLlamaV3Adapter,
    LMStudioAdapter,
    ColibriAdapter,
    *ONLINE,
)


class Guard(unittest.TestCase):
    def test_every_engine_plays_the_suite(self):
        """A new engine joins `engines.ENGINES` and this suite in the same change."""
        played = {adapter.id if adapter is not OllamaAdapter else "ollama" for adapter in ADAPTERS}
        self.assertEqual(played, set(engines.ENGINES))
        self.assertEqual(
            len(played), 11, "five managed engines, the connected server (D-3), five online providers (D-4)"
        )

    def test_each_declared_function_covered(self):
        for ident in engines.ENGINES:
            for f in engines.FUNCTIONS:
                etat = engines.ENGINES[ident].grid()[f][0]
                if etat in ("natif", "adapte") and f not in CHECKED_ELSEWHERE:
                    self.assertTrue(
                        hasattr(Conformance, "verifier_" + f), f"{ident} : aucune vérification pour « {f} »"
                    )


if __name__ == "__main__":
    unittest.main()
