"""Followed jobs (V2 X-3, RUNTIME-013, EXECUTION-005): a long command runs in the background after the same decision
and approval as any command; the turn goes on; its state and the end of its output are read; cancelling stops its own
process tree and nothing else; a job past its timeout stops; a conversation cannot cancel another's job."""

import os
import shlex
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

import context  # noqa: F401

_TEMP = Path(tempfile.mkdtemp(prefix="lutin-jobs-"))
for key, value in {
    "LUTIN_RACINE": str(_TEMP / "projet"),
    "LUTIN_DONNEES": str(_TEMP / "donnees"),
    "LUTIN_MEMOIRE": str(_TEMP / "memoire"),
    "LUTIN_SANS_DEMARRAGE": "1",
    "LUTIN_SANS_GARDE": "1",
}.items():
    os.environ.setdefault(key, value)
(_TEMP / "projet").mkdir(exist_ok=True)

from lutin import core as _m  # noqa: E402
from lutin import change_review, followed_jobs  # noqa: E402

PY = sys.executable


def slow_command(seconds=60):
    """A command that prints a line every tenth of a second for `seconds`, on one line (cmd stops at a line break)."""
    code = f"import time; [(print('line', i, flush=True), time.sleep(0.1)) for i in range({seconds * 10})]"
    return [PY, "-c", code]


def shell_line(argv):
    """The command line a shell runs as `argv`: cmd on Windows, sh elsewhere (shlex quotes the code's own quotes)."""
    return subprocess.list2cmdline(argv) if os.name == "nt" else shlex.join(argv)


def wait_until(condition, timeout=20):
    end = time.time() + timeout
    while time.time() < end:
        if condition():
            return True
        time.sleep(0.1)
    return False


class Jobs(unittest.TestCase):
    def tearDown(self):
        followed_jobs.stop_all()

    def test_a_job_runs_in_the_background_and_its_output_is_read(self):
        began = time.time()
        state = followed_jobs.start(slow_command(60), False, str(_TEMP / "projet"), conversation="c1")
        self.assertLess(time.time() - began, 5, "start does not wait for the command")
        self.assertTrue(state["id"].startswith("j-"))
        self.assertTrue(wait_until(lambda: "line 3" in followed_jobs.tail(state["id"])))
        status = followed_jobs.status(state["id"])
        self.assertTrue(status["running"])
        self.assertIsNone(status["exit"])

    def test_a_finished_job_says_its_exit_code(self):
        state = followed_jobs.start([PY, "-c", "print('done'); raise SystemExit(3)"], False, None)
        self.assertTrue(wait_until(lambda: followed_jobs.status(state["id"])["ended"] is not None))
        status = followed_jobs.status(state["id"])
        self.assertEqual((status["exit"], status["running"], status["reason"]), (3, False, None))
        self.assertIn("done", followed_jobs.tail(state["id"]))

    def test_cancel_stops_its_own_tree_and_nothing_else(self):
        bystander = subprocess.Popen(slow_command(60), stdout=subprocess.DEVNULL)
        self.addCleanup(bystander.kill)
        state = followed_jobs.start(slow_command(60), False, None, conversation="c1")
        self.assertTrue(wait_until(lambda: "line 1" in followed_jobs.tail(state["id"])))
        with self.assertRaises(followed_jobs.JobError):
            followed_jobs.cancel(state["id"], conversation="another")
        self.assertTrue(followed_jobs.status(state["id"])["running"], "another conversation cannot stop it")
        status = followed_jobs.cancel(state["id"], conversation="c1")
        self.assertEqual((status["running"], status["reason"]), (False, "cancelled"))
        log = followed_jobs.folder() / f"{state['id']}.log"
        size = log.stat().st_size
        time.sleep(1.5)
        self.assertEqual(log.stat().st_size, size, "the job's process was really stopped: its output no longer grows")
        self.assertIsNone(bystander.poll(), "a process the job did not start keeps running")

    def test_a_job_past_its_timeout_is_stopped(self):
        state = followed_jobs.start(slow_command(60), False, None, timeout=1)
        self.assertTrue(wait_until(lambda: followed_jobs.status(state["id"])["ended"] is not None, 15))
        self.assertEqual(followed_jobs.status(state["id"])["reason"], "timeout")

    def test_a_limit_on_running_jobs_and_unknown_ids(self):
        for _ in range(followed_jobs.MAX_RUNNING):
            followed_jobs.start(slow_command(60), False, None)
        with self.assertRaises(followed_jobs.JobError):
            followed_jobs.start(slow_command(60), False, None)
        # a state file outside the jobs folder, reachable by a path that climbs out of it
        (followed_jobs.folder() / "j-").mkdir(parents=True, exist_ok=True)
        outside = followed_jobs.folder().parent / "x.json"
        outside.write_bytes(b'{"id": "j-x", "started": 0, "ended": 1, "exit": 0}')
        self.addCleanup(outside.unlink)
        for bad in ("../x", "j-../x", "j-/../../x", "x", "j-" + "a" * 40):
            with self.assertRaises(followed_jobs.JobError):
                followed_jobs.status(bad)

    def test_stopping_lutin_stops_the_jobs(self):
        state = followed_jobs.start(slow_command(60), False, None)
        followed_jobs.stop_all()
        status = followed_jobs.status(state["id"])
        self.assertEqual((status["running"], status["reason"]), (False, "lutin_stopped"))


class FromTheModel(unittest.TestCase):
    """The tools: `executer` with `suivre`, then `commande_suivie`."""

    def tearDown(self):
        followed_jobs.stop_all()

    def ctx(self, agreed=True, conv="conv-1"):
        self.asked = []
        return {
            "accord": lambda title, detail, diff, auto=False: (self.asked.append(detail), agreed)[1],
            "conv": {"id": conv, "messages": []},
            "stop": threading.Event(),
        }

    def command(self):
        return shell_line(slow_command(60))

    def test_a_followed_command_asks_first_then_the_turn_goes_on(self):
        ctx = self.ctx()
        began = time.time()
        answer = change_review._call_tool("executer", {"commande": self.command(), "suivre": True}, ctx)
        self.assertLess(time.time() - began, 5)
        self.assertEqual(len(self.asked), 1, "the same approval as any command")
        job = answer.split("tâche suivie ")[1].split(" ")[0]
        self.assertTrue(wait_until(lambda: "line 2" in followed_jobs.tail(job)))
        state = change_review._call_tool("commande_suivie", {"id": job, "action": "etat"}, ctx)
        self.assertIn("line", state)
        self.assertIn("en cours", state)
        stopped = change_review._call_tool("commande_suivie", {"id": job, "action": "annuler"}, ctx)
        self.assertIn("annulée", stopped)

    def test_a_refused_command_starts_no_job(self):
        before = len(followed_jobs.listing())
        answer = change_review._call_tool("executer", {"commande": self.command(), "suivre": True}, self.ctx(False))
        self.assertIn("Refusé", answer)
        self.assertEqual(len(followed_jobs.listing()), before)

    def test_another_conversation_cannot_read_or_cancel_the_job(self):
        answer = change_review._call_tool("executer", {"commande": self.command(), "suivre": True}, self.ctx())
        job = answer.split("tâche suivie ")[1].split(" ")[0]
        for action in ("etat", "annuler"):
            with self.assertRaises(_m.ToolError):
                change_review._call_tool("commande_suivie", {"id": job, "action": action}, self.ctx(conv="other"))
        self.assertTrue(followed_jobs.status(job)["running"])

    def test_without_commande_suivie_the_command_is_waited_for(self):
        """A tiny window (ADR 0018) leaves commande_suivie out: executer loses `suivre`, and a `suivre` sent anyway
        starts no job the model could not read back."""
        from lutin import tool_table

        for num_ctx, followed in ((tool_table.TINY_WINDOW, False), (16384, True)):
            tools = {t["function"]["name"]: t for t in _m.mode_tools(dict(_m.settings(), num_ctx=num_ctx))}
            self.assertEqual("commande_suivie" in tools, followed, num_ctx)
            self.assertEqual("suivre" in tools["executer"]["function"]["parameters"]["properties"], followed, num_ctx)
        whole = next(t for t in _m.TOOLS if t["function"]["name"] == "executer")
        self.assertIn("suivre", whole["function"]["parameters"]["properties"], "the shared definition stays whole")
        ctx = dict(self.ctx(), outils_autorises={"executer", "lire"})
        before = len(followed_jobs.listing())
        quick = [PY, "-c", "print('wai' + 'ted')"]
        command = shell_line(quick)
        answer = change_review._call_tool("executer", {"commande": command, "suivre": True}, ctx)
        self.assertIn("waited", answer)
        self.assertEqual(len(followed_jobs.listing()), before)


if __name__ == "__main__":
    unittest.main()
