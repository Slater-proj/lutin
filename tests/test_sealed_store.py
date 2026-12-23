"""The encrypted store of secrets (ADR 0061): what is on the disk, who holds the key, and what happens without it.

The values are made up when the tests run: no key-like text is written in the repository."""

import functools
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import context  # noqa: F401

from lutin import sealed_store
from lutin.sealed_store import SealedError, Store

VALUE = "hv-" + os.urandom(12).hex()
ASK = sealed_store._ask
CHEAP = {"n": 2**4, "r": 8, "p": 1}  # the real cost is tried once, below


class Case(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.store = Store(self.folder)
        for patch in (
            mock.patch.object(sealed_store, "SCRYPT", CHEAP),
            mock.patch.dict(os.environ, {"LUTIN_SECRETS_PASSWORD": "", "LUTIN_SECRETS_PASSWORD_FILE": ""}),
        ):
            patch.start()
            self.addCleanup(patch.stop)
        self.addCleanup(self.store.lock)

    def raw(self):
        return self.store.path.read_text(encoding="utf-8")

    def put_in_place(self, text):
        """Another content for the file, as a program puts it: a new file that takes its place. Written over at the same
        size within the same tick of the clock, a file looks unchanged."""
        sealed_store.write_private(self.store.path, text.encode("utf-8"))


class AtRest(Case):
    def test_a_value_is_sealed_and_read_back_by_another_process(self):
        self.store.create()
        self.store.change({"github/token": VALUE, "vault/A": "é" + VALUE})
        self.assertNotIn(VALUE, self.raw())
        self.store.lock()
        self.assertEqual(Store(self.folder).value("github/token"), VALUE)
        self.assertEqual(Store(self.folder).value("vault/A"), "é" + VALUE)
        self.assertEqual(self.store.names("vault/"), ["vault/A"])
        self.assertIsNone(self.store.value("nothing"))
        self.assertEqual(list(self.folder.glob("*.tmp")), [])

    def test_the_same_value_twice_gives_two_boxes(self):
        self.store.create()
        self.store.change({"a": VALUE, "b": VALUE})
        entries = json.loads(self.raw())["entries"]
        self.assertNotEqual(entries["a"]["box"], entries["b"]["box"])

    def test_a_box_moved_to_another_name_or_changed_does_not_open(self):
        self.store.create()
        self.store.change({"a": VALUE, "b": "other value"})
        data = json.loads(self.raw())
        data["entries"]["b"] = data["entries"]["a"]
        self.put_in_place(json.dumps(data))
        self.assertIsNone(self.store.value("b"))
        self.assertEqual(self.store.value("a"), VALUE)
        data["entries"]["a"]["box"] = data["entries"]["a"]["box"][:-6] + "AAAA=="
        self.put_in_place(json.dumps(data))
        self.assertIsNone(self.store.value("a"))

    @unittest.skipIf(os.name == "nt", "the rights of a file are those of the folder on Windows")
    def test_the_files_are_for_their_owner_only(self):
        self.store.create()
        for path in self.folder.iterdir():
            self.assertEqual(path.stat().st_mode & 0o777, 0o600, path.name)

    def test_a_damaged_store_is_never_written_over(self):
        self.store.create()
        self.put_in_place("{")
        self.assertEqual(self.store.state(), "damaged")
        self.assertTrue(self.store.in_use(), "nothing falls back to writing in clear")
        for action in (
            self.store.create,
            lambda: self.store.change({"a": VALUE}),
            lambda: self.store.set_password("x" * 9),
        ):
            with self.assertRaises(SealedError):
                action()
        self.assertEqual(self.raw(), "{")
        self.assertIsNone(self.store.value("a"))
        aside = self.store.set_aside()
        self.assertEqual(aside.read_text(encoding="utf-8"), "{", "kept, under another name")
        self.assertEqual(self.store.state(), "absent")

    def test_without_the_package_nothing_opens_and_nothing_breaks(self):
        self.store.create()
        self.store.change({"a": VALUE})
        self.store.lock()
        with mock.patch.object(sealed_store, "_aead", return_value=None):
            self.assertEqual(self.store.state(), "unavailable")
            self.assertIsNone(self.store.value("a"))
            self.assertIn("cryptography", self.store.explain())
        self.store.lock()
        self.assertEqual(self.store.value("a"), VALUE)


class Holders(Case):
    @unittest.skipUnless(os.name == "nt", "DPAPI is Windows' own")
    def test_windows_holds_the_key_for_the_account(self):
        self.store.create()
        self.assertEqual(self.store.view(), {"state": "ready", "kind": "dpapi", "protected": True, "in_use": True})
        self.store.change({"a": VALUE})
        self.store.lock()
        with mock.patch.object(sealed_store, "dpapi", side_effect=OSError(13, "DPAPI")):
            self.assertEqual(self.store.state(), "unreadable")
            self.assertIsNone(self.store.value("a"))
            with self.assertRaises(sealed_store.Locked):
                self.store.change({"b": VALUE})

    def test_a_key_in_a_file_is_said_not_protected(self):
        with mock.patch.object(sealed_store, "system_kinds", return_value=["file"]):
            self.store.create()
            self.store.change({"a": VALUE})
            view = self.store.view()
            self.assertEqual((view["kind"], view["protected"]), ("file", False))
            self.store.lock()
            self.assertEqual(self.store.value("a"), VALUE)
            self.store.lock()
            next(self.folder.glob("*.key")).unlink()
            self.assertEqual(self.store.state(), "unreadable")

    def fake_keyring(self, works=True):
        """A keyring program: what it is given, by its command line and by its input."""
        kept, calls = {}, []

        def launcher(argv, input="", **_options):
            calls.append((argv, input))
            answer = mock.Mock(returncode=0 if works else 1, stdout="")
            ident = argv[argv.index("store", 2) + 1] if argv[0] == "secret-tool" else ""
            if argv[0] == "/usr/bin/security":
                words = input.split() if argv[1] == "-i" else argv
                ident = words[words.index("-a") + 1]
            if "lookup" in argv or "find-generic-password" in argv:
                answer.stdout = kept.get(ident, "") + "\n"
                answer.returncode = 0 if works and ident in kept else 1
            elif "clear" in argv or "delete-generic-password" in argv:
                kept.pop(ident, None)
            elif works:
                kept[ident] = input.split()[-1] if argv[0] != "secret-tool" else input
            return answer

        return launcher, kept, calls

    def test_the_keyrings_hold_the_key_and_no_command_line_shows_it(self):
        for kind in ("keychain", "secret_service"):
            with self.subTest(kind=kind), tempfile.TemporaryDirectory() as folder:
                launcher, kept, calls = self.fake_keyring()
                store = Store(folder)
                with (
                    mock.patch.object(sealed_store, "system_kinds", return_value=[kind, "file"]),
                    mock.patch.object(sealed_store, "_ask", functools.partial(ASK, launcher=launcher)),
                ):
                    store.create()
                    store.change({"a": VALUE})
                    self.assertEqual(store.view()["kind"], kind)
                    store.lock()
                    self.assertEqual(store.value("a"), VALUE)
                    key = next(iter(kept.values()))
                    self.assertEqual(len(key), 64)
                    self.assertFalse([argv for argv, _typed in calls if any(key in word for word in argv)])
                    self.assertNotIn(key, store.path.read_text(encoding="utf-8"))
                    store.set_password("a long password")
                    self.assertEqual(kept, {}, "the keyring no longer serves: it forgets the key")

    def test_a_keyring_that_does_not_keep_the_key_gives_way_to_the_file(self):
        launcher, _kept, _calls = self.fake_keyring(works=False)
        with (
            mock.patch.object(sealed_store, "system_kinds", return_value=["secret_service", "file"]),
            mock.patch.object(sealed_store, "_ask", functools.partial(ASK, launcher=launcher)),
        ):
            self.store.create()
        self.assertEqual(self.store.view()["kind"], "file")

    def test_the_tests_never_touch_the_keyring_of_who_runs_them(self):
        with mock.patch.object(sys, "platform", "darwin"), mock.patch.object(os, "name", "posix"):
            self.assertEqual(sealed_store.system_kinds(), ["file"])


class Password(Case):
    def test_the_password_opens_the_store_until_lutin_stops(self):
        self.store.create()
        self.store.change({"a": VALUE})
        self.store.set_password("a long password")
        self.assertEqual(self.store.value("a"), VALUE)
        self.store.lock()
        self.assertEqual(self.store.state(), "locked")
        self.assertIsNone(self.store.value("a"))
        self.assertFalse(self.store.unlock("another password"))
        self.assertEqual(self.store.state(), "locked")
        self.assertTrue(self.store.unlock("a long password"))
        self.assertEqual(self.store.value("a"), VALUE)
        self.store.set_password("")
        self.assertNotEqual(self.store.view()["kind"], "password")
        self.store.lock()
        self.assertEqual(self.store.value("a"), VALUE)

    def test_a_password_too_short_is_refused(self):
        with self.assertRaises(SealedError):
            self.store.set_password("short")
        self.assertEqual(self.store.state(), "absent")

    def test_a_server_gives_it_at_start(self):
        with mock.patch.dict(os.environ, {"LUTIN_SECRETS_PASSWORD": "from the environment"}):
            self.store.create()
            self.store.change({"a": VALUE})
            self.assertEqual(self.store.view()["kind"], "password")
        self.store.lock()
        self.assertEqual(self.store.state(), "locked")
        self.store.lock()
        secret = self.folder / "password"
        secret.write_text("from the environment\n", encoding="utf-8")
        with mock.patch.dict(os.environ, {"LUTIN_SECRETS_PASSWORD_FILE": str(secret)}):
            self.assertEqual(self.store.value("a"), VALUE)

    def test_given_later_it_takes_over_a_store_kept_another_way(self):
        self.assertEqual(sealed_store.at_start(self.store), "", "no store, nothing to say")
        self.store.create()
        self.assertNotEqual(self.store.view()["kind"], "password")
        with mock.patch.dict(os.environ, {"LUTIN_SECRETS_PASSWORD": "from the environment"}):
            self.assertEqual(sealed_store.at_start(self.store), "")
        self.assertEqual(self.store.view()["kind"], "password")
        self.store.lock()
        self.assertIn("mot de passe", sealed_store.at_start(self.store))

    def test_the_real_cost_and_a_file_that_asks_for_too_much(self):
        with mock.patch.object(sealed_store, "SCRYPT", {"n": 2**17, "r": 8, "p": 1}):
            self.store.set_password("a long password")
            self.store.lock()
            self.assertTrue(self.store.unlock("a long password"))
        data = json.loads(self.raw())
        data["key"]["n"] = 2**30
        self.put_in_place(json.dumps(data))
        with self.assertRaises(SealedError):
            self.store.unlock("a long password")


class SealedFiles(Case):
    def test_a_file_opens_with_the_same_key_even_after_a_password(self):
        self.store.create()
        content = self.store.seal_file(VALUE.encode())
        self.assertNotIn(VALUE.encode(), content)
        self.assertEqual(self.store.open_file(content), VALUE.encode())
        self.store.set_password("a long password")
        self.store.lock()
        self.store.unlock("a long password")
        self.assertEqual(self.store.open_file(content), VALUE.encode())
        with self.assertRaises(SealedError):
            self.store.open_file(b"not a backup")


if __name__ == "__main__":
    unittest.main()
