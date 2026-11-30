"""Characterisation of the HTTP handler by route family (node routes, relayed routes, static files, uploads).

Written before `lutin.server` was split into a package: it pins the answers (status and key fields) of what the other test
files do not reach, so the split cannot change them unnoticed. A real server on 127.0.0.1, no network, a fake engine.
"""

import http.client
import json
import os
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

import context  # noqa: F401

_TEMP = Path(tempfile.mkdtemp(prefix="lutin-routes-"))
for key, value in {
    "LUTIN_RACINE": str(_TEMP / "projet"),
    "LUTIN_DONNEES": str(_TEMP / "donnees"),
    "LUTIN_MEMOIRE": str(_TEMP / "memoire"),
    "LUTIN_SANS_DEMARRAGE": "1",
    "LUTIN_SANS_GARDE": "1",
}.items():
    os.environ.setdefault(key, value)
for d in ("projet", "donnees", "memoire"):
    (_TEMP / d).mkdir(exist_ok=True)

from lutin import access, engines, machines, power  # noqa: E402
from lutin import core as A  # noqa: E402
from lutin import security as S  # noqa: E402
import quiet_node  # noqa: E402


class FakeEngine:
    id, name = "ollama", "Ollama"

    def models(self):
        return {"actif": True, "installes": ["m1"]}

    def model_capabilities(self, model):
        return {"outils": True}


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="lutin-routes-t-"))
        quiet_node.quiet(self)
        machines.state.FOLDER = self.tmp
        machines.CODES.clear()
        machines.PROBES.clear()
        A.PIN_LIMITER.evenements.clear()
        self.before = (A.SECURITY, A.DEVICES)
        A.SECURITY = S.Security(niveau=S.LOCAL)
        for patch in (
            mock.patch.object(engines, "by_id", lambda ident: FakeEngine()),
            mock.patch.object(A, "settings", lambda: dict(A.DEFAULT_SETTINGS)),
        ):
            patch.start()
            self.addCleanup(patch.stop)
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), A.Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.port = self.server.server_address[1]
        self.addCleanup(self.finish)

    def finish(self):
        self.server.shutdown()
        self.server.server_close()
        self.server.server_close()
        A.SECURITY, A.DEVICES = self.before
        machines.state.FOLDER = None
        power.cancel_shutdown()

    def http(self, method, path, body=None, headers=None, raw=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        data = json.dumps(body).encode() if body is not None else raw
        sent = {"Host": "127.0.0.1:%d" % self.port, "Content-Type": "application/json"}
        sent.update(headers or {})
        conn.request(method, path, body=data, headers=sent)
        r = conn.getresponse()
        payload = r.read()
        result = (r.status, payload, {k.lower(): v for k, v in r.getheaders()})
        conn.close()
        return result

    def json(self, *args, **kwargs):
        status, payload, _ = self.http(*args, **kwargs)
        return status, (json.loads(payload) if payload else {})

    def node_token(self):
        machines.node_enable(True)
        return {"X-Noeud": machines.node_exchange(machines.node_new_code()["code"], "Poste")["jeton"]}


class NodeRoutes(Base):
    def test_state_needs_a_token_then_describes_the_node(self):
        self.assertEqual(self.json("GET", "/api/noeud/etat")[0], 401)
        status, state = self.json("GET", "/api/noeud/etat", headers=self.node_token())
        self.assertEqual(status, 200)
        self.assertEqual(state["modeles"], ["m1"])

    def test_capabilities_and_requests_need_a_token(self):
        self.assertEqual(self.json("POST", "/api/noeud/capacites", {"modele": "m1"})[0], 401)
        self.assertEqual(self.json("POST", "/api/noeud/demande", {"droit": "maj"})[0], 401)
        headers = self.node_token()
        self.assertEqual(self.json("POST", "/api/noeud/capacites", {"modele": "m1"}, headers)[0], 200)
        self.assertEqual(
            self.json("POST", "/api/noeud/demande", {"droit": "maj"}, headers), (200, {"deja": False, "ok": True})
        )
        self.assertEqual(self.json("POST", "/api/noeud/demande", {"droit": "nimporte"}, headers)[0], 400)

    def test_shutdown_is_refused_until_the_owner_allows_it_then_can_be_cancelled(self):
        headers = self.node_token()
        self.assertEqual(self.json("POST", "/api/noeud/eteindre", {}, headers)[0], 403)
        machines.node_allow_shutdown(True)
        with (
            mock.patch.object(power, "SHUTDOWN_COMMANDS", {"linux": ["echo"], "windows": ["echo"], "macos": ["echo"]}),
            mock.patch.object(power.subprocess, "run", lambda *a, **k: None),
        ):
            status, reply = self.json("POST", "/api/noeud/eteindre", {}, headers)
            self.assertEqual((status, reply["dans_s"]), (200, power.SHUTDOWN_DELAY_S))
            cancelled = self.json("POST", "/api/noeud/eteindre", {"annuler": True}, headers)
            self.assertEqual(cancelled, (200, {"annulee": True}))

    def test_remote_update_is_refused_until_allowed_then_runs(self):
        headers = self.node_token()
        self.assertEqual(self.json("POST", "/api/noeud/maj", {}, headers)[0], 403)
        machines.node_allow_update(True)
        with mock.patch.object(access, "update", lambda: {"etat": "x"}):
            updated = self.json("POST", "/api/noeud/maj", {}, headers)
            self.assertEqual(updated, (200, {"ok": True, "maj": {"etat": "x"}}))
        with mock.patch.object(access, "update", side_effect=ValueError("non")):
            self.assertEqual(self.json("POST", "/api/noeud/maj", {}, headers), (400, {"erreur": "non"}))

    def test_pairing_a_wrong_code_is_a_403(self):
        machines.node_enable(True)
        self.assertEqual(self.json("POST", "/api/noeud/appairer", {"code": "000000", "nom": "x"})[0], 403)

    def test_node_chat_refuses_an_unknown_model_and_needs_a_token(self):
        self.assertEqual(self.json("POST", "/api/noeud/chat", {"corps": {}})[0], 401)
        headers = self.node_token()
        status, _ = self.json("POST", "/api/noeud/chat", {"corps": {"model": "absent", "messages": []}}, headers)
        self.assertEqual(status, 404)


class RelayedRoutes(Base):
    """The routes of the machine protocol, reached through /api/noeud/relais with the right to drive."""

    def setUp(self):
        super().setUp()
        self.headers = self.node_token()
        machines.node_allow_control(True)

    def relay(self, method, path, body=None, headers=None):
        return self.json(method, "/api/noeud/relais" + path, body, headers or self.headers)

    def test_a_conversation_can_be_pinned_renamed_and_deleted(self):
        conv = A.conv_new()
        conv["messages"] = [{"role": "user", "content": "a"}]
        A.conv_write(conv)
        self.assertEqual(self.relay("POST", "/api/epingler", {"id": conv["id"], "epingle": True})[0], 200)
        status, reply = self.relay("POST", "/api/renommer", {"id": conv["id"], "titre": "Neuf"})
        self.assertEqual((status, reply["titre"]), (200, "Neuf"))
        self.assertEqual(self.relay("POST", "/api/supprimer", {"id": conv["id"]}), (200, {"ok": True}))

    def test_a_conversation_with_a_turn_in_progress_cannot_be_changed(self):
        with mock.patch.dict(A.ACTIVE_TURNS, {"abcd1234": object()}):
            for path in ("/api/epingler", "/api/renommer", "/api/supprimer"):
                self.assertEqual(self.relay("POST", path, {"id": "abcd1234"})[0], 409, path)

    def test_stop_and_approve_answer_ok_and_the_old_memory_question_is_a_409(self):
        self.assertEqual(self.relay("POST", "/api/arreter", {"conversation": "abcd1234"})[0], 200)
        self.assertEqual(self.relay("POST", "/api/approuver", {"id": "zzz", "ok": True})[0], 400, "unknown request")
        self.assertEqual(
            self.relay("POST", "/api/memoire-choix", {"conversation": "abcd1234", "choix": "fichier"})[0], 409
        )

    def test_a_blank_message_is_a_400_before_any_turn(self):
        status, reply = self.relay("POST", "/api/chat", {"message": "  "})
        self.assertEqual(status, 400)
        self.assertIn("erreur", reply)

    def test_an_image_upload_through_the_relay_is_checked(self):
        status, _, _ = self.http("POST", "/api/noeud/relais/api/image", headers=self.headers, raw=b"not an image")
        self.assertEqual(status, 400)


class StaticAndUploads(Base):
    def test_the_manifest_and_icons_are_public_files(self):
        status, payload, headers = self.http("GET", "/manifest.webmanifest")
        self.assertEqual(status, 200)
        self.assertIn("manifest+json", headers["content-type"])
        self.assertTrue(json.loads(payload)["icons"])
        status, payload, headers = self.http("GET", "/icone-192.png")
        self.assertEqual((status, headers["content-type"]), (200, "image/png"))
        self.assertTrue(payload.startswith(b"\x89PNG"))
        status, _, headers = self.http("GET", "/icone.svg")
        self.assertEqual((status, headers["content-type"]), (200, "image/svg+xml; charset=utf-8"))

    def test_unknown_app_paths_are_404_and_assets_need_a_session(self):
        self.assertEqual(self.json("GET", "/app/nothing-here", headers={"X-Token": A.TOKEN})[0], 404)
        A.SECURITY = S.Security(niveau=S.RESEAU)
        self.assertEqual(self.json("GET", "/app/assets/x.js")[0], 401)

    def test_the_sign_in_page_is_served_without_a_session_on_the_network_level(self):
        A.SECURITY = S.Security(niveau=S.RESEAU)
        status, payload, headers = self.http("GET", "/app/")
        self.assertEqual((status, headers["content-type"]), (200, "text/html; charset=utf-8"))
        self.assertIn(b"<html", payload)

    def test_uploads_exist_only_through_the_relay(self):
        self.assertEqual(self.http("POST", "/api/image", {}, {"X-Token": A.TOKEN})[0], 404)
        self.assertEqual(self.http("GET", "/nope")[0], 404)

    def test_every_answer_carries_the_security_headers(self):
        _, _, headers = self.http("GET", "/manifest.webmanifest", headers={"Accept-Encoding": "gzip"})
        self.assertEqual(headers["vary"], "Accept-Encoding")
        self.assertEqual(headers["x-content-type-options"], "nosniff")
        self.assertEqual(headers["cache-control"], "no-store")


if __name__ == "__main__":
    unittest.main()
