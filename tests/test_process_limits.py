"""Memory and process-count limits of commands and followed jobs (V2 EXECUTION-005, scenario S5-5).

A child that allocates more than the memory limit, or starts more processes than the process limit, is stopped with
the reason `limit`, its whole tree with it; the model reads which limit, with the category `permission`. The amounts
stay small (a 100 MB limit, a limit of 3 processes).

Windows uses a job object, POSIX `setrlimit` in the child. Skipped where the system has no such facility: the memory
case on macOS (it does not enforce RLIMIT_AS), the process case without /proc (the count of the user's processes is
read there) or as root (the system exempts root from RLIMIT_NPROC).
"""

import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

import context  # noqa: F401

_TEMP = Path(tempfile.mkdtemp(prefix="lutin-limits-"))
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
from lutin import failures, followed_jobs, process_limits  # noqa: E402
from lutin.tools import commands, process  # noqa: E402

PY = sys.executable
MB = 1024**2
ALLOCATE = "b = bytearray(400 * 1024 * 1024); print('ALLOC' + '-DONE')"
# starts 6 sleeping children, printing the pid of each as it goes; with a limit of 3 the third start fails
FORK = (
    "import subprocess, sys\n"
    "for i in range(6):\n"
    "    p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'],"
    " stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)\n"
    "    print('child', p.pid, flush=True)\n"
)

MEMORY_ENFORCED = os.name == "nt" or (sys.platform.startswith("linux"))
PROCESSES_ENFORCED = os.name == "nt" or (
    os.path.isdir("/proc") and hasattr(os, "geteuid") and os.geteuid() != 0 and sys.platform.startswith("linux")
)


def alive(pid):
    """True while the process runs."""
    if os.name == "nt":
        import ctypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.OpenProcess.restype = ctypes.c_void_p
        handle = kernel32.OpenProcess(0x00100000 | 0x1000, False, int(pid))  # SYNCHRONIZE | QUERY_LIMITED_INFORMATION
        if not handle:
            return False
        try:
            return kernel32.WaitForSingleObject(ctypes.c_void_p(handle), 0) == 0x102  # WAIT_TIMEOUT
        finally:
            kernel32.CloseHandle(ctypes.c_void_p(handle))
    try:
        os.kill(int(pid), 0)
    except OSError:
        return False
    try:  # a zombie is dead
        with open(f"/proc/{int(pid)}/stat", "rb") as handle:
            return handle.read().split(b")")[-1].split()[0] != b"Z"
    except OSError:
        return True


def children(output):
    return [
        int(line.split()[1]) for line in output.decode("utf-8", "replace").splitlines() if line.startswith("child ")
    ]


def wait_dead(pids, seconds=5):
    deadline = time.time() + seconds
    while time.time() < deadline and any(alive(p) for p in pids):
        time.sleep(0.1)
    return [p for p in pids if alive(p)]


class Settings(unittest.TestCase):
    def test_the_limits_are_settings_with_safe_defaults(self):
        self.assertEqual(_m.DEFAULT_SETTINGS["limite_processus_commande"], process_limits.DEFAULT_PROCESSES)
        self.assertGreater(process_limits.DEFAULT_PROCESSES, 0, "a process limit by default")
        limits = process_limits.Limits.from_settings({"limite_ram_commande_go": 0.5, "limite_processus_commande": 9})
        self.assertEqual((limits.memory, limits.processes), (512 * MB, 9))
        limits = process_limits.Limits.from_settings({}, memory=MB)
        self.assertEqual((limits.memory, limits.processes), (MB, process_limits.DEFAULT_PROCESSES))
        self.assertEqual(_m.settings()["limite_processus_commande"], 512)

    def test_the_setting_is_in_the_api(self):
        from lutin.api_v1 import configuration

        self.assertEqual(configuration.SETTINGS["command_process_limit"][0], "limite_processus_commande")


class CommandLimits(unittest.TestCase):
    @unittest.skipUnless(MEMORY_ENFORCED, "macOS does not enforce RLIMIT_AS")
    def test_a_command_that_allocates_too_much_is_stopped(self):
        limits = process_limits.Limits(memory=100 * MB)
        code, output, reason = process.start_process([PY, "-c", ALLOCATE], False, None, timeout=60, limits=limits)
        self.assertEqual((code, reason, limits.hit()), (None, "limit", process_limits.MEMORY), output[-500:])
        self.assertNotIn(b"ALLOC-DONE", output)

    @unittest.skipUnless(os.name == "nt", "only the Windows job tells a limit while the command runs")
    def test_a_command_that_survives_its_failed_allocation_is_stopped_at_once(self):
        script = "import time\ntry:\n    b = bytearray(400 * 1024 * 1024)\nexcept MemoryError:\n    time.sleep(30)\n"
        limits = process_limits.Limits(memory=100 * MB)
        start = time.monotonic()
        code, output, reason = process.start_process([PY, "-c", script], False, None, timeout=60, limits=limits)
        self.assertEqual((code, reason, limits.hit()), (None, "limit", process_limits.MEMORY), output[-500:])
        self.assertLess(time.monotonic() - start, 10, "stopped when the job said so, not at the end of its sleep")

    def test_without_a_limit_the_same_command_runs(self):
        limits = process_limits.Limits()
        code, output, reason = process.start_process([PY, "-c", ALLOCATE], False, None, timeout=60, limits=limits)
        self.assertEqual((code, reason, limits.hit()), (0, None, None), output[-500:])

    @unittest.skipUnless(PROCESSES_ENFORCED, "no per-command process count here (no /proc, or root)")
    def test_a_command_that_starts_too_many_processes_is_stopped_with_its_tree(self):
        limits = process_limits.Limits(processes=3)
        code, output, reason = process.start_process([PY, "-c", FORK], False, None, timeout=60, limits=limits)
        self.assertEqual((code, reason, limits.hit()), (None, "limit", process_limits.PROCESSES), output[-800:])
        started = children(output)
        self.assertTrue(0 < len(started) < 6, output[-800:])
        self.assertEqual(wait_dead(started), [], "the children it started stop with it")

    def test_a_normal_end_leaves_alone_what_the_command_opened(self):
        """Kill on close is for a stop, a timeout or a limit: a program opened on purpose stays open."""
        script = (
            "import subprocess, sys\n"
            "p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(20)'],"
            " stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)\n"
            "print('child', p.pid, flush=True)\n"
        )
        limits = process_limits.Limits(memory=200 * MB, processes=20)
        code, output, reason = process.start_process([PY, "-c", script], False, None, timeout=60, limits=limits)
        self.assertEqual((code, reason), (0, None), output[-500:])
        (child,) = children(output)
        self.addCleanup(process.kill_tree, child)
        time.sleep(0.3)
        self.assertTrue(alive(child), "the job was closed without killing")

    @unittest.skipUnless(os.name == "nt", "the job object is Windows'")
    def test_closing_the_job_kills_the_tree_as_when_lutin_dies(self):
        limits = process_limits.Limits()
        p = subprocess.Popen([PY, "-c", "import time; time.sleep(60)"])
        self.addCleanup(lambda: p.poll() is None and p.kill())
        self.assertTrue(limits.attach(p), "kill on close is set even without a limit")
        limits.close(kill=True)
        self.assertEqual(wait_dead([p.pid]), [])

    def test_the_model_reads_which_limit_with_its_category(self):
        for which, words in (("memory", "mémoire"), ("processes", "processus"), (None, "limite")):
            ctx = {"limite_atteinte": which}
            text = commands._run_decided(
                "x", ctx, "cmd", None, lambda *a: (None, b"partial output", "limit"), contained=True
            )
            self.assertIn(words, text)
            self.assertIn("partial output", text)
            self.assertEqual(ctx["failure_category"], failures.PERMISSION)
        self.assertIn(failures.PERMISSION, failures.CATEGORIES)

    def test_executer_passes_the_settings_limits(self):
        seen = {}

        def fake(cmd, shell, cwd, stop=None, timeout=240, limite_ram=0, env=None, on_kill=None, limits=None):
            seen["limits"] = limits
            return 0, b"ok", None

        original = process.start_process
        process.start_process = fake
        try:
            ctx = {"accord": lambda *a, **k: True, "limite_ram": 3 * MB}
            commands.run_tool("python --version", ctx)
        finally:
            process.start_process = original
        self.assertEqual(seen["limits"].memory, 3 * MB)
        self.assertEqual(seen["limits"].processes, _m.settings()["limite_processus_commande"])

    def test_executer_says_which_limit_stopped_the_command(self):
        def fake(cmd, shell, cwd, stop=None, timeout=240, limite_ram=0, env=None, on_kill=None, limits=None):
            limits._hit = process_limits.PROCESSES
            return None, b"partial", "limit"

        original = process.start_process
        process.start_process = fake
        try:
            ctx = {"accord": lambda *a, **k: True}
            text = commands.run_tool("python --version", ctx)
        finally:
            process.start_process = original
        self.assertIn("Nombre de processus", text)
        self.assertEqual(ctx["failure_category"], failures.PERMISSION)


class JobLimits(unittest.TestCase):
    def wait(self, ident, seconds=60):
        deadline = time.time() + seconds
        while time.time() < deadline:
            state = followed_jobs.status(ident)
            if state.get("ended") is not None:
                return state
            time.sleep(0.2)
        followed_jobs.cancel(ident)
        self.fail("the job did not end")
        return None

    @unittest.skipUnless(MEMORY_ENFORCED, "macOS does not enforce RLIMIT_AS")
    def test_a_followed_job_that_allocates_too_much_stops_on_the_limit(self):
        state = followed_jobs.start([PY, "-c", ALLOCATE], False, None, limits=process_limits.Limits(memory=100 * MB))
        state = self.wait(state["id"])
        self.assertEqual(state["reason"], "limit", followed_jobs.tail(state["id"]))
        text = followed_jobs.tool(state["id"], "etat", {"conv": {"id": ""}})
        self.assertIn("limite", text)

    @unittest.skipUnless(os.name == "nt", "only the Windows job tells a limit while the command runs")
    def test_a_followed_job_that_survives_its_failed_allocation_is_stopped_at_once(self):
        script = "import time\ntry:\n    b = bytearray(400 * 1024 * 1024)\nexcept MemoryError:\n    time.sleep(30)\n"
        start = time.monotonic()
        state = followed_jobs.start([PY, "-c", script], False, None, limits=process_limits.Limits(memory=100 * MB))
        state = self.wait(state["id"])
        self.assertEqual(state["reason"], "limit")
        self.assertLess(time.monotonic() - start, 10)

    @unittest.skipUnless(PROCESSES_ENFORCED, "no per-command process count here (no /proc, or root)")
    def test_a_followed_job_that_starts_too_many_processes_stops_with_its_tree(self):
        state = followed_jobs.start([PY, "-c", FORK], False, None, limits=process_limits.Limits(processes=3))
        state = self.wait(state["id"])
        self.assertEqual(state["reason"], "limit", followed_jobs.tail(state["id"]))
        started = children(followed_jobs.tail(state["id"]).encode())
        self.assertTrue(started)
        self.assertEqual(wait_dead(started), [])

    def test_a_job_takes_the_settings_limits_by_default(self):
        state = followed_jobs.start([PY, "-c", "print('hi')"], False, None)
        state = self.wait(state["id"])
        self.assertEqual((state["exit"], state["reason"]), (0, None))


if __name__ == "__main__":
    unittest.main()
