"""Machine detection: graphics card and its memory, RAM, processor, disks.

Every system read goes through a `lanceur` (a function that runs a command and returns its output): tests give it
recorded outputs of real machines, without depending on the PC running the tests. Nothing here writes to disk or opens
the network.
"""

import json
import os
import platform
import re
import shutil
import subprocess
from dataclasses import asdict, dataclass, field
from pathlib import Path

from .i18n import t as _t

GO = 1024**3
VENDORS = {"0x10de": "nvidia", "0x1002": "amd", "0x8086": "intel"}


@dataclass
class Gpu:
    """A graphics card as detected."""

    nom: str
    fabricant: str  # nvidia | amd | intel | apple | inconnu
    vram_go: float  # card memory (unified memory for Apple)
    libre_go: float = 0.0  # 0 = unknown
    source: str = ""  # where the figure comes from (useful to understand a detection error)


# Graphics cards built into the processor: Ollama does not use them (or badly), and their "memory" is only a share of
# the RAM. They are recognised by their name and are not used to choose models: a machine with only an integrated card
# is chosen like a machine without a card (the RAM counts). A card declared by hand (LUTIN_GPU) is always believed.
INTEGRATED = re.compile(
    r"\b(UHD|Iris|HD Graphics|Intel\(R\) Graphics|Arc\(TM\) Graphics|Arc Graphics|Radeon\(TM\) Graphics|Radeon Graphics|Radeon\(TM\) \d{3}M|Radeon \d{3}M|Vega \d+ Graphics|Vega Graphics)",
    re.I,
)


def integrated_is(g):
    """True if the card is built into the processor (and not declared by hand)."""
    return (
        g.fabricant in ("intel", "amd", "inconnu")
        and not g.source.startswith("déclarée")
        and bool(INTEGRATED.search(g.nom))
    )


@dataclass
class Disk:
    """A fixed disk with its free and total size."""

    racine: str
    libre_go: float
    total_go: float


@dataclass
class Profile:
    """What the machine is: system, processor, RAM, graphics cards, disks."""

    systeme: str = ""  # windows | linux | macos
    architecture: str = ""
    cpu: str = ""
    coeurs: int = 0
    ram_go: float = 0.0
    ram_libre_go: float = 0.0
    gpus: list = field(default_factory=list)
    disques: list = field(default_factory=list)

    def gpu_principal(self):
        """The card Ollama will most likely use: the largest memory, NVIDIA first at equal memory."""
        usable = [g for g in self.gpus if not integrated_is(g)]
        if not usable:
            return None
        return max(usable, key=lambda g: (g.vram_go, g.fabricant == "nvidia"))

    def gpus_integrees(self):
        """The graphics cards built into the processor."""
        return [g for g in self.gpus if integrated_is(g)]

    def budget_go(self):
        """The memory we accept to fill with a model.

        85% of the card (the desktop keeps a little); on a Mac the memory is shared; without a card, the RAM (60%).
        LUTIN_BUDGET_GO imposes it (server shared with other services: "8" = at most 8 GB for the models); a container
        memory limit is already taken into account in the RAM.
        """
        # The environment variable wins over the setting.
        wanted = impose_budget(os.environ.get("LUTIN_BUDGET_GO", "")) or impose_budget(USER_BUDGET())
        if wanted:
            return wanted
        g = self.gpu_principal()
        if g and g.fabricant == "apple":
            return round(g.vram_go * 0.75, 1)
        if g and g.fabricant in ("nvidia", "amd") and g.vram_go >= 3:
            return round(g.vram_go * 0.85, 1)
        return round(self.ram_go * 0.6, 1)

    def budget_impose(self):
        """The person fixed the models' memory themselves (LUTIN_BUDGET_GO or the setting).

        It is then a ceiling for the whole model, RAM included.
        """
        return bool(impose_budget(os.environ.get("LUTIN_BUDGET_GO", "")) or impose_budget(USER_BUDGET()))

    def sans_gpu(self):
        """True if there is no usable graphics card (integrated or too small ones do not count)."""
        g = self.gpu_principal()
        return not (g and (g.fabricant in ("nvidia", "amd", "apple") and g.vram_go >= 3))

    def classe(self):
        """The class of the machine from its budget: sans_gpu, petite, moyenne, grande or tres_grande."""
        budget = self.budget_go()
        if self.sans_gpu():
            return "sans_gpu"
        if budget < 10:  # cards of 4 to 11 GB
            return "petite"
        if budget < 18:  # 12 to 20 GB
            return "moyenne"
        if budget < 36:  # 24 to 40 GB
            return "grande"
        return "tres_grande"

    def resume(self):
        """One line describing the machine (processor, RAM, card)."""
        g = self.gpu_principal()
        card = (
            _t("{} ({:g} Go)").format(g.nom, g.vram_go)
            if g
            else (
                _t("carte intégrée au processeur, non utilisée")
                if self.gpus_integrees()
                else _t("aucune carte graphique utilisable")
            )
        )
        return _t("{} · {} Go de RAM · {}").format(self.cpu or _t("processeur inconnu"), round(self.ram_go), card)

    def en_dict(self):
        """The profile as a plain dict."""
        return asdict(self)

    @staticmethod
    def depuis_dict(d):
        """The profile rebuilt from the dict `en_dict` gave."""
        p = Profile(**{k: v for k, v in d.items() if k not in ("gpus", "disques")})
        p.gpus = [Gpu(**g) for g in d.get("gpus", [])]
        p.disques = [Disk(**x) for x in d.get("disques", [])]
        return p


# ---------------------------------------------------------------- reading commands


def launch(commande, timeout=8):
    """Run a command and return its text output ('' if absent, failing or too slow).

    A command that never answers (PowerShell while WMI is blocked) is not left behind: at the time limit it is stopped
    with everything it started, and on Windows it also dies with Lutin, whatever way Lutin ends (its job object)."""
    from . import process_limits

    try:
        process = subprocess.Popen(
            commande,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            errors="replace",
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            **({} if os.name == "nt" else {"start_new_session": True}),
        )
    except (OSError, subprocess.SubprocessError, ValueError):
        return ""
    limits, answered = process_limits.Limits(), False
    try:
        limits.attach(process)
        output, _ = process.communicate(timeout=timeout)
        answered = True
        return output if process.returncode == 0 else ""
    except (OSError, subprocess.SubprocessError, ValueError):
        return ""
    finally:
        if answered:
            limits.close()
        else:
            _stop(process, limits)


def _stop(process, limits):
    """Stop a command of `launch` and what it started, then give its pipe back."""
    if limits.job is not None:
        limits.close(kill=True)  # by the kernel, at once: taskkill may wait for the same WMI as the command
    else:
        from .tools.process import kill_tree

        kill_tree(process.pid)
    try:
        process.kill()
        process.communicate(timeout=5)
    except (OSError, subprocess.SubprocessError, ValueError):
        pass  # a program that left the tree still holds the pipe: do not wait for it


# ---------------------------------------------------------------- parsing outputs (pure functions, tested on recordings)


def parse_nvidia_smi(text):
    """`nvidia-smi --query-gpu=name,memory.total,memory.free --format=csv,noheader,nounits` -> list of Gpu (MB values)."""
    gpus = []
    for line in (text or "").splitlines():
        parts = [part.strip() for part in line.split(",")]
        if len(parts) < 2:
            continue
        try:
            total = float(parts[-2] if len(parts) >= 3 else parts[-1])
            free = float(parts[-1]) if len(parts) >= 3 else 0.0
        except ValueError:
            continue
        name = ", ".join(parts[:-2] if len(parts) >= 3 else parts[:-1]).strip() or "NVIDIA"
        gpus.append(Gpu(name, "nvidia", round(total / 1024, 1), round(free / 1024, 1), "nvidia-smi"))
    return gpus


def _vendor_from_name(name):
    lowered = name.lower()
    for word, vendor in (
        ("nvidia", "nvidia"),
        ("geforce", "nvidia"),
        ("quadro", "nvidia"),
        ("rtx", "nvidia"),
        ("amd", "amd"),
        ("radeon", "amd"),
        ("intel", "intel"),
        ("arc", "intel"),
        ("apple", "apple"),
    ):
        if word in lowered:
            return vendor
    return "inconnu"


def _integer_registry(value):
    """The Windows registry gives video memory either as an integer or as a list of bytes (little-endian)."""
    if isinstance(value, int):
        return value
    if isinstance(value, list) and value and all(isinstance(x, int) for x in value):
        return int.from_bytes(bytes(x & 255 for x in value), "little")
    return 0


SCRIPT_GPU_WINDOWS = (
    "$r=@(); "
    "Get-ItemProperty 'HKLM:\\SYSTEM\\CurrentControlSet\\Control\\Class\\{4d36e968-e325-11ce-bfc1-08002be10318}\\0*' -ErrorAction SilentlyContinue | "
    "ForEach-Object { if ($_.DriverDesc) { $r += [pscustomobject]@{ nom=$_.DriverDesc; octets=$_.'HardwareInformation.qwMemorySize' } } }; "
    "$c=@(Get-CimInstance Win32_VideoController -ErrorAction SilentlyContinue | ForEach-Object { [pscustomobject]@{ nom=$_.Name; adapter=$_.AdapterRAM } }); "
    "[pscustomobject]@{ registre=$r; wmi=$c } | ConvertTo-Json -Depth 4 -Compress"
)


def parse_gpus_windows(text):
    """Output of SCRIPT_GPU_WINDOWS.

    WMI's AdapterRAM field caps at 4 GB: the registry value (64 bits) is preferred when it exists.
    """
    try:
        data = json.loads(text or "{}")
    except ValueError:
        return []
    if not isinstance(data, dict):
        return []

    def as_list(x):
        return x if isinstance(x, list) else ([x] if x else [])

    registry = {}
    for item in as_list(data.get("registre")):
        name, size = str(item.get("nom") or "").strip(), _integer_registry(item.get("octets"))
        if name and size:
            registry[name] = size
    gpus = []
    for item in as_list(data.get("wmi")):
        name = str(item.get("nom") or "").strip()
        if not name or "basic render" in name.lower() or "remote" in name.lower() or "virtual" in name.lower():
            continue
        size, source = registry.get(name, 0), "registre"
        if not size:
            size, source = int(item.get("adapter") or 0), "wmi (plafonné à 4 Go)"
        gpus.append(Gpu(name, _vendor_from_name(name), round(size / GO, 1), 0.0, source))
    return gpus


def parse_declared_gpu(text):
    """A graphics card declared by hand (LUTIN_GPU variable, useful in a container or when detection fails).

    Forms: "24", "NVIDIA RTX 4090=24" or "Radeon RX 7900=20:amd".
    """
    text = (text or "").strip()
    if not text:
        return []
    name, _, rest = text.rpartition("=") if "=" in text else ("", "", text)
    vram, _, vendor_text = rest.partition(":")
    try:
        gb = float(vram.replace(",", "."))
    except ValueError:
        return []
    if not 0.5 <= gb <= 1024:
        return []
    name = name.strip() or "Carte déclarée"
    vendor = (
        vendor_text.strip().lower()
        if vendor_text.strip().lower() in ("nvidia", "amd", "intel", "apple")
        else (_vendor_from_name(name) if name != "Carte déclarée" else "nvidia")
    )
    return [Gpu(name, "nvidia" if vendor == "inconnu" else vendor, round(gb, 1), 0.0, "déclarée (LUTIN_GPU)")]


def read_gpus_linux(racine="/sys/class/drm"):
    """AMD/Intel/NVIDIA cards seen by the kernel (no tool to install). The memory comes from mem_info_vram_total (AMD)."""
    gpus = []
    base = Path(racine)
    if not base.is_dir():
        return gpus
    for card in sorted(base.glob("card[0-9]*")):
        if "-" in card.name:
            continue
        device = card / "device"
        try:
            vendor = VENDORS.get((device / "vendor").read_text().strip().lower(), "inconnu")
        except OSError:
            continue
        size = 0
        try:
            size = int((device / "mem_info_vram_total").read_text().strip())
        except (OSError, ValueError):
            pass
        gpus.append(Gpu(f"Carte {card.name[4:]} ({vendor})", vendor, round(size / GO, 1), 0.0, "sysfs"))
    return gpus


# ---------------------------------------------------------------- memory, processor, disks


def _ram_windows():
    import ctypes

    class MemoryStatus(ctypes.Structure):
        _fields_ = [
            ("length", ctypes.c_ulong),
            ("load", ctypes.c_ulong),
            ("total", ctypes.c_ulonglong),
            ("free", ctypes.c_ulonglong),
            ("e1", ctypes.c_ulonglong),
            ("e2", ctypes.c_ulonglong),
            ("e3", ctypes.c_ulonglong),
            ("e4", ctypes.c_ulonglong),
            ("e5", ctypes.c_ulonglong),
        ]

    status = MemoryStatus()
    status.length = ctypes.sizeof(status)
    if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
        return status.total / GO, status.free / GO
    return 0.0, 0.0


def name_cpu_linux(text):
    """The processor name from /proc/cpuinfo ("Intel(R) Core(TM) i7-1165G7"), or an empty string."""
    for line in (text or "").splitlines():
        if line.lower().startswith("model name") and ":" in line:
            return " ".join(line.split(":", 1)[1].split())
    return ""


def parse_meminfo(text):
    """/proc/meminfo -> (total, available) in GB."""
    values = {}
    for line in (text or "").splitlines():
        if ":" in line:
            key, rest = line.split(":", 1)
            parts = rest.split()
            if parts and parts[0].isdigit():
                values[key] = int(parts[0]) * 1024
    return values.get("MemTotal", 0) / GO, values.get("MemAvailable", values.get("MemFree", 0)) / GO


def cpus_available(racine="/sys/fs/cgroup"):
    """The number of processors this process can really use.

    The machine's cores, unless a container was given a limit (cpus: '6' in docker-compose).
    """
    count = os.cpu_count() or 0
    try:
        # cgroup v2: "600000 100000" = 6 processors; "max 100000" = no limit.
        quota, period = (Path(racine) / "cpu.max").read_text().split()[:2]
        if quota != "max" and int(period) > 0:
            return min(count, max(1, int(-(-int(quota) // int(period)))))
    except (OSError, ValueError):
        pass
    try:
        quota = int((Path(racine) / "cpu/cpu.cfs_quota_us").read_text().strip())  # cgroup v1
        period = int((Path(racine) / "cpu/cpu.cfs_period_us").read_text().strip())
        if quota > 0 and period > 0:
            count = min(count, max(1, int(-(-quota // period))))
    except (OSError, ValueError):
        pass
    return count


def _no_user_budget():
    return ""


# Replaced by core: the "budget_go" setting (in GB, 0 = automatic); this module does not read the settings itself.
USER_BUDGET = _no_user_budget


def impose_budget(text):
    """The budget the user wants (GB), or 0 if none was given or the value is absurd."""
    try:
        value = float(str(text).replace(",", ".").strip())
    except ValueError:
        return 0.0
    return round(value, 1) if 0.5 <= value <= 4096 else 0.0


def container_limit(racine="/sys/fs/cgroup"):
    """(limit, used) in GB of the memory of a container that was given a limit (mem_limit, --memory), else (0, 0).

    Without a limit, /proc/meminfo shows the host machine's RAM, not what the container may use.
    """
    base = Path(racine)
    # cgroup v2, then v1.
    for limit_file, usage_file in (
        ("memory.max", "memory.current"),
        ("memory/memory.limit_in_bytes", "memory/memory.usage_in_bytes"),
    ):
        try:
            raw = (base / limit_file).read_text().strip()
            if not raw.isdigit() or int(raw) >= 1 << 50:  # "max" or "unlimited" (v1: a huge number)
                continue
            return int(raw) / GO, int((base / usage_file).read_text().strip()) / GO
        except (OSError, ValueError):
            continue
    return 0.0, 0.0


def read_ram(systeme, launcher=launch):
    """(total, free) RAM in GB on this system; (0, 0) when it cannot be read."""
    if systeme == "windows":
        return _ram_windows()
    if systeme == "linux":
        try:
            total, available = parse_meminfo(Path("/proc/meminfo").read_text())
        except OSError:
            return 0.0, 0.0
        limit, used = container_limit()
        if limit and limit < total:  # limited container: that limit counts, not the machine's RAM
            total, available = limit, min(available, max(0.0, limit - used))
        return total, available
    if systeme == "macos":
        total = launcher(["sysctl", "-n", "hw.memsize"]).strip()
        return (int(total) / GO if total.isdigit() else 0.0), 0.0
    return 0.0, 0.0


def list_disks(systeme):
    """The fixed disks of the machine (and, in a container, the volumes), without duplicates."""
    roots = []
    if systeme == "windows":
        import ctypes

        mask = ctypes.windll.kernel32.GetLogicalDrives()
        for i in range(26):
            letter = chr(65 + i) + ":\\"
            # 3 = fixed disk (no USB key, network drive, CD).
            if mask & (1 << i) and ctypes.windll.kernel32.GetDriveTypeW(letter) == 3:
                roots.append(letter)
    else:
        # In a container, the volumes count.
        roots = ["/", str(Path.home())] + [
            x
            for x in (
                os.environ.get("LUTIN_HOME"),
                os.environ.get("OLLAMA_MODELS"),
                os.environ.get("LUTIN_WORKSPACE") or os.environ.get("LUTIN_TRAVAIL"),
            )
            if x and Path(x).exists()
        ]
    disks, seen = [], set()
    for root in roots:
        try:
            usage = shutil.disk_usage(root)
        except OSError:
            continue
        key = (usage.total, usage.free)
        if key in seen:
            continue
        seen.add(key)
        disks.append(Disk(root, round(usage.free / GO, 1), round(usage.total / GO, 1)))
    return disks


def demo_profile():
    """A fictitious machine (LUTIN_DEMO variable).

    The documentation screenshots never show the hardware or the paths of the person taking them.
    """
    return Profile(
        systeme="windows",
        architecture="amd64",
        cpu="AMD Ryzen 7 7700 8-Core Processor",
        coeurs=16,
        ram_go=32.0,
        ram_libre_go=21.4,
        gpus=[Gpu("NVIDIA GeForce RTX 4070", "nvidia", 12.0, 10.6, "démonstration")],
        disques=[Disk("C:\\", 412.0, 931.0)],
    )


def detect(launcher=launch):
    """The full profile of this machine."""
    if os.environ.get("LUTIN_DEMO"):
        return demo_profile()
    system = {"Windows": "windows", "Linux": "linux", "Darwin": "macos"}.get(
        platform.system(), platform.system().lower()
    )
    p = Profile(
        systeme=system,
        architecture=platform.machine().lower(),
        cpu=platform.processor() or "",
        coeurs=cpus_available(),
    )
    if system == "linux" and (not p.cpu or p.cpu in ("x86_64", "aarch64")):
        try:
            p.cpu = name_cpu_linux(Path("/proc/cpuinfo").read_text()) or p.cpu
        except OSError:
            pass
    p.ram_go, p.ram_libre_go = (round(x, 1) for x in read_ram(system, launcher))
    nvidia = (
        parse_nvidia_smi(
            launcher(["nvidia-smi", "--query-gpu=name,memory.total,memory.free", "--format=csv,noheader,nounits"])
        )
        if shutil.which("nvidia-smi")
        else []
    )
    others = []
    if system == "windows":
        others = parse_gpus_windows(launcher(["powershell", "-NoProfile", "-Command", SCRIPT_GPU_WINDOWS], 20))
        # nvidia-smi is more reliable for NVIDIA.
        others = [g for g in others if not (g.fabricant == "nvidia" and nvidia)]
    elif system == "linux":
        others = [g for g in read_gpus_linux() if not (g.fabricant == "nvidia" and nvidia)]
    elif system == "macos" and p.architecture in ("arm64", "aarch64"):
        others = [Gpu("Apple Silicon (mémoire partagée)", "apple", round(p.ram_go, 1), 0.0, "mémoire unifiée")]
    p.gpus = nvidia + others
    declared = parse_declared_gpu(os.environ.get("LUTIN_GPU", ""))
    if declared:
        p.gpus = declared  # the user's declaration wins over detection
    p.disques = list_disks(system)
    return p
