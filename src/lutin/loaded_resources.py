"""What is loaded in memory right now, and how to unload it: Ollama models, the llama.cpp server, ComfyUI, and the
programs that use the most memory.

The Health page shows the "RAM used / video memory used" figures. This module says WHAT occupies them and offers a
button for each thing Lutin knows how to unload. Nothing is ever unloaded without a click.
- Ollama: each loaded model (size, share on the graphics card, expiry time); unload = `keep_alive: 0`.
- llama.cpp run by Lutin: the server and the model (or the router); unload = stop the server (it restarts on demand).
- ComfyUI: the video memory its cache keeps; unload = POST /free (models and cache released).
- Heaviest programs: for information only (Lutin does not close other programs).
No dependency: measures through ctypes (Windows), /proc (Linux) or ps (macOS)."""

import ctypes
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

from . import engine_memory, engines, windows_processes
from .i18n import t as _t
from . import app_context as _context

RE_MODEL = re.compile(r"^[A-Za-z0-9_./:@+-]{1,200}$")
KNOWN = {
    "ollama": "Ollama",
    "ollama app": "Ollama",
    "ollama_llama_server": "Ollama (modèle)",
    "llama-server": "llama.cpp",
    "llama-swap": "llama-swap",
    "vllm": "vLLM",
    "lm studio": "LM Studio",
    "lmstudio": "LM Studio",
    "python": "Python (ComfyUI, scripts…)",
    "pythonw": "Python (ComfyUI, scripts…)",
    "python3": "Python (ComfyUI, scripts…)",
    "comfyui": "ComfyUI",
}
MEMO = {"t": 0.0, "v": [], "gpu_t": 0.0, "gpu": {}}
GB = 1024**3


def _request_json(url, body=None, delay=3):
    from . import local_ports

    # A stopped local server is known at once (on Windows a refused connection costs 2 s).
    local_ports.check(url)
    req = urllib.request.Request(
        url,
        data=None if body is None else json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="GET" if body is None else "POST",
    )
    with urllib.request.urlopen(req, timeout=delay) as r:
        text = r.read().decode("utf-8", "replace")
    return json.loads(text) if text.strip() else {}


def address_ollama():
    """The address of the Ollama server (core.OLLAMA)."""
    from . import core as _m

    return _m.OLLAMA


def address_comfy():
    """The address of ComfyUI: COMFY_URL, or the local default port."""
    return os.environ.get("COMFY_URL", "http://127.0.0.1:8188").rstrip("/")


# --------------------------------------------------------------------------- memory of one program, list of programs


def memory_process(pid, peak=False):
    """Bytes of RAM (working set) used by this process, or None. `peak`: the most it has used since it started."""
    try:
        if os.name == "nt":

            class Counters(ctypes.Structure):
                _fields_ = [
                    ("cb", ctypes.c_ulong),
                    ("PageFaultCount", ctypes.c_ulong),
                    ("PeakWorkingSetSize", ctypes.c_size_t),
                    ("WorkingSetSize", ctypes.c_size_t),
                    ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                    ("PagefileUsage", ctypes.c_size_t),
                    ("PeakPagefileUsage", ctypes.c_size_t),
                ]

            kernel = ctypes.windll.kernel32
            kernel.OpenProcess.restype = ctypes.c_void_p
            handle = kernel.OpenProcess(0x1000 | 0x0010, False, int(pid))
            if not handle:
                return None
            try:
                counters = Counters()
                counters.cb = ctypes.sizeof(counters)
                ok = ctypes.windll.psapi.GetProcessMemoryInfo(
                    ctypes.c_void_p(handle), ctypes.byref(counters), counters.cb
                )
                return int(counters.PeakWorkingSetSize if peak else counters.WorkingSetSize) if ok else None
            finally:
                kernel.CloseHandle(ctypes.c_void_p(handle))
        for line in Path(f"/proc/{int(pid)}/status").read_text(errors="replace").splitlines():
            if line.startswith("VmHWM:" if peak else "VmRSS:"):
                return int(line.split()[1]) * 1024
    except (OSError, ValueError, AttributeError):
        pass
    return None


def parse_tasklist(text):
    """Output of `tasklist /FO CSV /NH` -> [(name without .exe, bytes)]. The last field is the memory ("123 456 Ko" or
    "123,456 K" depending on the language): only its digits count."""
    out = []
    for line in text.splitlines():
        fields = [c.strip('"') for c in re.findall(r'"([^"]*)"', line)]
        if len(fields) < 5:
            continue
        digits = re.sub(r"\D", "", fields[-1])
        if digits:
            out.append((re.sub(r"\.exe$", "", fields[0], flags=re.I), int(digits) * 1024))
    return out


def parse_ps(text):
    """Output of `ps -axo rss=,comm=` -> [(name, bytes)] (RSS in KB)."""
    out = []
    for line in text.splitlines():
        m = re.match(r"^\s*(\d+)\s+(.+?)\s*$", line)
        if m:
            out.append((Path(m.group(2)).name, int(m.group(1)) * 1024))
    return out


def read_proc(root="/proc"):
    """[(name, bytes)] of all readable processes in /proc (Linux)."""
    out = []
    try:
        dirs = [d for d in Path(root).iterdir() if d.name.isdigit()]
    except OSError:
        return out
    for d in dirs:
        try:
            name, rss = "", 0
            for line in (d / "status").read_text(errors="replace").splitlines():
                if line.startswith("Name:"):
                    name = line.split(None, 1)[1].strip()
                elif line.startswith("VmRSS:"):
                    rss = int(line.split()[1]) * 1024
            if name and rss:
                out.append((name, rss))
        except (OSError, ValueError, IndexError):
            continue
    return out


PROCESS_MEMO = {"t": -99.0, "v": None}


def list_process(launcher=subprocess.run):
    """[(name, bytes)] of the processes on the machine (one per process; grouped later). [] when unknown. Cached for 2
    seconds when the real runner is used: one reading of the Health page asks for it twice."""
    if launcher is subprocess.run and PROCESS_MEMO["v"] is not None and time.monotonic() - PROCESS_MEMO["t"] < 2:
        return PROCESS_MEMO["v"]
    found = _list_process(launcher)
    if launcher is subprocess.run:
        PROCESS_MEMO.update(t=time.monotonic(), v=found)
    return found


def _from_windows(read, *args):
    """What Windows itself answers, None when it does not (an older or a locked one): a program is then asked instead."""
    try:
        return read(*args)
    except (OSError, AttributeError, ValueError):
        return None


def _list_process(launcher):
    try:
        if os.name == "nt":
            if launcher is subprocess.run:
                found = _from_windows(windows_processes.names)
                if found:
                    return found
            r = launcher(["tasklist", "/FO", "CSV", "/NH"], capture_output=True, timeout=10)
            # the Windows console writes in its own code page
            return parse_tasklist(r.stdout.decode("oem", "replace"))
        if sys.platform == "darwin":
            r = launcher(["ps", "-axo", "rss=,comm="], capture_output=True, timeout=10)
            return parse_ps(r.stdout.decode("utf-8", "replace"))
        return read_proc()
    except (OSError, subprocess.SubprocessError):
        return []


def group(processes, count=8):
    """The heaviest programs: [{nom, libelle, nombre, octets, ia}] (processes with the same name are added up), from the
    biggest to the smallest."""
    groups = {}
    for name, nbytes in processes:
        entry = groups.setdefault(name.lower(), {"nom": name, "nombre": 0, "octets": 0})
        entry["nombre"] += 1
        entry["octets"] += nbytes
    items = sorted(groups.values(), key=lambda entry: -entry["octets"])[:count]
    return [
        {
            "nom": entry["nom"],
            "libelle": _t(KNOWN[entry["nom"].lower()]) if entry["nom"].lower() in KNOWN else entry["nom"],
            "nombre": entry["nombre"],
            "octets": entry["octets"],
            "ia": entry["nom"].lower() in KNOWN,
        }
        for entry in items
    ]


def heavy_programs(count=8):
    """Cached for 5 seconds: listing the processes starts a program on Windows."""
    # documentation screenshots: fictitious programs
    if os.environ.get("LUTIN_DEMO"):
        return [
            {"nom": n, "libelle": n, "nombre": k, "octets": int(go * 1024**3), "ia": False}
            for n, k, go in (
                ("Navigateur", 24, 3.1),
                ("Éditeur de code", 9, 1.8),
                ("Messagerie", 3, 0.9),
                ("Lecteur de musique", 2, 0.5),
            )
        ]
    if time.monotonic() - MEMO["t"] > 5:
        MEMO.update(t=time.monotonic(), v=group(list_process(), count))
    return MEMO["v"]


# --------------------------------------------------------------------------- where the model is: graphics card or RAM


def parse_gpu_process(text):
    """Output of `nvidia-smi --query-compute-apps=pid,process_name,used_memory --format=csv,noheader,nounits` ->
    {pid: (name, bytes or None)}. On Windows the driver often answers "[N/A]": bytes = None."""
    out = {}
    for line in text.splitlines():
        fields = [c.strip() for c in line.split(",")]
        if len(fields) < 3 or not fields[0].isdigit():
            continue
        try:
            nbytes = int(float(fields[-1])) * 1024**2
        except ValueError:
            nbytes = None
        out[int(fields[0])] = (Path(",".join(fields[1:-1])).name, nbytes)
    return out


def gpu_per_process(launcher=subprocess.run):
    """{pid: (name, video bytes or None)} from nvidia-smi (cached for 4 s). {} without an NVIDIA card."""
    if time.monotonic() - MEMO["gpu_t"] < 4:
        return MEMO["gpu"]
    import shutil

    exe = shutil.which("nvidia-smi")
    value = {}
    if exe:
        try:
            r = launcher(
                [exe, "--query-compute-apps=pid,process_name,used_memory", "--format=csv,noheader,nounits"],
                capture_output=True,
                timeout=6,
            )
            value = parse_gpu_process(r.stdout.decode("utf-8", "replace"))
        except (OSError, subprocess.SubprocessError):
            value = {}
    MEMO.update(gpu_t=time.monotonic(), gpu=value)
    return value


def vram_windows_process(pid, launcher=subprocess.run):
    """Dedicated video memory of ONE process on Windows, from the performance counters ("GPU Process Memory"): with WDDM
    the NVIDIA driver answers "[N/A]" per process, these counters do answer.
    Bytes, or None when Windows does not say so (counter missing, older version)."""
    if os.name != "nt":
        return None
    command = rf"$s=(Get-Counter '\GPU Process Memory(pid_{int(pid)}_*)\Dedicated Usage' -ErrorAction Stop).CounterSamples; ($s | Measure-Object CookedValue -Sum).Sum"
    try:
        r = launcher(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", command],
            capture_output=True,
            timeout=8,
            creationflags=0x08000000,
        )
        value = r.stdout.decode("utf-8", "replace").strip().replace(",", ".")
        return int(float(value)) if r.returncode == 0 and value else None
    except (OSError, subprocess.SubprocessError, ValueError):
        return None


PATTERN_ENGINE = re.compile(r"^(llama|ollama|lm[ _-]?studio|vllm|coli)", re.I)
# Ollama is seen through its own interface: only the other servers can stay "invisible"
PATTERN_ORPHAN = re.compile(r"^(llama|lm[ _-]?studio|vllm|coli)", re.I)

PROCESS_SCRIPT = (
    "[Console]::OutputEncoding=[Text.Encoding]::UTF8; $v=@{}; "
    "try { foreach($s in (Get-Counter '\\GPU Process Memory(*)\\Dedicated Usage' -ErrorAction Stop).CounterSamples) { if($s.InstanceName -match '^pid_(\\d+)_') { $k=[int]$Matches[1]; if($v.ContainsKey($k)){$v[$k]+=[long]$s.CookedValue}else{$v[$k]=[long]$s.CookedValue} } } } catch {}; "
    "$h=@{}; try { foreach($s in (Get-Counter '\\GPU Process Memory(*)\\Shared Usage' -ErrorAction Stop).CounterSamples) { if($s.InstanceName -match '^pid_(\\d+)_') { $k=[int]$Matches[1]; if($h.ContainsKey($k)){$h[$k]+=[long]$s.CookedValue}else{$h[$k]=[long]$s.CookedValue} } } } catch {}; "
    "$r=@(Get-CimInstance Win32_Process | Where-Object { $_.Name -match '^(llama|ollama|lm[ _-]?studio|vllm|coli)' } | ForEach-Object { "
    "[pscustomobject]@{pid=[int]$_.ProcessId; ppid=[int]$_.ParentProcessId; nom=$_.Name; exe=$_.ExecutablePath; cmd=$_.CommandLine; ram=[long]$_.WorkingSetSize; vram=$(if($v.Count -gt 0){[long]$v[[int]$_.ProcessId]}else{$null}); shared=$(if($h.Count -gt 0){[long]$h[[int]$_.ProcessId]}else{$null})} }); "
    "ConvertTo-Json -Compress -InputObject $r"
)


def parse_snapshot(text):
    """JSON output of the Windows script -> [{pid, ppid, nom, exe, ram, vram}] (vram None: Windows does not give it)."""
    try:
        raw = json.loads(text) if text.strip() else []
    except ValueError:
        return []
    if isinstance(raw, dict):
        raw = [raw]
    out = []
    for x in raw if isinstance(raw, list) else []:
        try:
            out.append(
                {
                    "pid": int(x["pid"]),
                    "ppid": int(x.get("ppid") or 0),
                    "nom": re.sub(r"\.exe$", "", str(x.get("nom") or ""), flags=re.I),
                    "exe": str(x.get("exe") or ""),
                    "cmd": str(x.get("cmd") or "")[:1500],
                    "ram": int(x.get("ram") or 0),
                    "vram": None if x.get("vram") is None else int(x["vram"]),
                    # memory of the computer the card uses as its own (Windows): what overflows it, and the transfer buffers
                    "shared": None if x.get("shared") is None else int(x["shared"]),
                }
            )
        except (KeyError, TypeError, ValueError):
            continue
    return out


def _snapshot_proc(root="/proc", gpu=None):
    """Linux: the engine processes read from /proc, with the video memory from nvidia-smi when it gives it."""
    gpu = gpu if gpu is not None else gpu_per_process()
    out = []
    try:
        dirs = [d for d in Path(root).iterdir() if d.name.isdigit()]
    except OSError:
        return out
    for d in dirs:
        try:
            name, ppid, rss = "", 0, 0
            for line in (d / "status").read_text(errors="replace").splitlines():
                if line.startswith("Name:"):
                    name = line.split(None, 1)[1].strip()
                elif line.startswith("PPid:"):
                    ppid = int(line.split()[1])
                elif line.startswith("VmRSS:"):
                    rss = int(line.split()[1]) * 1024
            if not name or not PATTERN_ENGINE.match(name):
                continue
            try:
                exe = os.readlink(str(d / "exe"))
            except OSError:
                exe = ""
            pid = int(d.name)
            try:
                cmd = (d / "cmdline").read_bytes().replace(b"\0", b" ").decode("utf-8", "replace").strip()[:1500]
            except OSError:
                cmd = ""
            out.append(
                {
                    "pid": pid,
                    "ppid": ppid,
                    "nom": name,
                    "exe": exe,
                    "cmd": cmd,
                    "ram": rss,
                    "vram": (gpu.get(pid) or (None, None))[1] if gpu else None,
                }
            )
        except (OSError, ValueError, IndexError):
            continue
    return out


def snapshot_process(launcher=subprocess.run, force=False):
    """The engine processes of the machine (llama-server, Ollama, LM Studio, vLLM...) with their parent and what they
    use: [{pid, ppid, nom, exe, ram, vram}]. Cached for 6 s: getting it may start a program."""
    if not force and time.monotonic() - MEMO.get("inst_t", -99) < 6:
        return MEMO.get("inst", [])
    value = []
    try:
        direct = (
            _from_windows(windows_processes.chosen, PATTERN_ENGINE)
            if os.name == "nt" and launcher is subprocess.run
            else None
        )
        if direct is not None:
            value = direct
        elif os.name == "nt":
            # tasklist is fast: PowerShell (1 to 3 s) only starts when there is an engine to look at
            if not any(PATTERN_ENGINE.match(name) for name, _ in list_process()):
                value = []
            else:
                r = launcher(
                    ["powershell", "-NoProfile", "-NonInteractive", "-Command", PROCESS_SCRIPT],
                    capture_output=True,
                    timeout=15,
                    creationflags=0x08000000,
                )
                value = parse_snapshot(r.stdout.decode("utf-8", "replace"))
        elif sys.platform == "darwin":
            r = launcher(["ps", "-axo", "pid=,ppid=,rss=,comm="], capture_output=True, timeout=10)
            for line in r.stdout.decode("utf-8", "replace").splitlines():
                m = re.match(r"^\s*(\d+)\s+(\d+)\s+(\d+)\s+(.+?)\s*$", line)
                if m and PATTERN_ENGINE.match(Path(m.group(4)).name):
                    value.append(
                        {
                            "pid": int(m.group(1)),
                            "ppid": int(m.group(2)),
                            "nom": Path(m.group(4)).name,
                            "exe": m.group(4),
                            "ram": int(m.group(3)) * 1024,
                            "vram": None,
                        }
                    )
        else:
            value = _snapshot_proc()
    except (OSError, subprocess.SubprocessError):
        value = []
    MEMO.update(inst_t=time.monotonic(), inst=value)
    return value


def descendants(processes, root):
    """The ids of `root` and of all its descendants (the llama.cpp router starts one process per model, and it is the
    one holding the video memory)."""
    children = {}
    for x in processes:
        children.setdefault(x["ppid"], []).append(x["pid"])
    seen, stack = {int(root)}, [int(root)]
    while stack:
        for f in children.get(stack.pop(), []):
            if f not in seen:
                seen.add(f)
                stack.append(f)
    return seen


def parse_log_llamacpp(text):
    """What llama-server wrote while loading -> {couches_gpu, couches, gpu, cpu} (bytes); None if the log says nothing.
    Examples: "offloaded 33/33 layers to GPU", "CUDA0 model buffer size = 4403.49 MiB"."""
    # several loads in the same log (router): keep only the last one
    start = text.rfind("load_tensors: offloading")
    if start > 0:
        text = text[start:]
    layers = re.findall(r"offloaded (\d+)/(\d+) layers to GPU", text)
    buffers = re.findall(r"([A-Za-z_]+\d*) model buffer size\s*=\s*([\d.]+) MiB", text)
    if not layers and not buffers:
        return None

    def on_cpu(name):
        n = name.upper()
        # "CUDA_Host": computer memory reserved for the card, so it counts as RAM
        return n.startswith("CPU") or "HOST" in n

    gpu = sum(float(v) for n, v in buffers if not on_cpu(n))
    cpu = sum(float(v) for n, v in buffers if on_cpu(n))
    # with the context cache (KV) and the compute buffers: everything the server really reserved on each side
    others = re.findall(r"([A-Za-z_]+\d*) (?:KV|RS|compute) buffer size\s*=\s*([\d.]+) MiB", text)
    gpu_total = gpu + sum(float(v) for n, v in others if not on_cpu(n))
    cpu_total = cpu + sum(float(v) for n, v in others if on_cpu(n))
    return {
        "couches_gpu": int(layers[-1][0]) if layers else None,
        "couches": int(layers[-1][1]) if layers else None,
        "gpu": int(gpu * 1024**2),
        "cpu": int(cpu * 1024**2),
        "gpu_total": int(gpu_total * 1024**2),
        "cpu_total": int(cpu_total * 1024**2),
    }


def placement_llamacpp(engine):
    """Where the llama.cpp model really is: on the card or on the processor, from the server log. And the variant of the
    installed program (cuda, vulkan, cpu)."""
    try:
        log = (engine.folder() / "serveur.log").read_text(encoding="utf-8", errors="replace")
    except OSError:
        log = ""
    return parse_log_llamacpp(log), (engine.config().get("variante_installee") or "")


def variant_advice(engine, variant):
    """If the installed program does not use a graphics card although the machine has one: say so (the most frequent
    cause of a model "in RAM")."""
    try:
        from . import config
        from . import llamacpp_engine as ml

        profile = (engines.CONTEXT.get("profil_attendu") or engines.CONTEXT["profil"])()
        wanted = ml.auto_variant(profile, config.system_info())
    except Exception:  # noqa: BLE001
        return ""
    if variant in ("", "cpu") and wanted in ("cuda", "vulkan"):
        return _t(
            "Ce llama.cpp est la version processeur : le modèle tourne sur la mémoire vive, plus lentement. Modèles › Moteurs › llama.cpp › Réinstaller prend la version pour ta carte graphique."
        )
    return ""


# --------------------------------------------------------------------------- what is loaded


OVERFLOW_LEAST = 1024**3  # under it, the shared memory is the buffers every engine has


def overflow(shared, kept_in_memory, vram):
    """The bytes the driver moved from a full card to the memory without a word, 0 when it did not or nothing says so.

    `shared`: the memory of the computer the engine uses through the card; `kept_in_memory`: the part of the model the
    engine put there itself, which Windows counts as shared too. A card with room left overflows nothing."""
    if shared is None or kept_in_memory is None or not vram or not vram.get("total"):
        return 0
    over = shared - kept_in_memory
    full = (vram.get("libre") or 0) < max(OVERFLOW_LEAST, 0.08 * vram["total"])
    return over if full and over >= OVERFLOW_LEAST else 0


def overflow_advice(over, program):
    """What to do when a card overflows by `over` bytes; `program`: the file the driver has to be told about."""
    said = _t(
        "La carte graphique déborde de {} Go dans la mémoire vive : les réponses sont 5 à 20 fois plus lentes. Raccourcis la conversation, prends une précision plus légère ou ferme ce qui occupe la carte."
    ).format(round(over / GB, 1))
    if program:
        said += " " + _t(
            "Pour que cela n'arrive plus : Panneau de configuration NVIDIA › Gérer les paramètres 3D › Paramètres de programme, ajoute {}, puis règle « CUDA - Sysmem Fallback Policy » sur « Prefer No Sysmem Fallback »."
        ).format(program)
    return said


def _watch_overflow(cards, vram):
    """Add `debordement` (a sentence) to the entry of an engine whose card overflows."""
    if not cards or os.name != "nt" or not vram:
        return
    snapshot = snapshot_process()
    for card in cards:
        if card["genre"] == "llamacpp":
            mine = [x for x in snapshot if x["pid"] in (card.get("pids") or [])]
            kept = card.get("garde_en_ram")
        else:  # one server for all its models
            mine = [x for x in snapshot if x["nom"].lower().startswith("ollama")]
            kept = sum(other["ram"] for other in cards if other["genre"] == card["genre"])
        known = [x["shared"] for x in mine if x.get("shared") is not None]
        over = overflow(sum(known) if known else None, kept, vram)
        if over:
            card["debordement"] = overflow_advice(over, max(mine, key=lambda x: x.get("shared") or 0)["exe"])


def loaded_ollama():
    """The models Ollama has loaded right now (see /api/ps)."""
    try:
        models = _request_json(address_ollama() + "/api/ps", None, 3).get("models", [])
    except (urllib.error.URLError, OSError, ValueError):
        return []
    out = []
    for m in models:
        name = m.get("name") or m.get("model") or "?"
        size, vram = int(m.get("size") or 0), int(m.get("size_vram") or 0)
        out.append(
            {
                "id": "ollama:" + name,
                "genre": "ollama",
                "moteur": "Ollama",
                "nom": name,
                "vram": vram,
                "ram": max(0, size - vram),
                "taille": size,
                "detail": _t("garde en mémoire jusqu'à {}").format(str(m["expires_at"])[11:16])
                if m.get("expires_at")
                and str(m["expires_at"])[:4].isdigit()
                and not str(m["expires_at"]).startswith("0001")
                else "",
                "dechargeable": True,
            }
        )
    return out


def loaded_llamacpp():
    """The llama.cpp server run by Lutin, if it is running (one card for the router and its models)."""
    engine = engines.ENGINES.get("llamacpp")
    if engine is None or not hasattr(engine, "router_active") or engine.is_external():
        return []
    from . import llamacpp_engine as ml

    with ml.SERVER["verrou"]:
        p = ml.SERVER["proc"]
        running = p is not None and p.poll() is None
        name, names = ml.SERVER["modele"], ml.SERVER["noms"]
    if not running:
        return []
    router = name == ml.ROUTER
    place, variant = placement_llamacpp(engine)
    snapshot = snapshot_process()
    # the server and its child processes (router: one per model)
    tree = descendants(snapshot, p.pid)
    tracked = [x for x in snapshot if x["pid"] in tree]
    measures = [x["vram"] for x in tracked if x["vram"] is not None]
    # Windows performance counters, per process
    vram = sum(measures) if measures else None
    if vram is None:
        gpu_map = gpu_per_process()
        values = [gpu_map[pid][1] for pid in tree if pid in gpu_map and gpu_map[pid][1] is not None]
        # nvidia-smi when it gives it
        vram = sum(values) if values else None
    if vram is None and place and place["gpu"]:
        # otherwise what the server announced while loading
        vram = place.get("gpu_total") or place["gpu"]
    process_ram = sum(x["ram"] for x in tracked) if tracked else memory_process(p.pid)
    ram, cache = process_ram, 0
    if place and place["gpu"] and process_ram:
        # The model file is memory-mapped so it can be copied to the card: Windows counts it in the program's memory
        # until it needs the room, although the model is on the card.
        real = place.get("cpu_total") or place["cpu"]
        if process_ram > real:
            ram, cache = real, process_ram - real
    detail = (
        _t("le serveur garde les modèles demandés ; arrêté, il redémarre tout seul au prochain message")
        if router
        else _t("redémarre tout seul au prochain message")
    )
    if place and place["couches"]:
        detail = (
            _t("{} couches sur {} sont sur la carte graphique").format(place["couches_gpu"], place["couches"])
            + " · "
            + detail
        )
    minutes = engine_memory.minutes_kept()
    detail += " · " + (
        _t("se décharge tout seul après {} min sans demande").format(minutes)
        if minutes
        else _t("se décharge dès que la réponse est finie")
    )
    if cache > 524288000:
        detail += " · " + _t(
            "Windows compte aussi {} Go du fichier du modèle lu en mémoire (cache libérable) : ce n'est pas du modèle chargé en RAM"
        ).format(round(cache / GB, 1))
    return [
        {
            "id": "llamacpp",
            "genre": "llamacpp",
            "moteur": "llama.cpp",
            "nom": _t("routeur ({} modèles disponibles)").format(len(names)) if router else name,
            "vram": vram,
            "ram": ram,
            "taille": (ram or 0) + (vram or 0),
            "detail": detail,
            "avertissement": variant_advice(engine, variant),
            "dechargeable": True,
            "pids": sorted(tree),
            "garde_en_ram": place.get("cpu_total") if place else None,
        }
    ]


def folders_lutin():
    """The folders where Lutin installed programs: Lutin may stop their processes still alive; it never closes the
    others' programs."""
    out = []
    for ident in ("llamacpp",):
        engine = engines.ENGINES.get(ident)
        try:
            d = engine.folder() if engine is not None and hasattr(engine, "folder") else None
        except Exception:  # noqa: BLE001
            d = None
        if d:
            out.append(Path(d))
    return out


def _at_lutin(exe, cmd=""):
    """Does this program come from Lutin's install folder? From its file, or else (Windows does not always give the path
    of a program started by another account) from its command line."""
    dirs = [d.resolve() for d in folders_lutin() if d]
    if exe:
        try:
            path = Path(exe).resolve()
            if any(d in path.parents for d in dirs):
                return True
        except OSError:
            pass
    text = str(cmd or "").replace("\\", "/").lower()
    return bool(text) and any(str(d).replace("\\", "/").lower() in text for d in dirs)


def describe_command(cmd):
    """A short description such as "sur le port 8081, modèle qwen3.gguf" (translated text), built from the command line
    of a llama-server: enough to recognise where it comes from. Empty when unknown."""
    text = str(cmd or "")
    port = re.search(r"--port[ =](\d{2,5})", text)
    model = re.search(r"(?:-m|--model)[ =]\"?([^\s\"]+)", text) or re.search(r"--models-preset[ =]\"?([^\s\"]+)", text)
    parts = []
    if port:
        parts.append(_t("sur le port {}").format(port.group(1)))
    if model:
        parts.append(_t("modèle {}").format(re.split(r"[\\/]", model.group(1))[-1]))
    return ", ".join(parts)


def loaded_orphans(tracked):
    """Model servers that occupy the machine WITHOUT being driven by Lutin right now: a llama-server left alive after a
    hard stop, an LM Studio, a vLLM... Without this list their video memory showed as "other programs" and there was
    nothing to unload. Lutin only stops those that come from its own install folder."""
    candidates = {x["pid"]: x for x in snapshot_process() if PATTERN_ORPHAN.match(x["nom"]) and x["pid"] not in tracked}
    roots = {}
    for x in candidates.values():
        r = x
        while r["ppid"] in candidates and r["ppid"] != r["pid"]:
            r = candidates[r["ppid"]]
        roots.setdefault(r["pid"], []).append(x)
    out = []
    for pid, members in roots.items():
        root = candidates[pid]
        vram_list = [x["vram"] for x in members if x["vram"] is not None]
        vram = sum(vram_list) if vram_list else None
        ram = sum(x["ram"] for x in members)
        ours = _at_lutin(root["exe"], root.get("cmd"))
        detail = (
            _t("resté en vie après un ancien lancement de Lutin : tu peux l'arrêter ici")
            if ours
            else _t(
                "pas piloté par ce Lutin (lancé à la main, par un autre programme, ou par un autre Lutin déjà lancé sur cette machine) : ferme-le toi-même"
            )
        )
        what = describe_command(root.get("cmd"))
        if what:
            detail = what + " · " + detail
        out.append(
            {
                "id": f"processus:{pid}",
                "genre": "processus",
                "moteur": root["nom"],
                "nom": f"pid {pid}",
                "vram": vram,
                "ram": ram,
                "taille": ram + (vram or 0),
                "detail": detail,
                "dechargeable": ours,
                "libelle_bouton": _t("Arrêter"),
                "pids": sorted(x["pid"] for x in members),
            }
        )
    return sorted(out, key=lambda c: -c["taille"])


def _comfy_started_by_lutin():
    """True when the ComfyUI process was started by Lutin and is still running."""
    try:
        from . import addons_comfyui

        p = addons_comfyui.PROCESS.get("popen")
        return p is not None and p.poll() is None
    except Exception:  # noqa: BLE001
        return False


def loaded_comfy():
    """ComfyUI's video cache (what it keeps reserved on the card), and whether it is busy generating."""
    try:
        stats = _request_json(address_comfy() + "/system_stats", None, 1.5)
    except (urllib.error.URLError, OSError, ValueError):
        return []
    device = (stats.get("devices") or [{}])[0]
    reserved = None
    if device.get("torch_vram_total") is not None and device.get("torch_vram_free") is not None:
        # what the ComfyUI cache keeps reserved on the card
        reserved = max(0, int(device["torch_vram_total"]) - int(device["torch_vram_free"]))
    try:
        queue = _request_json(address_comfy() + "/queue", None, 1.5)
        jobs = len(queue.get("queue_running") or [])
    except (urllib.error.URLError, OSError, ValueError):
        jobs = 0
    return [
        {
            "id": "comfyui",
            "genre": "comfyui",
            "moteur": "ComfyUI",
            "nom": "ComfyUI",
            "vram": reserved,
            "ram": None,
            "taille": reserved or 0,
            "detail": _t("génère {} image(s) : attends la fin avant de décharger").format(jobs)
            if jobs
            else _t("modèles d'images gardés en mémoire vidéo (cache)"),
            "dechargeable": not jobs,
            "fermable": _comfy_started_by_lutin() and not jobs,
        }
    ]


def state():
    """Everything the page needs: the machine's memory, what is loaded (with what is needed to unload it), and the
    heaviest programs."""
    from . import core as _m

    ram, vram = _m.system_memory(), _m.video_memory()
    tracked_cards = loaded_llamacpp()
    tracked = set()
    for card in tracked_cards:
        tracked.update(card.get("pids") or [])
    ollama = loaded_ollama()
    _watch_overflow(ollama + tracked_cards, vram)
    charges = ollama + tracked_cards + loaded_orphans(tracked) + loaded_comfy()
    return {"ram": ram, "vram": vram, "charges": charges, "programmes": heavy_programs(), "quand": time.time()}


# --------------------------------------------------------------------------- unloading


def stop_process(pid, all_pids, launcher=subprocess.run):
    """Stops a program and its children. Windows: taskkill /T; elsewhere: SIGTERM to the children, then to the parent."""
    if os.name == "nt":
        r = launcher(
            ["taskkill", "/PID", str(int(pid)), "/T", "/F"], capture_output=True, timeout=20, creationflags=0x08000000
        )
        if r.returncode not in (0, 128):
            raise ValueError(
                _t("Impossible d'arrêter le programme (pid {}) : {}").format(
                    pid, (r.stderr or r.stdout).decode("oem", "replace").strip()[:200]
                )
            )
        return
    import signal

    # the parent last
    for p in sorted(all_pids, key=lambda x: x == pid):
        try:
            os.kill(int(p), signal.SIGTERM)
        except OSError as e:
            if p == pid:
                raise ValueError(_t("Impossible d'arrêter le programme (pid {}) : {}").format(pid, e)) from e


def unload(ident):
    """Unloads one item of the list (by its id): {ok, message}. Raises ValueError for an invalid request."""
    ident = str(ident or "")
    if ident.startswith("ollama:"):
        name = ident[7:]
        if not RE_MODEL.match(name) or ".." in name:
            raise ValueError(_t("Nom de modèle invalide."))
        try:
            _request_json(address_ollama() + "/api/generate", {"model": name, "prompt": "", "keep_alive": 0}, 60)
        except (urllib.error.URLError, OSError, ValueError) as e:
            raise ValueError(_t("Ollama n'a pas déchargé « {} » : {}").format(name, e)) from e
        return {"ok": True, "message": _t("« {} » est déchargé : la mémoire est libre.").format(name)}
    if ident.startswith("processus:"):
        try:
            pid = int(ident[10:])
        except ValueError:
            raise ValueError(_t("Programme inconnu.")) from None
        snapshot = snapshot_process(force=True)
        target = next((x for x in snapshot if x["pid"] == pid and PATTERN_ORPHAN.match(x["nom"])), None)
        if target is None:
            raise ValueError(_t("Ce programme n'est plus là."))
        if not _at_lutin(target["exe"], target.get("cmd")):
            raise ValueError(_t("Ce programme n'a pas été installé par Lutin : ferme-le toi-même."))
        stop_process(pid, descendants(snapshot, pid))
        MEMO["inst_t"] = -99
        return {"ok": True, "message": _t("Le programme (pid {}) est arrêté : sa mémoire est libre.").format(pid)}
    if ident == "llamacpp":
        engine = engines.ENGINES.get("llamacpp")
        if engine is None or not hasattr(engine, "stop"):
            raise ValueError(_t("llama.cpp n'est pas disponible."))
        engine.stop(save=True)  # the cache of the conversation kept: given back when the model returns
        return {
            "ok": True,
            "message": _t(
                "Le serveur llama.cpp est arrêté : la mémoire est libre (il redémarre tout seul au prochain message)."
            ),
        }
    if ident == "comfyui:close":
        if not _comfy_started_by_lutin():
            raise ValueError(_t("Ce ComfyUI n'a pas été lancé par Lutin : ferme-le toi-même."))
        from . import addons_comfyui

        addons_comfyui.stop_comfyui()
        return {
            "ok": True,
            "message": _t("ComfyUI est fermé : sa mémoire est libre (Lutin le relance quand il en a besoin)."),
        }
    if ident == "comfyui":
        try:
            _request_json(address_comfy() + "/free", {"unload_models": True, "free_memory": True}, 10)
        except (urllib.error.URLError, OSError, ValueError) as e:
            raise ValueError(_t("ComfyUI n'a pas libéré sa mémoire : {}").format(e)) from e
        return {"ok": True, "message": _t("ComfyUI libère ses modèles : la mémoire vidéo sera libre dans un instant.")}
    raise ValueError(_t("On ne sait pas décharger cette ressource."))


# The state this module keeps, declared for a new context and its conformance test (ADR 0014, stage 3).
_context.register(__name__, MEMO, PROCESS_MEMO, initial=True)
