"""Memory and process-count limits of commands and followed jobs (V2 EXECUTION-005, scenario S5-5).

A child that allocates more than the memory limit, or starts more processes than the process limit, is stopped with
the reason `limit`, its whole tree with it; the model reads which limit, with the category `permission`. The amounts
stay small (a 100 MB limit, a limit of 3 processes).

Windows uses a job object. POSIX: `setrlimit(RLIMIT_AS)` in the child for the memory, and Lutin's own count of the
processes of the command's session (read in /proc, while the loop that watches the command calls `hit`) for the process
number: `RLIMIT_NPROC` cannot give a per-command count (the kernel counts tasks this /proc does not show), so it stays
only as a backstop with a large margin. Skipped where the system has no such facility: the memory case on macOS (it
does not enforce RLIMIT_AS), the process case without /proc.
"""

import json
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
from lutin import failures, followed_jobs, hardware, process_limits  # noqa: E402
from lutin.tools import commands, process  # noqa: E402

PY = sys.executable
MB = 1024**2
ALLOCATE = "b = bytearray(400 * 1024 * 1024); print('ALLOC' + '-DONE')"
# starts up to 100 sleeping children, one every 50 ms, printing the pid of each as it goes; with a limit of 3 the
# command is stopped (POSIX: seen by the watching loop within a second; Windows: the fourth start fails) long before
# the hundredth
FORK_COUNT = 100
FORK = (
    "import subprocess, sys, time\n"
    f"for i in range({FORK_COUNT}):\n"
    "    p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'],"
    " stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)\n"
    "    print('child', p.pid, flush=True)\n"
    "    time.sleep(0.05)\n"
)
# a command that starts `n` sleeping children (the pids are not printed) and then sleeps itself, or ends at once
HOLD = "import subprocess, sys, time\n[subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)']) for i in range({n})]\n"

MEMORY_ENFORCED = os.name == "nt" or (sys.platform.startswith("linux"))
PROCESSES_ENFORCED = os.name == "nt" or (os.path.isdir("/proc") and sys.platform.startswith("linux"))
LINUX = sys.platform.startswith("linux")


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
    except OSError:  # no /proc here (macOS), or a zombie waited for since the line above: only the system can tell
        try:
            os.kill(int(pid), 0)
        except OSError:
            return False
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

    @unittest.skipUnless(PROCESSES_ENFORCED, "no per-command process count here (no /proc)")
    def test_a_command_that_starts_too_many_processes_is_stopped_with_its_tree(self):
        limits = process_limits.Limits(processes=3)
        code, output, reason = process.start_process([PY, "-c", FORK], False, None, timeout=60, limits=limits)
        self.assertEqual((code, reason, limits.hit()), (None, "limit", process_limits.PROCESSES), output[-800:])
        started = children(output)
        self.assertTrue(0 < len(started) < FORK_COUNT, output[-800:])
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

    def hold(self, children, wait=True):
        """A command in a session of its own that starts `children` sleeping processes; with `wait` it sleeps too."""
        code = HOLD.format(n=children) + ("time.sleep(30)" if wait else "")
        leader = subprocess.Popen([PY, "-c", code], start_new_session=True)
        self.addCleanup(self.stop_group, leader)
        return leader

    @staticmethod
    def stop_group(leader):
        try:
            os.killpg(leader.pid, 9)
        except OSError:
            pass  # nothing left in the group
        leader.wait()

    def wait_count(self, leader, at_least):
        deadline = time.time() + 10
        while time.time() < deadline and (process_limits.session_process_count(leader.pid) or 0) < at_least:
            time.sleep(0.05)

    @unittest.skipUnless(LINUX, "the POSIX count reads /proc")
    def test_the_count_is_the_live_processes_of_the_session_of_the_command(self):
        leader = self.hold(2)
        self.wait_count(leader, 3)
        self.assertEqual(process_limits.session_process_count(leader.pid), 3, "the leader and its two children")
        self.assertEqual(process_limits.session_process_count(os.getsid(0) + 10**7), 0, "another session: none")
        os.killpg(leader.pid, 9)
        leader.wait()
        deadline = time.time() + 5
        while time.time() < deadline and process_limits.session_process_count(leader.pid):
            time.sleep(0.05)
        self.assertEqual(process_limits.session_process_count(leader.pid), 0, "the dead are not counted")

    @unittest.skipUnless(LINUX, "the POSIX count reads /proc")
    def test_a_finished_child_nobody_reaped_is_not_a_running_process(self):
        code = "import subprocess, sys, time\nsubprocess.Popen([sys.executable, '-c', 'pass'])\ntime.sleep(30)"
        leader = subprocess.Popen([PY, "-c", code], start_new_session=True)
        self.addCleanup(self.stop_group, leader)
        self.wait_count(leader, 2)  # the child shows, then ends and stays a zombie of the leader
        deadline = time.time() + 10
        while time.time() < deadline and process_limits.session_process_count(leader.pid) != 1:
            time.sleep(0.05)
        self.assertEqual(process_limits.session_process_count(leader.pid), 1, "only the leader runs")

    @unittest.skipUnless(LINUX, "the POSIX count reads /proc")
    def test_a_child_in_a_group_of_its_own_is_still_in_the_session(self):
        """A shell with job control puts what it starts in groups of their own: they belong to the command still."""
        child = "import os, time\nos.setpgid(0, 0)\ntime.sleep(30)"
        code = f"import subprocess, sys, time\nsubprocess.Popen([sys.executable, '-c', {child!r}])\ntime.sleep(30)"
        leader = subprocess.Popen([PY, "-c", code], start_new_session=True)
        self.addCleanup(self.stop_group, leader)
        self.wait_count(leader, 2)
        self.assertEqual(process_limits.session_process_count(leader.pid), 2)

    @unittest.skipUnless(LINUX, "the POSIX count reads /proc")
    def test_hit_counts_while_the_command_runs_and_names_the_processes(self):
        leader = self.hold(3)
        generous, tight = process_limits.Limits(processes=50), process_limits.Limits(processes=3)
        for limits in (generous, tight):
            limits.attach(leader)
        self.wait_count(leader, 4)
        self.assertEqual(tight.hit(), process_limits.PROCESSES, "4 processes over a limit of 3")
        self.assertIsNone(generous.hit(), "4 processes under a limit of 50")
        self.assertEqual(tight.hit(), process_limits.PROCESSES, "a hit is kept")
        exactly = process_limits.Limits(processes=4)
        exactly.attach(leader)
        self.assertIsNone(exactly.hit(), "4 processes are within a limit of 4")

    @unittest.skipUnless(LINUX, "the POSIX count reads /proc")
    def test_hit_does_not_count_once_the_command_has_ended(self):
        leader = self.hold(3, wait=False)
        leader.wait()
        self.wait_count(leader, 3)
        self.assertGreaterEqual(process_limits.session_process_count(leader.pid), 3, "the children outlive the leader")
        limits = process_limits.Limits(processes=1)
        limits.attach(leader)
        self.assertIsNone(limits.hit(), "what a finished command left running is not a limit")

    @unittest.skipUnless(LINUX, "RLIMIT_NPROC is POSIX")
    def test_the_kernel_limit_is_only_a_backstop_far_above_the_setting(self):
        import resource

        limits = process_limits.Limits(processes=7)
        original, original_count = process_limits.resource.setrlimit, process_limits._user_process_count
        seen = []
        process_limits.resource.setrlimit = lambda kind, pair: seen.append((kind, pair))
        process_limits._user_process_count = lambda: 100
        try:
            limits.popen_kwargs()["preexec_fn"]()
        finally:
            process_limits.resource.setrlimit = original
            process_limits._user_process_count = original_count
        (wanted,) = [pair for kind, pair in seen if kind == resource.RLIMIT_NPROC]
        top = 100 + 7 + process_limits.BACKSTOP_MARGIN
        hard = resource.getrlimit(resource.RLIMIT_NPROC)[1]
        self.assertEqual(wanted[0], top if hard == resource.RLIM_INFINITY else min(top, hard))
        self.assertGreaterEqual(process_limits.BACKSTOP_MARGIN, 1000)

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

    @unittest.skipUnless(PROCESSES_ENFORCED, "no per-command process count here (no /proc)")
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


# a program that never answers, as PowerShell when WMI is blocked, and the program it started: both write their pid
BLOCKED = (
    "import os, subprocess, sys, time\n"
    "with open(sys.argv[1], 'a') as f:\n"
    "    f.write(f'{os.getpid()}\\n')\n"
    "if len(sys.argv) > 2:\n"
    "    subprocess.Popen([sys.executable, sys.argv[2], sys.argv[1]])\n"
    "time.sleep(40)\n"
)
# Lutin asking for the graphics card in a thread that does not hold its exit, until the test tells it to end
ASKING = (
    "import json, os, sys, threading, time\n"
    "sys.path.insert(0, sys.argv[1])\n"
    "from lutin import hardware\n"
    "threading.Thread(target=hardware.launch, args=(json.loads(sys.argv[2]), 60), daemon=True).start()\n"
    "while not os.path.exists(sys.argv[3]):\n"
    "    time.sleep(0.05)\n"
)


class HardwareProbe(unittest.TestCase):
    """`hardware.launch`, which runs the PowerShell that reads the graphics card: a blocked probe never stays behind."""

    def setUp(self):
        folder = Path(tempfile.mkdtemp(prefix="probe-", dir=_TEMP))
        self.pids, script = folder / "pids.txt", folder / "blocked.py"
        script.write_text(BLOCKED, encoding="utf-8")
        # the real interpreter: the one of a virtual environment on Windows is a launcher that starts it
        self.command = [getattr(sys, "_base_executable", PY) or PY, str(script), str(self.pids), str(script)]
        self.addCleanup(lambda: [process.kill_tree(pid) for pid in self.started() if alive(pid)])

    def started(self):
        return [int(pid) for pid in self.pids.read_text().split()] if self.pids.exists() else []

    def test_a_probe_past_its_time_limit_is_stopped_with_what_it_started(self):
        start = time.monotonic()
        self.assertEqual(hardware.launch(self.command, 6), "")
        self.assertLess(time.monotonic() - start, 25, "the wait ends at the time limit, not with the program")
        self.assertEqual(len(self.started()), 2, "the probe and the program it started ran")
        self.assertEqual(wait_dead(self.started()), [])

    @unittest.skipUnless(os.name == "nt", "only a Windows job ties a program to the life of Lutin")
    def test_a_blocked_probe_dies_with_lutin(self):
        for ending in ("exit", "killed"):
            with self.subTest(ending=ending):
                self.pids.unlink(missing_ok=True)
                source = str(Path(hardware.__file__).resolve().parent.parent)
                end = self.pids.with_name(ending + ".txt")
                asking = [self.command[0], "-c", ASKING, source, json.dumps(self.command), str(end)]
                with subprocess.Popen(asking) as lutin:
                    self.addCleanup(lambda lutin=lutin: lutin.poll() is None and lutin.kill())
                    deadline = time.time() + 20
                    while time.time() < deadline and len(self.started()) < 2:
                        time.sleep(0.05)
                    started = self.started()
                    self.assertEqual([alive(pid) for pid in started], [True, True], "the probe is blocked")
                    if ending == "killed":
                        lutin.kill()
                    else:
                        end.touch()
                        lutin.wait(20)
                self.assertEqual(wait_dead(started), [], "the probe is left behind")

    def test_a_probe_that_answers_gives_its_text_and_a_failing_or_absent_one_nothing(self):
        self.assertEqual(hardware.launch([PY, "-c", "print('card')"], 20).strip(), "card")
        self.assertEqual(hardware.launch([PY, "-c", "print('card'); raise SystemExit(3)"], 20), "")
        self.assertEqual(hardware.launch([str(_TEMP / "absent")]), "")


if __name__ == "__main__":
    unittest.main()
