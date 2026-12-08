"""Limits on the processes a command starts (V2 EXECUTION-005): memory per process and number of processes.

Two settings give them: `limite_ram_commande_go` (memory of one process, 0: none) and `limite_processus_commande`
(processes of one command at once, its children included, 0: none; 512 by default).

- Windows: a job object holds the command and everything it starts (`attach`, right after the process starts). The job
  limits the memory of each process and the number of active processes; the job reports a limit hit through a
  completion port, read by `hit`. The job kills its whole tree when it is closed with `kill=True` (a stop, a timeout, a
  limit) or when Lutin dies (kill on close); after a normal end it is closed without killing, so a program the command
  opened on purpose (an editor, a browser) stays open.
- POSIX memory: `popen_kwargs` gives a `preexec_fn` that sets `RLIMIT_AS` in the child before the command runs
  (macOS does not enforce it). The system says nothing when it is hit: `hit` reads the end of the output of a command
  that failed for the allocation failures (MemoryError, ENOMEM).
- POSIX processes: Lutin counts them itself. `attach` remembers the command's leader, which the callers start in a
  session of its own; each `hit` call, made while the command runs by the loop that watches it, counts the live
  processes of that session (read in /proc, zombies left out, the leader included, as the Windows job does) and the
  limit is hit when there are more than the setting. The caller then kills the whole group. This is per command and
  exact: `RLIMIT_NPROC` is not, because the kernel counts every task of the user, including tasks this /proc cannot
  see (another WSL distribution, a container of the same uid), so "processes now + setting" is refused too early.
  `RLIMIT_NPROC` stays only as a fork-bomb backstop with a large margin (`BACKSTOP_MARGIN`), for what spreads faster
  than the watching loop; hitting it shows in the output (EAGAIN), which `hit` also reads. The count is made at the
  pace of the loop (0.2 s for a command, 0.5 s for a followed job), so a command may start a few processes over the
  limit before it is stopped. A process that leaves the session (a daemon that calls setsid) is not counted. Without
  /proc (macOS) there is no process limit; a command started by root is watched like any other.

CPU time is bounded by the command's timeout, not here.
"""

import ctypes
import os

from .core_proxy import lazy_core as _m  # core imports this module back: see core_proxy

DEFAULT_PROCESSES = 512
BACKSTOP_MARGIN = 4096  # processes over the user's count at the start that the kernel allows (RLIMIT_NPROC, a backstop)
MEMORY = "memory"
PROCESSES = "processes"

try:
    import resource
except ImportError:  # Windows
    resource = None

# What a program writes when the system refused it memory or a new process (POSIX: nothing else tells).
_POSIX_MARKERS = (
    (MEMORY, ("MemoryError", "Cannot allocate memory", "out of memory", "std::bad_alloc", "Out of memory")),
    (PROCESSES, ("Resource temporarily unavailable", "fork: retry", "can't start new thread", "BlockingIOError")),
)


class Limits:
    """The limits of one command run: build one per run (it keeps the job and what was hit)."""

    def __init__(self, memory=0, processes=0):
        self.memory = max(0, int(memory or 0))
        self.processes = max(0, int(processes or 0))
        self.job = None
        self.port = None
        self.leader = None  # POSIX: the command's first process, which leads the session `hit` counts
        self._hit = None

    @classmethod
    def from_settings(cls, settings=None, memory=None):
        """From the settings (`memory`, in bytes, overrides the memory setting when given)."""
        settings = _m.settings() if settings is None else settings
        if memory is None:
            memory = float(settings.get("limite_ram_commande_go", 0) or 0) * 1024**3
        processes = settings.get("limite_processus_commande", DEFAULT_PROCESSES)
        return cls(memory, processes)

    def active(self):
        return bool(self.memory or self.processes)

    # ----------------------------------------------------------------------------------------------------- POSIX
    def popen_kwargs(self):
        """The `subprocess.Popen` arguments that set the limits in the child (POSIX); {} elsewhere or without limits."""
        if resource is None or os.name == "nt" or not self.active():
            return {}
        settings = []
        if self.memory:
            settings.append((resource.RLIMIT_AS, self.memory))
        if self.processes and hasattr(resource, "RLIMIT_NPROC"):
            count = _user_process_count()
            if count is not None:
                settings.append((resource.RLIMIT_NPROC, count + self.processes + BACKSTOP_MARGIN))
        applied = []
        for kind, wanted in settings:
            _soft, hard = resource.getrlimit(kind)
            value = wanted if hard == resource.RLIM_INFINITY else min(wanted, hard)
            applied.append((kind, (value, value)))
        if not applied:
            return {}

        def apply():  # runs in the child between fork and exec: only the system calls, nothing that takes a lock
            for kind, pair in applied:
                resource.setrlimit(kind, pair)

        return {"preexec_fn": apply}

    # --------------------------------------------------------------------------------------------------- Windows
    def attach(self, process):
        """Windows: put the process (and what it starts from now on) in a job with the limits. Kill on close is set
        even without a limit: Lutin's death takes the command's tree with it. False when the job could not be made
        (the command then runs without it, which is logged). POSIX: remembers the process, whose session `hit` counts
        (the caller started it in a session of its own); False, there is no job."""
        if os.name != "nt":
            self.leader = process
            return False
        try:
            self.job, self.port = _windows_job(process, self.memory, self.processes)
            return True
        except OSError as error:
            _m.log_event(f"Limites de la commande impossibles (objet job Windows) : {error!r}")
            return False

    def hit(self, output=b"", code=None):
        """The limit the command hit (MEMORY or PROCESSES), or None. Windows: what the job reported. POSIX: the
        processes of the command's session counted now, while it runs; the memory (and a fork backstop) read from the
        end of the output of a command that failed, when a limit was set."""
        if self._hit is None and self.port is not None:
            self._hit = _windows_messages(self.port)
        if self._hit is None and self._too_many_processes():
            self._hit = PROCESSES
        if self._hit is None and os.name != "nt" and self.active() and code not in (0, None):
            text = bytes(output[-20000:]).decode("utf-8", "replace")
            for kind, markers in _POSIX_MARKERS:
                if (kind == MEMORY and not self.memory) or (kind == PROCESSES and not self.processes):
                    continue
                if any(marker in text for marker in markers):
                    self._hit = kind
                    break
        return self._hit

    def _too_many_processes(self):
        """POSIX: more live processes in the command's session than the setting, while its leader runs."""
        leader = self.leader
        if not self.processes or leader is None or os.name == "nt" or leader.poll() is not None:
            return False
        count = session_process_count(leader.pid)
        return count is not None and count > self.processes

    def close(self, kill=False):
        """Close the job: with `kill`, every process still in it stops; without, they go on (no limit is lost: a
        process keeps the limits of its job)."""
        job, port, self.job, self.port = self.job, self.port, None, None
        if job is None:
            return
        kernel32 = _kernel32()
        if not kill:
            _set_limits(job, self.memory, self.processes, kill_on_close=False)
        kernel32.CloseHandle(job)
        if port is not None:
            kernel32.CloseHandle(port)


def _user_process_count():
    """How many processes this user has now (Linux /proc), or None where it cannot be read."""
    try:
        uid = os.getuid()
        return sum(1 for entry in os.scandir("/proc") if entry.name.isdigit() and _owner(entry) == uid)
    except (OSError, AttributeError):
        return None


def session_process_count(session):
    """The live processes (zombies left out) of the session `session` in /proc, or None where /proc cannot be read."""
    try:
        entries = [entry.name for entry in os.scandir("/proc") if entry.name.isdigit()]
    except OSError:
        return None
    count = 0
    for name in entries:
        try:
            with open(f"/proc/{name}/stat", "rb") as handle:
                # pid (comm) state ppid pgrp session ...: comm may hold spaces and parentheses, so cut after the last ")"
                fields = handle.read().rpartition(b")")[2].split()
            if fields[0] != b"Z" and int(fields[3]) == session:
                count += 1
        except (OSError, ValueError, IndexError):
            continue  # it ended meanwhile
    return count


def _owner(entry):
    try:
        return entry.stat(follow_symlinks=False).st_uid
    except OSError:
        return None


# ------------------------------------------------------------------------------------------------- Windows job objects
_LIMIT_ACTIVE_PROCESS = 0x8
_LIMIT_PROCESS_MEMORY = 0x100
_LIMIT_KILL_ON_JOB_CLOSE = 0x2000
_EXTENDED_LIMIT_INFORMATION = 9
_ASSOCIATE_COMPLETION_PORT = 7
_MSG_ACTIVE_PROCESS_LIMIT = 3
_MSG_PROCESS_MEMORY_LIMIT = 9
_MSG_JOB_MEMORY_LIMIT = 10


def _structures():
    from ctypes import wintypes

    class BasicLimits(ctypes.Structure):
        _fields_ = [
            ("PerProcessUserTimeLimit", ctypes.c_int64),
            ("PerJobUserTimeLimit", ctypes.c_int64),
            ("LimitFlags", wintypes.DWORD),
            ("MinimumWorkingSetSize", ctypes.c_size_t),
            ("MaximumWorkingSetSize", ctypes.c_size_t),
            ("ActiveProcessLimit", wintypes.DWORD),
            ("Affinity", ctypes.c_size_t),
            ("PriorityClass", wintypes.DWORD),
            ("SchedulingClass", wintypes.DWORD),
        ]

    class IoCounters(ctypes.Structure):
        _fields_ = [("c%d" % i, ctypes.c_uint64) for i in range(6)]

    class ExtendedLimits(ctypes.Structure):
        _fields_ = [
            ("Basic", BasicLimits),
            ("Io", IoCounters),
            ("ProcessMemoryLimit", ctypes.c_size_t),
            ("JobMemoryLimit", ctypes.c_size_t),
            ("PeakProcessMemoryUsed", ctypes.c_size_t),
            ("PeakJobMemoryUsed", ctypes.c_size_t),
        ]

    class CompletionPort(ctypes.Structure):
        _fields_ = [("CompletionKey", ctypes.c_void_p), ("CompletionPort", wintypes.HANDLE)]

    return ExtendedLimits, CompletionPort


def _kernel32():
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateJobObjectW.restype = wintypes.HANDLE
    kernel32.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
    kernel32.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    kernel32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    kernel32.CreateIoCompletionPort.restype = wintypes.HANDLE
    kernel32.CreateIoCompletionPort.argtypes = [wintypes.HANDLE, wintypes.HANDLE, ctypes.c_size_t, wintypes.DWORD]
    kernel32.GetQueuedCompletionStatus.argtypes = [
        wintypes.HANDLE,
        ctypes.POINTER(wintypes.DWORD),
        ctypes.POINTER(ctypes.c_size_t),
        ctypes.POINTER(ctypes.c_void_p),
        wintypes.DWORD,
    ]
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    return kernel32


def _set_limits(job, memory, processes, kill_on_close=True):
    extended_limits, _ = _structures()
    info = extended_limits()
    flags = _LIMIT_KILL_ON_JOB_CLOSE if kill_on_close else 0
    if memory:
        flags |= _LIMIT_PROCESS_MEMORY
        info.ProcessMemoryLimit = int(memory)
    if processes:
        flags |= _LIMIT_ACTIVE_PROCESS
        info.Basic.ActiveProcessLimit = int(processes)
    info.Basic.LimitFlags = flags
    return _kernel32().SetInformationJobObject(
        job, _EXTENDED_LIMIT_INFORMATION, ctypes.byref(info), ctypes.sizeof(info)
    )


def _windows_job(process, memory, processes):
    """A job with the limits and a completion port, the process assigned to it: (job, port). OSError on a failure."""
    kernel32 = _kernel32()
    _, completion_port = _structures()
    job = kernel32.CreateJobObjectW(None, None)
    if not job:
        raise ctypes.WinError(ctypes.get_last_error())
    port = None
    try:
        port = kernel32.CreateIoCompletionPort(ctypes.c_void_p(-1).value, None, 0, 1)
        if not port:
            raise ctypes.WinError(ctypes.get_last_error())
        association = completion_port(CompletionKey=None, CompletionPort=port)
        if not kernel32.SetInformationJobObject(
            job, _ASSOCIATE_COMPLETION_PORT, ctypes.byref(association), ctypes.sizeof(association)
        ):
            raise ctypes.WinError(ctypes.get_last_error())
        if not _set_limits(job, memory, processes):
            raise ctypes.WinError(ctypes.get_last_error())
        if not kernel32.AssignProcessToJobObject(job, int(process._handle)):
            raise ctypes.WinError(ctypes.get_last_error())
    except OSError:
        kernel32.CloseHandle(job)
        if port:
            kernel32.CloseHandle(port)
        raise
    return job, port


def _windows_messages(port):
    """Read the job's messages waiting on its port, without waiting: the limit hit, or None."""
    from ctypes import wintypes

    kernel32 = _kernel32()
    message, key, overlapped = wintypes.DWORD(), ctypes.c_size_t(), ctypes.c_void_p()
    found = None
    while kernel32.GetQueuedCompletionStatus(
        port, ctypes.byref(message), ctypes.byref(key), ctypes.byref(overlapped), 0
    ):
        if message.value in (_MSG_PROCESS_MEMORY_LIMIT, _MSG_JOB_MEMORY_LIMIT):
            found = found or MEMORY
        elif message.value == _MSG_ACTIVE_PROCESS_LIMIT:
            found = found or PROCESSES
    return found
