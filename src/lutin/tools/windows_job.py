"""Windows job objects: cap the memory of a command and of the processes it starts."""

import ctypes
import os

from .. import core as _m


def limit_process_memory(p, limite_octets):
    """Windows : le processus (et ceux qu'il lance ensuite) ne peut pas dépasser cette mémoire ; au-delà son allocation échoue et il s'arrête, le PC reste intact.
    Renvoie le handle du « job » à fermer ensuite, ou None (limite 0, autre système, ou échec : la commande tourne alors sans limite). Fonction non testée sur une vraie machine."""
    if os.name != "nt" or limite_octets <= 0:
        return None
    try:
        from ctypes import wintypes

        class Basique(ctypes.Structure):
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

        class Compteurs(ctypes.Structure):
            _fields_ = [("c%d" % i, ctypes.c_uint64) for i in range(6)]

        class Etendu(ctypes.Structure):
            _fields_ = [
                ("Basique", Basique),
                ("Compteurs", Compteurs),
                ("ProcessMemoryLimit", ctypes.c_size_t),
                ("JobMemoryLimit", ctypes.c_size_t),
                ("PeakProcessMemoryUsed", ctypes.c_size_t),
                ("PeakJobMemoryUsed", ctypes.c_size_t),
            ]

        k = ctypes.windll.kernel32
        k.CreateJobObjectW.restype = wintypes.HANDLE
        k.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
        k.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
        k.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
        job = k.CreateJobObjectW(None, None)
        if not job:
            return None
        info = Etendu()
        info.Basique.LimitFlags = 0x100  # JOB_OBJECT_LIMIT_PROCESS_MEMORY
        info.ProcessMemoryLimit = int(limite_octets)
        if not k.SetInformationJobObject(
            job, 9, ctypes.byref(info), ctypes.sizeof(info)
        ) or not k.AssignProcessToJobObject(job, int(p._handle)):
            k.CloseHandle(job)
            return None
        return job
    except Exception as erreur:  # noqa: BLE001
        _m.log_event(f"Limite de mémoire des commandes impossible : {erreur!r}")
        return None
