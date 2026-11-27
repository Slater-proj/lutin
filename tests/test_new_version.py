"""The new Lutin version is announced without installing anything: spaced checks, silent offline, can be ignored, shown by the
page. (fake GitHub, real server on 127.0.0.1)"""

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

_TEMP = Path(tempfile.mkdtemp(prefix="lutin-version-"))
for key, value in {
    "LUTIN_RACINE": str(_TEMP / "projet"),
    "LUTIN_DONNEES": str(_TEMP / "donnees"),
    "LUTIN_MEMOIRE": str(_TEMP / "memoire"),
    "LUTIN_SANS_DEMARRAGE": "1",
    "LUTIN_SANS_GARDE": "1",
    "OLLAMA_URL": "http://127.0.0.1:9",
}.items():
    os.environ.setdefault(key, value)
os.environ["LUTIN_CONFIG"] = str(_TEMP / "config" / "config.json")
os.environ["LUTIN_VERSION_CACHE"] = str(_TEMP / "cache" / "lutin-version.json")
for d in ("projet", "donnees", "memoire", "config", "cache"):
    (_TEMP / d).mkdir(exist_ok=True)

from lutin import offline, updates  # noqa: E402
from lutin import core as A  # noqa: E402

FOLDERS = {"cache": str(_TEMP / "cache")}
SERVER = ThreadingHTTPServer(("127.0.0.1", 0), A.Handler)
threading.Thread(target=SERVER.serve_forever, daemon=True).start()
PORT = SERVER.server_address[1]


def fake_github(version, calls=None):
    def http(url, entetes=None, delai=10):
        if calls is not None:
            calls.append(url)
        body = json.dumps(
            {
                "tag_name": "v" + version,
                "assets": [
                    {
                        "name": f"lutin-{version}-py3-none-any.whl",
                        "browser_download_url": "https://exemple/x.whl",
                    }
                ],
            }
        ).encode()
        return 200, {}, body

    return http


def request_api(method, path, body=None):
    conn = http.client.HTTPConnection("127.0.0.1", PORT, timeout=10)
    h = {"Host": "127.0.0.1:%d" % PORT, "X-Token": A.TOKEN}
    data = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        h["Content-Type"] = "application/json"
    conn.request(method, path, body=data, headers=h)
    r = conn.getresponse()
    text = r.read().decode("utf-8", "replace")
    conn.close()
    return r.status, json.loads(text)


class Checks(unittest.TestCase):
    def setUp(self):
        updates.version_file(FOLDERS).unlink(missing_ok=True)

    def test_a_newer_version_is_announced_once_a_day(self):
        calls = []
        t = [1_700_000_000.0]
        d = updates.check_lutin(FOLDERS, http=fake_github("0.5.0", calls), maintenant=lambda: t[0])
        self.assertEqual(d["version"], "0.5.0")
        t[0] += 3600
        updates.check_lutin(FOLDERS, http=fake_github("0.6.0", calls), maintenant=lambda: t[0])
        self.assertEqual(len(calls), 1, "une seule requête par 24 h")
        self.assertEqual(updates.read_version_file(updates.version_file(FOLDERS))["version"], "0.5.0")
        t[0] += 24 * 3600
        updates.check_lutin(FOLDERS, http=fake_github("0.6.0", calls), maintenant=lambda: t[0])
        self.assertEqual(len(calls), 2)

    def test_new_version_only_if_newer_and_not_ignored(self):
        path = updates.version_file(FOLDERS)
        updates.check_lutin(FOLDERS, http=fake_github("1.2.3"))
        new = updates.new_version(path, "1.2.0")
        self.assertEqual(
            (new["version"], new["actuelle"], new["page"], new["commande"]),
            ("1.2.3", "1.2.0", "https://github.com/Slater-proj/lutin/releases/tag/v1.2.3", "lutin update"),
        )
        self.assertIsNone(updates.new_version(path, "1.2.3"), "déjà à jour")
        self.assertIsNone(updates.new_version(path, "2.0.0"), "jamais de retour en arrière")
        self.assertIsNone(
            updates.new_version(path, "1.2.3rc4+branche"), "une candidate de la même version n'est pas « en retard »"
        )
        updates.ignore_version(path, "1.2.3")
        self.assertIsNone(updates.new_version(path, "1.2.0"))
        updates.check_lutin(FOLDERS, http=fake_github("1.3.0"), force=True)
        self.assertEqual(
            updates.new_version(path, "1.2.0")["version"], "1.3.0", "la version suivante est annoncée de nouveau"
        )

    def test_blocked_api_the_public_page_gives_the_version(self):
        """Company network, GitHub API blocked: github.com/…/releases/latest redirects to …/tag/vX.Y.Z, which is enough."""

        def api_blocked(url, entetes=None, delai=10):
            if "api.github.com" in url:
                raise OSError("API bloquée par le réseau")
            return (
                200,
                {"x-lutin-url-finale": "https://github.com/Slater-proj/lutin/releases/tag/v0.7.0"},
                b"<html></html>",
            )

        version, wheel, error = updates.latest_release_detail(http=api_blocked)
        self.assertEqual((version, error), ("0.7.0", ""))
        self.assertEqual(
            wheel, "https://github.com/Slater-proj/lutin/releases/download/v0.7.0/lutin-0.7.0-py3-none-any.whl"
        )
        d = updates.check_lutin(FOLDERS, http=api_blocked, force=True)
        self.assertEqual(d["version"], "0.7.0")
        self.assertNotIn("erreur", d)

    def test_everything_blocked_the_cause_is_kept_and_the_date_does_not_move(self):
        def outage(url, entetes=None, delai=10):
            raise OSError("SSL: CERTIFICATE_VERIFY_FAILED")

        version, wheel, error = updates.latest_release_detail(http=outage)
        self.assertEqual((version, wheel), (None, None))
        self.assertIn("api.github.com : SSL: CERTIFICATE_VERIFY_FAILED", error)
        self.assertIn("github.com : SSL: CERTIFICATE_VERIFY_FAILED", error)
        d = updates.check_lutin(FOLDERS, http=outage, force=True)
        self.assertIn("CERTIFICATE_VERIFY_FAILED", d["erreur"])
        self.assertFalse(d.get("date"), "pas de date : on réessaie au prochain démarrage")

    def test_strict_offline_says_so_clearly(self):
        with mock.patch.object(offline, "is_active", return_value=True):
            version, _, error = updates.latest_release_detail()
        self.assertIsNone(version)
        self.assertIn("hors ligne", error.lower())

    def test_in_a_container_the_command_is_docker_s(self):
        with mock.patch.dict(os.environ, {"LUTIN_DOCKER": "1"}):
            self.assertEqual(updates.update_command(), "docker compose pull && docker compose up -d")

    def test_offline_and_no_network_break_nothing(self):
        def outage(url, entetes=None, delai=10):
            raise OSError("pas de réseau")

        def refused(url, entetes=None, delai=10):
            raise offline.OfflineError("hors ligne")

        for fake in (outage, refused):
            d = updates.check_lutin(FOLDERS, http=fake, force=True)
            self.assertNotIn("version", d)
        self.assertIsNone(updates.new_version(updates.version_file(FOLDERS), "0.1.0"))
        self.assertIsNone(updates.new_version(_TEMP / "absent.json", "0.1.0"))


class Server(unittest.TestCase):
    def setUp(self):
        updates.version_file(FOLDERS).unlink(missing_ok=True)

    def test_the_status_announces_the_version_and_it_can_be_ignored(self):
        self.assertIsNone(request_api("GET", "/api/v1/status")[1]["new_version"])
        updates.check_lutin(FOLDERS, http=fake_github("99.0.0"))
        new = request_api("GET", "/api/v1/status")[1]["new_version"]
        self.assertEqual(new["version"], "99.0.0")
        self.assertEqual(
            request_api("POST", "/api/v1/lutin/ignored-version", {"version": "99.0.0"}), (200, {"new_version": None})
        )
        self.assertIsNone(request_api("GET", "/api/v1/status")[1]["new_version"])

    def test_the_page_contains_the_banner(self):
        banners = (
            Path(__file__).resolve().parent.parent / "frontend" / "src" / "components" / "LutinBanners.svelte"
        ).read_text(encoding="utf-8")
        self.assertIn("new_version", banners)
        self.assertIn("/lutin/ignored-version", banners)


if __name__ == "__main__":
    unittest.main()
