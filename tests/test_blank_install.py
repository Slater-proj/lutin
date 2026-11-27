"""Walk through a blank install (no data, no engine answering): no page crashes, no read route answers with a 5xx error,
and the main page loads. It is the safety net of the stabilisation: a regression that breaks a screen at first launch shows up here."""

import gzip
import http.client
import json
import os
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from typing import ClassVar

import context  # noqa: F401

_TEMP = Path(tempfile.mkdtemp(prefix="lutin-vierge-"))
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

SERVER = ThreadingHTTPServer(("127.0.0.1", 0), A.Handler)
threading.Thread(target=SERVER.serve_forever, daemon=True).start()
PORT = SERVER.server_address[1]


# Read routes with no side effect and no access to the external network (network discovery, web search and online update are left out).
def read_routes():
    """Every GET route of /api/v1 without a parameter in its path, but those that ask the internet (GitHub, ollama.com) and the backup (a .zip, not JSON)."""
    from lutin import api_v1

    remote = (
        "/third-party-skills",
        "/models/library",
        "/models/variants",
        "/github",
        "/models/recommendation",
        "/project-commands/{",
    )
    return sorted(
        r["path"]
        for r in api_v1.table()
        if r["method"] == "GET"
        and "{" not in r["path"]
        and r["path"] != "/api/v1/backup"
        and not any(x in r["path"] for x in remote)
    )


def fetch(path):
    c = http.client.HTTPConnection("127.0.0.1", PORT, timeout=30)
    c.request("GET", path, headers={"Host": "127.0.0.1:%d" % PORT, "X-Token": A.TOKEN})
    r = c.getresponse()
    body = r.read().decode("utf-8", "replace")
    c.close()
    return r.status, body


class BlankInstall(unittest.TestCase):
    def test_main_page_loads(self):
        status, body = fetch("/")
        self.assertEqual(status, 200)
        self.assertIn("<html", body.lower())

    def test_no_read_route_crashes(self):
        self.assertGreater(len(read_routes()), 50)
        for path in read_routes():
            with self.subTest(path=path):
                status, body = fetch(path)
                self.assertLess(status, 500, (path, body[:300]))
                self.assertNotEqual(status, 403, path)  # the token is sent: a refusal here would hide a crash
                json.loads(body)  # still readable JSON, even when refused

    def test_blank_state_explains_first_launch(self):
        status, body = fetch("/api/v1/setup")
        self.assertEqual(status, 200)
        self.assertTrue(
            json.loads(body)["needed"], "sans moteur ni modèle, la page montre le guide du premier lancement"
        )

    def test_unknown_route_is_a_clean_404(self):
        for path in ("/api/cette-route-n-existe-pas", "/api/v1/cette-route-n-existe-pas"):
            status, _corps = fetch(path)
            self.assertEqual(status, 404, path)

    def test_paths_outside_folder_refused(self):
        for path in (
            "/fichier/../../../etc/passwd",
            "/lib/../server.py",
            "/image/..%2f..%2fsecret",
            "/piece/%2e%2e/%2e%2e/x",
        ):
            with self.subTest(path=path):
                status, body = fetch(path)
                self.assertIn(status, (400, 403, 404), path)
                self.assertNotIn("root:", body)


class DamagedData(unittest.TestCase):
    """A data file cut in two (power cut), empty, or of another type (old version, edited by hand) must never stop the app from answering."""

    FILES: ClassVar = {
        "reglages.json": ("/api/v1/settings", "/api/v1/status"),
        "noeud.json": ("/api/v1/node", "/api/v1/machines", "/api/noeud/etat"),
        "machines.json": ("/api/v1/machines",),
    }  # file -> routes that read it
    CONTENTS: ClassVar = ["{", "[]", "null", '"texte"', '{"moteur": 3, "machine": [], "jetons": "x", "extinction": {}}']

    def tearDown(self):
        for f in self.FILES:
            (A.DATA / f).unlink(missing_ok=True)

    def test_damaged_files(self):
        for file in self.FILES:
            for content in self.CONTENTS:
                (A.DATA / file).write_text(content, encoding="utf-8")
                for path in self.FILES[file]:
                    with self.subTest(file=file, content=content, path=path):
                        status, body = fetch(path)
                        self.assertLess(status, 500, body[:300])


class Compression(unittest.TestCase):
    def request(self, path, encoding=None):
        c = http.client.HTTPConnection("127.0.0.1", PORT, timeout=30)
        headers = {"Host": "127.0.0.1:%d" % PORT, "X-Token": A.TOKEN}
        if encoding:
            headers["Accept-Encoding"] = encoding
        c.request("GET", path, headers=headers)
        r = c.getresponse()
        body = r.read()
        c.close()
        return r, body

    def test_page_is_compressed_only_if_browser_asks(self):
        r_raw, raw = self.request("/api/v1/models/catalog?advanced=1")  # one of the largest answers
        self.assertIsNone(r_raw.getheader("Content-Encoding"))
        r_gz, compressed = self.request("/api/v1/models/catalog?advanced=1", "gzip, deflate, br")
        self.assertEqual(r_gz.getheader("Content-Encoding"), "gzip")
        self.assertEqual(r_gz.getheader("Vary"), "Accept-Encoding")
        self.assertEqual(int(r_gz.getheader("Content-Length")), len(compressed))
        self.assertEqual(gzip.decompress(compressed), raw, "le contenu est identique")
        self.assertLess(len(compressed), len(raw) / 2)

    def test_small_answer_is_not_compressed(self):
        r, body = self.request("/api/v1/actions-log", "gzip")  # empty on a blank install: a few bytes
        self.assertLess(len(body), 1400)
        self.assertIsNone(r.getheader("Content-Encoding"), "trop petite : la compression ne gagnerait rien")
        json.loads(body)

    def test_compressed_status_stays_valid_json(self):
        r, body = self.request("/api/v1/status", "gzip")
        data = gzip.decompress(body) if r.getheader("Content-Encoding") == "gzip" else body
        self.assertIn("version", json.loads(data))


if __name__ == "__main__":
    unittest.main()
