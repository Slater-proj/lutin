"""Speech written down on this machine (lutin.speech): a dictation, and a recording attached to a message.

Against a fake Ollama (tests/test_engine.py) and a fake llama-server, both here; no real model and no real voice. What is fixed:
who hears and in which order, that a recording is recognised by its content, that a dictation is never written on the disk, that
a voice never leaves this machine whatever a project allows, and that nothing is a dead end: each refusal says what to do."""

import base64
import json
import struct
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from email.parser import BytesParser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import ClassVar
from unittest import mock

import test_engine as T  # the fake engine and a server (imported as a module: its tests do not run here)

from lutin import addons, attachments, engines, gate, gguf_header, gguf_model, locality, outbound_policy, speech
from lutin import addons_voicestudio as voicestudio
from lutin.agent import ollama
from lutin.openai_engine import OpenAIEngine, to_openai

HEARING, DEAF = "gemma-ears:4b", "qwen3.8:27b"


def wav(seconds=0.1, tone=0):
    samples = struct.pack("<h", tone) * int(16000 * seconds)
    head = (
        b"RIFF"
        + struct.pack("<I", 36 + len(samples))
        + b"WAVEfmt "
        + struct.pack("<IHHIIHH", 16, 1, 1, 16000, 32000, 2, 16)
    )
    return head + b"data" + struct.pack("<I", len(samples)) + samples


MP3 = b"ID3\x04\x00\x00\x00\x00\x00\x00" + b"\xff\xfb\x90\x00" + bytes(400)
FLAC = b"fLaC" + bytes(60)
HEARD = []  # what a fake engine was given: {path, fields, file, name} for a form, {path, body} for JSON
ANSWER = {"text": "bonjour tout le monde", "code": 200}


def form_of(handler):
    """The fields and the file of a form, read as a server does."""
    raw = handler.rfile.read(int(handler.headers.get("Content-Length") or 0))
    message = BytesParser().parsebytes(b"Content-Type: " + handler.headers["Content-Type"].encode() + b"\r\n\r\n" + raw)
    entry = {"path": handler.path, "fields": {}, "file": b"", "name": "", "key": handler.headers.get("Authorization")}
    for part in message.get_payload():
        name = part.get_param("name", header="content-disposition")
        if name == "file":
            entry["file"], entry["name"] = part.get_payload(decode=True), part.get_filename()
        else:
            entry["fields"][name] = part.get_payload()
    return entry


def reply(handler, code, value):
    data = json.dumps(value).encode("utf-8")
    handler.send_response(code)
    handler.send_header("Content-Type", "application/json")
    handler.send_header("Content-Length", str(len(data)))
    handler.end_headers()
    handler.wfile.write(data)


_ollama_post = T.FakeOllama.do_POST


def ollama_that_hears(handler):
    """The fake Ollama, with `/v1/audio/transcriptions` as its documentation gives it."""
    if handler.path != "/v1/audio/transcriptions":
        return _ollama_post(handler)
    HEARD.append(form_of(handler))
    if ANSWER["code"] != 200:
        return reply(handler, ANSWER["code"], {"error": {"message": "the model cannot do it"}})
    return reply(handler, 200, {"text": ANSWER["text"]})


class FakeLlama(BaseHTTPRequestHandler):
    """A llama-server: `MODELS` is what it lists ({name: input_modalities or None}), `PROPS` its `/props`."""

    MODELS: ClassVar[dict] = {}
    PROPS: ClassVar[dict] = {}
    OLD = False

    def log_message(self, *a):
        pass

    def do_GET(self):
        if self.path.endswith("/v1/models"):
            entries = [
                {"id": name, **({"architecture": {"input_modalities": reads}} if reads else {})}
                for name, reads in self.MODELS.items()
            ]
            return reply(self, 200, {"data": entries})
        if self.path.startswith("/props"):
            return reply(self, 200, self.PROPS)
        return reply(self, 404, {})

    def do_POST(self):
        if self.path.endswith("/audio/transcriptions"):
            entry = form_of(self)
            if self.OLD:
                return reply(self, 404, {"error": {"message": "File Not Found"}})
            HEARD.append(entry)
            if ANSWER["code"] != 200:
                return reply(self, ANSWER["code"], {"error": {"message": "the request exceeds the context size"}})
            return reply(self, 200, {"text": ANSWER["text"]})
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)))
        HEARD.append({"path": self.path, "body": body})
        if not body.get("stream"):
            return reply(self, 200, {"choices": [{"message": {"content": ANSWER["text"]}, "finish_reason": "stop"}]})
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        self.wfile.write(
            b'data: {"choices": [{"delta": {"content": "I heard a voice."}, "finish_reason": "stop"}]}\n\ndata: [DONE]\n\n'
        )
        return None


def send(path, data, headers=None):
    """POST a file to /api/v1: (status, answer or error)."""
    request = urllib.request.Request(
        T.BASE + "/api/v1" + path,
        data=data,
        headers={"X-Token": T.A.TOKEN, "Content-Type": "application/octet-stream", **(headers or {})},
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return response.status, json.loads(response.read())
    except urllib.error.HTTPError as refused:
        with refused:
            return refused.code, json.loads(refused.read())["error"]


class Speech(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), FakeLlama)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.addClassCleanup(cls.server.server_close)
        cls.addClassCleanup(cls.server.shutdown)
        hears = mock.patch.object(T.FakeOllama, "do_POST", ollama_that_hears)
        hears.start()
        cls.addClassCleanup(hears.stop)

    def setUp(self):
        HEARD.clear()
        ANSWER.update(text="bonjour tout le monde", code=200)
        FakeLlama.MODELS, FakeLlama.PROPS, FakeLlama.OLD = {}, {}, False
        self.forget()
        self.addCleanup(self.forget)
        self.addCleanup(T.regler, {"moteur": "ollama", "modele": DEAF})
        # no other engine of the machine that runs the tests is ever asked
        self.others(engines.by_id("ollama"))

    def others(self, *known):
        patched = mock.patch.object(engines, "entries", lambda: list(known))
        patched.start()
        self.addCleanup(patched.stop)

    @staticmethod
    def forget():
        T.CAPACITES_FAUX.clear()
        ollama.CAPABILITIES.clear()
        ollama.RELAYED.clear()
        T.INSTALLES[:] = [DEAF]
        for kept in attachments.folder().glob("*") if attachments.folder().is_dir() else ():
            kept.unlink()

    @staticmethod
    def install_ears(name=HEARING):
        T.INSTALLES.append(name)
        T.CAPACITES_FAUX[name] = ["completion", "audio"]
        ollama.CAPABILITIES.clear()

    def llama(self, **models):
        """llama.cpp, at the address of the fake server, answers the conversations."""
        FakeLlama.MODELS = models
        engine = engines.by_id("llamacpp")
        address = "http://127.0.0.1:%d/v1" % self.server.server_address[1]
        patched = mock.patch.object(engine, "config", lambda: {"url": address, "cle": "k3y"})
        patched.start()
        self.addCleanup(patched.stop)
        for cache in ("_hears_cache", "_window_cache", "_template_cache"):
            engine.__dict__.pop(cache, None)
        self.others(engine)
        T.regler({"moteur": "llamacpp", "modele": next(iter(models))})
        return engine

    # -- a recording is recognised by what it is

    def test_a_recording_is_known_by_its_first_bytes(self):
        self.assertEqual([speech.kind_of(data) for data in (wav(), MP3, FLAC, MP3[10:])], ["wav", "mp3", "flac", "mp3"])
        others = (
            b"",
            b"RIFF1234WEBPVP8 ",
            b"ID3 is a tag",
            "é".encode("utf-16"),
            b"\xff\xd8\xff\xe0JFIF",
            b"%PDF-1.7",
            b"text",
        )
        self.assertEqual([speech.kind_of(data) for data in others], [None] * len(others))

    # -- a dictation

    def test_nothing_that_hears_says_what_to_install(self):
        self.assertEqual(T.appel("GET", "/speech"), {"available": False, "by": "", "main": False})
        status, error = send("/speech/transcriptions", wav())
        self.assertEqual((status, error["code"]), (409, "nothing_hears"))
        self.assertIn("Installe un modèle qui entend", error["message"])

    def test_ollama_writes_a_dictation_down_with_the_model_that_announces_it_hears(self):
        self.install_ears()
        self.assertEqual(T.appel("GET", "/speech"), {"available": True, "by": HEARING, "main": False})
        self.assertEqual(HEARD, [], "asking what hears sends nothing and loads nothing")
        status, answer = send("/speech/transcriptions", wav())
        self.assertEqual((status, answer), (200, {"text": "bonjour tout le monde", "by": HEARING}))
        self.assertEqual((HEARD[0]["fields"]["model"], HEARD[0]["file"]), (HEARING, wav()))
        self.assertFalse(attachments.folder().is_dir() and any(attachments.folder().iterdir()), "nothing on the disk")

    def test_the_model_that_answers_comes_first(self):
        self.install_ears()
        self.install_ears("other-ears:1b")
        self.assertEqual(T.appel("GET", "/speech?model=" + HEARING), {"available": True, "by": HEARING, "main": True})

    def test_a_model_that_ollama_runs_in_its_cloud_never_gets_a_voice(self):
        self.install_ears("gemma-ears:4b-cloud")
        self.assertFalse(T.appel("GET", "/speech")["available"])
        self.install_ears("renamed")
        with mock.patch.object(ollama.agent, "ollama_json", self.relayed(ollama.agent.ollama_json)):
            self.assertFalse(engines.by_id("ollama").hears("renamed"), "its name does not say it, Ollama does")

    @staticmethod
    def relayed(real):
        def call(path, body=None, timeout=8):
            answer = real(path, body, timeout)
            return dict(answer, remote_host="https://ollama.com") if path == "/api/show" else answer

        return call

    def test_what_is_not_a_recording_and_what_is_too_big_are_refused(self):
        self.install_ears()
        for data in (b"", b"hello", b"%PDF-1.7 something"):
            status, error = send("/speech/transcriptions", data)
            self.assertEqual((status, error["code"]), (400, "invalid_request"), data)
        status, error = send("/speech/transcriptions", wav() + bytes(speech.DICTATION_MAX))
        self.assertEqual((status, error["code"]), (413, "too_large"))
        self.assertEqual(HEARD, [])

    def test_a_kind_ollama_does_not_read_is_asked_again_in_wav(self):
        self.install_ears()
        status, error = send("/speech/transcriptions", MP3)
        self.assertEqual((status, error["code"]), (409, "needs_wav"))
        self.assertEqual(HEARD, [])

    def test_an_engine_that_fails_says_why_without_the_sound(self):
        self.install_ears()
        ANSWER["code"] = 400
        status, error = send("/speech/transcriptions", wav())
        self.assertEqual((status, error["code"]), (400, "invalid_request"))
        self.assertIn(HEARING, error["message"])
        self.assertIn("the model cannot do it", error["message"])

    def test_the_marks_of_a_speech_model_are_taken_off(self):
        for written, wanted in (
            ("language French<asr_text>Bonjour à tous", "Bonjour à tous"),
            ("<think>hm</think> Hello.", "Hello."),
            ("The language is <b>", "The language is <b>"),
            (None, ""),
        ):
            self.assertEqual(speech.cleaned(written), wanted)

    def test_voicestudio_writes_it_down_when_it_is_set_up_and_running(self):
        with (
            mock.patch.object(addons, "actif", lambda ident: ident == voicestudio.IDENT),
            mock.patch.object(addons, "_port_open", lambda host, port: host == "127.0.0.1"),
            mock.patch.object(
                voicestudio, "_request", return_value=(200, "application/json", b'{"text": " salut "}')
            ) as asked,
        ):
            self.assertEqual(T.appel("GET", "/speech")["by"], "VoiceStudio")
            self.assertEqual(send("/speech/transcriptions", MP3), (200, {"text": "salut", "by": "VoiceStudio"}))
        self.assertEqual(asked.call_args.kwargs["fichier"], ("file", "recording.mp3", MP3))
        self.assertFalse(voicestudio.ready(), "not set up: not used")

    # -- llama-server

    def test_llama_server_says_which_model_hears(self):
        engine = self.llama(ears=["text", "audio"], eyes=["text", "image"], old=None)
        self.assertEqual([engine.hears(name) for name in ("ears", "eyes", "old")], [True, False, False])
        engine.__dict__.pop("_hears_cache")
        FakeLlama.PROPS = {"modalities": {"vision": False, "audio": True}}
        self.assertTrue(engine.hears("old"), "a server without `architecture` says it in /props")
        self.assertEqual(send("/speech/transcriptions", MP3)[1], {"text": "bonjour tout le monde", "by": "ears"})
        self.assertEqual((HEARD[0]["name"], HEARD[0]["key"]), ("recording.mp3", "Bearer k3y"))

    def test_a_server_without_the_route_is_asked_in_a_chat(self):
        self.llama(ears=["text", "audio"])
        FakeLlama.OLD = True
        self.assertEqual(send("/speech/transcriptions", wav())[1]["text"], "bonjour tout le monde")
        parts = HEARD[0]["body"]["messages"][0]["content"]
        self.assertEqual(
            parts[1],
            {"type": "input_audio", "input_audio": {"data": base64.b64encode(wav()).decode(), "format": "wav"}},
        )
        self.assertEqual(HEARD[0]["body"]["chat_template_kwargs"], {"enable_thinking": False})

    def test_the_managed_server_knows_it_from_the_projector_without_starting(self):
        folder = Path(tempfile.mkdtemp(prefix="lutin-ears-"))
        for name, says in (("ears", True), ("eyes", False)):
            gguf_header.write(folder / (name + ".gguf"), {"general.architecture": "llama"})
            gguf_header.write(
                folder / ("mmproj-" + name + ".gguf"), {"general.architecture": "clip", "clip.has_audio_encoder": says}
            )
        gguf_header.write(folder / "plain.gguf", {"general.architecture": "llama"})
        engine = engines.by_id("llamacpp")
        with (
            mock.patch.object(engine, "is_external", lambda: False),
            mock.patch.object(engine, "models_folder", lambda: folder),
            mock.patch.object(engine, "shared", dict),
            mock.patch.object(engine, "start", side_effect=AssertionError("no model is loaded to answer")),
        ):
            self.assertEqual(
                [engine.hears(name) for name in ("ears", "eyes", "plain", "missing")], [True, False, False, False]
            )
        self.assertFalse(gguf_model.projector_hears(folder / "missing.gguf"))

    def test_the_managed_server_is_held_while_it_listens(self):
        engine = engines.by_id("llamacpp")
        with (
            mock.patch.object(engine, "_ensure_server", return_value=True) as ensured,
            mock.patch.object(engine, "_answer_finished") as finished,
            mock.patch.object(OpenAIEngine, "transcribe", side_effect=OSError("gone")),
            self.assertRaises(OSError),
        ):
            engine.transcribe(wav(), "wav", "ears", 8192)
        self.assertEqual(ensured.call_args.args[0], {"model": "ears", "options": {"num_ctx": 8192}})
        finished.assert_called_once()

    # -- a voice stays on this machine

    def test_no_policy_lets_a_recording_leave(self):
        class Elsewhere(OpenAIEngine):
            id, name = "elsewhere", "Elsewhere"

            def address(self):
                return "http://192.0.2.7:8080/v1"

            def hears(self, model):
                return True

            def _open(self, request, timeout):
                raise AssertionError("nothing may be sent")

        engine = Elsewhere()
        body = {
            "model": "m",
            "messages": [{"role": "user", "content": "x", "audio": [{"data": "AA", "format": "wav"}]}],
        }
        for place in (locality.LOCAL_NETWORK, locality.INTERNET, locality.PAIRED_MACHINE):
            with (
                mock.patch.object(gate, "place_of", lambda *_, place=place: place),
                mock.patch.object(outbound_policy, "allows", lambda *_: True),
            ):
                self.assertFalse(speech.here(engine))
                for call in (
                    lambda: gate.transcribe(engine, wav(), "wav", "m", 0, 5),
                    lambda: gate.chat(engine, body, 5, gate.SERVING),
                    lambda: gate.chat_stream(engine, body, 5, gate.SERVING),
                ):
                    with self.assertRaises(gate.Refused) as refused:
                        call()
                    self.assertEqual(refused.exception.rule, gate.RECORDING)
        with mock.patch.object(gate, "refusal", lambda *_: None), self.assertRaises(gate.Refused):
            gate.paired({"nom": "attic", "adresse": "http://192.0.2.8:8777"}, body, lambda: self.fail("sent"))

    def test_an_online_engine_or_a_machine_in_front_never_hears(self):
        settings = dict(T.A.settings(), modele=HEARING)
        self.install_ears()
        engine = engines.by_id("ollama")
        with mock.patch.object(engine, "online", True, create=True):
            self.assertIsNone(speech.way(settings))
        with mock.patch.object(engine, "audio_in_chat", True):
            self.assertTrue(speech.heard_by(settings))
            routed = mock.Mock(local=engine)
            type(routed).routes = True
            with mock.patch.object(speech, "_engine_of", lambda _: routed):
                self.assertFalse(speech.heard_by(settings))
                self.assertEqual(speech.way(settings).name, HEARING, "the engine here still writes it down")

    def test_a_recording_is_refused_for_a_conversation_of_another_machine(self):
        with (
            mock.patch("lutin.api_v1.remote._host", lambda ident: {"id": ident}),
            mock.patch("lutin.api_v1.remote._relay_json_raw", side_effect=AssertionError("sent")),
        ):
            status, error = send("/machines/abc/attachments", wav(), {"X-Name": "memo.wav"})
        self.assertEqual(status, 400)
        self.assertIn("ne quitte pas cette machine", error["message"])
        with self.assertRaises(ValueError):
            attachments.save(wav(), "memo.wav")  # the door the paired machine has here

    # -- a recording attached to a message

    def test_it_is_written_down_when_the_model_does_not_hear(self):
        self.install_ears()
        status, made = send("/attachments", wav(), {"X-Name": "memo.txt"})
        self.assertEqual((status, made["recording"], made["characters"]), (201, "transcribed", 21))
        self.assertRegex(made["id"], r"^[0-9a-f]{20}\.wav$", "named from its content, not from its name")
        self.assertEqual(len(HEARD), 1)
        self.assertEqual(send("/attachments", wav(), {"X-Name": "again.wav"})[1]["id"], made["id"])
        self.assertEqual(len(HEARD), 1, "the same recording is written down once")
        T.chat("What does it say?", pieces=[{"id": made["id"], "nom": "memo.wav"}], reponses=[[{"content": "Hello."}]])
        said = next(m for m in reversed(T.RECUES[-1]["messages"]) if m["role"] == "user")
        self.assertIn("bonjour tout le monde", said["content"])
        self.assertIn("Transcription de l'enregistrement joint : memo.wav", said["content"])
        self.assertNotIn("audio", said)

    def test_it_is_refused_when_nothing_hears_and_nothing_is_kept(self):
        status, error = send("/attachments", wav(), {"X-Name": "memo.wav"})
        self.assertEqual((status, error["code"]), (409, "nothing_hears"))
        self.install_ears()
        self.assertEqual(send("/attachments", FLAC, {"X-Name": "memo.flac"})[1]["code"], "needs_wav")
        ANSWER["text"] = "  "
        self.assertIn("Aucune parole", send("/attachments", wav(), {"X-Name": "memo.wav"})[1]["message"])
        self.assertFalse(attachments.folder().is_dir() and any(attachments.folder().iterdir()))

    def test_a_model_that_hears_gets_the_sound_itself(self):
        self.llama(ears=["text", "audio"], deaf=["text"])
        status, made = send("/attachments", MP3, {"X-Name": "memo.mp3"})
        self.assertEqual((status, made["recording"], made["characters"]), (201, "heard", 0))
        self.assertEqual(HEARD, [], "nothing is written down")
        conversation = T.appel("POST", "/conversations", {}, attendu=201)["id"]
        T.chat("Listen", conversation, pieces=[{"id": made["id"], "nom": "memo.mp3"}])
        parts = self.sent()
        self.assertEqual(parts[1]["input_audio"], {"data": base64.b64encode(MP3).decode(), "format": "mp3"})
        self.assertIn("memo.mp3", parts[0]["text"])
        stored = T.appel("GET", "/conversations/" + conversation)["messages"][0]
        self.assertEqual(stored["pieces"], [{"id": made["id"], "nom": "memo.mp3"}])
        self.assertNotIn("audio", stored)
        self.assertEqual(T.texte_de(self.next_turn(conversation, "deaf")), "I heard a voice.")

    def next_turn(self, conversation, model):
        """The same conversation answered by a model that does not hear: the recording is still in the last messages."""
        HEARD.clear()
        events = T.chat("And then?", conversation, modele=model)
        told = " ".join(str(m["content"]) for m in HEARD[-1]["body"]["messages"])
        self.assertNotIn("input_audio", told)
        self.assertIn("ce modèle ne l'entend pas", told)
        return events

    @staticmethod
    def sent():
        bodies = [
            entry["body"] for entry in HEARD if entry["path"].endswith("/chat/completions") and entry["body"]["stream"]
        ]
        return next(m["content"] for m in reversed(bodies[0]["messages"]) if m["role"] == "user")

    def test_a_turn_writes_down_what_its_model_does_not_hear(self):
        """Attached for a model that hears, then sent to one that does not: its words are written down before the answer."""
        self.llama(deaf=["text"], ears=["text", "audio"])
        made = send("/attachments?model=ears", wav(), {"X-Name": "memo.wav"})[1]
        self.assertEqual(made["recording"], "heard")
        events = T.chat("Listen", pieces=[{"id": made["id"], "nom": "memo.wav"}], modele="deaf")
        told = [e["texte"] for e in events if e["type"] == "info"]
        self.assertTrue(any("Je transcris « memo.wav »" in line for line in told), told)
        self.assertIn("bonjour tout le monde", self.sent())

    def test_the_sound_becomes_a_part_and_a_missing_file_does_not_stop_the_turn(self):
        one = {"role": "user", "content": "x", "audio": [{"data": "AA==", "format": "wav"}]}
        self.assertEqual(
            to_openai({"messages": [one]})["messages"][0]["content"],
            [{"type": "text", "text": "x"}, {"type": "input_audio", "input_audio": {"data": "AA==", "format": "wav"}}],
        )
        gone = [{"role": "user", "content": "x", "audio": ["f" * 20 + ".wav"]}]
        self.assertEqual(attachments.with_recordings(gone, lambda: True), [{"role": "user", "content": "x"}])
        self.assertIn("ne peut pas écouter", attachments.with_recordings(gone, lambda: False)[0]["content"])
        plain = [{"role": "user", "content": "x"}]
        self.assertIs(attachments.with_recordings(plain, lambda: self.fail("asked for nothing")), plain)


if __name__ == "__main__":
    unittest.main()
