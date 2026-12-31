"""Starting a program: bounded output (head and tail kept), stop and time limit, and stopping a process with all
its children."""

import os
import subprocess
import threading
import time

from .. import child_env


def kill_tree(pid):
    """Stop a process and all its child processes (otherwise cmd leaves the tests running in the background).

    `pid` is one the caller started and still holds (SECURITY-011): Lutin itself and pid 0 are never a target."""
    if not pid or pid == os.getpid():
        return
    if os.name == "nt":
        # No pipe to read: on Windows a pipe handle created here can be inherited by a program another thread starts at
        # the same moment, and reading it then waits for that program to end (a connector removal hung for good).
        try:
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(pid)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=15,
            )
        except subprocess.TimeoutExpired:
            pass
    else:
        kill_posix_tree(pid)


def start_token(pid):
    """What tells the process `pid` from any other process that will reuse the id: its start time as the system keeps it
    (Windows: the creation time; Linux: the start tick in /proc), as text. None when the process is gone (a zombie too),
    when `pid` is not an id, or where the system gives no way to read it (then a process can never be told apart: callers
    must treat it as unverifiable and leave it alone). Read-only: it never signals the process."""
    if isinstance(pid, bool) or not isinstance(pid, int) or pid <= 0:
        return None
    if os.name == "nt":
        return _windows_start_token(pid)
    try:
        with open(f"/proc/{pid}/stat", "rb") as handle:
            # pid (comm) state ppid pgrp session ...: comm may hold spaces and parentheses, so cut after the last ")"
            fields = handle.read().rpartition(b")")[2].split()
        if fields[0] == b"Z":
            return None
        return "proc:" + fields[19].decode("ascii")  # the 22nd field of the line: the start time, in ticks since boot
    except (OSError, IndexError, ValueError):
        return None


def _windows_start_token(pid):
    import ctypes
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    kernel.GetProcessTimes.argtypes = [wintypes.HANDLE] + [ctypes.POINTER(wintypes.FILETIME)] * 4
    handle = kernel.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return None
    try:
        code = wintypes.DWORD()
        if not kernel.GetExitCodeProcess(handle, ctypes.byref(code)) or code.value != 259:  # 259: still active
            return None
        created, exited, kernel_time, user_time = (wintypes.FILETIME() for _ in range(4))
        if not kernel.GetProcessTimes(
            handle, ctypes.byref(created), ctypes.byref(exited), ctypes.byref(kernel_time), ctypes.byref(user_time)
        ):
            return None
        return "win:%d" % ((created.dwHighDateTime << 32) | created.dwLowDateTime)
    finally:
        kernel.CloseHandle(handle)


def kill_posix_tree(pid):
    """The group of `pid` when it leads one of its own (start_process gives it one), else `pid` alone: a process that
    sits in Lutin's group or in a stranger's never takes that group down with it (SECURITY-011)."""
    if not pid or pid == os.getpid():
        return
    try:
        group = os.getpgid(pid)
        if group == pid and group != os.getpgrp():
            os.killpg(group, 9)
            return
    except OSError:
        pass
    try:
        os.kill(pid, 9)
    except OSError:
        pass


# bytes kept at the start AND at the end of what a command writes: the rest is dropped (a command that prints gigabytes
# does not fill the RAM)
BOUNDED_OUTPUT = 200_000


class Buffer:
    """Keep the start and the end of a stream (never more than 2 x bound in memory).

    The middle is counted then dropped.
    """

    def __init__(self, bound):
        self.bound, self.head, self.queue, self.omitted = bound, bytearray(), bytearray(), 0

    def add(self, chunk):
        """Add a morceau: fill the head first, then keep only the last `borne` bytes in the tail."""
        if len(self.head) < self.bound:
            taken = chunk[: self.bound - len(self.head)]
            self.head += taken
            chunk = chunk[len(taken) :]
        if chunk:
            self.queue += chunk
            if len(self.queue) > self.bound:
                excess = len(self.queue) - self.bound
                self.omitted += excess
                del self.queue[:excess]

    def content(self):
        """The kept bytes: head, a marker counting the omitted bytes, then tail."""
        middle = (f"\n... ({self.omitted} octets omis) ...\n").encode() if self.omitted else b""
        return bytes(self.head) + middle + bytes(self.queue)


def read_stream(stream, buffer, watch=None):
    """Read a stream to its end into a Buffer (run in a thread); a closed or broken stream just ends the loop. `watch` is
    given each chunk as it comes."""
    try:
        while True:
            chunk = stream.read1(65536)
            if not chunk:
                break
            buffer.add(chunk)
            if watch is not None:
                watch(chunk)
    except (OSError, ValueError):
        pass


def start_process(
    cmd,
    shell,
    cwd,
    stop=None,
    timeout=240,
    limite_ram=0,
    env=None,
    on_kill=None,
    limits=None,
    stdin=None,
    watch=None,
):
    """Start a command; return (code, output, reason), with reason None, "delai", "stop" (stop asked by the user) or
    "limit" (a limit of `limits` was hit: `limits.hit()` says which; the tree is killed).

    The output is bounded (start + end). `limits` (a `process_limits.Limits`, V2 EXECUTION-005) caps the memory of each
    process and the number of processes; without it, `limite_ram` (bytes) alone. The command gets the minimal
    environment of `child_env`, never Lutin's own (V2 F-7); `env` gives the one the caller built the same way (the
    docker program). `on_kill` runs after the process tree is killed on a stop, a timeout or a limit: a `docker exec`
    that dies leaves what it started in the container, which `on_kill` then stops (V2 X-2). `stdin`: an open file the
    program reads (default: Lutin's own); `watch`: called with each chunk of its output, not of its errors, as it comes.
    """
    from .. import process_limits

    if limits is None:
        limits = process_limits.Limits(memory=limite_ram)
    p = subprocess.Popen(
        cmd,
        shell=shell,
        cwd=cwd,
        env=child_env.minimal() if env is None else env,
        stdin=stdin,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        **({} if os.name == "nt" else {"start_new_session": True}),
        **limits.popen_kwargs(),
    )
    limits.attach(p)
    stdout_buffer, stderr_buffer = Buffer(BOUNDED_OUTPUT), Buffer(BOUNDED_OUTPUT)
    readers = [
        threading.Thread(target=read_stream, args=(p.stdout, stdout_buffer, watch), daemon=True),
        threading.Thread(target=read_stream, args=(p.stderr, stderr_buffer), daemon=True),
    ]
    for reader in readers:
        reader.start()
    deadline, reason = time.time() + timeout, None
    try:
        while p.poll() is None:
            if stop is not None and stop.is_set():
                reason = "stop"
                break
            if time.time() > deadline:
                reason = "delai"
                break
            if limits.hit():
                reason = "limit"
                break
            time.sleep(0.2)
        if reason:
            kill_tree(p.pid)
            if on_kill is not None:
                try:
                    on_kill()
                except Exception:  # noqa: BLE001 - the stop has happened, a failing helper changes nothing
                    pass
            try:
                p.wait(5)
            except subprocess.TimeoutExpired:
                pass
        for reader, flux in zip(readers, (p.stdout, p.stderr), strict=False):
            # a child process left in the background can keep the pipe open: do not wait forever
            reader.join(1.5)
            if not reader.is_alive():
                # read to the end: give the pipe back at once, without waiting for the garbage collector (a pipe that
                # is still being read stays with its reader)
                flux.close()
        if reason is None and limits.hit(stdout_buffer.content() + stderr_buffer.content(), p.returncode):
            # the command ended on a limit (on POSIX its output says so): what it left running stops too (its group;
            # on Windows its job, closed below)
            reason = "limit"
            if os.name != "nt":
                try:
                    os.killpg(p.pid, 9)
                except OSError:
                    pass
    finally:
        # a stop, a timeout or a limit: what the tree still runs dies with the job; a normal end leaves alone what the
        # command opened on purpose
        limits.close(kill=bool(reason))
    return (p.returncode if reason is None else None), stdout_buffer.content() + stderr_buffer.content(), reason
