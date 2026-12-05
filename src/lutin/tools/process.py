"""Starting a program: bounded output (head and tail kept), stop and time limit, and stopping a process with all
its children."""

import ctypes
import os
import subprocess
import threading
import time

from .. import child_env
from .windows_job import limit_process_memory


def kill_tree(pid):
    """Stop a process and all its child processes (otherwise cmd leaves the tests running in the background)."""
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
        try:
            # the command has its own group (see start_process): its child processes stop with it
            os.killpg(os.getpgid(pid), 9)
        except OSError:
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


def read_stream(stream, buffer):
    """Read a stream to its end into a Buffer (run in a thread); a closed or broken stream just ends the loop."""
    try:
        while True:
            chunk = stream.read1(65536)
            if not chunk:
                break
            buffer.add(chunk)
    except (OSError, ValueError):
        pass


def start_process(cmd, shell, cwd, stop=None, timeout=240, limite_ram=0, env=None, on_kill=None):
    """Start a command; return (code, output, reason), with reason None, "delai" or "stop" (stop asked by the user).

    The output is bounded (start + end) and the command's memory can be limited (limite_ram, in bytes, Windows).
    The command gets the minimal environment of `child_env`, never Lutin's own (V2 F-7); `env` gives the one the caller
    built the same way (the docker program). `on_kill` runs after the process tree is killed on a stop or a timeout: a
    `docker exec` that dies leaves what it started in the container, which `on_kill` then stops (V2 X-2).
    """
    p = subprocess.Popen(
        cmd,
        shell=shell,
        cwd=cwd,
        env=child_env.minimal() if env is None else env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        **({} if os.name == "nt" else {"start_new_session": True}),
    )
    job = limit_process_memory(p, limite_ram)
    stdout_buffer, stderr_buffer = Buffer(BOUNDED_OUTPUT), Buffer(BOUNDED_OUTPUT)
    readers = [
        threading.Thread(target=read_stream, args=(p.stdout, stdout_buffer), daemon=True),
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
    finally:
        if job and os.name == "nt":
            ctypes.windll.kernel32.CloseHandle(job)
    return (p.returncode if reason is None else None), stdout_buffer.content() + stderr_buffer.content(), reason
