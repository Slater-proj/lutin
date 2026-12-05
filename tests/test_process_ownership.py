"""Worker isolation and process ownership (V2 SECURITY-011, EXECUTION-005, ADR 0033).

A command the model runs, a followed job and an MCP server inherit nothing of Lutin's environment but what a program
needs (`child_env`), and stopping one of them stops its own process tree and nothing else: a process it did not start
keeps running, Lutin's own process group is never the target. The processes are real (Python itself, no installed
program); the group rule of POSIX is also checked on a mocked `os`, so it is read on Windows too.
"""

import json
import os
import subprocess
import sys
import tempfile
import textwrap
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

import context  # noqa: F401

_TEMP = Path(tempfile.mkdtemp(prefix="lutin-ownership-"))
for key, value in {
    "LUTIN_RACINE": str(_TEMP / "projet"),
    "LUTIN_DONNEES": str(_TEMP / "donnees"),
    "LUTIN_MEMOIRE": str(_TEMP / "memoire"),
    "LUTIN_CONFIG": str(_TEMP / "config.json"),
    "LUTIN_SANS_DEMARRAGE": "1",
    "LUTIN_SANS_GARDE": "1",
}.items():
    os.environ.setdefault(key, value)
for _folder in ("projet", "donnees", "memoire"):
    (_TEMP / _folder).mkdir(exist_ok=True)

from lutin import child_env, followed_jobs, mcp  # noqa: E402
from lutin.tools import process  # noqa: E402

PY = sys.executable

# Built at run time: the CI's secret scan must not find a key shape written in the repository.
PLANTED = {
    "LUTIN_PLANTED_TOKEN": "planted-" + "1" * 12,
    "GITHUB_TOKEN": "ghp_" + "0" * 36,
    "SERVICE_API_KEY": "planted",
    "DB_PASSWORD": "planted",
    "CLOUD_CREDENTIALS": "planted",
    "SESSION_SECRET": "planted",
}

# A parent that starts a child; both write a heartbeat (their pid and a counter) every tenth of a second.
FAMILY = textwrap.dedent(
    """
    import os, subprocess, sys, time
    folder = sys.argv[1]
    if len(sys.argv) == 2:
        subprocess.Popen([sys.executable, __file__, folder, "child"])
    name = "child" if len(sys.argv) > 2 else "parent"
    for i in range(600):
        with open(os.path.join(folder, name), "w") as f:
            f.write(f"{os.getpid()} {i}")
        time.sleep(0.1)
    """
)

DUMP = "import json, os, sys; json.dump(dict(os.environ), open(sys.argv[1], 'w', encoding='utf-8'))"


def wait_until(condition, timeout=20):
    end = time.time() + timeout
    while time.time() < end:
        if condition():
            return True
        time.sleep(0.1)
    return False


def beats(path):
    """The counter of a heartbeat file, or None while it is not written."""
    try:
        return int(path.read_text(encoding="utf-8").split()[1])
    except (OSError, IndexError, ValueError):
        return None


def still_beating(path, wait=1.0):
    before = beats(path)
    time.sleep(wait)
    return beats(path) != before


def upper(env):
    return {k.upper(): v for k, v in env.items()} if os.name == "nt" else dict(env)


class Family(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp(prefix="family-", dir=_TEMP))
        self.script = self.folder / "family.py"
        self.script.write_bytes(FAMILY.encode())
        bystander_folder = self.folder / "bystander"
        bystander_folder.mkdir()
        self.bystander_beat = bystander_folder / "child"  # started alone: it starts nothing
        # started by the test, not by the job: it lives in the test's own process group
        self.bystander = subprocess.Popen([PY, str(self.script), str(bystander_folder), "alone"])
        self.addCleanup(self._kill_bystander)
        self.assertTrue(wait_until(lambda: beats(self.bystander_beat) is not None))

    def _kill_bystander(self):
        self.bystander.kill()
        self.bystander.wait(10)

    def assert_family_stopped_bystander_alive(self):
        for name in ("parent", "child"):
            self.assertFalse(still_beating(self.folder / name), f"the job's {name} is stopped")
        self.assertIsNone(self.bystander.poll(), "a process the job did not start keeps running")
        self.assertTrue(still_beating(self.bystander_beat), "and it keeps working")


class CommandStop(Family):
    """`start_process`, the command tool's start: a stop kills the command and what it started, nothing else."""

    def test_a_stop_kills_the_command_tree_only(self):
        stop = threading.Event()
        result = {}

        def run():
            result["value"] = process.start_process([PY, str(self.script), str(self.folder)], False, None, stop=stop)

        worker = threading.Thread(target=run)
        worker.start()
        self.assertTrue(wait_until(lambda: beats(self.folder / "child") is not None), "the child started")
        stop.set()
        worker.join(30)
        self.assertFalse(worker.is_alive())
        self.assertEqual(result["value"][2], "stop")
        self.assert_family_stopped_bystander_alive()

    def test_a_timeout_kills_the_command_tree_only(self):
        start = time.time()
        code, _output, reason = process.start_process([PY, str(self.script), str(self.folder)], False, None, timeout=3)
        self.assertEqual((code, reason), (None, "delai"))
        self.assertLess(time.time() - start, 30)
        self.assert_family_stopped_bystander_alive()


class JobCancel(Family):
    """A followed job: cancelling it kills the tree it recorded, nothing else."""

    def tearDown(self):
        followed_jobs.stop_all()

    def test_cancel_kills_the_recorded_tree_only(self):
        state = followed_jobs.start([PY, str(self.script), str(self.folder)], False, None, conversation="c1")
        self.assertTrue(wait_until(lambda: beats(self.folder / "child") is not None), "the child started")
        followed_jobs.cancel(state["id"], conversation="c1")
        self.assert_family_stopped_bystander_alive()


class PosixGroups(unittest.TestCase):
    """On POSIX, `kill_tree` signals a whole group only when the process leads a group that is not Lutin's own: a pid
    that joined Lutin's group (or someone else's) is killed alone, so a stop never reaches Lutin or a stranger."""

    def kill(self, pid, group_of_pid, own_group=100):
        calls = []
        with (
            mock.patch.object(process.os, "getpgid", side_effect=lambda p: group_of_pid, create=True),
            mock.patch.object(process.os, "getpgrp", side_effect=lambda: own_group, create=True),
            mock.patch.object(process.os, "killpg", side_effect=lambda g, s: calls.append(("group", g)), create=True),
            mock.patch.object(process.os, "kill", side_effect=lambda p, s: calls.append(("pid", p))),
        ):
            process.kill_posix_tree(pid)
        return calls

    def test_a_group_leader_is_killed_with_its_group(self):
        self.assertEqual(self.kill(4242, group_of_pid=4242), [("group", 4242)])

    def test_a_process_in_lutins_group_is_killed_alone(self):
        self.assertEqual(self.kill(4242, group_of_pid=100), [("pid", 4242)])
        # the leader of Lutin's own group (the shell that started it): never its group, which holds Lutin
        self.assertEqual(self.kill(4242, group_of_pid=4242, own_group=4242), [("pid", 4242)])

    def test_a_process_in_another_group_is_killed_alone(self):
        self.assertEqual(self.kill(4242, group_of_pid=777), [("pid", 4242)])

    def test_lutin_itself_is_never_a_target(self):
        self.assertEqual(self.kill(os.getpid(), group_of_pid=os.getpid(), own_group=os.getpid()), [])
        self.assertEqual(self.kill(0, group_of_pid=0), [])


class JobEnvironment(unittest.TestCase):
    """A followed job, like a command, gets the minimal environment: no Lutin variable, no secret."""

    def tearDown(self):
        followed_jobs.stop_all()

    def test_a_job_inherits_no_secret(self):
        out = _TEMP / "job-env.json"
        out.unlink(missing_ok=True)
        with mock.patch.dict(os.environ, PLANTED):
            state = followed_jobs.start([PY, "-c", DUMP, str(out)], False, None, conversation="c1")
        self.assertTrue(wait_until(lambda: followed_jobs.status(state["id"])["ended"] is not None))
        received = upper(json.loads(out.read_text(encoding="utf-8")))
        for name in PLANTED:
            self.assertFalse(name in received, f"{name} reached the job")
        self.assertIn("PATH", received)


class SecretShapedSettings(unittest.TestCase):
    """A package-manager setting is passed for its mirror or cache folder, never when its value has a key's shape."""

    def test_a_setting_holding_a_key_is_dropped(self):
        parent = {
            "PATH": "/usr/bin",
            "NPM_CONFIG_REGISTRY": "https://registry.local/",
            "NPM_CONFIG_EXTRA": "ghp_" + "a1" * 18,
            "PIP_EXTRA": "sk-" + "b2" * 12,
        }
        env = child_env.minimal(parent=parent, windows=False)
        self.assertEqual(sorted(env), ["NPM_CONFIG_REGISTRY", "PATH"])


MCP_SERVER = textwrap.dedent(
    """
    import json, os, sys
    with open(os.environ["DUMP_TO"], "w", encoding="utf-8") as f:
        json.dump(dict(os.environ), f)
    for line in sys.stdin:
        message = json.loads(line)
        if "id" not in message:
            continue
        if message.get("method") == "initialize":
            result = {"protocolVersion": message["params"]["protocolVersion"], "capabilities": {"tools": {}},
                      "serverInfo": {"name": "env-dump", "version": "1"}}
        elif message.get("method") == "tools/list":
            result = {"tools": []}
        else:
            result = {}
        sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": message["id"], "result": result}) + "\\n")
        sys.stdout.flush()
    """
)


class McpServers(unittest.TestCase):
    """An MCP server gets only the variables its configuration names; closing one server leaves the others running."""

    def setUp(self):
        mcp.write({"serveurs": {}})
        self.addCleanup(mcp.close)
        self.script = _TEMP / "mcp_server.py"
        self.script.write_bytes(MCP_SERVER.encode())

    def start(self, name, env=None):
        out = _TEMP / f"mcp-{name}.json"
        out.unlink(missing_ok=True)
        ident = mcp.add(name, [PY, str(self.script)], env={"DUMP_TO": str(out), **(env or {})})
        with mock.patch.dict(os.environ, PLANTED):
            mcp.refresh(ident)
        return ident, upper(json.loads(out.read_text(encoding="utf-8")))

    def test_a_server_gets_only_its_own_variables(self):
        _ident, received = self.start("Alpha", {"ALPHA_TOKEN": "given"})
        for name in PLANTED:
            self.assertFalse(name in received, f"{name} reached the server")
        self.assertEqual(received.get("ALPHA_TOKEN"), "given")
        _ident, other = self.start("Beta")
        self.assertNotIn("ALPHA_TOKEN", other, "a server never receives another server's variables")

    def test_closing_one_server_leaves_the_other_running(self):
        alpha, _ = self.start("Alpha")
        beta, _ = self.start("Beta")
        alpha_proc = mcp.connection(alpha).proc
        beta_proc = mcp.connection(beta).proc
        mcp.close(alpha)
        self.assertTrue(wait_until(lambda: alpha_proc.poll() is not None), "the closed server stopped")
        self.assertIsNone(beta_proc.poll(), "the other server keeps running")


if __name__ == "__main__":
    unittest.main()
