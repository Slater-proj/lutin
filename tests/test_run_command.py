"""`lutin run "task" --json` (V2 task L-5, API-001), on a real server with the fake engine of tests/test_engine.py.

One task, no person: the events of the turn go to stdout as NDJSON under their v1 names, then one `result` line; the exit
code says how it ended (0 done, 1 failed, 2 Lutin unreachable, 3 something needed an approval). An action that asks is
refused, never waited for: only what a rule or the run's own options allow happens."""

import io
import json
import os
import shutil
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest import mock

import test_api_v1_turns as U  # its callers and the fake engine of tests/test_engine.py (imported as a module: its tests do not run here)

from lutin import cli, client, run_task  # noqa: E402

T, A, api = U.T, U.A, U.api
FOLDER = T.PROJET / "run-command"


def local_client(address=None):
    c = client.LocalClient(T.TEMP)
    c.address, c.token = address or T.BASE, A.TOKEN
    return c


def run(task, scenario, address=None, **options):
    T.SCENARIO[:] = scenario
    out, err = [], []
    code = run_task.run(local_client(address), task, out=out.append, err=err.append, **options)
    return code, out, err


class RunJson(unittest.TestCase):
    def setUp(self):
        shutil.rmtree(FOLDER, ignore_errors=True)
        FOLDER.mkdir(parents=True)
        self.addCleanup(shutil.rmtree, FOLDER, True)
        (FOLDER / "in.txt").write_text("the input\n", encoding="utf-8")

    def test_a_task_done_prints_its_events_then_a_result(self):
        code, out, _ = run(
            "Read the input",
            [[T.appel_outil("lire", chemin="run-command/in.txt")], [{"content": "It says: the input."}]],
            json_output=True,
        )
        self.assertEqual(code, run_task.DONE)
        lines = [json.loads(line) for line in out]
        types = [line["type"] for line in lines]
        self.assertIn("tool_call", types)
        self.assertIn("tool_result", types)
        self.assertEqual(types[-2:], ["end", "result"], "the result comes last, after the turn's end")
        result = lines[-1]
        self.assertEqual(
            {k: result[k] for k in ("exit_code", "answer", "refused", "errors")},
            {"exit_code": 0, "answer": "It says: the input.", "refused": [], "errors": []},
        )
        self.assertRegex(result["conversation_id"], r"^[a-f0-9]{8}$")
        self.assertIn("Read the input", json.dumps(A.conv_read(result["conversation_id"])["messages"]))

    def test_an_action_that_asks_is_refused_and_said(self):
        code, out, _ = run(
            "Write it",
            [[T.appel_outil("ecrire", chemin="run-command/out.txt", contenu="x")], [{"content": "I could not."}]],
            json_output=True,
        )
        self.assertEqual(code, run_task.REFUSED)
        result = json.loads(out[-1])
        self.assertEqual(len(result["refused"]), 1)
        self.assertIn("run-command/out.txt", result["refused"][0])
        self.assertFalse((FOLDER / "out.txt").exists(), "refused, not written")

    def test_the_run_options_allow_writes_without_asking(self):
        code, out, _ = run(
            "Write it",
            [[T.appel_outil("ecrire", chemin="run-command/out.txt", contenu="x")], [{"content": "Written."}]],
            json_output=True,
            auto_writes=True,
        )
        self.assertEqual(code, run_task.DONE, out[-1])
        self.assertEqual((FOLDER / "out.txt").read_text(encoding="utf-8"), "x")
        self.assertNotIn("approval_request", [json.loads(line)["type"] for line in out])

    def test_an_engine_error_is_a_failure(self):
        code, out, _ = run("Hello", [[{"error": "model requires more system memory"}]] * 3, json_output=True)
        self.assertEqual(code, run_task.FAILED)
        self.assertTrue(json.loads(out[-1])["errors"])

    def test_lutin_unreachable(self):
        code, out, _ = run("Hello", [], address="http://127.0.0.1:9", json_output=True)
        self.assertEqual(code, run_task.UNAVAILABLE)
        self.assertEqual(json.loads(out[-1])["exit_code"], run_task.UNAVAILABLE)

    def test_without_json_the_answer_is_printed_for_a_person(self):
        code, out, _ = run("Hello", [[{"content": "Hi there."}]], json_output=False)
        self.assertEqual(code, run_task.DONE)
        self.assertIn("Hi there.", "".join(out))
        for line in out:
            self.assertFalse(line.startswith("{"), "no JSON for a person")


class Command(unittest.TestCase):
    def setUp(self):
        # `lutin` reads the configuration of the installation it finds and leaves its path in LUTIN_CONFIG: without this,
        # it was the real one of the machine, and the tests that followed wrote in the person's own work folder
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        env = mock.patch.dict(os.environ, {"LUTIN_HOME": home.name})
        env.start()
        self.addCleanup(env.stop)

    def test_the_command_line_reaches_the_run(self):
        seen = {}

        def fake_run(c, task, **options):
            seen.update(options, task=task)
            options["out"]("{}")
            return run_task.REFUSED

        stdout = io.StringIO()
        with (
            mock.patch("lutin.cli.server_commands.ready_client", lambda: object()),
            mock.patch.object(run_task, "run", fake_run),
            redirect_stdout(stdout),
            redirect_stderr(io.StringIO()),
        ):
            code = cli.main(["run", "Fix", "the", "tests", "--json", "--auto-writes", "--mode", "technical"])
        self.assertEqual(code, run_task.REFUSED, "the exit code is the run's")
        self.assertEqual(
            (seen["task"], seen["json_output"], seen["auto_writes"], seen["auto_commands"], seen["mode"]),
            ("Fix the tests", True, True, False, "technical"),
        )
        self.assertEqual(stdout.getvalue(), "{}\n")

    def test_lutin_not_running(self):
        with (
            mock.patch("lutin.cli.server_commands.ready_client", lambda: None),
            redirect_stdout(io.StringIO()),
            redirect_stderr(io.StringIO()),
        ):
            self.assertEqual(cli.main(["run", "x"]), run_task.UNAVAILABLE)


if __name__ == "__main__":
    unittest.main()
