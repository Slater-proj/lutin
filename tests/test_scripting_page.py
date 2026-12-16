"""The page « using Lutin from a script » (docs/SCRIPTING.md and docs/SCRIPTING.fr.md, 2.2 step 8): every example runs.

Each `sh` and `python` block of the two pages is run as it is written, on the real server of tests/test_api_v1.py with a
stand-in engine: `curl` lines with curl (the variables `$LUTIN_URL` and `$LUTIN_TOKEN` filled as a shell would), `lutin`
lines with this checkout's command line, Python blocks with this interpreter. The two pages hold the same blocks, so the
French reader runs what the English reader runs. A block that uses the `api` function of the page gets the block that
defines it first, as the page says.

What this does not prove: that the examples run on a real model (the stand-in answers « Bonjour ! »), nor in PowerShell.
"""

import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import test_api_v1 as V  # its temporary folders, its server and its callers (imported as a module: its tests do not run here)
import test_openai_endpoint as O  # its stand-in engine

from lutin import agent, batches  # noqa: E402

A = V.A
DOCS = Path(__file__).resolve().parent.parent / "docs"
PAGES = (DOCS / "SCRIPTING.md", DOCS / "SCRIPTING.fr.md")
SRC = Path(__file__).resolve().parent.parent / "src"
BLOCK = re.compile(r"^```(sh|python)\n(.*?)^```", re.M | re.S)


def blocks(page):
    return [(kind, text) for kind, text in BLOCK.findall(page.read_text(encoding="utf-8"))]


def setUpModule():
    V.setUpModule()


class Page(unittest.TestCase):
    def test_both_pages_hold_the_same_examples_and_link_to_each_other(self):
        english, french = (blocks(page) for page in PAGES)
        self.assertGreaterEqual(len(english), 7)
        self.assertEqual(english, french)
        self.assertIn("SCRIPTING.fr.md", PAGES[0].read_text(encoding="utf-8"))
        self.assertIn("SCRIPTING.md", PAGES[1].read_text(encoding="utf-8"))
        readme = (DOCS.parent / "README.md").read_text(encoding="utf-8")
        self.assertTrue("docs/SCRIPTING.md" in readme, "the README sums it up and links to it")


class Examples(unittest.TestCase):
    def setUp(self):
        self.engine = O.FakeEngine(installed=("qwen3:4b",))
        self.engine.caps = {"qwen3:4b": ["completion", "vision"]}
        self.tokens = O.endpoint.Tokens(Path(tempfile.mkdtemp(prefix="lutin-scripting-")) / "api_tokens.json")
        for patch in (
            mock.patch.object(A, "API_TOKENS", self.tokens),
            mock.patch.object(agent, "current_engine", lambda r=None: self.engine),
        ):
            patch.start()
            self.addCleanup(patch.stop)
        status, answer = V.call("PATCH", "/api/v1/openai-endpoint", V.OWNER, {"enabled": True, "understood": True})
        self.assertEqual(status, 200, answer)
        self.addCleanup(V.call, "PATCH", "/api/v1/openai-endpoint", V.OWNER, {"enabled": False})
        status, answer = V.call("POST", "/api/v1/openai-endpoint/tokens", V.OWNER, {"name": "script", "days": 1})
        self.assertEqual(status, 201, answer)
        secret = answer["secret"]
        # the place a script runs from: a picture beside it
        self.cwd = Path(tempfile.mkdtemp(prefix="lutin-scripting-cwd-"))
        self.addCleanup(shutil.rmtree, self.cwd, ignore_errors=True)
        (self.cwd / "photo.png").write_bytes(O.PNG)
        # the console file Lutin writes when it starts
        console = self.cwd / "console.json"
        console.write_text(
            json.dumps({"adresse": "http://127.0.0.1:%d" % V.PORT, "jeton": A.CONSOLE_TOKEN}), encoding="utf-8"
        )
        # the working folder of the batch examples, added as the person adds one: notes to summarise
        self.root = Path(tempfile.mkdtemp(prefix="lutin-scripting-project-")).resolve()
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        status, answer = V.call("POST", "/api/v1/projects", V.OWNER, {"path": str(self.root), "name": "Scripts"})
        self.assertIn(status, (200, 201), answer)
        mine = [p["id"] for p in answer["projects"] if Path(p["path"]).resolve() == self.root]
        self.addCleanup(V.call, "DELETE", "/api/v1/projects/" + mine[0], V.OWNER)
        (self.root / "notes").mkdir()
        for name in ("a.md", "b.md"):
            (self.root / "notes" / name).write_text("# Note\nA short note.\n", encoding="utf-8")
        # it is the folder Lutin works in now (the API reads a relative path from there)
        patch = mock.patch.object(batches._context, "root", lambda: self.root)
        patch.start()
        self.addCleanup(patch.stop)
        self.env = dict(
            os.environ,
            LUTIN_URL="http://127.0.0.1:%d" % V.PORT,
            LUTIN_TOKEN=secret,
            LUTIN_CONSOLE=str(console),
            PYTHONPATH=str(SRC) + os.pathsep + os.environ.get("PYTHONPATH", ""),
            PYTHONIOENCODING="utf-8",
        )

    def run_block(self, kind, text, page_blocks):
        if kind == "python":
            if "api(" in text and "def api(" not in text:
                text = next(t for k, t in page_blocks if k == "python" and "def api(" in t) + "\n" + text
            return self.run_argv([sys.executable, "-c", text], self.cwd)
        argv = shlex.split(text)
        argv = [re.sub(r"\$(LUTIN_[A-Z]+)", lambda m: self.env[m.group(1)], arg) for arg in argv]
        if argv[0] == "curl":
            curl = shutil.which("curl")
            if curl is None:
                self.skipTest("curl is not installed here (it is on Windows 10+ and on the CI)")
            return self.run_argv([curl, *argv[1:]], self.cwd)
        self.assertEqual(argv[0], "lutin", text)
        # the command line reads the configuration of its installation: a portable one (LUTIN_HOME) of its own, whose
        # working folder is the project, never this machine's
        home = Path(tempfile.mkdtemp(prefix="lutin-scripting-home-"))
        self.addCleanup(shutil.rmtree, home, ignore_errors=True)
        (home / "config").mkdir()
        (home / "config" / "config.json").write_text(
            json.dumps({"emplacements": {"travail": str(self.root)}}), encoding="utf-8"
        )
        env = {k: v for k, v in self.env.items() if k not in ("LUTIN_DONNEES", "LUTIN_MEMOIRE", "LUTIN_CONFIG")}
        env.update(LUTIN_HOME=str(home), LUTIN_RACINE=str(self.root))
        return self.run_argv([sys.executable, "-m", "lutin", *argv[1:]], self.root, env)

    def run_argv(self, argv, cwd, env=None):
        done = subprocess.run(
            argv, cwd=cwd, env=env or self.env, capture_output=True, text=True, encoding="utf-8", timeout=120
        )
        self.assertEqual(done.returncode, 0, "%s\n%s\n%s" % (argv[:3], done.stdout, done.stderr))
        return done.stdout

    def test_every_example_of_both_pages_runs(self):
        for page in PAGES:
            found = blocks(page)
            for index, (kind, text) in enumerate(found):
                with self.subTest(page=page.name, example=index + 1):
                    out = self.run_block(kind, text, found)
                    self.assertTrue(out.strip(), "the example prints something")
                    self.assertNotIn('"error"', out)
                    first = text.lstrip().split("\n", 1)[0]
                    if "/v1/models" in first:
                        self.assertIn("qwen3:4b", [model["id"] for model in json.loads(out)["data"]])
                    elif "/v1/chat/completions" in first:
                        self.assertEqual(json.loads(out)["choices"][0]["message"]["content"], "Bonjour !")
                    elif kind == "python" and "/v1/chat/completions" in text:
                        self.assertIn(out.strip(), ("Bonjour", "Bonjour !"), "streamed, or whole")
                    elif first.startswith("lutin batch"):
                        self.assertIn("summaries", out)
        image = next(request for request in self.engine.requests if request["messages"][-1].get("images"))
        self.assertEqual(len(image["messages"][-1]["images"]), 1, "the picture reached the model")


if __name__ == "__main__":
    unittest.main()
