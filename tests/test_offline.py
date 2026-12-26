"""Strict offline mode: no connection to anything but this machine and the declared services (checked on real connections)."""

import http.client
import json
import os
import socket
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

import context  # noqa: F401

_TEMP = Path(tempfile.mkdtemp(prefix="lutin-horsligne-"))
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

from lutin import locality, offline, updates, ollama_client  # noqa: E402
from lutin import core as A  # noqa: E402
from lutin import security as S  # noqa: E402
from lutin.hardware import Gpu, Profile  # noqa: E402
from lutin.serving import LutinServer  # noqa: E402


class FauxOllama(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        body = json.dumps(
            {"models": [{"name": "qwen2.5-coder:7b", "digest": "d"}]}
            if self.path == "/api/tags"
            else {"version": "0.12"}
        ).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


SERVER = ThreadingHTTPServer(("127.0.0.1", 0), FauxOllama)
threading.Thread(target=SERVER.serve_forever, daemon=True).start()
OLLAMA_ADDRESS = "http://127.0.0.1:%d" % SERVER.server_address[1]


class Base(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory()
        self.config = Path(self.t.name) / "config" / "config.json"
        self.config.parent.mkdir()
        self.config.write_text(json.dumps({"hors_ligne": False}), encoding="utf-8")
        self.env = mock.patch.dict(os.environ, {"LUTIN_CONFIG": str(self.config), "OLLAMA_URL": OLLAMA_ADDRESS})
        self.env.start()
        os.environ.pop("LUTIN_HORS_LIGNE", None)

    def tearDown(self):
        self.env.stop()
        self.t.cleanup()

    def cut(self, value=True):
        offline.set_mode(value, self.config)


class State(Base):
    def test_reading_the_configuration_and_change_taken_into_account_at_once(self):
        self.assertFalse(offline.is_active())
        self.cut(True)
        self.assertTrue(offline.is_active())
        self.assertTrue(json.loads(self.config.read_text(encoding="utf-8"))["hors_ligne"])
        self.cut(False)
        self.assertFalse(offline.is_active())

    def rewrite_keeping_mtime(self, text, mtime_ns):
        self.config.write_text(text, encoding="utf-8")
        os.utime(self.config, ns=(mtime_ns, mtime_ns))

    def test_a_rewrite_with_the_same_mtime_and_another_size_is_seen(self):
        mtime_ns = self.config.stat().st_mtime_ns
        self.rewrite_keeping_mtime('{"hors_ligne": false}', mtime_ns)
        self.assertFalse(offline.is_active())
        self.rewrite_keeping_mtime('{"hors_ligne": true}', mtime_ns)
        self.assertTrue(offline.is_active())

    def test_a_rewrite_whose_mtime_goes_backwards_is_seen(self):
        mtime_ns = self.config.stat().st_mtime_ns
        self.rewrite_keeping_mtime('{"hors_ligne": false}', mtime_ns)
        self.assertFalse(offline.is_active())
        self.rewrite_keeping_mtime('{"hors_ligne": true}', mtime_ns - 5_000_000_000)
        self.assertTrue(offline.is_active())

    def test_environment_variable_forces_the_mode(self):
        with mock.patch.dict(os.environ, {"LUTIN_HORS_LIGNE": "1"}):
            self.assertTrue(offline.is_active())
        with mock.patch.dict(os.environ, {"LUTIN_HORS_LIGNE": "non"}):
            self.assertFalse(offline.is_active())

    def test_missing_or_damaged_file_activates_nothing_and_does_not_crash(self):
        self.config.write_text("{pas du json", encoding="utf-8")
        self.assertFalse(offline.is_active())
        self.config.unlink()
        self.assertFalse(offline.is_active())

    def test_setting_keeps_the_rest_of_the_configuration(self):
        self.config.write_text(json.dumps({"installe": True, "securite": {"niveau": "reseau"}}), encoding="utf-8")
        self.cut(True)
        d = json.loads(self.config.read_text(encoding="utf-8"))
        self.assertEqual((d["installe"], d["securite"]["niveau"], d["hors_ligne"]), (True, "reseau", True))

    def test_guard(self):
        offline.guard("https://exemple.org/x")  # mode off: everything passes
        self.cut(True)
        for ok in (OLLAMA_ADDRESS + "/api/tags", "http://localhost:11434/", "http://127.0.0.1/"):
            offline.guard(ok)
        for non in (
            "https://exemple.org/x",
            "http://192.168.1.10/",
            "https://registry.ollama.ai/v2/library/qwen3/manifests/8b",
            "http:///",
        ):
            with self.assertRaises(offline.OfflineError, msg=non):
                offline.guard(non)

    def test_declared_services_are_allowed(self):
        self.cut(True)
        with mock.patch.dict(
            os.environ, {"OLLAMA_URL": "http://ollama:11434", "LUTIN_OUTIL_URL": "http://192.168.1.50:8765"}
        ):
            offline.guard("http://ollama:11434/api/tags")
            offline.guard("http://192.168.1.50:8765/api/sante")
            with self.assertRaises(offline.OfflineError):
                offline.guard("http://192.168.1.51:8765/")

    def test_require_online(self):
        offline.require_online("télécharger")
        self.cut(True)
        with self.assertRaises(offline.OfflineError) as e:
            offline.require_online("télécharger un modèle")
        self.assertIn("télécharger un modèle", str(e.exception))


class EgressPoints(Base):
    def setUp(self):
        super().setUp()
        self.cut(True)
        self.contacts = []
        reel = socket.socket.connect

        def spy(sock, address, *a, **k):
            self.contacts.append(address[0] if isinstance(address, tuple) else str(address))
            return reel(sock, address, *a, **k)

        self.spy = mock.patch.object(socket.socket, "connect", spy)
        self.spy.start()

    def tearDown(self):
        self.spy.stop()
        super().tearDown()

    def external(self):
        return [c for c in self.contacts if c not in ("127.0.0.1", "::1", "localhost")]

    def test_model_download_refused_without_contacting_ollama(self):
        with self.assertRaises(offline.OfflineError):
            ollama_client.Ollama(OLLAMA_ADDRESS).download("qwen3:8b")
        self.assertEqual(self.contacts, [])
        with self.assertRaises(offline.OfflineError):
            A.install_model("qwen3:8b")
        self.assertEqual(self.contacts, [])

    def test_file_download_refused(self):
        with self.assertRaises(offline.OfflineError):
            ollama_client.download_file("https://ollama.com/download/OllamaSetup.exe", Path(self.t.name) / "x.exe")
        self.assertEqual(self.contacts, [])

    def test_web_refused_and_web_tools_removed(self):
        with self.assertRaises(A.ToolError) as e:
            A.web_download("https://exemple.org/")
        self.assertIn("hors ligne", str(e.exception))
        self.assertEqual(self.external(), [])
        names = {t["function"]["name"] for t in A.mode_tools(dict(A.DEFAULT_SETTINGS, web=True))}
        self.assertFalse(names & {"web_chercher", "web_lire"})
        self.cut(False)
        names = {t["function"]["name"] for t in A.mode_tools(dict(A.DEFAULT_SETTINGS, web=True))}
        self.assertTrue({"web_chercher", "web_lire"} <= names)

    def test_model_checks_do_not_go_out_to_the_internet(self):
        machine = Profile(ram_go=32, ram_libre_go=20, gpus=[Gpu("x", "nvidia", 24)])
        cfg = {
            "modeles": {"choisis": {"code": "qwen2.5-coder:7b"}, "ignores": []},
            "catalogue_url": "https://exemple.org/catalogue.json",
        }
        d = {"cache": Path(self.t.name) / "cache", "config": self.config.parent}
        r = updates.check(
            machine, cfg, d, ollama_client.Ollama(OLLAMA_ADDRESS), force=True
        )  # real http_get, real resolution: nothing must leave
        self.assertEqual(self.external(), [], "aucune connexion vers autre chose que cette machine")
        self.assertTrue(any("hors ligne" in e for e in r["erreurs"]))
        self.assertEqual(
            [p["type"] for p in r["propositions"]], ["nouveau"], "la comparaison avec la liste livrée reste possible"
        )
        self.assertEqual(r["catalogue"], "absent")

    def test_http_get_refused_directly(self):
        with self.assertRaises(offline.OfflineError):
            updates.http_get("https://registry.ollama.ai/v2/library/qwen3/manifests/8b")
        self.assertEqual(self.contacts, [])

    def test_what_stays_local_works(self):
        self.assertTrue(ollama_client.Ollama(OLLAMA_ADDRESS).is_active())
        self.assertIn("qwen2.5-coder:7b", ollama_client.Ollama(OLLAMA_ADDRESS).installed())
        self.assertEqual(set(self.external()), set())


class ServerTests(Base):
    def setUp(self):
        super().setUp()
        self.avant = (A.SECURITY, A.DEVICES)
        A.SECURITY = S.Security()
        self.srv = LutinServer(("127.0.0.1", 0), A.Handler)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.port = self.srv.server_address[1]

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        A.SECURITY, A.DEVICES = self.avant
        super().tearDown()

    def call(self, method, path, body=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        c.request(
            method,
            path,
            body=json.dumps(body).encode() if body is not None else None,
            headers={"Host": "127.0.0.1:%d" % self.port, "X-Token": A.TOKEN, "Content-Type": "application/json"},
        )
        r = c.getresponse()
        return r.status, json.loads(r.read().decode("utf-8") or "{}")

    def test_switch_through_the_api_and_visible_in_the_state(self):
        self.assertFalse(self.call("GET", "/api/v1/status")[1]["offline"])
        statut, d = self.call("POST", "/api/v1/offline", {})
        self.assertEqual((statut, d["active"]), (200, True))
        self.assertTrue(self.call("GET", "/api/v1/status")[1]["offline"])
        statut, d = self.call("POST", "/api/v1/models", {"name": "qwen3:8b"})
        self.assertEqual(statut, 409)
        self.assertIn("hors ligne", d["error"]["message"])
        statut, d = self.call("DELETE", "/api/v1/offline")
        self.assertEqual((statut, d["active"]), (200, False))
        self.assertFalse(json.loads(self.config.read_text(encoding="utf-8"))["hors_ligne"])


class Filet(Base):
    """The single net (offline.install_net): what holds when a caller forgets offline.guard."""

    def test_allowed_addresses(self):
        for host in (
            "127.0.0.1",
            "::1",
            "localhost",
            "192.168.1.20",
            "10.0.0.5",
            "172.16.3.4",
            "169.254.10.1",
            "100.101.102.103",
            "fd12::1",
            "fe80::1%3",
            "::ffff:192.168.1.2",
        ):
            self.assertTrue(offline.address_allowed(host), host)
        for host in ("93.184.216.34", "8.8.8.8", "2606:4700::1111", "::ffff:8.8.8.8", "", "100.128.0.1"):
            self.assertFalse(offline.address_allowed(host), host)

    def test_a_name_is_judged_on_its_addresses(self):
        with mock.patch.object(locality.socket, "getaddrinfo", return_value=[(2, 1, 6, "", ("192.168.1.9", 0))]):
            self.assertTrue(offline.address_allowed("nas.maison"))
        with mock.patch.object(
            locality.socket,
            "getaddrinfo",
            return_value=[(2, 1, 6, "", ("192.168.1.9", 0)), (2, 1, 6, "", ("93.184.216.34", 0))],
        ):
            self.assertFalse(offline.address_allowed("mixte.example"), "one public address is enough to refuse")
        with mock.patch.object(locality.socket, "getaddrinfo", side_effect=OSError("no DNS")):
            self.assertFalse(offline.address_allowed("inconnu.example"))

    def test_the_net_refuses_a_public_connection_before_any_send(self):
        offline.install_net()
        offline.install_net()  # twice: still one hook
        self.config.write_text(json.dumps({"hors_ligne": True}), encoding="utf-8")
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            with self.assertRaises(offline.OfflineError):
                s.connect(("93.184.216.34", 80))
            u = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            with self.assertRaises(offline.OfflineError):
                u.sendto(b"x", ("8.8.8.8", 53))
            u.close()
        finally:
            s.close()
        server = socket.socket()
        server.bind(("127.0.0.1", 0))
        server.listen(1)
        c = socket.create_connection(server.getsockname(), timeout=5)  # this machine stays reachable
        c.close()
        server.close()

    def test_outside_strict_mode_the_net_lets_through(self):
        offline.install_net()
        self.config.write_text(json.dumps({"hors_ligne": False}), encoding="utf-8")
        offline._audit("socket.connect", (None, ("93.184.216.34", 80)))  # nothing raised: the mode is off
        offline._audit("open", ("x", "r", 0))  # other events are ignored at once


if __name__ == "__main__":
    unittest.main()
