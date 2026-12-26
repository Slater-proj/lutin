"""What runs on Windows, read from the system itself: the processes, their command line, and the memory of the graphics card each one holds.

`tasklist` and PowerShell gave the same facts by starting a program: 1.5 s and up to 7 s each time, again every fifteen seconds while the
page is open. Here one reading takes a few milliseconds. Every function raises OSError when the system does not answer: the caller then goes
back to the programs. Only the right to ask for limited information is requested of a process, never the right to read its memory.
"""

import ctypes
import re

_PROCESSES = 5  # SystemProcessInformation
_COMMAND_LINE = 60  # ProcessCommandLineInformation (Windows 8.1 and later)
_TOO_SMALL = 0xC0000004
_LIMITED = 0x1000  # PROCESS_QUERY_LIMITED_INFORMATION
_MORE_DATA = 0x800007D2  # PDH_MORE_DATA
_LARGE = 0x00000400  # PDH_FMT_LARGE
_NO_CAP = 0x00008000  # PDH_FMT_NOCAP100


class _Text(ctypes.Structure):
    _fields_ = [("length", ctypes.c_ushort), ("room", ctypes.c_ushort), ("buffer", ctypes.c_void_p)]


class _Process(ctypes.Structure):
    _fields_ = [
        ("next", ctypes.c_uint32),
        ("threads", ctypes.c_uint32),
        ("private_set", ctypes.c_int64),
        ("hard_faults", ctypes.c_uint32),
        ("threads_peak", ctypes.c_uint32),
        ("cycles", ctypes.c_uint64),
        ("created", ctypes.c_int64),
        ("user_time", ctypes.c_int64),
        ("kernel_time", ctypes.c_int64),
        ("name", _Text),
        ("priority", ctypes.c_int32),
        ("pid", ctypes.c_void_p),
        ("parent", ctypes.c_void_p),
        ("handles", ctypes.c_uint32),
        ("session", ctypes.c_uint32),
        ("key", ctypes.c_size_t),
        ("virtual_peak", ctypes.c_size_t),
        ("virtual", ctypes.c_size_t),
        ("faults", ctypes.c_uint32),
        ("working_peak", ctypes.c_size_t),
        ("working", ctypes.c_size_t),
    ]


class _Value(ctypes.Structure):
    _fields_ = [("status", ctypes.c_uint32), ("large", ctypes.c_int64)]


class _Item(ctypes.Structure):
    _fields_ = [("name", ctypes.c_wchar_p), ("value", _Value)]


def _unsigned(code):
    return code & 0xFFFFFFFF


def _text(item):
    return ctypes.wstring_at(item.buffer, item.length // 2) if item.buffer and item.length else ""


def processes():
    """[(pid, parent, name, bytes in memory)] of every process, whoever it belongs to."""
    ask = ctypes.windll.ntdll.NtQuerySystemInformation
    room = 1 << 20
    for _ in range(8):  # the list grows between the two calls
        buffer = ctypes.create_string_buffer(room)
        needed = ctypes.c_uint32()
        code = _unsigned(ask(_PROCESSES, buffer, room, ctypes.byref(needed)))
        if code != _TOO_SMALL:
            break
        room = max(needed.value, room) + (1 << 16)
    if code:
        raise OSError("the list of the processes was refused (0x%08X)" % code)
    found = []
    at = 0
    while True:
        entry = _Process.from_buffer(buffer, at)
        if entry.pid:  # 0 is the idle time
            found.append((entry.pid, entry.parent or 0, _text(entry.name), entry.working))
        if not entry.next:
            return found
        at += entry.next


def origin(pid):
    """(path of the program, command line) of a process, "" for what the system keeps to itself."""
    kernel, ntdll = ctypes.windll.kernel32, ctypes.windll.ntdll
    kernel.OpenProcess.restype = ctypes.c_void_p
    handle = kernel.OpenProcess(_LIMITED, False, pid)
    if not handle:
        return "", ""
    handle = ctypes.c_void_p(handle)
    try:
        path = ctypes.create_unicode_buffer(32768)
        size = ctypes.c_uint32(len(path))
        exe = path.value if kernel.QueryFullProcessImageNameW(handle, 0, path, ctypes.byref(size)) else ""
        needed = ctypes.c_uint32()
        ntdll.NtQueryInformationProcess(handle, _COMMAND_LINE, None, 0, ctypes.byref(needed))
        if not 0 < needed.value < (1 << 20):
            return exe, ""
        buffer = ctypes.create_string_buffer(needed.value)
        if ntdll.NtQueryInformationProcess(handle, _COMMAND_LINE, buffer, needed.value, ctypes.byref(needed)):
            return exe, ""
        return exe, _text(_Text.from_buffer(buffer))
    finally:
        kernel.CloseHandle(handle)


def card_memory():
    """({pid: bytes on the card}, {pid: bytes of the computer lent to the card}). OSError when Windows does not count them."""
    pdh = ctypes.windll.pdh
    query = ctypes.c_void_p()
    if pdh.PdhOpenQueryW(None, 0, ctypes.byref(query)):
        raise OSError("the counters of Windows do not answer")
    try:
        counters = []
        for kind in ("Dedicated", "Shared"):
            counter = ctypes.c_void_p()
            path = "\\GPU Process Memory(*)\\%s Usage" % kind
            code = _unsigned(pdh.PdhAddEnglishCounterW(query, path, 0, ctypes.byref(counter)))
            if code:
                raise OSError("no counter of the memory of the card (0x%08X)" % code)
            counters.append(counter)
        code = _unsigned(pdh.PdhCollectQueryData(query))
        if code:
            raise OSError("the memory of the card was not counted (0x%08X)" % code)
        return tuple(_per_process(pdh, counter) for counter in counters)
    finally:
        pdh.PdhCloseQuery(query)


def _per_process(pdh, counter):
    size, count = ctypes.c_uint32(0), ctypes.c_uint32(0)
    wanted = _LARGE | _NO_CAP
    code = _unsigned(pdh.PdhGetFormattedCounterArrayW(counter, wanted, ctypes.byref(size), ctypes.byref(count), None))
    if code != _MORE_DATA:
        raise OSError("the memory of the card was not read (0x%08X)" % code)
    buffer = ctypes.create_string_buffer(size.value)
    code = _unsigned(pdh.PdhGetFormattedCounterArrayW(counter, wanted, ctypes.byref(size), ctypes.byref(count), buffer))
    if code:
        raise OSError("the memory of the card was not read (0x%08X)" % code)
    found = {}
    for item in (_Item * count.value).from_buffer(buffer):
        owner = re.match(r"pid_(\d+)_", item.name or "")
        if owner and item.value.status in (0, 1):  # valid, or new since the last reading
            found[int(owner[1])] = found.get(int(owner[1]), 0) + max(0, item.value.large)
    return found


def names():
    """[(name without .exe, bytes)] of every process, what `tasklist` gave."""
    return [(re.sub(r"\.exe$", "", name, flags=re.I), size) for _pid, _parent, name, size in processes() if name]


def chosen(pattern):
    """The processes whose name `pattern` matches, with their origin and what they hold: [{pid, ppid, nom, exe, cmd, ram, vram, shared}]."""
    kept = [entry for entry in processes() if pattern.match(entry[2])]
    if not kept:
        return []
    try:
        card, lent = card_memory()
    except OSError:  # no such counter on this Windows: unknown, not zero
        card = lent = None
    found = []
    for pid, parent, name, size in kept:
        exe, command = origin(pid)
        found.append(
            {
                "pid": pid,
                "ppid": parent,
                "nom": re.sub(r"\.exe$", "", name, flags=re.I),
                "exe": exe,
                "cmd": command[:1500],
                "ram": size,
                "vram": None if card is None else card.get(pid, 0),
                "shared": None if lent is None else lent.get(pid, 0),
            }
        )
    return found
