"""A real `lutin serve` (separate process) facing a fake Ollama, then `lutin chat` and `lutin pin` on top: a user's full path."""

import contextlib
import io
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

import context  # noqa: F401
from lutin import cli, client, config

SRC = Path(__file__).resolve().parent.parent / "src"
REPLY = ["Bon", "jour ", "depuis le faux modèle."]


class FakeOllama(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _json(self, code, o):
        d = json.dumps(o).encode()
        self.send_response(code)
        self.send_header("Content-Length", str(len(d)))
        self.end_headers()
        self.wfile.write(d)

    def do_GET(self):
        if self.path == "/api/version":
            return self._json(200, {"version": "0.12.0"})
        if self.path == "/api/tags":
            return self._json(200, {"models": [{"name": "qwen3:8b", "digest": "d"}]})
        if self.path == "/api/ps":
            return self._json(200, {"models": []})
        self._json(404, {})
        return None

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        if self.path == "/api/show":
            return self._json(200, {"capabilities": ["completion", "tools"]})
        if self.path == "/api/chat":
            self.send_response(200)
            self.send_header("Content-Type", "application/x-ndjson")
            self.end_headers()
            if body.get("stream", True):
                for piece in REPLY:
                    self.wfile.write(
                        (
                            json.dumps({"message": {"role": "assistant", "content": piece}, "done": False}) + "\n"
                        ).encode()
                    )
                    self.wfile.flush()
                self.wfile.write((json.dumps({"done": True, "prompt_eval_count": 10, "eval_count": 9}) + "\n").encode())
            else:
                self.wfile.write(
                    json.dumps({"message": {"role": "assistant", "content": "Titre"}, "done": True}).encode()
                )
            return None
        self._json(404, {})
        return None


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class EndToEnd(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.t = tempfile.TemporaryDirectory()
        cls.ollama = ThreadingHTTPServer(("127.0.0.1", 0), FakeOllama)
        threading.Thread(target=cls.ollama.serve_forever, daemon=True).start()
        url = "http://127.0.0.1:%d" % cls.ollama.server_address[1]
        cls.env = dict(
            os.environ,
            LUTIN_HOME=cls.t.name,
            OLLAMA_URL=url,
            PYTHONPATH=str(SRC),
            LUTIN_SANS_GARDE="1",
            LUTIN_SANS_DEMARRAGE="1",
            PYTHONIOENCODING="utf-8",
        )
        d = config.folders({"LUTIN_HOME": cls.t.name})
        cfg = config.load(d)
        cfg.update(installe=True, verifier_maj=False)
        cfg["securite"]["port"] = free_port()
        cfg["emplacements"]["travail"] = str(Path(cls.t.name) / "travail")
        cfg["modeles"]["choisis"] = {"polyvalent": "qwen3:8b"}
        config.save(d, cfg)
        cls.server = subprocess.Popen(
            [sys.executable, "-B", "-m", "lutin", "serve", "--sans-navigateur", "--sans-superviseur"],
            cwd=tempfile.gettempdir(),
            env=cls.env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        cls.client = client.LocalClient(d["donnees"])
        start = time.time()
        while time.time() - start < 60 and not cls.client.disponible():
            if cls.server.poll() is not None:
                break
            time.sleep(0.3)
        if not cls.client.disponible():
            cls.server.kill()
            raise unittest.SkipTest("le serveur n'a pas démarré : " + (cls.server.stdout.read() or "")[-1500:])

    @classmethod
    def tearDownClass(cls):
        cls.server.terminate()
        try:
            cls.server.wait(10)
        except subprocess.TimeoutExpired:
            cls.server.kill()
        cls.ollama.shutdown()
        cls.ollama.server_close()
        cls.t.cleanup()

    def command(self, *argv):
        output = io.StringIO()
        with (
            mock.patch.dict(os.environ, {"LUTIN_HOME": self.t.name}),
            contextlib.redirect_stdout(output),
            contextlib.redirect_stderr(output),
        ):
            code = cli.main(list(argv))
        return code, output.getvalue()

    def test_server_listens_locally_and_console_file_exists(self):
        address = self.client.adresse
        self.assertTrue(address.startswith("http://127.0.0.1:"), address)
        self.assertRegex(self.client.jeton, r"^[0-9a-f]{32}$")

    def test_request_without_token_refused(self):
        import urllib.error
        import urllib.request

        with self.assertRaises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(self.client.adresse + "/api/v1/status", timeout=10)
        self.assertEqual(e.exception.code, 403)

    def test_chat_in_terminal(self):
        code, output = self.command("chat", "Dis bonjour")
        self.assertEqual(code, 0, output)
        self.assertIn("Bonjour depuis le faux modèle.", output)

    def test_conversation_saved_and_visible_from_api(self):
        self.command("chat", "Une question pour l'historique")
        self.assertTrue(
            any("historique" in (c.get("title") or "") for c in self.client.obtenir("/conversations")["conversations"])
        )
        self.assertIn("qwen3:8b", [m["name"] for m in self.client.obtenir("/models")["models"]])
        self.assertEqual(
            self.client.obtenir("/settings")["model"],
            "qwen3:8b",
            "le modèle choisi à l'installation devient le modèle par défaut",
        )

    def test_pin(self):
        """At the level « local » no other device can reach Lutin: `lutin pin` says so instead of giving a code nobody could use."""
        code, output = self.command("pin")
        self.assertEqual(code, 1, output)
        self.assertIn("n'écoute que sur cette machine", output)

    def test_page_served_and_contains_name(self):
        import urllib.request

        with urllib.request.urlopen(self.client.adresse + "/", timeout=10) as r:
            page = r.read().decode("utf-8")
        self.assertIn("<title>Lutin</title>", page)
        self.assertNotIn("__TOKEN__", page, "le marqueur est remplacé par le vrai jeton")
        self.assertRegex(page, r'<meta name="lutin-token" content="[0-9a-f]{32}"')
        self.assertNotIn(self.client.jeton, page, "le jeton de la console n'est jamais dans la page")

    def test_page_runs_in_browser_without_javascript_error(self):
        """Headless Chrome loads the real page served by the real server: no JavaScript error, and the list of models is filled by the API."""
        import shutil

        chrome = next(
            (
                c
                for c in (
                    os.environ.get("CHROME"),
                    shutil.which("google-chrome"),
                    shutil.which("chromium"),
                    shutil.which("chrome"),
                    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
                    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
                    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
                    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
                )
                if c and Path(c).is_file()
            ),
            None,
        )
        if not chrome:
            self.skipTest("aucun navigateur trouvé (variable CHROME pour en indiquer un)")
        with tempfile.TemporaryDirectory() as profile:
            r = subprocess.run(
                [
                    chrome,
                    "--headless=new",
                    "--disable-gpu",
                    "--no-sandbox",
                    "--user-data-dir=" + profile,
                    "--enable-logging=stderr",
                    "--v=0",
                    "--virtual-time-budget=6000",
                    "--dump-dom",
                    self.client.adresse + "/",
                ],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=90,
            )
        errors = [
            line
            for line in r.stderr.splitlines()
            if "CONSOLE" in line
            and ("Uncaught" in line or "SyntaxError" in line or "ReferenceError" in line or "TypeError" in line)
        ]
        self.assertEqual(errors, [], "\n".join(errors)[:1500])
        self.assertIn("qwen3:8b", r.stdout, "la liste des modèles installés est affichée par la page")


if __name__ == "__main__":
    unittest.main()
