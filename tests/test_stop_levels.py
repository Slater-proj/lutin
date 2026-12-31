"""Stop at every level (V2 RUNTIME-004): a turn, a tool, a process, a followed job and a connector call stop on Stop or
on their time limit, and no process they started is left behind, children and grandchildren included.

Each test starts a real process tree: a Python program that starts a child, which starts a grandchild, each writing its
process id into a file and then sleeping for two minutes. The test stops the level it covers, then checks that every
process id written is gone. Hermetic: only the Python running the tests, in temporary folders.

Workers (team mode) do not exist yet: their level is not covered here.
"""

import json
import os
import subprocess
import sys
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import ClassVar
from unittest import mock

import test_engine as T  # the fake engine, its temporary folders and a server (its tests do not run here)

from lutin import change_review, failures, followed_jobs, mcp  # noqa: E402
from lutin import core as _m  # noqa: E402
from lutin.tools import process  # noqa: E402

A = T.A
PY = sys.executable
HERE = Path(__file__).resolve().parent
WORK = T.PROJET / "stop-levels"
WORK.mkdir(exist_ok=True)
TREE = WORK / "tree.py"
TREE.write_bytes(
    b"import os, subprocess, sys, time\n"
    b"pids, depth = sys.argv[1], int(sys.argv[2])\n"
    b"with open(pids, 'a', encoding='utf-8') as f:\n"
    b"    f.write(f'{os.getpid()}\\n')\n"
    b"if depth > 0:\n"
    b"    subprocess.Popen([sys.executable, __file__, pids, str(depth - 1)])\n"
    b"time.sleep(120)\n"
)


def alive(pid):
    """True while the process exists and has not ended (a zombie waiting for its parent counts as ended)."""
    if os.name == "nt":
        import ctypes

        kernel = ctypes.windll.kernel32
        handle = kernel.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return False
        try:
            code = ctypes.c_ulong()
            kernel.GetExitCodeProcess(handle, ctypes.byref(code))
            return code.value == 259  # STILL_ACTIVE
        finally:
            kernel.CloseHandle(handle)
    return alive_posix(pid)


def alive_posix(pid):
    if not signalled(pid):
        return False
    try:
        with open(f"/proc/{pid}/stat", encoding="utf-8", errors="replace") as stat:
            return stat.read().rsplit(")", 1)[1].split()[0] != "Z"
    except (OSError, IndexError):
        # no /proc here (macOS), or a zombie its parent waited for since the line above: only the system can tell which
        return signalled(pid)


def signalled(pid):
    """True when the process can be sent a signal: it exists, a zombie included."""
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def wait_until(condition, timeout=20):
    end = time.time() + timeout
    while time.time() < end:
        if condition():
            return True
        time.sleep(0.1)
    return False


def read_pids(path):
    try:
        return [int(line) for line in path.read_text(encoding="utf-8").split()]
    except (OSError, ValueError):
        return []


class Tree(unittest.TestCase):
    """A process tree per test, and the check that none of it is left."""

    count = 3  # the program, its child and its grandchild

    def setUp(self):
        self.pids_file = WORK / f"pids-{self.id().rsplit('.', 1)[-1]}.txt"
        self.pids_file.unlink(missing_ok=True)
        self.addCleanup(self._kill_leftovers)

    def _kill_leftovers(self):
        """A failed test must not leave its tree running."""
        for pid in read_pids(self.pids_file):
            if alive(pid):
                process.kill_tree(pid)

    def argv(self):
        return [PY, str(TREE), str(self.pids_file), str(self.count - 1)]

    def command(self):
        """The same tree as a command line for the `executer` tool."""
        return subprocess.list2cmdline(self.argv()) if os.name == "nt" else " ".join(f"'{a}'" for a in self.argv())

    def started(self):
        """Wait until the whole tree runs; its process ids."""
        self.assertTrue(
            wait_until(lambda: len(read_pids(self.pids_file)) >= self.count), "the tree did not start in time"
        )
        pids = read_pids(self.pids_file)
        self.assertTrue(all(alive(pid) for pid in pids), "the tree runs before the stop")
        return pids

    def assertGone(self, pids):
        wait_until(lambda: not any(alive(pid) for pid in pids), 15)
        self.assertEqual([pid for pid in pids if alive(pid)], [], "a process of the tree is left behind")


class Alive(unittest.TestCase):
    """The check itself: a zombie its new parent (init) waits for while it is being looked at has ended. It was said to be
    alive, and the test failed on a process that was not there any more."""

    def test_a_process_waited_for_between_the_two_looks_is_gone(self):
        with (
            mock.patch.object(os, "kill", side_effect=[None, ProcessLookupError]),
            mock.patch("builtins.open", side_effect=FileNotFoundError),
        ):
            self.assertFalse(alive_posix(12345))

    def test_a_process_is_still_seen_where_there_is_no_proc(self):
        with (
            mock.patch.object(os, "kill", return_value=None),
            mock.patch("builtins.open", side_effect=FileNotFoundError),
        ):
            self.assertTrue(alive_posix(12345))

    @unittest.skipUnless(os.path.isdir("/proc/self"), "the state of a process is read in /proc")
    def test_a_real_zombie_waited_for_while_it_is_looked_at_is_gone(self):
        child = subprocess.Popen([PY, "-c", ""])
        self.addCleanup(child.wait)
        os.waitid(os.P_PID, child.pid, os.WEXITED | os.WNOWAIT)  # it has ended, nobody has waited for it: a zombie
        self.assertFalse(alive_posix(child.pid), "a zombie counts as ended")
        self.assertTrue(signalled(child.pid), "and it is still there")
        real_open = open

        def waited_for_first(*args, **kwargs):
            child.wait()
            return real_open(*args, **kwargs)

        with mock.patch("builtins.open", waited_for_first):
            self.assertFalse(alive_posix(child.pid))


class ProcessLevel(Tree):
    """`tools.process.start_process`: what every command of the model runs through."""

    def test_stop_kills_the_whole_tree(self):
        stop, out = threading.Event(), {}
        worker = threading.Thread(
            target=lambda: out.update(result=process.start_process(self.argv(), False, str(WORK), stop, timeout=60))
        )
        worker.start()
        pids = self.started()
        stop.set()
        worker.join(20)
        self.assertFalse(worker.is_alive())
        self.assertEqual(out["result"][2], "stop")
        self.assertGone(pids)

    def test_the_time_limit_kills_the_whole_tree(self):
        out = {}
        worker = threading.Thread(
            target=lambda: out.update(result=process.start_process(self.argv(), False, str(WORK), None, timeout=6))
        )
        worker.start()
        pids = self.started()
        worker.join(30)
        self.assertFalse(worker.is_alive())
        self.assertEqual(out["result"][2], "delai")
        self.assertGone(pids)

    def test_kill_tree_kills_the_children_too(self):
        proc = subprocess.Popen(
            self.argv(), stdout=subprocess.DEVNULL, **({} if os.name == "nt" else {"start_new_session": True})
        )
        pids = self.started()
        process.kill_tree(proc.pid)
        proc.wait(10)
        self.assertGone(pids)


class ToolLevel(Tree):
    """The `executer` tool, as the model calls it: Stop raises TurnStopped, the time limit is a result."""

    def ctx(self, stop):
        return {
            "accord": lambda title, detail, diff, auto=False: True,
            "conv": {"id": "c-stop", "messages": []},
            "stop": stop,
        }

    def test_stop_during_a_command_ends_the_tool_and_its_tree(self):
        stop = threading.Event()
        ctx, out = self.ctx(stop), {}

        def run():
            try:
                out["result"] = change_review._call_tool("executer", {"commande": self.command()}, ctx)
            except _m.TurnStopped:
                out["stopped"] = True

        worker = threading.Thread(target=run)
        worker.start()
        pids = self.started()
        stop.set()
        worker.join(20)
        self.assertFalse(worker.is_alive())
        self.assertTrue(out.get("stopped"), out)
        self.assertGone(pids)

    def test_a_command_past_its_time_limit_is_a_timeout_and_leaves_nothing(self):
        ctx, out = self.ctx(threading.Event()), {}
        _m.settings()  # the first reading puts the limit of the settings in force: before the one of this test, not during
        with mock.patch.object(_m, "COMMAND_TIMEOUT_S", 6):
            worker = threading.Thread(
                target=lambda: out.update(
                    result=change_review._call_tool("executer", {"commande": self.command()}, ctx)
                )
            )
            worker.start()
            pids = self.started()
            worker.join(30)
        self.assertFalse(worker.is_alive())
        self.assertIn("a été arrêtée (avec ses sous-processus)", out["result"])
        self.assertEqual(ctx.get("failure_category"), failures.TIMEOUT, "the result is a timeout (RUNTIME-011)")
        self.assertGone(pids)


class FollowedJobLevel(Tree):
    """`followed_jobs`: a command in the background (X-3). Its own tests check that the output stops growing; these
    check the process ids."""

    def tearDown(self):
        followed_jobs.stop_all()

    def test_cancel_kills_the_whole_tree(self):
        state = followed_jobs.start(self.argv(), False, str(WORK), conversation="c1")
        pids = self.started()
        followed_jobs.cancel(state["id"], conversation="c1")
        self.assertGone(pids)

    def test_the_time_limit_kills_the_whole_tree(self):
        state = followed_jobs.start(self.argv(), False, str(WORK), timeout=6)
        pids = self.started()
        self.assertTrue(wait_until(lambda: followed_jobs.status(state["id"])["ended"] is not None, 30))
        self.assertEqual(followed_jobs.status(state["id"])["reason"], "timeout")
        self.assertGone(pids)

    def test_stopping_lutin_kills_every_tree(self):
        followed_jobs.start(self.argv(), False, str(WORK))
        pids = self.started()
        followed_jobs.stop_all()
        self.assertGone(pids)


class ConnectorLevel(Tree):
    """A call to an MCP server (a program Lutin starts): Stop ends the call at once and tells the server; the server and
    its child stop with the connection."""

    count = 2  # the server and the child it starts

    def setUp(self):
        super().setUp()
        self.cancelled = WORK / "cancelled.txt"
        self.cancelled.unlink(missing_ok=True)
        mcp.write({"serveurs": {}})
        self.ident = mcp.add(
            "Lent",
            [PY, str(HERE / "fixtures" / "slow_mcp_server.py")],
            env={"SLOW_MCP_PIDS": str(self.pids_file), "SLOW_MCP_CANCELLED": str(self.cancelled)},
        )
        self.addCleanup(mcp.close)
        mcp.refresh(self.ident)
        mcp.set_value(self.ident, outil="attendre", autorise=True)

    def test_stop_ends_a_hung_call_and_closing_kills_the_server_tree(self):
        pids = self.started()
        stop, out = threading.Event(), {}
        ctx = {"accord": lambda *a, **k: True, "stop": stop}

        def run():
            try:
                out["result"] = mcp.call(mcp.name_tool(self.ident, "attendre"), {}, ctx)
            except _m.TurnStopped:
                out["stopped"] = time.monotonic()

        worker = threading.Thread(target=run)
        worker.start()
        time.sleep(0.5)
        asked = time.monotonic()
        stop.set()
        worker.join(10)
        self.assertFalse(worker.is_alive())
        self.assertIn("stopped", out, out)
        self.assertLess(out["stopped"] - asked, 2, "the call ends at once, not at its time limit")
        self.assertTrue(
            wait_until(lambda: self.cancelled.exists() and self.cancelled.read_text(encoding="utf-8").strip(), 5),
            "the server is told the request is cancelled",
        )
        self.assertEqual(json.loads(self.cancelled.read_text(encoding="utf-8").splitlines()[0])["reason"], "stopped")
        mcp.close(self.ident)
        self.assertGone(pids)

    def test_stopping_lutin_kills_every_server_tree(self):
        pids = self.started()
        mcp.close()
        self.assertGone(pids)


class HungHttpConnector(BaseHTTPRequestHandler):
    """An MCP connector reached by HTTP whose tool never answers (until the test ends)."""

    received: ClassVar[list] = []  # the messages it got
    release = threading.Event()

    def log_message(self, *args):
        pass

    def do_POST(self):
        message = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        self.received.append(message)
        method, ident = message.get("method"), message.get("id")
        if method == "tools/call":
            self.release.wait(30)
        result = (
            {"protocolVersion": "2025-03-26", "capabilities": {"tools": {}}, "serverInfo": {"name": "hung"}}
            if method == "initialize"
            else {
                "tools": [
                    {"name": "attendre", "inputSchema": {"type": "object"}, "annotations": {"readOnlyHint": True}}
                ]
            }
            if method == "tools/list"
            else {}
        )
        body = (
            json.dumps({"jsonrpc": "2.0", "id": ident, "result": result}).encode("utf-8") if ident is not None else b""
        )
        self.send_response(200 if body else 202)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class HttpConnectorLevel(unittest.TestCase):
    """A call to an MCP connector reached by HTTP: no process, but Stop must end the wait at once (the POST used to hold
    it for up to 90 s)."""

    def setUp(self):
        HungHttpConnector.received.clear()
        HungHttpConnector.release.clear()
        server = ThreadingHTTPServer(("127.0.0.1", 0), HungHttpConnector)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.addCleanup(HungHttpConnector.release.set)
        mcp.write({"serveurs": {}})
        self.ident = mcp.add("Distant", url=f"http://127.0.0.1:{server.server_address[1]}/mcp")
        self.addCleanup(mcp.close)
        mcp.refresh(self.ident)
        mcp.set_value(self.ident, outil="attendre", autorise=True)

    def test_stop_ends_a_hung_http_call_at_once_and_tells_the_connector(self):
        stop, out = threading.Event(), {}

        def run():
            try:
                out["result"] = mcp.call(
                    mcp.name_tool(self.ident, "attendre"), {}, {"accord": lambda *a, **k: True, "stop": stop}
                )
            except _m.TurnStopped:
                out["stopped"] = time.monotonic()

        worker = threading.Thread(target=run)
        worker.start()
        self.assertTrue(
            wait_until(lambda: any(m.get("method") == "tools/call" for m in HungHttpConnector.received), 10)
        )
        asked = time.monotonic()
        stop.set()
        worker.join(10)
        self.assertFalse(worker.is_alive())
        self.assertIn("stopped", out, out)
        self.assertLess(out["stopped"] - asked, 2, "the call ends at once, not when the POST gives up")
        self.assertTrue(
            wait_until(lambda: any(m.get("method") == "notifications/cancelled" for m in HungHttpConnector.received), 5)
        )


class TurnLevel(Tree):
    """A whole turn through the server (the fake engine asks for the command): Stop ends the turn, the command's tree
    with it. `test_engine.Assistant.test_stop_really_stops_turn` and `test_stop_gives_back_control_even_if_model_is_frozen`
    cover a stop before the command and a frozen model."""

    def test_stop_during_a_command_ends_the_turn_and_leaves_nothing(self):
        def stop_when_started():
            if wait_until(lambda: len(read_pids(self.pids_file)) >= self.count and A.ACTIVE_TURNS):
                T.appel("POST", "/conversations/" + next(iter(A.ACTIVE_TURNS)) + "/stop", {})

        threading.Thread(target=stop_when_started, daemon=True).start()
        began = time.time()
        events = T.chat(
            "Lance le programme",
            reponses=[[T.appel_outil("executer", commande=self.command())], [{"content": "ne doit pas arriver"}]],
            decider=lambda e: True,
        )
        pids = read_pids(self.pids_file)
        self.assertEqual(len(pids), self.count, "the command ran")
        self.assertLess(time.time() - began, 60)
        self.assertTrue(any(e["type"] == "info" and e["texte"].startswith("Arrêté") for e in events))
        self.assertNotIn("ne doit pas arriver", T.texte_de(events))
        self.assertEqual(A.ACTIVE_TURNS, {}, "the seat is free")
        self.assertGone(pids)


if __name__ == "__main__":
    unittest.main()
