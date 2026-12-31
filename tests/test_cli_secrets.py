"""`lutin secrets` (ADR 0061): the state, the migration of the secrets of 2.2 after a yes, and the way back."""

import argparse
import contextlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import context  # noqa: F401

from lutin import client, core, sealed_store
from lutin.cli import secret_store

VALUE = "ghp_" + os.urandom(12).hex()


class Secrets(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.file = self.folder / "github.json"
        self.file.write_text(json.dumps({"jeton": VALUE}), encoding="utf-8")
        self.running = False
        for patch in (
            mock.patch.object(secret_store, "context", lambda: ({"donnees": str(self.folder)}, {})),
            mock.patch.object(client.LocalClient, "is_available", lambda _self: self.running),
            mock.patch.object(core, "DATA", self.folder),
            mock.patch.object(sealed_store, "SCRYPT", {"n": 2**4, "r": 8, "p": 1}),
        ):
            patch.start()
            self.addCleanup(patch.stop)
        self.addCleanup(sealed_store.Store(self.folder).lock)

    def run_it(self, action, answer="o", file=None, typed=()):
        out, typed = io.StringIO(), iter(typed)
        args = argparse.Namespace(action=action, fichier=file, oui=False)
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = secret_store.command_secrets(args, lambda _question: answer, lambda _question: next(typed))
        self.assertNotIn(VALUE, out.getvalue())
        return code, out.getvalue()

    def content(self):
        return self.file.read_text(encoding="utf-8")

    def test_the_state_says_what_waits_and_changes_nothing(self):
        code, text = self.run_it("status")
        self.assertEqual(code, 0)
        self.assertIn("github.json", text)
        self.assertEqual(sorted(p.name for p in self.folder.iterdir()), ["github.json"])

    def test_a_no_changes_nothing(self):
        self.assertEqual(self.run_it("migrate", answer="n")[0], 0)
        self.assertIn(VALUE, self.content())

    def test_there_and_back(self):
        self.assertEqual(self.run_it("migrate")[0], 0)
        self.assertNotIn(VALUE, self.content())
        self.assertEqual(self.run_it("undo")[0], 0)
        self.assertIn(VALUE, self.content())
        self.assertEqual(self.run_it("migrate")[0], 0)
        backup = max((self.folder / "sauvegardes").iterdir()).name
        self.assertEqual(self.run_it("restore", file=backup)[0], 0)
        self.assertIn(VALUE, self.content())

    def test_nothing_runs_beside_a_lutin_that_runs(self):
        self.running = True
        for action in ("migrate", "undo", "restore", "password"):
            self.assertEqual(self.run_it(action)[0], 1, action)
        self.assertIn(VALUE, self.content())

    def test_a_password_is_typed_twice_and_only_after_the_migration(self):
        self.assertEqual(self.run_it("password", typed=["a long password"] * 2)[0], 1)
        self.run_it("migrate")
        self.assertEqual(self.run_it("password", typed=["a long password", "another"])[0], 1)
        self.assertEqual(self.run_it("password", typed=["a long password"] * 2)[0], 0)
        store = sealed_store.Store(self.folder)
        store.lock()
        self.assertEqual(store.state(), "locked")
        self.assertEqual(self.run_it("password", typed=["wrong password"])[0], 1)
        self.assertEqual(self.run_it("password", typed=["a long password", ""])[0], 0)
        self.assertNotEqual(store.view()["kind"], "password")


if __name__ == "__main__":
    unittest.main()
