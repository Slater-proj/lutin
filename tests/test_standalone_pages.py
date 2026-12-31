"""The pages drawn without the interface (lutin.standalone_pages): sign-in, « Lutin is stopped », and what makes Lutin installable (ADR 0052)."""

import base64
import hashlib
import json
import re
import unittest
from pathlib import Path
from unittest import mock

import test_api_v1 as V  # the server at the "network" level (its tests do not run here)
import test_web_app as P  # `get`

from lutin import i18n, standalone_pages, web_app

FRONTEND = Path(__file__).resolve().parents[1] / "frontend"
TOKENS = {
    "bg": "--color-bg",
    "surface": "--color-surface",
    "border": "--color-border-strong",
    "text": "--color-text",
    "muted": "--color-text-muted",
    "accent": "--color-accent",
    "on-accent": "--color-on-accent",
    "danger": "--color-danger",
}


def setUpModule():
    V.setUpModule()


class Served(unittest.TestCase):
    def test_the_manifest_and_the_worker_are_public_and_hold_nothing_of_the_person(self):
        for path, kind in (
            ("/manifest.webmanifest", "application/manifest+json"),
            ("/service-worker.js", "text/javascript"),
        ):
            for headers in (V.OWNER, V.ELSEWHERE):
                status, answered, body = P.get(path, headers)
                self.assertEqual((status, answered["Content-Type"].split(";")[0]), (200, kind))
                self.assertEqual(answered["Cache-Control"], "no-store", "a new version is seen at once")
                self.assertNotIn(V.A.TOKEN, body)

    def test_the_page_of_the_interface_allows_its_worker_and_no_other(self):
        self.assertIn("worker-src 'self'", web_app.CSP)

    def test_the_sign_in_page_names_its_fields_and_speaks_the_language_of_lutin(self):
        page = P.get("/", V.ELSEWHERE)[2]
        for field in ("pin", "nom"):
            self.assertRegex(page, r'<label for="%s">[^<]+</label><input id="%s"' % (field, field))
        with (
            mock.patch.object(standalone_pages, "_language", lambda: "en"),
            mock.patch.dict("os.environ", {"LUTIN_LANGUE": "en"}),
        ):
            page = standalone_pages.login_page()
        self.assertIn('<html lang="en">', page)
        self.assertIn("6-digit code", page)
        self.assertNotIn("connexion", page)


class Content(unittest.TestCase):
    def test_the_colours_are_those_of_the_design_tokens(self):
        tokens = (FRONTEND / "src" / "styles" / "tokens.css").read_text(encoding="utf-8")
        for name, token in TOKENS.items():
            wanted = re.search(re.escape(token) + r": light-dark\((#\w+), (#\w+)\)", tokens).groups()
            self.assertIn("--%s:light-dark(%s,%s)" % (name, *wanted), standalone_pages.STYLE, token)
        light, dark = re.search(r"--color-bg: light-dark\((#\w+), (#\w+)\)", tokens).groups()
        self.assertEqual(standalone_pages.BACKGROUND, {"light": light, "dark": dark})
        page = (FRONTEND / "index.html").read_text(encoding="utf-8")
        script = (FRONTEND / "src" / "lib" / "theme.ts").read_text(encoding="utf-8")
        for scheme, colour in standalone_pages.BACKGROUND.items():
            self.assertIn('media="(prefers-color-scheme: %s)" content="%s"' % (scheme, colour), page)
            self.assertIn('%s: "%s"' % (scheme, colour), script)

    def test_the_manifest_is_in_the_language_of_lutin_and_its_shortcuts_are_areas(self):
        french = standalone_pages.web_manifest()
        self.assertEqual((french["lang"], french["description"]), ("fr", "Assistant IA local"))
        with (
            mock.patch.object(standalone_pages, "_language", lambda: "en"),
            mock.patch.dict("os.environ", {"LUTIN_LANGUE": "en"}),
        ):
            english = standalone_pages.web_manifest()
        self.assertEqual((english["lang"], english["description"]), ("en", "Local AI assistant"))
        self.assertNotEqual([s["name"] for s in french["shortcuts"]], [s["name"] for s in english["shortcuts"]])
        areas = (FRONTEND / "src" / "lib" / "areas.ts").read_text(encoding="utf-8")
        for shortcut in french["shortcuts"]:
            self.assertIn('id: "%s"' % shortcut["url"].removeprefix("/#/"), areas)

    def test_the_policy_of_the_stopped_page_names_its_only_script(self):
        page, policy = standalone_pages.stopped_page()
        (script,) = re.findall(r"<script>(.*?)</script>", page, re.S)
        digest = base64.b64encode(hashlib.sha256(script.encode("utf-8")).digest()).decode("ascii")
        self.assertIn("script-src 'sha256-%s'" % digest, policy)
        self.assertNotIn("http-equiv", page, "no page that reloads itself on a timer: it waits for the server")

    def test_the_worker_stores_nothing_and_carries_the_page_unchanged(self):
        worker = standalone_pages.service_worker()
        self.assertNotRegex(worker, r"\bcaches\b|indexedDB", "nothing is kept: the page carries a token")
        carried = re.search(r"^const PAGE = (.*);$", worker, re.M).group(1)
        self.assertEqual(json.loads(carried), standalone_pages.stopped_page()[0])
        self.assertIn(i18n.t("Lutin est arrêté"), json.loads(carried))


if __name__ == "__main__":
    unittest.main()
