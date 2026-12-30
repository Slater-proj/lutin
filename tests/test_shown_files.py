"""A file of a conversation shown in the browser (lutin.shown_files): who may ask, what the address gives, what it never does."""

import http.client
import shutil
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

import context  # noqa: F401

from lutin import core as _m
from lutin import offline, serving, shown_files
from lutin import security as S

PAGE = "<!DOCTYPE html>\n<html><head><script src='game.js'></script></head><body>Flipper</body></html>"


class Shown(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="lutin-shown-")).resolve()
        self.addCleanup(shutil.rmtree, self.root, True)
        was = _m.ROOT
        _m.ROOT = self.root
        self.addCleanup(setattr, _m, "ROOT", was)
        for patch in (
            mock.patch("lutin.workspaces.active", lambda _config: None),
            mock.patch.object(offline, "is_active", lambda *a: False),
        ):
            patch.start()
            self.addCleanup(patch.stop)
        shown_files._FOLDERS.clear()
        self.conversation = _m.conv_new()["id"]
        self.addCleanup(_m.conv_delete, self.conversation)
        for name, text in {
            "site/flipper.html": PAGE,
            "site/game.js": "let score = 0",
            "site/data/levels.json": "[]",
            "site/notes.docx": "x",
            "site/.env": "KEY=1",
            "site/server.pem": "x",
            "secret.txt": "above",
        }.items():
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")

    def address(self, path):
        return shown_files.address(self.conversation, path)

    def read(self, address, host="lutin:8765"):
        return shown_files.read(address.removeprefix("/shown/"), host)

    def refused(self, address):
        with self.assertRaises(ValueError):
            self.read(address)


class WhatIsGiven(Shown):
    def test_a_page_and_the_files_beside_it(self):
        where = self.address("site/flipper.html")
        self.assertRegex(where, r"^/shown/[\w-]{20,}/flipper\.html$")
        data, kind, headers = self.read(where)
        self.assertEqual(kind, "text/html; charset=utf-8")
        self.assertIn(b"Flipper", data)
        self.assertTrue(data.startswith(b"<!DOCTYPE html><script>"), "the storage comes after the doctype")
        self.assertIn("sandbox allow-scripts", headers["Content-Security-Policy"])
        self.assertNotIn("allow-same-origin", headers["Content-Security-Policy"])
        beside = where.replace("flipper.html", "game.js")
        self.assertEqual(self.read(beside)[0], b"let score = 0")
        self.assertEqual(self.read(where.replace("flipper.html", "data/levels.json"))[0], b"[]")
        self.assertEqual(self.address("site/flipper.html"), where, "the same address while it lasts")

    def test_what_is_never_given(self):
        where = self.address("site/flipper.html")
        for name in (
            ".env",
            "server.pem",
            "../secret.txt",
            "..%2Fsecret.txt",
            "data",
            "",
            "gone.js",
            "notes.docx",
            "C:/x",
        ):
            with self.subTest(name):
                self.refused(where.replace("flipper.html", name))
        for path in ("site/.env", "site/server.pem", "gone.html", "../secret.txt"):
            with self.subTest(path), self.assertRaises(ValueError):
                self.address(path)

    def test_a_file_the_browser_does_not_show_is_downloaded_alone(self):
        where = self.address("site/notes.docx")
        _data, _kind, headers = self.read(where)
        self.assertIn("attachment", headers["Content-Disposition"])
        self.refused(where.replace("notes.docx", "flipper.html"))

    def test_the_data_of_lutin_is_never_beside(self):
        own = _m.DATA.resolve() / "made"
        own.mkdir(parents=True, exist_ok=True)
        self.addCleanup(shutil.rmtree, own, True)
        for name in ("a.html", "b.html"):
            (own / name).write_text("x", encoding="utf-8")
        with (
            mock.patch("lutin.produced_files.named_in", lambda *_: own / "a.html"),
            mock.patch("lutin.produced_files.check", lambda item: Path(item["chemin"]).resolve()),
        ):
            where = self.address("a.html")
            self.assertIn(b"x", self.read(where)[0])
            self.refused(where.replace("a.html", "b.html"))

    def test_an_address_ends(self):
        where = self.address("site/flipper.html")
        with mock.patch.object(time, "monotonic", return_value=time.monotonic() + shown_files.KEPT_S + 1):
            self.refused(where)
        self.refused("/shown/" + "k" * 32 + "/flipper.html")

    def test_nothing_is_loaded_from_the_internet_when_lutin_is_offline(self):
        where = self.address("site/flipper.html")
        self.assertIn("https://", self.read(where)[2]["Content-Security-Policy"])
        with mock.patch.object(offline, "is_active", lambda *a: True):
            self.assertNotIn("https://", self.read(where)[2]["Content-Security-Policy"])

    def test_a_host_that_is_not_one_is_not_copied_into_the_policy(self):
        policy = self.read(self.address("site/flipper.html"), "a; script-src *")[2]["Content-Security-Policy"]
        self.assertNotIn("script-src *", policy)


class ByTheServer(Shown):
    def setUp(self):
        super().setUp()
        for name, value in (("SECURITY", S.Security(niveau=S.RESEAU)), ("DEVICES", S.Devices())):
            patch = mock.patch.object(_m, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        ticket = _m.DEVICES.appairer(_m.DEVICES.nouveau_pin(write=False), "browser")
        self.session = {"Cookie": f"{S.NAME_COOKIE}={ticket}"}
        self.server = serving.LutinServer(("127.0.0.1", 0), _m.Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def get(self, path, headers=None):
        """What another device of the network gets."""
        connection = http.client.HTTPConnection("127.0.0.1", self.server.server_address[1], timeout=20)
        try:
            connection.request("GET", path, headers={"X-Forwarded-For": "192.168.1.9", **(headers or {})})
            answer = connection.getresponse()
            return answer.status, dict(answer.getheaders()), answer.read()
        finally:
            connection.close()

    def test_open_asks_for_a_session_and_shown_for_its_key(self):
        where = f"/open/{self.conversation}?path=site/flipper.html"
        self.assertEqual(self.get(where)[0], 401)
        status, headers, _body = self.get(where, self.session)
        self.assertEqual(status, 302)
        status, headers, body = self.get(headers["Location"])
        self.assertEqual(status, 200)
        self.assertIn(b"Flipper", body)
        self.assertIn("sandbox", headers["Content-Security-Policy"])
        self.assertNotIn("Set-Cookie", headers)
        status, _headers, body = self.get(f"/open/{self.conversation}?path=gone.html", self.session)
        self.assertEqual(status, 404)
        self.assertIn(b"<html", body.lower())


if __name__ == "__main__":
    unittest.main()
