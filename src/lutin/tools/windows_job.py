"""Windows job objects: cap the memory of a command and of the processes it starts."""

import ctypes
import os

from ..core_proxy import lazy_core as _m  # core imports this module back: see core_proxy


def limit_process_memory(p, limite_octets):
    """Windows: the process (and those it starts later) cannot exceed this memory; beyond it the allocation fails and
    the process stops, the PC stays intact.

    Return the handle of the job, to close afterwards, or None (limit 0, another system, or a failure: the command then
    runs without a limit). This function has not been tested on a real machine.
    """
    if os.name != "nt" or limite_octets <= 0:
        return None
    try:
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
                ("Basique", BasicLimits),
                ("Compteurs", IoCounters),
                ("ProcessMemoryLimit", ctypes.c_size_t),
                ("JobMemoryLimit", ctypes.c_size_t),
                ("PeakProcessMemoryUsed", ctypes.c_size_t),
                ("PeakJobMemoryUsed", ctypes.c_size_t),
            ]

        kernel32 = ctypes.windll.kernel32
        kernel32.CreateJobObjectW.restype = wintypes.HANDLE
        kernel32.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
        kernel32.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
        kernel32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
        job = kernel32.CreateJobObjectW(None, None)
        if not job:
            return None
        info = ExtendedLimits()
        info.Basique.LimitFlags = 0x100  # JOB_OBJECT_LIMIT_PROCESS_MEMORY
        info.ProcessMemoryLimit = int(limite_octets)
        if not kernel32.SetInformationJobObject(
            job, 9, ctypes.byref(info), ctypes.sizeof(info)
        ) or not kernel32.AssignProcessToJobObject(job, int(p._handle)):
            kernel32.CloseHandle(job)
            return None
        return job
    except Exception as error:  # noqa: BLE001
        _m.log_event(f"Limite de mémoire des commandes impossible : {error!r}")
        return None
