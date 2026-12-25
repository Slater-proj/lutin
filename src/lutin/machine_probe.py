"""What the machine can hold and how fast it reads it (3.0, E.2): the facts the placement planner works on.

`hardware` names the parts of the machine (the card, the processor, the disks) and stays the source of the profile. This
module adds what a placement needs: exact bytes, the free part of each memory, their speed, the link of the card, the
kind of each disk and its measured read speed, and what Lutin leaves to the other programs.

Every figure is None when the system does not give it: the planner then takes a careful default and says it is one.
Nothing here needs administrator rights, writes a setting or opens the network. The commands go through a `launcher`,
so the tests replay the outputs of real machines.
"""

import json
import os
import re
import shutil
import threading
import time
from pathlib import Path

from . import app_context as _context, hardware

GIB = 1 << 30
MIB = 1 << 20

NVIDIA_FIELDS = "name,memory.total,memory.free,pcie.link.gen.max,pcie.link.width.max,driver_version"
# Useful bytes per second of one lane, by PCI Express generation (after the coding of the line, before the protocol).
PCIE_LANE = {1: 0.25e9, 2: 0.5e9, 3: 0.985e9, 4: 1.97e9, 5: 3.94e9, 6: 7.56e9}
# What a large copy really gets of it.
PCIE_SHARE = 0.8

SCRIPT_WINDOWS = (
    "$m=@(Get-CimInstance Win32_PhysicalMemory -EA SilentlyContinue | % { [pscustomobject]@{ "
    'speed=$_.ConfiguredClockSpeed; width=$_.DataWidth; slot="$($_.BankLabel) $($_.DeviceLocator)" } }); '
    "$d=@(Get-PhysicalDisk -EA SilentlyContinue | % { [pscustomobject]@{ "
    'id="$($_.DeviceId)"; media="$($_.MediaType)"; bus="$($_.BusType)" } }); '
    "$p=@(Get-Partition -EA SilentlyContinue | ? DriveLetter | % { [pscustomobject]@{ "
    'letter="$($_.DriveLetter)"; disk="$($_.DiskNumber)" } }); '
    "[pscustomobject]@{memory=$m;disks=$d;parts=$p} | ConvertTo-Json -Depth 4 -Compress"
)

# What the person does on the PC while the model runs (the question of the first launch), in bytes left to it.
# The memory counts everything that is not the model: the system, the desktop, the programs.
USES = ("nothing", "office", "games")
DEFAULT_USE = "office"
_RESERVES = {
    "nothing": {"vram": GIB // 2, "ram": 4 * GIB, "disk": 5 * GIB},
    "office": {"vram": GIB, "ram": 8 * GIB, "disk": 10 * GIB},
    "games": {"vram": 4 * GIB, "ram": 16 * GIB, "disk": 20 * GIB},
}
# On a small machine the reserve never takes more than this share of each memory.
_MOST = {
    "nothing": {"vram": 0.1, "ram": 0.25, "disk": 0.05},
    "office": {"vram": 0.15, "ram": 0.4, "disk": 0.1},
    "games": {"vram": 0.5, "ram": 0.6, "disk": 0.2},
}


# ---------------------------------------------------------------- reading the outputs (pure functions)


def _number(text):
    """The first number of `text` ("16.0 GT/s PCIe", "[N/A]"), or None."""
    found = re.search(r"\d+(?:\.\d+)?", str(text))
    return float(found.group()) if found else None


def pcie_speed(generation, lanes):
    """The bytes per second a large copy gets on this link, or None."""
    if not lanes or generation not in PCIE_LANE:
        return None
    return round(PCIE_LANE[generation] * lanes * PCIE_SHARE)


def parse_nvidia(text):
    """The cards of `nvidia-smi --query-gpu=NVIDIA_FIELDS --format=csv,noheader,nounits` (sizes in MiB)."""
    cards = []
    for line in (text or "").splitlines():
        parts = [part.strip() for part in line.split(",")]
        if len(parts) < 6:
            continue
        name = ", ".join(parts[:-5])
        total, free, generation, lanes = (_number(part) for part in parts[-5:-1])
        if not total:
            continue
        cards.append(
            {
                "name": name or "NVIDIA",
                "vendor": "nvidia",
                "integrated": False,
                "vram_total": round(total * MIB),
                "vram_free": None if free is None else round(free * MIB),
                "link_speed": pcie_speed(int(generation or 0), int(lanes or 0)),
                "memory_speed": None,
                "driver": parts[-1] if _number(parts[-1]) else "",
            }
        )
    return cards


def _listed(value):
    """`value` as a list of dictionaries: PowerShell writes a list of one item as the item alone."""
    items = value if isinstance(value, list) else [value]
    return [item for item in items if isinstance(item, dict)]


def _channels(modules):
    """The width in bits of the memory, all channels together.

    Modules that name their channel are counted by it. Others: a desktop or laptop processor has 128 bits, reached with
    two modules; four modules do not double it."""
    named = {}
    for module in modules:
        found = re.search(r"(?:controller\s*\d+\W*)?channel\s*\W?([A-Z0-9])", str(module.get("slot")), re.IGNORECASE)
        if not found:
            break
        named[found.group().upper()] = _number(module.get("width")) or 64
    else:
        if named:
            return int(sum(named.values()))
    return int(min(128, sum(_number(module.get("width")) or 64 for module in modules)))


def memory_speed(modules):
    """The bytes per second of the memory at its best, from its modules [{speed (MT/s), width (bits), slot}]."""
    speeds = [speed for speed in (_number(module.get("speed")) for module in modules) if speed]
    if not speeds:
        return None
    return round(min(speeds) * 1e6 * _channels(modules) / 8)


def _disk_kind(media, bus):
    media, bus = str(media).lower(), str(bus).lower()
    if "nvme" in bus or bus == "17":
        return "nvme"
    if media in ("ssd", "4"):
        return "ssd"
    if media in ("hdd", "3"):
        return "hdd"
    return "unknown"


def parse_windows(text):
    """({"C": kind of its disk}, bytes per second of the memory or None) from the output of SCRIPT_WINDOWS."""
    try:
        data = json.loads(text or "{}")
    except ValueError:
        return {}, None
    if not isinstance(data, dict):
        return {}, None
    kinds = {str(disk.get("id")): _disk_kind(disk.get("media"), disk.get("bus")) for disk in _listed(data.get("disks"))}
    letters = {
        str(part.get("letter")).upper(): kinds.get(str(part.get("disk")), "unknown")
        for part in _listed(data.get("parts"))
    }
    return letters, memory_speed(_listed(data.get("memory")))


def parse_dmidecode(text):
    """The modules of `dmidecode -t 17` (Linux, when Lutin may run it): [{speed, width, slot}]."""
    modules = []
    for block in (text or "").split("Memory Device")[1:]:
        fields = dict(re.findall(r"^\s*([^:\n]+):\s*(.+?)\s*$", block, re.MULTILINE))
        speed = _number(fields.get("Configured Memory Speed") or fields.get("Configured Clock Speed") or "")
        if speed and _number(fields.get("Size", "")):
            slot = f"{fields.get('Bank Locator', '')} {fields.get('Locator', '')}"
            modules.append({"speed": speed, "width": _number(fields.get("Data Width", "")) or 64, "slot": slot})
    return modules


def parse_commit(text):
    """(limit, free) in bytes of what Linux lets programs reserve, from /proc/meminfo; (None, None) when it does not
    count it (the default setting: only the memory itself limits)."""
    values = {key: int(number) * 1024 for key, number in re.findall(r"^(\w+):\s+(\d+) kB", text or "", re.MULTILINE)}
    if "CommitLimit" not in values or "Committed_AS" not in values:
        return None, None
    return values["CommitLimit"], max(0, values["CommitLimit"] - values["Committed_AS"])


# ---------------------------------------------------------------- reading the machine


def _nvml_memory_speeds():
    """The bytes per second of the memory of each NVIDIA card, from the library its driver installs; [] without it.

    The clock counts one of the two transfers of a cycle: a card of 7,501 MHz on 192 bits reads 360 GB/s."""
    import ctypes

    try:
        library = ctypes.CDLL("nvml.dll" if os.name == "nt" else "libnvidia-ml.so.1")
    except OSError:
        return []
    try:
        if library.nvmlInit_v2() != 0:
            return []
        try:
            count, speeds = ctypes.c_uint(), []
            if library.nvmlDeviceGetCount_v2(ctypes.byref(count)) != 0:
                return []
            for index in range(min(count.value, 64)):
                device, width, clock = ctypes.c_void_p(), ctypes.c_uint(), ctypes.c_uint()
                known = (
                    library.nvmlDeviceGetHandleByIndex_v2(index, ctypes.byref(device)) == 0
                    and library.nvmlDeviceGetMemoryBusWidth(device, ctypes.byref(width)) == 0
                    and library.nvmlDeviceGetMaxClockInfo(device, 2, ctypes.byref(clock)) == 0
                )
                speeds.append(round(clock.value * 1e6 * 2 * width.value / 8) or None if known else None)
            return speeds
        finally:
            library.nvmlShutdown()
    except AttributeError:  # an old driver, without one of these functions
        return []


def read_sysfs_cards(root="/sys/class/drm"):
    """The AMD and Intel cards the Linux kernel shows, with what it knows of their memory and their link."""

    def text(path):
        try:
            return path.read_text().strip()
        except OSError:
            return ""

    cards, base = [], Path(root)
    if not base.is_dir():
        return cards
    for card in sorted(base.glob("card[0-9]*")):
        if "-" in card.name:
            continue
        device = card / "device"
        vendor = hardware.VENDORS.get(text(device / "vendor").lower())
        if vendor not in ("amd", "intel"):
            continue
        total, used = _number(text(device / "mem_info_vram_total")), _number(text(device / "mem_info_vram_used"))
        transfer, lanes = _number(text(device / "max_link_speed")), _number(text(device / "max_link_width"))
        generation = {2.5: 1, 5.0: 2, 8.0: 3, 16.0: 4, 32.0: 5, 64.0: 6}.get(transfer, 0)
        cards.append(
            {
                "name": f"{vendor.upper() if vendor == 'amd' else vendor.capitalize()} ({card.name})",
                "vendor": vendor,
                # A graphics part of the processor shows no memory of its own, or the small share the firmware gives it.
                "integrated": not total or total <= 2 * GIB,
                "vram_total": int(total or 0),
                "vram_free": int(total - used) if total and used is not None else None,
                "link_speed": pcie_speed(generation, int(lanes or 0)),
                "memory_speed": None,
            }
        )
    return cards


def _windows_memory():
    """(total, free, limit of what programs may reserve, what is left of it) in bytes."""
    import ctypes

    class Status(ctypes.Structure):
        _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong)] + [
            (name, ctypes.c_ulonglong)
            for name in ("total", "free", "commit", "commit_free", "space", "space_free", "extended")
        ]

    status = Status(length=ctypes.sizeof(Status))
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
        return 0, 0, None, None
    return status.total, status.free, status.commit, status.commit_free


# What stays free on the system disk when the page file of Windows grows.
SYSTEM_DISK_LEFT = 5 * GIB


def page_file_room(total, limit, disk_total, disk_free):
    """The bytes by which Windows can still enlarge its page file, hence what it can promise to programs.

    It does so by itself when a program asks for more, up to three times the memory or an eighth of the disk, and never
    past the free room of the disk: on a full system disk there is nothing left to give."""
    most = min(3 * total, disk_total // 8)
    return max(0, min(most - max(0, limit - total), disk_free - SYSTEM_DISK_LEFT))


def read_memory(system, launcher=hardware.launch):
    """{"total", "free", "commit_limit", "commit_free"} of the memory, in bytes."""
    limit = room = None
    if system == "windows":
        total, free, limit, room = _windows_memory()
    else:
        total, free = (round(value * GIB) for value in hardware.read_ram(system, launcher))
        if system == "linux":
            try:
                # 2: the kernel refuses to promise more than the limit. Otherwise the limit is only written there.
                if Path("/proc/sys/vm/overcommit_memory").read_text().strip() == "2":
                    limit, room = parse_commit(Path("/proc/meminfo").read_text())
            except OSError:
                pass
    return {"total": total, "free": free or None, "commit_limit": limit, "commit_free": room}


def _linux_disk_kind(path, root="/sys/dev/block"):
    """The kind of the disk that holds `path`: the block device, then the disk its partition belongs to."""
    try:
        device = os.stat(path).st_dev
        block = (Path(root) / f"{os.major(device)}:{os.minor(device)}").resolve(strict=True)
    except (OSError, AttributeError):
        return "unknown"  # a container's own file system, a network folder
    for folder in (block, block.parent):
        try:
            turning = (folder / "queue" / "rotational").read_text().strip()
        except OSError:
            continue
        return "nvme" if folder.name.startswith("nvme") else "hdd" if turning == "1" else "ssd"
    return "unknown"


def _existing(path):
    """`path`, or its first parent that exists: the folder of the models may not have been created yet."""
    path = Path(path)
    for folder in (path, *path.parents):
        if folder.exists():
            return folder
    return path


def disk_of(path, system, letters):
    """{"path", "kind", "total", "free"} of the disk that will hold the file or folder `path`."""
    folder = _existing(path)
    kind = "unknown"
    if system == "windows":
        import ctypes

        drive = folder.resolve().drive
        network = drive.startswith("\\\\") or ctypes.windll.kernel32.GetDriveTypeW(drive + "\\") == 4
        kind = "network" if network else letters.get(drive[:1].upper(), "unknown")
    elif system == "linux":
        kind = _linux_disk_kind(folder)
    elif system == "macos":
        kind = "ssd"
    try:
        usage = shutil.disk_usage(folder)
        total, free = usage.total, usage.free
    except OSError:
        total = free = None
    return {"path": str(path), "kind": kind, "total": total, "free": free}


_lock = threading.Lock()
_fixed = {}  # what does not change while Lutin runs: "letters", "memory_speed", "card_speeds"
_reads = {}  # path of a folder -> bytes per second measured on its disk


def _fixed_facts(system, launcher):
    """The facts asked once: the script of Windows takes several seconds."""
    with _lock:
        if _fixed:
            return dict(_fixed)
    letters, speed = {}, None
    if system == "windows":
        letters, speed = parse_windows(launcher(["powershell", "-NoProfile", "-Command", SCRIPT_WINDOWS], 30))
    elif system == "linux" and shutil.which("dmidecode"):
        speed = memory_speed(parse_dmidecode(launcher(["dmidecode", "-t", "17"])))
    facts = {"letters": letters, "memory_speed": speed, "card_speeds": _nvml_memory_speeds()}
    with _lock:
        _fixed.update(facts)
    return facts


def _cards(system, profile, speeds, launcher):
    """Every card, the figures of the driver first, the others from the profile already read."""
    nvidia = []
    if shutil.which("nvidia-smi"):
        nvidia = parse_nvidia(launcher(["nvidia-smi", f"--query-gpu={NVIDIA_FIELDS}", "--format=csv,noheader,nounits"]))
    for card, speed in zip(nvidia, speeds, strict=False):
        card["memory_speed"] = speed
    if any(gpu.source.startswith("déclarée") for gpu in profile.gpus):
        nvidia, others = [], profile.gpus  # a card declared by hand replaces the detection, as in the profile
    else:
        others = [gpu for gpu in profile.gpus if not (gpu.fabricant == "nvidia" and nvidia)]
        if system == "linux":
            listed = read_sysfs_cards()
            others = [gpu for gpu in others if gpu.fabricant not in ("amd", "intel")]
            nvidia += listed
    return nvidia + [_from_gpu(gpu) for gpu in others]


def _from_gpu(gpu):
    """A card as the profile knows it."""
    return {
        "name": gpu.nom,
        "vendor": gpu.fabricant,
        "integrated": hardware.integrated_is(gpu),
        "vram_total": round(gpu.vram_go * GIB),
        "vram_free": round(gpu.libre_go * GIB) or None,
        "link_speed": None,
        "memory_speed": None,
        "driver": "",
    }


def probe(models_folder, profile=None, launcher=hardware.launch):
    """The facts of this machine for a model kept in `models_folder`. All sizes in bytes, speeds in bytes per second."""
    profile = profile or hardware.detect(launcher)
    system = profile.systeme
    if os.environ.get("LUTIN_DEMO"):
        return _demo(profile, models_folder)
    fixed = _fixed_facts(system, launcher)
    memory = dict(read_memory(system, launcher), speed=fixed["memory_speed"])
    cards = _cards(system, profile, fixed["card_speeds"], launcher)
    disk = dict(disk_of(models_folder, system, fixed["letters"]), read_speed=_reads.get(str(models_folder)))
    return {
        "system": system,
        "cards": cards,
        "memory": memory,
        "disk": disk,
        "unified": any(card["vendor"] == "apple" for card in cards),
        # The NVIDIA driver of Windows moves to the memory, without a word, what overflows the card: everything slows
        # down instead of failing. The setting that forbids it is in the driver's own base, which Lutin does not read.
        "silent_overflow": system == "windows" and any(card["vendor"] == "nvidia" for card in cards),
    }


def from_profile(profile, models_folder=None):
    """The same facts from the profile alone, at once: no command is run, the speeds are not known."""
    if os.environ.get("LUTIN_DEMO"):
        return _demo(profile, models_folder or "")
    path = str(models_folder or "")
    holding = [disk for disk in profile.disques if path.lower().startswith(disk.racine.lower())] or profile.disques[:1]
    # The deepest root that holds the folder (« /data » before « / »).
    disk = max(holding, key=lambda one: len(one.racine), default=None)
    return {
        "system": profile.systeme,
        "cards": [_from_gpu(gpu) for gpu in profile.gpus],
        "memory": {
            "total": round(profile.ram_go * GIB),
            "free": round(profile.ram_libre_go * GIB) or None,
            "commit_limit": None,
            "commit_free": None,
            "speed": None,
        },
        "disk": {
            "path": path,
            "kind": "unknown",
            "total": round(disk.total_go * GIB) if disk else None,
            "free": round(disk.libre_go * GIB) if disk else None,
            "read_speed": None,
        },
        "unified": any(gpu.fabricant == "apple" for gpu in profile.gpus),
        "silent_overflow": profile.systeme == "windows" and any(gpu.fabricant == "nvidia" for gpu in profile.gpus),
    }


def _demo(profile, models_folder):
    """The fictitious machine of the screenshots, at the figures of its parts."""
    return {
        "system": profile.systeme,
        "cards": [
            {
                "name": gpu.nom,
                "vendor": gpu.fabricant,
                "integrated": False,
                "vram_total": round(gpu.vram_go * GIB),
                "vram_free": round(gpu.libre_go * GIB),
                "link_speed": pcie_speed(4, 16),
                "memory_speed": round(504e9),
            }
            for gpu in profile.gpus
        ],
        "memory": {
            "total": round(profile.ram_go * GIB),
            "free": round(profile.ram_libre_go * GIB),
            "commit_limit": round((profile.ram_go + 8) * GIB),
            "commit_free": round((profile.ram_libre_go + 8) * GIB),
            "speed": round(83.2e9),
        },
        "disk": {
            "path": str(models_folder),
            "kind": "nvme",
            "total": round(profile.disques[0].total_go * GIB),
            "free": round(profile.disques[0].libre_go * GIB),
            "read_speed": round(5.8e9),
        },
        "unified": False,
        "silent_overflow": True,
    }


# ---------------------------------------------------------------- what is left to the other programs


def reserve(facts, use=DEFAULT_USE, chosen=None):
    """{"vram", "ram", "disk"}: the bytes left to the rest of the PC for this use of it.

    `chosen` holds the values the person set with the sliders ({"ram": bytes}); each wins over the use."""
    use = use if use in USES else DEFAULT_USE
    sizes = {
        "vram": max((card["vram_total"] for card in facts["cards"] if not card["integrated"]), default=0),
        "ram": facts["memory"]["total"] or 0,
        "disk": facts["disk"]["total"] or 0,
    }
    kept = {}
    for name, size in sizes.items():
        wanted = (chosen or {}).get(name)
        if isinstance(wanted, (int, float)) and not isinstance(wanted, bool) and wanted >= 0:
            kept[name] = min(round(wanted), size)
        else:
            kept[name] = min(_RESERVES[use][name], round(size * _MOST[use][name]))
    return kept


# ---------------------------------------------------------------- the read speed of the disk

READ_SECONDS = 5.0
READ_BLOCK = 4 * MIB
READ_THREADS = 4
# A smaller file does not tell anything: a few blocks, often kept in the memory of the disk itself.
READ_LEAST = 256 * MIB


class _DirectFile:
    """A file read without the system's cache, by whole blocks at a given place; closed by `close`."""

    def __init__(self, path):
        self._windows = os.name == "nt"
        if self._windows:
            import ctypes
            from ctypes import wintypes

            self._api = ctypes.WinDLL("kernel32", use_last_error=True)
            self._api.CreateFileW.restype = wintypes.HANDLE
            self._api.CreateFileW.argtypes = [
                wintypes.LPCWSTR,
                wintypes.DWORD,
                wintypes.DWORD,
                ctypes.c_void_p,
                wintypes.DWORD,
                wintypes.DWORD,
                wintypes.HANDLE,
            ]
            self._api.ReadFile.argtypes = [
                wintypes.HANDLE,
                ctypes.c_void_p,
                wintypes.DWORD,
                ctypes.POINTER(wintypes.DWORD),
                ctypes.c_void_p,
            ]
            self._api.CloseHandle.argtypes = [wintypes.HANDLE]
            read, share_all, existing, unbuffered = 0x80000000, 7, 3, 0x20000000
            self._handle = self._api.CreateFileW(str(path), read, share_all, None, existing, unbuffered, None)
            if self._handle in (None, ctypes.c_void_p(-1).value):
                raise ctypes.WinError(ctypes.get_last_error())
        else:
            flag = getattr(os, "O_DIRECT", 0)
            self._handle = os.open(path, os.O_RDONLY | flag)
            if not flag:
                try:
                    import fcntl

                    fcntl.fcntl(self._handle, fcntl.F_NOCACHE, 1)  # macOS
                except (ImportError, AttributeError, OSError):
                    os.close(self._handle)
                    raise OSError("no direct read on this system") from None

    def read_into(self, buffer, offset):
        """Read a block into `buffer` (an anonymous mmap: its address is aligned as the disk wants); its length."""
        if not self._windows:
            return os.preadv(self._handle, [buffer], offset)
        import ctypes
        from ctypes import wintypes

        class Overlapped(ctypes.Structure):
            _fields_ = [
                ("internal", ctypes.c_void_p),
                ("internal_high", ctypes.c_void_p),
                ("offset", wintypes.DWORD),
                ("offset_high", wintypes.DWORD),
                ("event", wintypes.HANDLE),
            ]

        place = Overlapped(offset=offset & 0xFFFFFFFF, offset_high=offset >> 32)
        done = wintypes.DWORD()
        view = (ctypes.c_char * len(buffer)).from_buffer(buffer)
        try:
            if not self._api.ReadFile(
                self._handle, ctypes.byref(view), len(buffer), ctypes.byref(done), ctypes.byref(place)
            ):
                raise ctypes.WinError(ctypes.get_last_error())
        finally:
            del view  # the buffer cannot be closed while a view holds it
        return done.value

    def close(self):
        if self._windows:
            self._api.CloseHandle(self._handle)
        else:
            os.close(self._handle)


def measure_read(path, seconds=READ_SECONDS, open_direct=_DirectFile):
    """The bytes per second read in the file at `path`, past the system's cache, for `seconds`; None when it cannot.

    Several blocks are asked at once, as an engine does that streams its experts. The file is only read."""
    import mmap

    try:
        blocks = os.path.getsize(path) // READ_BLOCK
    except OSError:
        return None
    if blocks < 1:
        return None
    done, failed, lock = [0], [], threading.Lock()
    started = time.perf_counter()
    # Blocks far from each other, in an order that does not repeat before the whole file is read.
    step = next(step for step in range(max(1, blocks * 5 // 8), 2 * blocks + 2) if _prime_together(step, blocks))
    turn = [0]

    def work():
        file = buffer = None
        try:
            file = open_direct(path)
            buffer = mmap.mmap(-1, READ_BLOCK)
            while time.perf_counter() - started < seconds:
                with lock:
                    number, turn[0] = turn[0], turn[0] + 1
                length = file.read_into(buffer, number * step % blocks * READ_BLOCK)
                with lock:
                    done[0] += length
        except OSError as error:
            failed.append(error)
        finally:
            if buffer is not None:
                buffer.close()
            if file is not None:
                file.close()

    threads = [threading.Thread(target=work, daemon=True) for _ in range(READ_THREADS)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    elapsed = time.perf_counter() - started
    if failed or not done[0]:
        return None
    return round(done[0] / elapsed)


def _prime_together(one, other):
    import math

    return math.gcd(one, other) == 1


def largest_file(folder):
    """The largest model file under `folder` that a measure can read, or None."""
    best = (READ_LEAST - 1, None)
    try:
        for path in Path(folder).rglob("*"):
            if path.suffix.lower() in (".gguf", ".safetensors") or path.name.startswith("sha256-"):
                try:
                    best = max(best, (path.stat().st_size, path), key=lambda pair: pair[0])
                except OSError:
                    continue
    except OSError:
        pass
    return best[1]


def measure_disk(models_folder, seconds=READ_SECONDS):
    """Measure the disk of the models on the largest model already there; None when there is none, or no direct read.

    The result is kept for the plans that follow."""
    path = largest_file(models_folder)
    speed = measure_read(path, seconds) if path else None
    if speed:
        with _lock:
            _reads[str(models_folder)] = speed
    return speed


# The state this module keeps, declared for a new context and its conformance test (ADR 0014, stage 3).
_context.register(__name__, _fixed, _reads)
