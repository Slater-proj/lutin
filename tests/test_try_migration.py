"""tools/try_migration.py (3.0 G.1): the trial of the migration works on a copy, says what it found, and leaves the data
it was given as it was. The data is made up here, never taken from a person's folder."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import context  # noqa: F401

ROOT = Path(__file__).resolve().parent.parent
WRITE = """
import sys
sys.path.insert(0, sys.argv[1])
from lutin import memory_store, store
for n in range(5):
    store.write({"id": "%08x" % (n + 1), "titre": "Titre %d" % n, "maj": "2026-12-01 10:00",
                 "messages": [{"role": "user", "content": "bonjour %d" % n}]})
memory_store.add("une note", author="user", source="page")
store.close()
"""
TOKEN, KEY = "made-up-token-for-the-trial", "made-up-key-for-the-trial"


class Trial(unittest.TestCase):
    def setUp(self):
        self.home = Path(tempfile.mkdtemp(prefix="lutin-trial-test-"))
        self.addCleanup(shutil.rmtree, self.home, True)
        for folder in ("config", "donnees/addons", "memoire", "cache"):
            (self.home / folder).mkdir(parents=True)
        self.environment = {k: v for k, v in os.environ.items() if not k.startswith("LUTIN_")}
        self.environment.update(LUTIN_HOME=str(self.home), LUTIN_TESTS="1", PYTHONIOENCODING="utf-8")
        subprocess.run([sys.executable, "-B", "-c", WRITE, str(ROOT / "src")], env=self.environment, check=True)
        self.data = self.home / "donnees"
        servers = {"serveurs": {"demo": {"commande": "npx", "env": {"TOKEN": TOKEN}}}}
        (self.data / "mcp.json").write_text(json.dumps(servers), encoding="utf-8")
        (self.data / "addons" / "secrets.json").write_text(json.dumps({"telegram": {"jeton": KEY}}), encoding="utf-8")

    def everything(self):
        skipped = ("-wal", "-shm")
        return {str(f): f.read_bytes() for f in self.home.rglob("*") if f.is_file() and not f.name.endswith(skipped)}

    def run_trial(self, *more):
        done = subprocess.run(
            [sys.executable, "-B", str(ROOT / "tools" / "try_migration.py"), "--home", str(self.home), *more],
            env=self.environment,
            capture_output=True,
            encoding="utf-8",
        )
        return done.returncode, done.stdout + done.stderr

    def test_the_trial_passes_on_a_copy_and_the_original_does_not_move(self):
        before = self.everything()
        code, said = self.run_trial()
        self.assertEqual(code, 0, said)
        self.assertEqual(self.everything(), before)
        for words in ("5 conversations", "2 secret(s) moved", "the way back", "The trial passed."):
            self.assertIn(words, said)
        for secret in (TOKEN, KEY, "bonjour", "une note"):
            self.assertNotIn(secret, said, "counts only")

    def test_a_damaged_database_is_said(self):
        database = self.data / "lutin.db"
        content = bytearray(database.read_bytes())
        content[4096:12288] = b"\0" * 8192
        database.write_bytes(bytes(content))
        for side in ("lutin.db-wal", "lutin.db-shm"):
            (self.data / side).unlink(missing_ok=True)
        code, said = self.run_trial()
        self.assertEqual(code, 1, said)
        self.assertIn("The trial failed", said)

    def test_no_data_is_said(self):
        shutil.rmtree(self.data)
        code, said = self.run_trial()
        self.assertEqual(code, 2)
        self.assertIn("No data here", said)


if __name__ == "__main__":
    unittest.main()
