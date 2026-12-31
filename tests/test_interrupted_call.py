"""A tool call cut by a killed process is never run again (V2 F-6, ADR 0027 item 5b, phase 1 exit).

The turn runs in its own process on a scripted engine (tests/fixtures/crash_turn.py); its command leaves a mark, then
waits; the test kills the process during the command. The call must be in the stored conversation (written before
the tool ran), the next turn must give it a synthetic « interrupted » result that the model reads, and the command
must not have run a second time.
"""

import json
import os
import signal
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

import context  # noqa: F401

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "crash_turn.py"


def kill_tree(process):
    if os.name == "nt":
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(process.pid)], capture_output=True, timeout=30)
    else:
        try:
            os.killpg(os.getpgid(process.pid), signal.SIGKILL)
        except OSError:
            process.kill()
    process.wait(30)


def stored_messages(home, conversation):
    """The messages as they are on the disk. Windows may still hold the files of a process that was just killed: the read is
    then refused for a moment (« disk I/O error »)."""
    db = home / "home" / "donnees" / "lutin.db"
    deadline = time.monotonic() + 10
    while True:
        con = sqlite3.connect(f"file:{db.as_posix()}?mode=ro", uri=True, timeout=15)
        try:
            rows = con.execute(
                "SELECT body FROM messages WHERE conversation = ? ORDER BY position", (conversation,)
            ).fetchall()
            return [json.loads(body) for (body,) in rows]
        except sqlite3.OperationalError:
            if time.monotonic() > deadline:
                raise
        finally:
            con.close()
        time.sleep(0.2)


class KilledMidCall(unittest.TestCase):
    def setUp(self):
        self.home = Path(tempfile.mkdtemp(prefix="lutin-crash-"))
        self.marker = self.home / "runs.txt"

    def start(self, script, conversation=None):
        path = self.home / f"script-{time.monotonic_ns()}.json"
        path.write_bytes(json.dumps(script).encode())
        args = [sys.executable, "-B", str(FIXTURE), str(self.home), str(path)] + (
            [conversation] if conversation else []
        )
        return subprocess.Popen(
            args,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            env=dict(os.environ, PYTHONIOENCODING="utf-8"),
            **({} if os.name == "nt" else {"start_new_session": True}),
        )

    def test_a_call_cut_by_a_killed_process_is_answered_interrupted_and_never_run_again(self):
        mark = str(self.marker).replace("\\", "/")
        command = f"\"{sys.executable}\" -c \"import time; open('{mark}', 'a').write('x'); time.sleep(20)\""
        first = self.start([{"tool": "executer", "args": {"commande": command}}, {"text": "Done."}])
        try:
            line = first.stdout.readline().split()
            self.assertEqual(line[0], "conversation", line or first.stderr.read())
            conversation = line[1]
            deadline = time.monotonic() + 60
            while not self.marker.exists() and time.monotonic() < deadline:
                time.sleep(0.1)
            self.assertTrue(self.marker.exists(), "the command started")
        finally:
            kill_tree(first)
            first.stdout.close()
            first.stderr.close()

        messages = stored_messages(self.home, conversation)
        calls = [m for m in messages if m.get("role") == "assistant" and m.get("tool_calls")]
        self.assertEqual(len(calls), 1, "the call was written before the tool ran (otherwise the crash loses it)")
        self.assertEqual(calls[0]["tool_calls"][0]["function"]["name"], "executer")
        self.assertFalse(any(m.get("role") == "tool" for m in messages), "the tool never answered")

        second = self.start([{"text": "I check the state before doing anything again."}], conversation)
        out, err = second.communicate(timeout=120)
        self.assertEqual(second.returncode, 0, err[-1500:])
        requests = json.loads(next(line for line in out.splitlines() if line.startswith("requests ")).split(" ", 1)[1])
        sent = requests[0]["messages"]
        interrupted = [m for m in sent if m.get("role") == "tool"]
        self.assertEqual(len(interrupted), 1, "the model reads one result for the cut call")
        self.assertIn("Interrompu", interrupted[0]["content"])
        self.assertIn("vérifie", interrupted[0]["content"], "the model is told the action may have happened")
        self.assertEqual(self.marker.read_text(), "x", "the command did not run a second time")
        stored = stored_messages(self.home, conversation)
        self.assertTrue(
            any(m.get("role") == "tool" and "Interrompu" in m.get("content", "") for m in stored),
            "the synthetic result is kept in the conversation",
        )


if __name__ == "__main__":
    unittest.main()
