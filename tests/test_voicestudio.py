"""The VoiceStudio add-on: check, voices, reading aloud with agreement, transcription, cloning with a permission declaration, API key,
guard rails. Against a FAKE VoiceStudio (the real application is not started by the tests: see docs/VALIDATION)."""

import json
import os
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import context  # noqa: F401

_TEMP = Path(tempfile.mkdtemp(prefix="lutin-voix-"))
for key, value in {
    "LUTIN_RACINE": str(_TEMP / "projet"),
    "LUTIN_DONNEES": str(_TEMP / "donnees"),
    "LUTIN_MEMOIRE": str(_TEMP / "memoire"),
    "LUTIN_SANS_DEMARRAGE": "1",
    "LUTIN_SANS_GARDE": "1",
    "LUTIN_WEB_LOCAL": "1",
}.items():
    os.environ.setdefault(key, value)
(_TEMP / "projet").mkdir(exist_ok=True)

from lutin import addons, addons_voicestudio as vs  # noqa: E402
from lutin import core as _m  # noqa: E402
from lutin import change_review  # noqa: E402

AUDIO = b"RIFF" + b"\x00" * 400
SERVICE = {}


class FakeVoiceStudio(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _reply(self, code, body, content_type="application/json"):
        d = body if isinstance(body, bytes) else json.dumps(body).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(d)))
        self.end_headers()
        self.wfile.write(d)

    def _body(self):
        return self.rfile.read(int(self.headers.get("Content-Length") or 0))

    def _entry(self, body=b""):
        SERVICE["appels"].append(
            {
                "methode": self.command,
                "chemin": self.path,
                "corps": body,
                "auth": self.headers.get("Authorization", ""),
                "type": self.headers.get("Content-Type", ""),
            }
        )
        if SERVICE.get("cle") and self.headers.get("Authorization") != "Bearer " + SERVICE["cle"]:
            self._reply(401, {"detail": "API key required"})
            return False
        return True

    def do_GET(self):
        if not self._entry():
            return None
        if self.path == "/v1/audio/voices":
            voices = [
                {"voice_id": "p1", "id": "p1", "name": "Narrateur", "type": "profile", "language": "fr"},
                {"voice_id": "p2", "id": "p2", "name": "Anna", "type": "profile", "language": "en"},
            ]
            return self._reply(200, {"data": voices} if SERVICE.get("enveloppe") else voices)
        self._reply(404, {"detail": "nope"})
        return None

    def do_POST(self):
        body = self._body()
        if not self._entry(body):
            return None
        if self.path == "/v1/audio/speech":
            if SERVICE.get("erreur_deguisee"):
                return self._reply(200, {"error": {"message": "moteur non chargé"}})
            if SERVICE.get("refus"):
                return self._reply(400, {"error": {"message": "voix inconnue", "type": "invalid_request_error"}})
            return self._reply(200, AUDIO, "audio/wav")
        if self.path == "/v1/audio/transcriptions":
            return self._reply(200, {"text": SERVICE.get("texte", "bonjour tout le monde")})
        if self.path == "/profiles":
            return self._reply(200, {"id": "nouveau1", "name": "x"})
        if self.path.endswith("/attestation"):
            return self._reply(500 if SERVICE.get("attestation_en_panne") else 200, {"ok": True})
        self._reply(404, {"detail": "nope"})
        return None


class VoiceStudio(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), FakeVoiceStudio)
        cls.port = cls.server.server_address[1]
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        SERVICE.clear()
        SERVICE["appels"] = []
        for f in addons.folder_data().rglob("*"):
            if f.is_file():
                f.unlink()
        addons.save_settings(vs.IDENT, {"port": str(self.port), "cle": "", "format": "wav"})
        addons.activate(vs.IDENT, True)
        self.project = _m.ROOT
        (self.project / "voix.wav").write_bytes(b"RIFFxxxx")

    def make_ctx(self, granted=True, **extra):
        self.agreements = []
        return dict(
            {"accord": lambda t, d, df, auto=False: (self.agreements.append((t, d, auto)), granted)[1]}, **extra
        )

    # --- activation and check
    def test_check_counts_the_voices_and_activation_needs_a_service_that_answers(self):
        v = addons.check(vs.IDENT)
        self.assertTrue(v["ok"], v)
        self.assertIn("2 voix", v["etapes"][0]["message"])
        addons.activate(vs.IDENT, False)
        addons.save_settings(vs.IDENT, {"port": "1"})
        with self.assertRaises(addons.AddonError) as e:
            addons.activate(vs.IDENT, True)
        self.assertIn("ne répond pas", str(e.exception))
        self.assertFalse(addons.actif(vs.IDENT))

    def test_invalid_port(self):
        addons.save_settings(vs.IDENT, {"port": "abc"})
        with self.assertRaises(_m.ToolError):
            vs.list_voices()

    def test_both_forms_of_voice_list(self):
        for wrapper in (False, True):
            SERVICE["enveloppe"] = wrapper
            self.assertEqual([v["nom"] for v in vs.list_voices()], ["Narrateur", "Anna"])
        self.assertIn("Narrateur (id : p1) · fr", vs.text_voices())

    def test_tools_unusable_when_the_add_on_is_off(self):
        addons.activate(vs.IDENT, False)
        for name in ("voix_liste", "voix_parler", "voix_transcrire", "voix_cloner"):
            with self.assertRaises(_m.ToolError, msg=name):
                change_review._call_tool(name, {"texte": "x"}, self.make_ctx())

    # --- reading aloud
    def test_speaking_asks_for_agreement_creates_and_attaches_the_file(self):
        make_ctx = self.make_ctx()
        res = change_review._call_tool(
            "voix_parler", {"texte": "Bonjour à tous", "voix": "Narrateur", "vitesse": 1.5, "langue": "fr"}, make_ctx
        )
        self.assertIn("Audio créé", res)
        self.assertEqual(len(self.agreements), 1)
        self.assertFalse(self.agreements[0][2], "pas d'accord automatique sans la case")
        sent = next(a for a in SERVICE["appels"] if a["chemin"] == "/v1/audio/speech")
        body = json.loads(sent["corps"])
        self.assertEqual(
            (body["input"], body["voice"], body["response_format"], body["speed"], body["language"]),
            ("Bonjour à tous", "Narrateur", "wav", 1.5, "fr"),
        )
        file_path = Path(make_ctx["fichiers_joints"][0])
        self.assertEqual(file_path.read_bytes(), AUDIO)
        self.assertTrue(file_path.name.endswith(".wav") and "bonjour" in file_path.name)

    def test_speaking_refused_nothing_is_sent(self):
        res = vs.speak_tool({"texte": "Salut"}, self.make_ctx(granted=False))
        self.assertIn("Refusé", res)
        self.assertEqual([a for a in SERVICE["appels"] if a["chemin"] == "/v1/audio/speech"], [])

    def test_speaking_automatic_commands_box(self):
        vs.speak_tool({"texte": "Salut"}, self.make_ctx(auto_commandes=True))
        self.assertTrue(self.agreements[0][2])

    def test_speaking_guard_rails(self):
        for args in ({"texte": ""}, {"texte": "x" * 5000}, {"texte": "ok", "format": "exe"}):
            with self.assertRaises(_m.ToolError, msg=str(args)[:30]):
                vs.speak_tool(args, self.make_ctx())
        self.assertEqual(self.agreements, [])

    def test_speaking_service_errors_are_readable(self):
        SERVICE["refus"] = True
        with self.assertRaises(_m.ToolError) as e:
            vs.speak_tool({"texte": "Salut", "voix": "inconnue"}, self.make_ctx())
        self.assertIn("voix inconnue", str(e.exception))
        SERVICE["refus"] = False
        SERVICE["erreur_deguisee"] = True
        with self.assertRaises(_m.ToolError) as e:
            vs.speak_tool({"texte": "Salut"}, self.make_ctx())
        self.assertIn(
            "moteur non chargé", str(e.exception), "une erreur en JSON n'est pas enregistrée comme un fichier audio"
        )

    # --- API key
    def test_key_sent_and_never_shown(self):
        SERVICE["cle"] = "secret-tres-long-1234"
        with self.assertRaises(_m.ToolError) as e:
            vs.list_voices()
        self.assertIn("clé API", str(e.exception))
        self.assertNotIn("secret-tres-long", str(e.exception))
        addons.save_settings(vs.IDENT, {"cle": "secret-tres-long-1234"})
        self.assertEqual(len(vs.list_voices()), 2)
        self.assertEqual(SERVICE["appels"][-1]["auth"], "Bearer secret-tres-long-1234")
        self.assertNotIn(
            "secret-tres-long",
            json.dumps(addons.describe(vs.IDENT), default=str),
            "la clé n'est jamais renvoyée à la page",
        )

    # --- transcription
    def test_transcribing_sends_the_file_as_multipart(self):
        res = vs.transcribe_tool({"chemin": "voix.wav", "langue": "fr"}, self.make_ctx())
        self.assertIn("bonjour tout le monde", res)
        sent = next(a for a in SERVICE["appels"] if a["chemin"] == "/v1/audio/transcriptions")
        self.assertTrue(sent["type"].startswith("multipart/form-data; boundary="))
        self.assertIn(b'name="file"; filename="voix.wav"', sent["corps"])
        self.assertIn(b"RIFFxxxx", sent["corps"])
        self.assertIn(b'name="language"\r\n\r\nfr', sent["corps"])

    def test_transcribing_silence_and_file_refusals(self):
        SERVICE["texte"] = "  "
        self.assertIn("rien entendu", vs.transcribe_tool({"chemin": "voix.wav"}, self.make_ctx()))
        (self.project / "notes.txt").write_text("x", encoding="utf-8")
        for path in ("notes.txt", "absent.wav", "", "../../etc/passwd.wav"):
            with self.assertRaises(_m.ToolError, msg=path):
                vs.transcribe_tool({"chemin": path}, self.make_ctx())

    def test_transcribing_audio_generated_earlier(self):
        make_ctx = self.make_ctx()
        vs.speak_tool({"texte": "Salut"}, make_ctx)
        self.assertIn("bonjour", vs.transcribe_tool({"chemin": make_ctx["fichiers_joints"][0]}, self.make_ctx()))

    # --- cloning
    def test_cloning_requires_the_base_and_agreement_even_automatically(self):
        for args in (
            {"nom": "Moi", "chemin": "voix.wav"},
            {"nom": "Moi", "chemin": "voix.wav", "base": "peut-etre"},
            {"nom": "", "chemin": "voix.wav", "base": "ma_voix"},
        ):
            with self.assertRaises(_m.ToolError, msg=str(args)):
                vs.clone_tool(args, self.make_ctx())
        self.assertEqual(self.agreements, [])
        self.assertEqual([a for a in SERVICE["appels"] if a["chemin"] == "/profiles"], [])
        make_ctx = self.make_ctx(granted=False, auto_commandes=True, auto_ecriture=True)
        res = vs.clone_tool({"nom": "Moi", "chemin": "voix.wav", "base": "ma_voix"}, make_ctx)
        self.assertIn("Refusé", res)
        self.assertFalse(self.agreements[0][2], "l'accord automatique ne vaut jamais pour cloner une voix")
        self.assertIn("voix de l'utilisateur", self.agreements[0][1])
        self.assertEqual([a for a in SERVICE["appels"] if a["chemin"] == "/profiles"], [])

    def test_cloning_creates_the_profile_and_passes_the_declaration(self):
        res = vs.clone_tool(
            {
                "nom": "Ma voix",
                "chemin": "voix.wav",
                "base": "permission",
                "texte_reference": "Ceci est un test.",
                "langue": "fr",
            },
            self.make_ctx(),
        )
        self.assertIn("nouveau1", res)
        self.assertIn("permission", self.agreements[0][1].lower())
        sent = next(a for a in SERVICE["appels"] if a["chemin"] == "/profiles")
        for expected in (
            b'name="name"\r\n\r\nMa voix',
            b'name="kind"\r\n\r\nclone',
            b'name="ref_text"\r\n\r\nCeci est un test.',
            b'name="ref_audio"; filename="voix.wav"',
        ):
            self.assertIn(expected, sent["corps"])
        attestation = next(a for a in SERVICE["appels"] if a["chemin"] == "/profiles/nouveau1/attestation")
        self.assertEqual(json.loads(attestation["corps"]), {"basis": "speaker_permission"})
        vs.clone_tool({"nom": "Moi", "chemin": "voix.wav", "base": "ma_voix"}, self.make_ctx())
        last = [a for a in SERVICE["appels"] if a["chemin"].endswith("/attestation")][-1]
        self.assertEqual(json.loads(last["corps"]), {"basis": "own_voice"})

    def test_cloning_attestation_outage_is_reported(self):
        SERVICE["attestation_en_panne"] = True
        res = vs.clone_tool({"nom": "Moi", "chemin": "voix.wav", "base": "ma_voix"}, self.make_ctx())
        self.assertIn("nouveau1", res)
        self.assertIn("déclaration d'autorisation n'a pas pu", res)

    def test_cloning_recording_too_big(self):
        big = self.project / "gros.wav"
        with open(big, "wb") as f:
            f.truncate(vs.REF_MAX_BYTES + 1)
        with self.assertRaises(_m.ToolError):
            vs.clone_tool({"nom": "Moi", "chemin": "gros.wav", "base": "ma_voix"}, self.make_ctx())

    def test_the_file_name_cannot_break_the_sending(self):
        (self.project / "bi zarre'.wav").write_bytes(b"RIFFxxxx")
        vs.transcribe_tool({"chemin": "bi zarre'.wav"}, self.make_ctx())
        sent = next(a for a in SERVICE["appels"] if a["chemin"] == "/v1/audio/transcriptions")
        self.assertIn(
            b'filename="bi_zarre_.wav"', sent["corps"], "espaces et apostrophes remplacés : l'en-tête reste valide"
        )


if __name__ == "__main__":
    unittest.main()
