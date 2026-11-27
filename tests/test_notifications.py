"""Notifications: Gotify / ntfy / Telegram / webhook channels, secrets never returned, sending without following a redirect,
readable errors; all with fake servers."""

import json
import os
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

import context  # noqa: F401

_TEMP = Path(tempfile.mkdtemp(prefix="lutin-notif-"))
for key, value in {
    "LUTIN_RACINE": str(_TEMP / "projet"),
    "LUTIN_DONNEES": str(_TEMP / "donnees"),
    "LUTIN_MEMOIRE": str(_TEMP / "memoire"),
    "LUTIN_SANS_DEMARRAGE": "1",
}.items():
    os.environ.setdefault(key, value)
for d in ("projet", "donnees", "memoire"):
    (_TEMP / d).mkdir(exist_ok=True)

from lutin import core as _m  # noqa: E402,F401  (before the others: otherwise a circular import)
from lutin import notifications  # noqa: E402

TG_TOKEN = "123456789:AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"


class FakeResponse:
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self, n=-1):
        return b"{}"


class Channels(unittest.TestCase):
    def setUp(self):
        notifications.path_of().unlink(missing_ok=True)
        self.sent = []

        def opener(req, timeout=0):
            self.sent.append(
                (req.full_url, json.loads(req.data.decode("utf-8")), {k.lower(): v for k, v in req.header_items()})
            )
            return FakeResponse()

        self.opener = opener

    def test_gotify_sends_title_message_and_token_in_the_header(self):
        notifications.add("Tel", "gotify", {"url": "http://192.168.1.10:8080/", "jeton": "SECRET1", "priorite": "7"})
        channel = notifications.list_channels()[0]
        notifications.send(channel["id"], "⏰ Heure", "il est 19 h", self.opener)
        url, body, headers = self.sent[0]
        self.assertEqual(url, "http://192.168.1.10:8080/message")
        self.assertEqual((body["title"], body["message"], body["priority"]), ("⏰ Heure", "il est 19 h", 7))
        self.assertEqual(headers["x-gotify-key"], "SECRET1")

    def test_ntfy_uses_the_public_server_by_default_and_an_optional_token(self):
        notifications.add("N", "ntfy", {"sujet": "mes_alertes"})
        notifications.send(notifications.list_channels()[0]["id"], "t", "m", self.opener)
        url, body, headers = self.sent[0]
        self.assertEqual((url, body["topic"]), ("https://ntfy.sh", "mes_alertes"))
        self.assertNotIn("authorization", headers)

    def test_telegram_and_webhooks(self):
        notifications.add("T", "telegram", {"chat_id": "-100123", "jeton": TG_TOKEN})
        notifications.add("D", "webhook", {"url": "https://discord.example/api/webhooks/1/abc", "format": "discord"})
        notifications.add("S", "webhook", {"url": "https://hooks.example/x", "format": "slack"})
        notifications.add("J", "webhook", {"url": "https://hooks.example/y"})
        for c in notifications.list_channels():
            notifications.send(c["id"], "Titre", "Texte", self.opener)
        body = {u: c for u, c, _ in self.sent}
        self.assertIn("api.telegram.org/bot" + TG_TOKEN + "/sendMessage", next(u for u in body if "telegram" in u))
        self.assertIn("Texte", body["https://discord.example/api/webhooks/1/abc"]["content"])
        self.assertIn("Texte", body["https://hooks.example/x"]["text"])
        self.assertEqual(body["https://hooks.example/y"], {"title": "Titre", "message": "Texte"})

    def test_secrets_are_never_returned(self):
        notifications.add("Tel", "gotify", {"url": "http://h:8080", "jeton": "SECRET1"})
        notifications.add("D", "webhook", {"url": "https://discord.example/api/webhooks/1/SECRET2"})
        notifications.add("T", "telegram", {"chat_id": "1", "jeton": TG_TOKEN})
        text = json.dumps(notifications.list_channels())
        for secret in ("SECRET1", "SECRET2", TG_TOKEN):
            self.assertNotIn(secret, text)
        self.assertEqual(notifications.list_channels()[0]["secrets_definis"], ["jeton"])

    def test_clear_validation(self):
        for type_, params in (
            ("gotify", {"url": "ftp://x", "jeton": "a"}),
            ("gotify", {"url": "http://h", "jeton": ""}),
            ("gotify", {"url": "http://u:p@h", "jeton": "a"}),
            ("ntfy", {"sujet": "a b"}),
            ("telegram", {"chat_id": "abc", "jeton": TG_TOKEN}),
            ("telegram", {"chat_id": "1", "jeton": "pasunjeton"}),
            ("webhook", {"url": "https://x", "format": "xml"}),
            ("inconnu", {}),
        ):
            with self.assertRaises(ValueError, msg=(type_, params)):
                notifications.add("x", type_, params)
        with self.assertRaises(ValueError):
            notifications.add("", "ntfy", {"sujet": "ok"})
        self.assertEqual(notifications.list_channels(), [])

    def test_no_duplicate_name_and_bounded_number(self):
        notifications.add("Tel", "ntfy", {"sujet": "a"})
        with self.assertRaises(ValueError):
            notifications.add("tel", "ntfy", {"sujet": "b"})
        for i in range(notifications.MAX_CHANNELS - 1):
            notifications.add("c%d" % i, "ntfy", {"sujet": "s%d" % i})
        with self.assertRaises(ValueError):
            notifications.add("trop", "ntfy", {"sujet": "z"})

    def test_an_http_or_network_error_is_readable_and_has_no_secret(self):
        notifications.add("Tel", "gotify", {"url": "http://h:8080", "jeton": "SECRET1"})
        ident = notifications.list_channels()[0]["id"]

        def refused(req, timeout=0):
            raise urllib.error.HTTPError(req.full_url, 401, "non", {}, None)

        def silent(req, timeout=0):
            raise urllib.error.URLError(OSError("connexion refusée"))

        with self.assertRaises(ValueError) as e:
            notifications.send(ident, "t", "m", refused)
        self.assertIn("401", str(e.exception))
        with self.assertRaises(ValueError) as e:
            notifications.send(ident, "t", "m", silent)
        self.assertIn("connexion refusée", str(e.exception))
        self.assertNotIn("SECRET1", str(e.exception))

    def test_no_redirection_is_followed(self):
        h = notifications._NoRedirection()
        self.assertIsNone(h.redirect_request(mock.Mock(), None, 302, "x", {}, "http://ailleurs"))

    def test_the_message_is_bounded_and_the_channel_removable(self):
        notifications.add("Tel", "ntfy", {"sujet": "a"})
        ident = notifications.list_channels()[0]["id"]
        notifications.send(ident, "t" * 500, "m" * 20000, self.opener)
        body = self.sent[0][1]
        self.assertLessEqual(len(body["message"]), notifications.MAX_MESSAGE)
        self.assertLessEqual(len(body["title"]), 120)
        notifications.remove(ident)
        self.assertEqual(notifications.list_channels(), [])
        with self.assertRaises(ValueError):
            notifications.remove(ident)
        with self.assertRaises(ValueError):
            notifications.send(ident, "t", "m", self.opener)

    def test_the_test_sends_a_message(self):
        notifications.add("Tel", "ntfy", {"sujet": "a"})
        self.assertEqual(notifications.test_channel(notifications.list_channels()[0]["id"], self.opener), {"ok": True})
        self.assertIn("test", self.sent[0][1]["message"])

    def test_the_types_describe_the_fields_for_the_page(self):
        t = {x["id"]: x for x in notifications.channel_types()}
        self.assertEqual(set(t), {"gotify", "ntfy", "telegram", "webhook"})
        self.assertTrue(any(c["secret"] for c in t["gotify"]["champs"]))


if __name__ == "__main__":
    unittest.main()
