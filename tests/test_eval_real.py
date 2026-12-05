"""The opt-in evaluation run on a real engine (QUALITY-001, `runner.py --real`) is wired right and never starts by itself.

What is fixed here, without any real engine (this machine has none, and a test must not need one): the run is skipped
unless LUTIN_EVAL_REAL=1, an engine address and a model are all set; the suite itself (`runner.run_all`, every commit)
never reaches an engine, even with those variables set; a task run with the flag talks to the address it was given and
only to it, with no script, and scores its own checks; a task not marked `real` is refused.

The last class is the run itself, on a real engine: skipped here, run by whoever sets the variables
(`LUTIN_EVAL_REAL=1 LUTIN_EVAL_ENGINE_URL=http://127.0.0.1:11434 LUTIN_EVAL_MODEL=<model> python -B tests/test_eval_real.py`).
"""

import json
import os
import subprocess
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import context  # noqa: F401

EVAL = Path(__file__).resolve().parent / "eval"
sys.path.insert(0, str(EVAL))
import runner  # noqa: E402

SEEN = []


class FakeOllama(BaseHTTPRequestHandler):
    """An engine in Ollama's wire format that reads the file when asked and then answers from what it read."""

    def log_message(self, *args):
        pass

    def reply(self, payload):
        body = json.dumps(payload).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        self.reply({"models": [{"name": "fake-real:1b"}]})

    def do_POST(self):
        request = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        if self.path == "/api/show":
            self.reply({"capabilities": ["completion", "tools"]})
            return
        SEEN.append((self.path, request.get("model")))
        last = (request.get("messages") or [{}])[-1]
        if last.get("role") == "tool":
            message = {"role": "assistant", "content": "The code name is Hazel."}
        else:
            call = {"function": {"name": "lire", "arguments": {"chemin": "notes.txt"}}}
            message = {"role": "assistant", "content": "", "tool_calls": [call]}
        self.send_response(200)
        self.send_header("Content-Type", "application/x-ndjson")
        self.end_headers()
        line = json.dumps({"message": message, "done": True})
        self.wfile.write(line.encode("utf-8") if not request.get("stream", True) else (line + chr(10)).encode("utf-8"))


def run_task(task, *flags, env=None):
    done = subprocess.run(
        [sys.executable, "-B", str(EVAL / "run_task.py"), str(runner.TASKS / f"{task}.json"), *flags],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=120,
        env=dict(os.environ, **(env or {})),
    )
    return done, (json.loads(done.stdout.strip().splitlines()[-1]) if done.returncode == 0 else None)


class Skipped(unittest.TestCase):
    def test_nothing_starts_without_the_three_variables(self):
        full = {"LUTIN_EVAL_REAL": "1", "LUTIN_EVAL_ENGINE_URL": "http://127.0.0.1:9", "LUTIN_EVAL_MODEL": "m"}
        self.assertIsNone(runner.real_unavailable(full))
        for missing in full:
            env = {k: v for k, v in full.items() if k != missing}
            self.assertIn(missing, runner.real_unavailable(env), missing)
        self.assertIn("LUTIN_EVAL_REAL=1", runner.real_unavailable(dict(full, LUTIN_EVAL_REAL="yes")))
        self.assertIn("LUTIN_EVAL_REAL=1", runner.real_unavailable({}))

    def test_the_run_prints_why_it_is_skipped_and_succeeds(self):
        env = {k: v for k, v in os.environ.items() if not k.startswith("LUTIN_EVAL")}
        done = subprocess.run(
            [sys.executable, "-B", str(EVAL / "runner.py"), "--real"], capture_output=True, text=True, env=env
        )
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("real-model run skipped", done.stdout)

    def test_the_tasks_marked_real_are_plain_asks_without_scripted_state(self):
        names = [p.stem for p in runner.real_tasks()]
        self.assertGreaterEqual(len(names), 4)
        for path in runner.real_tasks():
            task = json.loads(path.read_text(encoding="utf-8"))
            for key in ("mission", "mcp_demo", "stop_after_requests", "command_timeout_s"):
                self.assertNotIn(key, task, f"{path.stem}: needs the script, not a task for a real model")
            self.assertTrue(task.get("request"), path.stem)


class Wiring(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), FakeOllama)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.url = "http://127.0.0.1:%d" % cls.server.server_address[1]

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()

    def setUp(self):
        SEEN.clear()

    def real(self, task="read_and_summarise", **env):
        variables = {"LUTIN_EVAL_REAL": "1", "LUTIN_EVAL_ENGINE_URL": self.url, "LUTIN_EVAL_MODEL": "fake-real:1b"}
        return run_task(task, "--real", env=dict(variables, **env))

    def test_a_real_run_asks_the_given_engine_with_the_given_model_and_scores_its_checks(self):
        done, report = self.real()
        self.assertEqual(done.returncode, 0, done.stderr[-800:])
        self.assertEqual({model for _, model in SEEN}, {"fake-real:1b"})
        self.assertGreaterEqual(len(SEEN), 2, "the engine was asked for the tool call and then for the answer")
        self.assertEqual((report["score"], report["max"]), (4, 4), report["results"])
        kinds = [r["check"]["check"] for r in report["results"]]
        self.assertNotIn("requests", kinds, "what counts the scripted requests is left out of a real run")

    def test_a_task_not_marked_real_is_refused(self):
        done, _ = self.real("loop_guard")
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("marked `real`", done.stderr)
        self.assertEqual(SEEN, [])

    def test_the_flag_alone_or_the_variable_alone_never_reaches_an_engine(self):
        task = str(runner.TASKS / "read_and_summarise.json")
        variables = {"LUTIN_EVAL_REAL": "1", "LUTIN_EVAL_ENGINE_URL": self.url, "LUTIN_EVAL_MODEL": "fake-real:1b"}
        flag_only = subprocess.run(
            [sys.executable, "-B", str(EVAL / "run_task.py"), task, "--real"],
            capture_output=True,
            text=True,
            env={k: v for k, v in os.environ.items() if not k.startswith("LUTIN_EVAL")},
        )
        self.assertEqual(flag_only.returncode, 0, flag_only.stderr[-400:])  # no variable: the scripted engine runs it
        variable_only, report = run_task("read_and_summarise", env=variables)
        self.assertEqual((variable_only.returncode, report["score"], report["max"]), (0, 5, 5))
        self.assertEqual(SEEN, [], "the suite's way of running a task never reaches the engine of the variables")

    def test_the_suite_does_not_run_a_real_engine_even_with_the_variables_set(self):
        os.environ.update({"LUTIN_EVAL_REAL": "1", "LUTIN_EVAL_ENGINE_URL": self.url, "LUTIN_EVAL_MODEL": "x"})
        self.addCleanup(
            lambda: [os.environ.pop(k) for k in ("LUTIN_EVAL_REAL", "LUTIN_EVAL_ENGINE_URL", "LUTIN_EVAL_MODEL")]
        )
        report = runner.run_one(runner.TASKS / "read_and_summarise.json")
        self.assertEqual((report["score"], report["max"]), (5, 5))
        self.assertEqual(SEEN, [])


@unittest.skipIf(
    runner.real_unavailable(), "opt-in: LUTIN_EVAL_REAL=1, LUTIN_EVAL_ENGINE_URL and LUTIN_EVAL_MODEL are not all set"
)
class RealEngine(unittest.TestCase):
    def test_the_tasks_marked_real_run_to_the_end_on_the_real_engine(self):
        """Not a gate on the score (a real model varies, there is no baseline for it): a task must run and report."""
        for path in runner.real_tasks():
            with self.subTest(task=path.stem):
                report = runner.run_one(path, real=True)
                self.assertNotIn("failure", report, report.get("failure"))
                print(f"real {path.stem}: {report['score']}/{report['max']}")


if __name__ == "__main__":
    unittest.main()
