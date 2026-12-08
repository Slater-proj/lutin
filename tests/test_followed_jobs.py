"""Followed jobs (V2 X-3, RUNTIME-013, EXECUTION-005): a long command runs in the background after the same decision
and approval as any command; the turn goes on; its state and the end of its output are read; cancelling stops its own
process tree and nothing else; a job past its timeout stops; a conversation cannot cancel another's job; a job survives a
restart of Lutin (it is recorded, marked lost when its process is gone, re-attached only when its process is verifiably the same)."""

import os
import shlex
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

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

    def test_the_stop_reason_is_written_before_the_job_is_killed(self):
        # the watcher sees the process end as soon as it is killed and writes the state itself: the reason must already
        # be in the state, or the job reads as ended for no reason (seen on a loaded machine)
        state = followed_jobs.start(slow_command(60), False, None)
        seen, kill = [], followed_jobs._kill

        def recording_kill(process):
            seen.append(followed_jobs.read(state["id"]).get("reason"))
            kill(process)

        with mock.patch.object(followed_jobs, "_kill", recording_kill):
            followed_jobs.stop_all()
        self.assertEqual(seen, ["lutin_stopped"])


class Restart(unittest.TestCase):
    """X-3: a followed job survives a restart of Lutin. What a job needs is recorded; at start a job whose process is gone is
    marked `lost` (its log stays readable), one whose process still runs and is verifiably the same (its start time matches) is
    re-attached for status, tail and cancel, and no process that is not verifiably the job's is ever adopted or killed
    (SECURITY-011). A real process stands for the one an earlier Lutin started: the state file is written as it would have been."""

    def setUp(self):
        from lutin.tools import process

        self.process = process
        if process.start_token(os.getpid()) is None:
            self.skipTest("this system gives no way to tell one process from another that reuses its id")
        self.addCleanup(followed_jobs.stop_all)
        self.addCleanup(self.forget)

    def forget(self):
        with followed_jobs.LOCK:
            followed_jobs.ADOPTED.clear()

    def orphan(self, code, timeout=3600, started=None, token=True):
        """A real process that an earlier Lutin started: its output goes to the job's log, its state file is written."""
        ident = "j-" + os.urandom(4).hex()
        followed_jobs.folder().mkdir(parents=True, exist_ok=True)
        log_path = followed_jobs.folder() / f"{ident}.log"
        with open(log_path, "wb") as log:
            process = subprocess.Popen([PY, "-c", code], stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL)
        self.addCleanup(self.stop, process)
        wait_until(lambda: self.process.start_token(process.pid) is not None or process.poll() is not None)
        state = {
            "id": ident,
            "command": "python -c ...",
            "folder": str(_TEMP / "projet"),
            "conversation": "c1",
            "pid": process.pid,
            "started": time.time() if started is None else started,
            "ended": None,
            "exit": None,
            "reason": None,
            "timeout": timeout,
            "log": str(log_path),
            "token": self.process.start_token(process.pid) if token is True else token,
        }
        followed_jobs._write(state)
        return ident, process

    @staticmethod
    def stop(process):
        if process.poll() is None:
            process.kill()
        process.wait(10)

    LOOP = "import time; [(print('line', i, flush=True), time.sleep(0.1)) for i in range(600)]"

    def test_a_started_job_records_what_a_restart_needs(self):
        state = followed_jobs.start(slow_command(60), False, str(_TEMP / "projet"), conversation="c1")
        stored = followed_jobs.read(state["id"])
        self.assertEqual(stored["log"], str(followed_jobs.folder() / f"{state['id']}.log"))
        self.assertEqual(stored["token"], self.process.start_token(state["pid"]), "the identity of the process")
        self.assertTrue(stored["token"])
        for field in ("id", "command", "folder", "conversation", "pid", "started"):
            self.assertTrue(stored[field], field)

    def test_the_start_token_tells_two_processes_apart_and_a_dead_one_has_none(self):
        child = subprocess.Popen([PY, "-c", "import time; time.sleep(60)"])
        self.addCleanup(self.stop, child)
        mine, theirs = self.process.start_token(os.getpid()), None
        self.assertTrue(wait_until(lambda: self.process.start_token(child.pid) is not None))
        theirs = self.process.start_token(child.pid)
        self.assertNotEqual(mine, theirs)
        self.assertEqual(self.process.start_token(child.pid), theirs, "stable for a process")
        child.kill()
        child.wait(10)
        self.assertIsNone(self.process.start_token(child.pid))
        for bad in (0, -1, None, "x"):
            self.assertIsNone(self.process.start_token(bad))

    def test_a_job_whose_process_is_gone_is_marked_lost_and_its_log_stays_readable(self):
        ident, process = self.orphan("print('it ran')")
        process.wait(10)
        followed_jobs.recover()
        status = followed_jobs.status(ident)
        self.assertEqual((status["running"], status["reason"], status["exit"]), (False, "lost", None))
        self.assertIsNotNone(followed_jobs.read(ident)["ended"], "written down: the next start does not look again")
        self.assertIn("it ran", followed_jobs.tail(ident))
        before = followed_jobs.read(ident)
        followed_jobs.recover()
        self.assertEqual(followed_jobs.read(ident), before)

    def test_a_running_job_with_the_same_process_is_reattached_for_status_tail_and_cancel(self):
        ident, process = self.orphan(self.LOOP)
        self.assertTrue(wait_until(lambda: "line 2" in followed_jobs.tail(ident)))
        followed_jobs.recover()
        self.assertIn(ident, followed_jobs.ADOPTED)
        status = followed_jobs.status(ident)
        self.assertTrue(status["running"])
        self.assertIn("line", followed_jobs.tail(ident))
        self.assertEqual([j["id"] for j in followed_jobs.listing("c1") if j["id"] == ident], [ident])
        with self.assertRaises(followed_jobs.JobError):
            followed_jobs.cancel(ident, conversation="another")
        self.assertIsNone(process.poll(), "another conversation cannot stop it")
        stopped = followed_jobs.cancel(ident, conversation="c1")
        self.assertEqual((stopped["running"], stopped["reason"]), (False, "cancelled"))
        self.assertTrue(wait_until(lambda: process.poll() is not None), "its process was really stopped")
        self.assertNotIn(ident, followed_jobs.ADOPTED)

    def test_the_model_reads_and_cancels_a_reattached_job_with_its_tool(self):
        ident, process = self.orphan(self.LOOP)
        self.assertTrue(wait_until(lambda: "line 1" in followed_jobs.tail(ident)))
        followed_jobs.recover()
        ctx = {"conv": {"id": "c1", "messages": []}, "stop": threading.Event()}
        state = change_review._call_tool("commande_suivie", {"id": ident, "action": "etat"}, ctx)
        self.assertIn("en cours", state)
        self.assertIn("line", state)
        self.assertIn("annulée", change_review._call_tool("commande_suivie", {"id": ident, "action": "annuler"}, ctx))
        self.assertTrue(wait_until(lambda: process.poll() is not None))

    def test_a_process_that_is_not_verifiably_the_jobs_is_never_adopted_nor_killed(self):
        other = self.process.start_token(os.getpid())
        cases = {
            "another process behind the same id": other,
            "no identity recorded (an older record)": None,
            "an identity that is not text": 12345,
        }
        for name, token in cases.items():
            with self.subTest(name):
                ident, process = self.orphan(self.LOOP, token=token)
                followed_jobs.recover()
                status = followed_jobs.status(ident)
                self.assertEqual((status["running"], status["reason"]), (False, "lost"), name)
                self.assertNotIn(ident, followed_jobs.ADOPTED)
                followed_jobs.cancel(ident)
                followed_jobs.stop_all()
                self.assertIsNone(process.poll(), name + ": the process is left alone")

    def test_an_id_that_is_reused_after_the_job_was_adopted_is_not_killed(self):
        ident, process = self.orphan(self.LOOP)
        followed_jobs.recover()
        self.assertIn(ident, followed_jobs.ADOPTED)
        with followed_jobs.LOCK:
            followed_jobs.ADOPTED[ident] = "the process that was adopted is gone; another one has this id now"
        self.assertFalse(followed_jobs.status(ident)["running"], "the process behind the id is not the job's any more")
        status = followed_jobs.cancel(ident)
        self.assertFalse(status["running"])
        self.assertIsNone(process.poll(), "cancel checks again before it kills, and kills nothing it cannot verify")

    def test_stopping_lutin_does_not_kill_an_id_that_is_no_longer_the_jobs(self):
        ident, process = self.orphan(self.LOOP)
        followed_jobs.recover()
        with followed_jobs.LOCK:
            followed_jobs.ADOPTED[ident] = "another process has this id now"
        followed_jobs.stop_all()
        self.assertIsNone(process.poll(), "stop_all reads the start time again before it kills")
        self.assertEqual(followed_jobs.status(ident)["reason"], "lutin_stopped")

    def test_a_reattached_job_that_ends_while_nobody_looks_is_told_so_without_an_exit_code(self):
        ident, _process = self.orphan(
            "import time; print('start', flush=True); time.sleep(1.5); print('end', flush=True)"
        )
        self.assertTrue(wait_until(lambda: "start" in followed_jobs.tail(ident)))
        followed_jobs.recover()
        self.assertTrue(followed_jobs.status(ident)["running"])
        self.assertTrue(wait_until(lambda: followed_jobs.status(ident)["ended"] is not None, 20))
        status = followed_jobs.status(ident)
        self.assertEqual((status["running"], status["exit"], status["reason"]), (False, None, "lost"))
        self.assertTrue(status["adopted"])
        self.assertIn("end", followed_jobs.tail(ident))
        ctx = {"conv": {"id": "c1", "messages": []}, "stop": threading.Event()}
        said = change_review._call_tool("commande_suivie", {"id": ident, "action": "etat"}, ctx)
        self.assertIn("ne la suivait plus", said)
        self.assertIn("inconnu", said, "no invented exit code")
        self.assertNotIn("code de sortie None", said)

    def test_a_reattached_job_keeps_its_timeout(self):
        ident, process = self.orphan(self.LOOP, timeout=5, started=time.time() - 100)
        followed_jobs.recover()
        self.assertTrue(wait_until(lambda: followed_jobs.status(ident)["ended"] is not None, 20))
        self.assertEqual(followed_jobs.status(ident)["reason"], "timeout")
        self.assertTrue(wait_until(lambda: process.poll() is not None), "stopped, as a job of this Lutin is")

    def test_stopping_lutin_stops_a_reattached_job_and_nothing_else(self):
        ident, process = self.orphan(self.LOOP)
        bystander = subprocess.Popen([PY, "-c", "import time; time.sleep(60)"])
        self.addCleanup(self.stop, bystander)
        followed_jobs.recover()
        followed_jobs.stop_all()
        self.assertEqual(followed_jobs.status(ident)["reason"], "lutin_stopped")
        self.assertTrue(wait_until(lambda: process.poll() is not None))
        self.assertIsNone(bystander.poll())

    def test_the_start_up_leaves_the_jobs_of_this_process_and_the_ended_ones_alone(self):
        mine = followed_jobs.start(slow_command(60), False, None)
        finished = followed_jobs.start([PY, "-c", "print('done')"], False, None)
        self.assertTrue(wait_until(lambda: followed_jobs.status(finished["id"])["ended"] is not None))
        before = followed_jobs.read(finished["id"])
        followed_jobs.recover()
        self.assertNotIn(mine["id"], followed_jobs.ADOPTED)
        self.assertTrue(followed_jobs.status(mine["id"])["running"])
        self.assertEqual(followed_jobs.read(finished["id"]), before)

    def test_a_state_file_that_cannot_be_read_does_not_stop_the_start_up(self):
        followed_jobs.folder().mkdir(parents=True, exist_ok=True)
        (followed_jobs.folder() / "j-bad0.json").write_bytes(b"{not json")
        (followed_jobs.folder() / "j-bad1.json").write_bytes(b'{"id": "j-bad1", "pid": "x", "started": 1}')
        followed_jobs.recover()
        self.assertEqual(followed_jobs.status("j-bad1")["reason"], "lost")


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


class StateFile(unittest.TestCase):
    def test_a_reader_never_sees_a_state_half_written(self):
        """The watcher rewrites the state while the page reads it: a read gets the old state or the new one, never an
        empty or cut file (a status read once failed with a JSON error in the middle of a write)."""
        state = {"id": "j-0123456789", "state": "running", "tail": "x" * 20000}
        followed_jobs._write(state)
        self.addCleanup(lambda: followed_jobs._state_path(state["id"]).unlink(missing_ok=True))
        stop = threading.Event()
        errors = []

        def writer():
            n = 0
            while not stop.is_set():
                n += 1
                followed_jobs._write(dict(state, n=n))

        thread = threading.Thread(target=writer, daemon=True)
        thread.start()
        try:
            deadline = time.monotonic() + 3
            while time.monotonic() < deadline and not errors:
                try:
                    self.assertEqual(followed_jobs.read(state["id"])["state"], "running")
                except ValueError as error:
                    errors.append(error)
        finally:
            stop.set()
            thread.join(10)
        self.assertEqual(errors, [])


if __name__ == "__main__":
    unittest.main()
