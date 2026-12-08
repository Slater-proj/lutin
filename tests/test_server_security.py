"""Does the server enforce the three access levels? (real server on 127.0.0.1, real requests, headers forged by hand)"""

import http.client
import json
import os
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path

import context  # noqa: F401

_TEMP = Path(tempfile.mkdtemp(prefix="lutin-secu-"))
for key, value in {
    "LUTIN_RACINE": str(_TEMP / "projet"),
    "LUTIN_DONNEES": str(_TEMP / "donnees"),
    "LUTIN_MEMOIRE": str(_TEMP / "memoire"),
    "LUTIN_SANS_DEMARRAGE": "1",
    "LUTIN_SANS_GARDE": "1",
    "OLLAMA_URL": "http://127.0.0.1:9",
}.items():
    os.environ.setdefault(key, value)
for d in ("projet", "donnees", "memoire"):
    (_TEMP / d).mkdir(exist_ok=True)

from lutin import core as A  # noqa: E402
from lutin import security as S  # noqa: E402

SERVER = ThreadingHTTPServer(("127.0.0.1", 0), A.Handler)
threading.Thread(target=SERVER.serve_forever, daemon=True).start()
PORT = SERVER.server_address[1]


def request(method, path, headers=None, body=None):
    c = http.client.HTTPConnection("127.0.0.1", PORT, timeout=10)
    h = {"Host": "127.0.0.1:%d" % PORT}
    h.update(headers or {})
    data = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        h["Content-Type"] = "application/json"
    c.request(method, path, body=data, headers=h)
    r = c.getresponse()
    text = r.read().decode("utf-8", "replace")
    result = (r.status, text, {k.lower(): v for k, v in r.getheaders()})
    c.close()
    return result


def json_of(text):
    try:
        return json.loads(text)
    except ValueError:
        return {}


class Base(unittest.TestCase):
    def setUp(self):
        self.before = (A.SECURITY, A.DEVICES, A.PIN_LIMITER, A.IP_LAN)
        A.DEVICES = S.Devices()
        A.PIN_LIMITER = S.RateLimiter(10, 60)

    def tearDown(self):
        A.SECURITY, A.DEVICES, A.PIN_LIMITER, A.IP_LAN = self.before

    def set_level(self, **kw):
        A.SECURITY = S.Security(**kw)


class LocalLevel(Base):
    def setUp(self):
        super().setUp()
        self.set_level(niveau=S.LOCAL)

    def test_the_page_holds_the_token_and_mermaid_is_strict(self):
        status, page, _ = request("GET", "/")
        self.assertEqual(status, 200)
        self.assertIn(A.TOKEN, page)
        frame = (Path(A.__file__).parent / "web" / "diagram_frame.js").read_text(
            encoding="utf-8"
        )  # the diagrams are drawn in their own frame (ADR 0011)
        self.assertNotIn('securityLevel: "loose"', frame)
        self.assertIn('securityLevel: "strict"', frame)

    def test_read_apis_require_the_token(self):
        self.assertEqual(request("GET", "/api/v1/skills")[0], 403)
        self.assertEqual(request("GET", "/api/v1/conversations/abcd1234")[0], 403)
        self.assertEqual(request("GET", "/api/v1/memory", {"X-Token": "faux"})[0], 403)
        self.assertEqual(request("GET", "/api/v1/skills", {"X-Token": A.TOKEN})[0], 200)

    def test_write_apis_require_the_token(self):
        self.assertEqual(request("PATCH", "/api/v1/settings", body={"model": "x"})[0], 403)
        self.assertEqual(request("PATCH", "/api/v1/settings", {"X-Token": "faux"}, {"model": "x"})[0], 403)

    def test_a_foreign_host_name_is_refused_dns_rebinding(self):
        for path in ("/", "/api/v1/skills", "/api/v1/status"):
            self.assertEqual(request("GET", path, {"Host": "evil.example.com", "X-Token": A.TOKEN})[0], 403, path)
        self.assertEqual(
            request(
                "PATCH", "/api/v1/settings", {"Host": "evil.example.com", "X-Token": A.TOKEN}, {"mode": "technical"}
            )[0],
            403,
        )

    def test_a_foreign_origin_is_refused_for_writes(self):
        h = {"X-Token": A.TOKEN}
        self.assertEqual(
            request("PATCH", "/api/v1/settings", dict(h, Origin="http://evil.example.com"), {"mode": "technical"})[0],
            403,
        )
        self.assertEqual(request("PATCH", "/api/v1/settings", dict(h, Origin="null"), {"mode": "technical"})[0], 403)
        self.assertEqual(
            request("PATCH", "/api/v1/settings", dict(h, Origin="http://127.0.0.1:%d" % PORT), {"mode": "technical"})[
                0
            ],
            200,
        )

    def test_pairing_is_useless_locally(self):
        status, _texte, _ = request("POST", "/api/appairer", body={"pin": "123456"})
        self.assertEqual(status, 400)

    def test_the_pin_code_is_not_asked_without_token(self):
        self.assertEqual(request("POST", "/api/v1/devices/pairing-code", body={})[0], 403)

    def test_security_headers_and_no_traversal(self):
        _, _, h = request("GET", "/")
        self.assertEqual(h.get("x-content-type-options"), "nosniff")
        self.assertEqual(h.get("referrer-policy"), "no-referrer")
        for path in (
            "/image/C:/Windows/win.ini",
            "/image/..%2f..%2fserver.py",
            "/piece/%2e%2e/core.py",
            "/fichier/..%2f..%2fx/core.py",
            "/app/assets/..%2f..%2fserver.py",
        ):
            self.assertNotEqual(request("GET", path)[0], 200, path)


class NetworkLevel(Base):
    def setUp(self):
        super().setUp()
        self.set_level(niveau=S.RESEAU)

    def test_without_a_paired_device_the_sign_in_page_is_seen_not_the_token(self):
        status, page, _ = request("GET", "/")
        self.assertEqual(status, 200)
        self.assertIn("connexion", page)
        self.assertNotIn(A.TOKEN, page, "le jeton n'est jamais servi à un appareil non appairé")

    def test_api_refused_without_session_even_with_the_page_token(self):
        self.assertEqual(request("GET", "/api/v1/skills", {"X-Token": A.TOKEN})[0], 401)
        self.assertEqual(request("PATCH", "/api/v1/settings", {"X-Token": A.TOKEN}, {"mode": "technical"})[0], 401)

    def test_pairing_by_pin(self):
        pin = A.DEVICES.nouveau_pin()
        bad = "000000" if pin != "000000" else "111111"
        self.assertEqual(request("POST", "/api/appairer", body={"pin": bad})[0], 403)
        status, _texte, h = request("POST", "/api/appairer", body={"pin": pin, "nom": "Téléphone"})
        self.assertEqual(status, 200)
        cookie = h["set-cookie"]
        self.assertIn("HttpOnly", cookie)
        self.assertIn("SameSite=Strict", cookie)
        self.assertNotIn("Secure", cookie, "pas de HTTPS en réseau local simple")
        session = cookie.split(";")[0]
        status, page, _ = request("GET", "/", {"Cookie": session})
        self.assertIn(A.TOKEN, page, "appareil appairé : il reçoit la vraie page")
        self.assertEqual(request("GET", "/api/v1/skills", {"Cookie": session, "X-Token": A.TOKEN})[0], 200)
        self.assertEqual(
            request("GET", "/api/v1/skills", {"Cookie": session})[0], 403, "la session ne remplace pas le jeton de page"
        )
        self.assertEqual(request("POST", "/api/appairer", body={"pin": pin})[0], 403, "un PIN ne sert qu'une fois")
        self.assertEqual(len(A.DEVICES.liste()), 1)
        self.assertEqual(
            json_of(request("GET", "/api/v1/devices", {"Cookie": session, "X-Token": A.TOKEN})[1])["devices"][0][
                "name"
            ],
            "Téléphone",
        )
        self.assertEqual(
            request("DELETE", "/api/v1/devices", {"X-Token": A.CONSOLE_TOKEN})[0], 200, "this machine ends the sessions"
        )
        self.assertEqual(
            request("GET", "/api/v1/skills", {"Cookie": session, "X-Token": A.TOKEN})[0], 401, "session révoquée"
        )

    def test_too_many_pin_attempts_are_limited(self):
        A.DEVICES.nouveau_pin()
        codes = [request("POST", "/api/appairer", body={"pin": "%06d" % i})[0] for i in range(12)]
        self.assertIn(429, codes)

    def test_the_machine_console_passes_without_pin_and_gets_one(self):
        status, text, _ = request("POST", "/api/v1/devices/pairing-code", {"X-Token": A.CONSOLE_TOKEN}, {})
        self.assertEqual(status, 201)
        self.assertRegex(json_of(text)["code"], r"^\d{6}$")
        self.assertEqual(request("GET", "/api/v1/skills", {"X-Token": A.CONSOLE_TOKEN})[0], 200)

    def test_public_host_refused_on_the_local_network(self):
        self.assertEqual(request("GET", "/", {"Host": "8.8.8.8"})[0], 403)
        self.assertEqual(request("GET", "/", {"Host": "evil.example.com"})[0], 403)


class ConfigInDocker(Base):
    """In Docker, the browser is never "on the machine": LUTIN_ADMIN_TOUS=1 opens the configuration (delete a file created...) to the people already admitted."""

    def setUp(self):
        super().setUp()
        self.set_level(niveau=S.RESEAU)
        # paired for writing: what is checked here is the right to configure (a device only reads by default, SECURITY-017)
        pin = A.DEVICES.nouveau_pin(write=True)
        _, _, h = request("POST", "/api/appairer", body={"pin": pin, "nom": "Téléphone"})
        self.cookie = h["set-cookie"].split(";")[0]

    def delete(self):
        return request(
            "DELETE",
            "/api/v1/conversations/absente/files/x",
            {"Cookie": self.cookie, "X-Token": A.TOKEN, "X-Forwarded-For": "10.0.0.5"},
        )

    def test_without_the_variable_a_paired_device_does_not_configure_and_the_page_says_what_to_do(self):
        from unittest import mock

        self.assertEqual(self.delete()[0], 403)
        with mock.patch.dict(os.environ, {"LUTIN_DOCKER": "1"}):
            status, text, _ = self.delete()
        self.assertEqual(status, 403)
        self.assertIn("LUTIN_ADMIN_TOUS", text, "dans Docker, le refus dit comment ouvrir le droit")

    def test_with_the_variable_in_docker_the_config_is_open_to_admins(self):
        from unittest import mock

        with mock.patch.dict(os.environ, {"LUTIN_DOCKER": "1", "LUTIN_ADMIN_TOUS": "1"}):
            status, _, _ = self.delete()
            self.assertNotEqual(status, 403, "la demande est traitée (ici : fichier introuvable)")
            self.assertEqual(
                request("DELETE", "/api/v1/conversations/absente/files/x", {"X-Forwarded-For": "10.0.0.5"})[0],
                401,
                "sans être admis (ni appareil appairé), rien n'est ouvert",
            )
        with mock.patch.dict(os.environ, {"LUTIN_ADMIN_TOUS": "1"}):
            self.assertEqual(self.delete()[0], 403, "hors Docker, la variable ne fait rien")


class RemoteAdmin(Base):
    """Outside Docker: the Access > Remote administration setting opens the configuration to the devices already admitted; only the machine itself can change it."""

    def setUp(self):
        super().setUp()
        self.set_level(niveau=S.RESEAU)
        # paired for writing: what is checked here is the right to configure (a device only reads by default, SECURITY-017)
        _, _, h = request("POST", "/api/appairer", body={"pin": A.DEVICES.nouveau_pin(write=True), "nom": "Autre PC"})
        self.cookie = h["set-cookie"].split(";")[0]
        self.config = _TEMP / "config.json"
        self.config.unlink(missing_ok=True)

    def remote(self, method, path, body=None):
        return request(method, path, {"Cookie": self.cookie, "X-Token": A.TOKEN, "X-Forwarded-For": "10.0.0.5"}, body)

    def test_closed_by_default_opened_from_the_machine_then_closed_again(self):
        from unittest import mock

        with mock.patch.dict(os.environ, {"LUTIN_CONFIG": str(self.config)}):
            fichier = "/api/v1/conversations/absente/files/x"
            status, text, _ = self.remote("DELETE", fichier)
            self.assertEqual(status, 403)
            self.assertIn("administration à distance", text.lower(), "le refus dit où l'ouvrir")
            self.assertEqual(
                self.remote("PATCH", "/api/v1/access/remote-admin", {"active": True})[0],
                403,
                "un appareil distant ne peut pas s'ouvrir lui-même la porte",
            )
            self.assertEqual(
                request("PATCH", "/api/v1/access/remote-admin", {"X-Token": A.CONSOLE_TOKEN}, {"active": True})[0],
                200,
                "depuis la machine : possible",
            )
            self.assertNotEqual(self.remote("DELETE", fichier)[0], 403, "ouvert : la demande est traitée")
            self.assertEqual(
                request("DELETE", fichier, {"X-Forwarded-For": "10.0.0.5"})[0],
                401,
                "sans être admis, rien n'est ouvert",
            )
            self.assertTrue(json_of(self.remote("GET", "/api/v1/access")[1])["remote_admin"]["active"])
            request("PATCH", "/api/v1/access/remote-admin", {"X-Token": A.CONSOLE_TOKEN}, {"active": False})
            self.assertEqual(self.remote("DELETE", fichier)[0], 403, "refermé")


class ProxyLevel(Base):
    def proxy(self, ips):
        self.set_level(niveau=S.PROXY, url_publique="https://lutin.exemple.fr", proxy_ips=ips)

    def test_proxy_identity_accepted_from_the_declared_proxy(self):
        self.proxy(["127.0.0.1"])
        h = {"Host": "lutin.exemple.fr", "Remote-User": "alice"}
        _statut, page, _ = request("GET", "/", h)
        self.assertIn(A.TOKEN, page)
        self.assertEqual(request("GET", "/api/v1/skills", dict(h, **{"X-Token": A.TOKEN}))[0], 200)

    def test_forged_header_ignored_when_the_connection_does_not_come_from_the_proxy(self):
        self.proxy(["10.9.9.9"])  # the declared proxy is not the one connecting (here 127.0.0.1)
        h = {"Host": "lutin.exemple.fr", "Remote-User": "admin"}
        _statut, page, _ = request("GET", "/", h)
        self.assertNotIn(A.TOKEN, page)
        self.assertIn("connexion", page)
        self.assertEqual(request("GET", "/api/v1/skills", dict(h, **{"X-Token": A.TOKEN}))[0], 401)

    def test_without_identity_sign_in_page(self):
        self.proxy(["127.0.0.1"])
        self.assertIn("connexion", request("GET", "/", {"Host": "lutin.exemple.fr"})[1])

    def test_another_host_name_refused(self):
        self.proxy(["127.0.0.1"])
        self.assertEqual(request("GET", "/", {"Host": "autre.exemple.fr", "Remote-User": "alice"})[0], 403)

    def test_the_cookie_is_secure_behind_https(self):
        self.proxy(["10.9.9.9"])
        pin = A.DEVICES.nouveau_pin()
        status, _, h = request(
            "POST", "/api/appairer", {"Host": "lutin.exemple.fr", "Origin": "https://lutin.exemple.fr"}, {"pin": pin}
        )
        self.assertEqual(status, 200)
        self.assertIn("Secure", h["set-cookie"])

    def setUp(self):
        super().setUp()
        self.set_level(niveau=S.LOCAL)
        self.ancien = A.MODEL_CHECKER
        self.appels = []
        A.MODEL_CHECKER = lambda portee: (
            self.appels.append(portee),
            {
                "propositions": [{"cle": "k", "type": "maj", "modele": "m", "raison": "r"}],
                "erreurs": [],
                "catalogue": "absent",
            },
        )[1]

    def tearDown(self):
        A.MODEL_CHECKER = self.ancien
        super().tearDown()

    def test_the_three_scopes(self):
        for portee in ("updates", "new", "all"):
            status, text, _ = request("POST", "/api/v1/models/check", {"X-Token": A.TOKEN}, {"scope": portee})
            self.assertEqual(status, 200, portee)
            self.assertIn("proposals", json_of(text))
        self.assertEqual(self.appels, ["maj", "nouveaux", "tout"])
        request("POST", "/api/v1/models/check", {"X-Token": A.TOKEN}, {})
        self.assertEqual(self.appels[-1], "tout", "portée par défaut")

    def test_unknown_scope_refused(self):
        self.assertEqual(request("POST", "/api/v1/models/check", {"X-Token": A.TOKEN}, {"scope": "x"})[0], 400)
        self.assertEqual(self.appels, [])

    def test_requires_the_token_and_authentication(self):
        self.assertEqual(request("POST", "/api/v1/models/check", body={"scope": "updates"})[0], 403)
        self.set_level(niveau=S.RESEAU)
        self.assertEqual(request("POST", "/api/v1/models/check", {"X-Token": A.TOKEN}, {"scope": "updates"})[0], 401)
        self.assertEqual(self.appels, [])

    def test_unavailable_outside_the_launcher(self):
        A.MODEL_CHECKER = None
        self.assertEqual(request("POST", "/api/v1/models/check", {"X-Token": A.TOKEN}, {"scope": "updates"})[0], 409)


class NodeRoutesAuthenticateFirst(Base):
    """A machine-protocol route refuses an unknown caller with 401 before it parses (or bounds) the body."""

    PATHS = (
        "/api/noeud/chat",
        "/api/noeud/partage",
        "/api/noeud/capacites",
        "/api/noeud/eteindre",
        "/api/noeud/maj",
        "/api/noeud/demande",
    )

    def setUp(self):
        super().setUp()
        self.set_level(niveau=S.LOCAL)

    def post_raw(self, path, body, headers=None):
        c = http.client.HTTPConnection("127.0.0.1", PORT, timeout=10)
        h = {"Host": "127.0.0.1:%d" % PORT, "Content-Type": "application/json"}
        h.update(headers or {})
        c.request("POST", path, body=body, headers=h)
        r = c.getresponse()
        r.read()
        c.close()
        return r.status

    def test_a_malformed_body_without_credentials_is_a_401_not_a_400(self):
        for path in self.PATHS:
            with self.subTest(path=path):
                self.assertEqual(self.post_raw(path, b"{not json"), 401)
                self.assertEqual(self.post_raw(path, b"[1, 2]", {"X-Noeud": "wrong"}), 401)

    def test_an_oversized_body_without_credentials_is_a_401_not_a_413(self):
        big = b" " * 2_100_000
        for path in self.PATHS:
            with self.subTest(path=path):
                self.assertEqual(self.post_raw(path, big), 401)

    def test_the_pairing_route_still_reads_its_body(self):
        self.assertEqual(self.post_raw("/api/noeud/appairer", b"{not json"), 400)


class ApiRoutesAuthenticateFirst(Base):
    """Every POST refuses a caller without the right (401 or 403) before it parses or bounds the body, and a caller with
    the right still gets the 400 or 413 of a bad body."""

    V1 = "/api/v1/approvals/abcd1234"  # right: session
    V1_CONFIGURATOR = "/api/v1/approval-rules"
    LEGACY = "/api/epingler"  # machine-protocol route, authenticated below the body in the old code
    BIG = b" " * 2_100_000

    def post_raw(self, path, body, headers=None):
        c = http.client.HTTPConnection("127.0.0.1", PORT, timeout=10)
        h = {"Host": "127.0.0.1:%d" % PORT, "Content-Type": "application/json"}
        h.update(headers or {})
        c.request("POST", path, body=body, headers=h)
        r = c.getresponse()
        r.read()
        c.close()
        return r.status

    def test_without_a_session_a_bad_body_is_a_401(self):
        self.set_level(niveau=S.RESEAU)
        for path in (self.V1, self.V1_CONFIGURATOR, self.LEGACY):
            with self.subTest(path=path):
                self.assertEqual(self.post_raw(path, b"{not json"), 401)
                self.assertEqual(self.post_raw(path, b"[1, 2]", {"X-Token": A.TOKEN}), 401)
                self.assertEqual(self.post_raw(path, self.BIG), 401)

    def test_with_a_session_but_a_wrong_page_token_a_bad_body_is_a_403(self):
        self.set_level(niveau=S.LOCAL)
        for path in (self.V1, self.V1_CONFIGURATOR, self.LEGACY):
            with self.subTest(path=path):
                self.assertEqual(self.post_raw(path, b"{not json"), 403)
                self.assertEqual(self.post_raw(path, self.BIG, {"X-Token": "wrong"}), 403)

    def test_with_the_right_a_bad_body_is_still_a_400_or_a_413(self):
        self.set_level(niveau=S.LOCAL)
        token = {"X-Token": A.TOKEN}
        for path in (self.V1, self.V1_CONFIGURATOR):
            with self.subTest(path=path):
                self.assertEqual(self.post_raw(path, b"{not json", token), 400)
                self.assertEqual(self.post_raw(path, b"[1]", token), 400)
                self.assertEqual(self.post_raw(path, self.BIG, token), 413)

    def test_an_unknown_route_is_a_404_for_a_session_and_a_401_without(self):
        self.set_level(niveau=S.LOCAL)
        self.assertEqual(self.post_raw("/api/v1/nope", b"{}", {"X-Token": A.TOKEN}), 404)
        self.assertEqual(self.post_raw("/api/v1/nope", b"{not json"), 403)
        self.set_level(niveau=S.RESEAU)
        self.assertEqual(self.post_raw("/api/v1/nope", b"{not json"), 401)


class PortableCommands(unittest.TestCase):
    """The reads without agreement and the forbidden paths, for Windows AND for Linux / macOS (the test runs everywhere)."""

    def test_windows_reads(self):
        lecture = A.build_read_commands(False)
        for ok in (
            "git status",
            "git diff HEAD",
            "dir",
            "dir docs",
            "type README.md",
            "where python",
            "echo bonjour",
            "python -V",
        ):
            self.assertTrue(lecture.match(ok), ok)
        for non in ("ls", "cat fichier", "del x", "git push", "git status && del x", "type a | more", "rm -rf ."):
            self.assertFalse(lecture.match(non), non)

    def test_posix_reads(self):
        lecture = A.build_read_commands(True)
        for ok in ("git status", "ls", "ls -la docs", "cat README.md", "pwd", "which python3", "echo bonjour"):
            self.assertTrue(lecture.match(ok), ok)
        for non in ("dir", "type x", "rm -rf .", "git push", "ls; rm x", "cat a > b", "sudo ls", "cat a | sh"):
            self.assertFalse(lecture.match(non), non)

    def test_paths_outside_the_work_folder(self):
        windows, posix = A.build_outside_project(False), A.build_outside_project(True)
        for hors in ("type C:\\Windows\\win.ini", "dir \\\\serveur\\partage", "type ..\\secret", "git log --output=x"):
            self.assertTrue(windows.search(hors), hors)
        for hors in (
            "cat /etc/passwd",
            "ls /",
            "cat ~/.ssh/id_rsa",
            "ls ../x",
            "cat x=/etc/hosts",
            "cat 'a' '/etc/shadow'",
        ):
            self.assertTrue(posix.search(hors), hors)
        for dedans in ("cat docs/notes.md", "ls src", "git log -3", "cat HEAD~1.txt"):
            self.assertFalse(posix.search(dedans), dedans)
        self.assertFalse(windows.search("dir /b"), "les options de dir sous Windows ne sont pas des chemins")

    def test_safe_reading_combines_both(self):
        self.assertTrue(A.safe_read_command("git status") and not A.safe_read_command("git status ../autre"))


if __name__ == "__main__":
    unittest.main()
