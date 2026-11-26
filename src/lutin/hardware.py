"""Détection de la machine : carte graphique et sa mémoire, RAM, processeur, disques.

Toutes les lectures du système passent par un `lanceur` (une fonction qui exécute une commande et renvoie sa sortie) : les tests lui donnent des sorties
enregistrées de vraies machines, sans dépendre du PC qui fait tourner les tests. Rien ici n'écrit sur le disque ni n'ouvre le réseau.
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
    nom: str
    fabricant: str  # nvidia | amd | intel | apple | inconnu
    vram_go: float  # mémoire de la carte (mémoire unifiée pour Apple)
    libre_go: float = 0.0  # 0 = inconnu
    source: str = ""  # d'où vient le chiffre (utile pour comprendre une erreur de détection)


# Cartes graphiques intégrées au processeur : Ollama ne s'en sert pas (ou mal), et leur « mémoire » n'est qu'une part de la RAM. On les reconnaît à leur nom et on ne s'en sert pas pour choisir
# les modèles : une machine avec seulement une carte intégrée se choisit comme une machine sans carte (la RAM compte). Une carte déclarée à la main (LUTIN_GPU) est toujours crue.
INTEGRATED = re.compile(
    r"\b(UHD|Iris|HD Graphics|Intel\(R\) Graphics|Arc\(TM\) Graphics|Arc Graphics|Radeon\(TM\) Graphics|Radeon Graphics|Radeon\(TM\) \d{3}M|Radeon \d{3}M|Vega \d+ Graphics|Vega Graphics)",
    re.I,
)


def integrated_is(g):
    return (
        g.fabricant in ("intel", "amd", "inconnu")
        and not g.source.startswith("déclarée")
        and bool(INTEGRATED.search(g.nom))
    )


@dataclass
class Disk:
    racine: str
    libre_go: float
    total_go: float


@dataclass
class Profile:
    systeme: str = ""  # windows | linux | macos
    architecture: str = ""
    cpu: str = ""
    coeurs: int = 0
    ram_go: float = 0.0
    ram_libre_go: float = 0.0
    gpus: list = field(default_factory=list)
    disques: list = field(default_factory=list)

    def gpu_principal(self):
        """La carte qu'Ollama utilisera le plus probablement : la plus grosse mémoire, NVIDIA d'abord à mémoire égale."""
        utilisables = [g for g in self.gpus if not integrated_is(g)]
        if not utilisables:
            return None
        return max(utilisables, key=lambda g: (g.vram_go, g.fabricant == "nvidia"))

    def gpus_integrees(self):
        return [g for g in self.gpus if integrated_is(g)]

    def budget_go(self):
        """Mémoire qu'on accepte de remplir avec un modèle. 85 % de la carte (le bureau en garde un peu) ; sur Mac la mémoire est partagée ; sans carte, la RAM (60 %).
        LUTIN_BUDGET_GO l'impose (serveur partagé avec d'autres services : « 8 » = au plus 8 Go pour les modèles) ; une limite de mémoire du conteneur est déjà prise en compte dans la RAM."""
        voulu = impose_budget(os.environ.get("LUTIN_BUDGET_GO", "")) or impose_budget(
            USER_BUDGET()
        )  # la variable d'environnement l'emporte sur le réglage
        if voulu:
            return voulu
        g = self.gpu_principal()
        if g and g.fabricant == "apple":
            return round(g.vram_go * 0.75, 1)
        if g and g.fabricant in ("nvidia", "amd") and g.vram_go >= 3:
            return round(g.vram_go * 0.85, 1)
        return round(self.ram_go * 0.6, 1)

    def budget_impose(self):
        """La personne a fixé elle-même la mémoire des modèles (LUTIN_BUDGET_GO ou le réglage) : c'est alors un plafond pour tout le modèle, mémoire vive comprise."""
        return bool(impose_budget(os.environ.get("LUTIN_BUDGET_GO", "")) or impose_budget(USER_BUDGET()))

    def sans_gpu(self):
        g = self.gpu_principal()
        return not (g and (g.fabricant in ("nvidia", "amd", "apple") and g.vram_go >= 3))

    def classe(self):
        b = self.budget_go()
        if self.sans_gpu():
            return "sans_gpu"
        if b < 10:  # cartes de 4 à 11 Go
            return "petite"
        if b < 18:  # 12 à 20 Go
            return "moyenne"
        if b < 36:  # 24 à 40 Go
            return "grande"
        return "tres_grande"

    def resume(self):
        g = self.gpu_principal()
        carte = (
            _t("{} ({:g} Go)").format(g.nom, g.vram_go)
            if g
            else (
                _t("carte intégrée au processeur, non utilisée")
                if self.gpus_integrees()
                else _t("aucune carte graphique utilisable")
            )
        )
        return _t("{} · {} Go de RAM · {}").format(self.cpu or _t("processeur inconnu"), round(self.ram_go), carte)

    def en_dict(self):
        return asdict(self)

    @staticmethod
    def depuis_dict(d):
        p = Profile(**{k: v for k, v in d.items() if k not in ("gpus", "disques")})
        p.gpus = [Gpu(**g) for g in d.get("gpus", [])]
        p.disques = [Disk(**x) for x in d.get("disques", [])]
        return p


# ---------------------------------------------------------------- lecture de commandes


def launch(commande, delai=8):
    """Exécute une commande et renvoie sa sortie texte ('' si absente, en erreur ou trop lente)."""
    try:
        r = subprocess.run(
            commande,
            capture_output=True,
            text=True,
            timeout=delai,
            encoding="utf-8",
            errors="replace",
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        return r.stdout if r.returncode == 0 else ""
    except (OSError, subprocess.SubprocessError, ValueError):
        return ""


# ---------------------------------------------------------------- analyse des sorties (fonctions pures, testées sur des enregistrements)


def parse_nvidia_smi(texte):
    """`nvidia-smi --query-gpu=name,memory.total,memory.free --format=csv,noheader,nounits` -> liste de Gpu (valeurs en Mo)."""
    gpus = []
    for ligne in (texte or "").splitlines():
        morceaux = [m.strip() for m in ligne.split(",")]
        if len(morceaux) < 2:
            continue
        try:
            total = float(morceaux[-2] if len(morceaux) >= 3 else morceaux[-1])
            libre = float(morceaux[-1]) if len(morceaux) >= 3 else 0.0
        except ValueError:
            continue
        nom = ", ".join(morceaux[:-2] if len(morceaux) >= 3 else morceaux[:-1]).strip() or "NVIDIA"
        gpus.append(Gpu(nom, "nvidia", round(total / 1024, 1), round(libre / 1024, 1), "nvidia-smi"))
    return gpus


def _vendor_from_name(nom):
    n = nom.lower()
    for mot, f in (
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
        if mot in n:
            return f
    return "inconnu"


def _integer_registry(valeur):
    """Le registre Windows donne la mémoire vidéo soit en entier, soit en liste d'octets (little-endian)."""
    if isinstance(valeur, int):
        return valeur
    if isinstance(valeur, list) and valeur and all(isinstance(x, int) for x in valeur):
        return int.from_bytes(bytes(x & 255 for x in valeur), "little")
    return 0


SCRIPT_GPU_WINDOWS = (
    "$r=@(); "
    "Get-ItemProperty 'HKLM:\\SYSTEM\\CurrentControlSet\\Control\\Class\\{4d36e968-e325-11ce-bfc1-08002be10318}\\0*' -ErrorAction SilentlyContinue | "
    "ForEach-Object { if ($_.DriverDesc) { $r += [pscustomobject]@{ nom=$_.DriverDesc; octets=$_.'HardwareInformation.qwMemorySize' } } }; "
    "$c=@(Get-CimInstance Win32_VideoController -ErrorAction SilentlyContinue | ForEach-Object { [pscustomobject]@{ nom=$_.Name; adapter=$_.AdapterRAM } }); "
    "[pscustomobject]@{ registre=$r; wmi=$c } | ConvertTo-Json -Depth 4 -Compress"
)


def parse_gpus_windows(texte):
    """Sortie de SCRIPT_GPU_WINDOWS. Le champ AdapterRAM de WMI plafonne à 4 Go : on préfère la valeur du registre (64 bits) quand elle existe."""
    try:
        donnees = json.loads(texte or "{}")
    except ValueError:
        return []
    if not isinstance(donnees, dict):
        return []

    def liste(x):
        return x if isinstance(x, list) else ([x] if x else [])

    registre = {}
    for e in liste(donnees.get("registre")):
        nom, octets = str(e.get("nom") or "").strip(), _integer_registry(e.get("octets"))
        if nom and octets:
            registre[nom] = octets
    gpus = []
    for e in liste(donnees.get("wmi")):
        nom = str(e.get("nom") or "").strip()
        if not nom or "basic render" in nom.lower() or "remote" in nom.lower() or "virtual" in nom.lower():
            continue
        octets, source = registre.get(nom, 0), "registre"
        if not octets:
            octets, source = int(e.get("adapter") or 0), "wmi (plafonné à 4 Go)"
        gpus.append(Gpu(nom, _vendor_from_name(nom), round(octets / GO, 1), 0.0, source))
    return gpus


def parse_declared_gpu(texte):
    """Carte graphique déclarée à la main (variable LUTIN_GPU, utile en conteneur ou quand la détection échoue) : « 24 », « NVIDIA RTX 4090=24 » ou « Radeon RX 7900=20:amd »."""
    texte = (texte or "").strip()
    if not texte:
        return []
    nom, _, reste = texte.rpartition("=") if "=" in texte else ("", "", texte)
    vram, _, fab = reste.partition(":")
    try:
        go = float(vram.replace(",", "."))
    except ValueError:
        return []
    if not 0.5 <= go <= 1024:
        return []
    nom = nom.strip() or "Carte déclarée"
    fabricant = (
        fab.strip().lower()
        if fab.strip().lower() in ("nvidia", "amd", "intel", "apple")
        else (_vendor_from_name(nom) if nom != "Carte déclarée" else "nvidia")
    )
    return [Gpu(nom, "nvidia" if fabricant == "inconnu" else fabricant, round(go, 1), 0.0, "déclarée (LUTIN_GPU)")]


def read_gpus_linux(racine="/sys/class/drm"):
    """Cartes AMD/Intel/NVIDIA vues par le noyau (sans outil à installer). La mémoire vient de mem_info_vram_total (AMD)."""
    gpus = []
    base = Path(racine)
    if not base.is_dir():
        return gpus
    for carte in sorted(base.glob("card[0-9]*")):
        if "-" in carte.name:
            continue
        dev = carte / "device"
        try:
            fabricant = VENDORS.get((dev / "vendor").read_text().strip().lower(), "inconnu")
        except OSError:
            continue
        octets = 0
        try:
            octets = int((dev / "mem_info_vram_total").read_text().strip())
        except (OSError, ValueError):
            pass
        gpus.append(Gpu(f"Carte {carte.name[4:]} ({fabricant})", fabricant, round(octets / GO, 1), 0.0, "sysfs"))
    return gpus


# ---------------------------------------------------------------- mémoire, processeur, disques


def _ram_windows():
    import ctypes

    class Etat(ctypes.Structure):
        _fields_ = [
            ("longueur", ctypes.c_ulong),
            ("charge", ctypes.c_ulong),
            ("total", ctypes.c_ulonglong),
            ("libre", ctypes.c_ulonglong),
            ("e1", ctypes.c_ulonglong),
            ("e2", ctypes.c_ulonglong),
            ("e3", ctypes.c_ulonglong),
            ("e4", ctypes.c_ulonglong),
            ("e5", ctypes.c_ulonglong),
        ]

    e = Etat()
    e.longueur = ctypes.sizeof(e)
    if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(e)):
        return e.total / GO, e.libre / GO
    return 0.0, 0.0


def name_cpu_linux(texte):
    """Le nom du processeur d'après /proc/cpuinfo (« Intel(R) Core(TM) i7-1165G7 »), ou une chaîne vide."""
    for ligne in (texte or "").splitlines():
        if ligne.lower().startswith("model name") and ":" in ligne:
            return " ".join(ligne.split(":", 1)[1].split())
    return ""


def parse_meminfo(texte):
    """/proc/meminfo -> (total, disponible) en Go."""
    valeurs = {}
    for ligne in (texte or "").splitlines():
        if ":" in ligne:
            cle, reste = ligne.split(":", 1)
            morceaux = reste.split()
            if morceaux and morceaux[0].isdigit():
                valeurs[cle] = int(morceaux[0]) * 1024
    return valeurs.get("MemTotal", 0) / GO, valeurs.get("MemAvailable", valeurs.get("MemFree", 0)) / GO


def cpus_available(racine="/sys/fs/cgroup"):
    """Le nombre de processeurs que ce processus peut vraiment utiliser : les cœurs de la machine, sauf si un conteneur a reçu une limite (cpus: '6' dans docker-compose)."""
    n = os.cpu_count() or 0
    try:
        quota, periode = (
            (Path(racine) / "cpu.max").read_text().split()[:2]
        )  # cgroup v2 : « 600000 100000 » = 6 processeurs ; « max 100000 » = pas de limite
        if quota != "max" and int(periode) > 0:
            n = min(n, max(1, int(-(-int(quota) // int(periode)))))
            return n
    except (OSError, ValueError):
        pass
    try:
        quota = int((Path(racine) / "cpu/cpu.cfs_quota_us").read_text().strip())  # cgroup v1
        periode = int((Path(racine) / "cpu/cpu.cfs_period_us").read_text().strip())
        if quota > 0 and periode > 0:
            n = min(n, max(1, int(-(-quota // periode))))
    except (OSError, ValueError):
        pass
    return n


def _no_user_budget():
    return ""


USER_BUDGET = _no_user_budget  # remplacé par core : le réglage « budget_go » (en Go, 0 = automatique) ; ce module ne lit pas les réglages lui-même


def impose_budget(texte):
    """Le budget voulu par l'utilisateur (Go), ou 0 s'il n'en a pas donné ou si la valeur est absurde."""
    try:
        v = float(str(texte).replace(",", ".").strip())
    except ValueError:
        return 0.0
    return round(v, 1) if 0.5 <= v <= 4096 else 0.0


def container_limit(racine="/sys/fs/cgroup"):
    """(limite, utilisé) en Go de la mémoire d'un conteneur à qui on a donné une limite (mem_limit, --memory), ou (0, 0) sans limite : /proc/meminfo montre alors la RAM de la machine hôte, pas ce que le conteneur a le droit d'utiliser."""
    base = Path(racine)
    for limite_f, usage_f in (
        ("memory.max", "memory.current"),
        ("memory/memory.limit_in_bytes", "memory/memory.usage_in_bytes"),
    ):  # cgroup v2, puis v1
        try:
            brut = (base / limite_f).read_text().strip()
            if not brut.isdigit() or int(brut) >= 1 << 50:  # « max » ou « illimité » (v1 : un nombre énorme)
                continue
            return int(brut) / GO, int((base / usage_f).read_text().strip()) / GO
        except (OSError, ValueError):
            continue
    return 0.0, 0.0


def read_ram(systeme, lanceur=launch):
    if systeme == "windows":
        return _ram_windows()
    if systeme == "linux":
        try:
            total, dispo = parse_meminfo(Path("/proc/meminfo").read_text())
        except OSError:
            return 0.0, 0.0
        limite, utilise = container_limit()
        if limite and limite < total:  # conteneur limité : c'est cette limite qui compte, pas la RAM de la machine
            total, dispo = limite, min(dispo, max(0.0, limite - utilise))
        return total, dispo
    if systeme == "macos":
        total = lanceur(["sysctl", "-n", "hw.memsize"]).strip()
        return (int(total) / GO if total.isdigit() else 0.0), 0.0
    return 0.0, 0.0


def list_disks(systeme):
    racines = []
    if systeme == "windows":
        import ctypes

        masque = ctypes.windll.kernel32.GetLogicalDrives()
        for i in range(26):
            lettre = chr(65 + i) + ":\\"
            if (
                masque & (1 << i) and ctypes.windll.kernel32.GetDriveTypeW(lettre) == 3
            ):  # 3 = disque fixe (pas de clé USB, lecteur réseau, CD)
                racines.append(lettre)
    else:
        racines = ["/", str(Path.home())] + [
            x
            for x in (
                os.environ.get("LUTIN_HOME"),
                os.environ.get("OLLAMA_MODELS"),
                os.environ.get("LUTIN_WORKSPACE") or os.environ.get("LUTIN_TRAVAIL"),
            )
            if x and Path(x).exists()
        ]  # conteneur : les volumes comptent
    disques, vus = [], set()
    for r in racines:
        try:
            u = shutil.disk_usage(r)
        except OSError:
            continue
        cle = (u.total, u.free)
        if cle in vus:
            continue
        vus.add(cle)
        disques.append(Disk(r, round(u.free / GO, 1), round(u.total / GO, 1)))
    return disques


def demo_profile():
    """Une machine fictive (variable LUTIN_DEMO) : les captures d'écran de la documentation ne montrent jamais le matériel ni les chemins de celui qui les prend."""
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


def detect(lanceur=launch):
    """Le profil complet de cette machine."""
    if os.environ.get("LUTIN_DEMO"):
        return demo_profile()
    systeme = {"Windows": "windows", "Linux": "linux", "Darwin": "macos"}.get(
        platform.system(), platform.system().lower()
    )
    p = Profile(
        systeme=systeme,
        architecture=platform.machine().lower(),
        cpu=platform.processor() or "",
        coeurs=cpus_available(),
    )
    if systeme == "linux" and (not p.cpu or p.cpu in ("x86_64", "aarch64")):
        try:
            p.cpu = name_cpu_linux(Path("/proc/cpuinfo").read_text()) or p.cpu
        except OSError:
            pass
    p.ram_go, p.ram_libre_go = (round(x, 1) for x in read_ram(systeme, lanceur))
    nvidia = (
        parse_nvidia_smi(
            lanceur(["nvidia-smi", "--query-gpu=name,memory.total,memory.free", "--format=csv,noheader,nounits"])
        )
        if shutil.which("nvidia-smi")
        else []
    )
    autres = []
    if systeme == "windows":
        autres = parse_gpus_windows(lanceur(["powershell", "-NoProfile", "-Command", SCRIPT_GPU_WINDOWS], 20))
        autres = [
            g for g in autres if not (g.fabricant == "nvidia" and nvidia)
        ]  # nvidia-smi est plus fiable pour NVIDIA
    elif systeme == "linux":
        autres = [g for g in read_gpus_linux() if not (g.fabricant == "nvidia" and nvidia)]
    elif systeme == "macos" and p.architecture in ("arm64", "aarch64"):
        autres = [Gpu("Apple Silicon (mémoire partagée)", "apple", round(p.ram_go, 1), 0.0, "mémoire unifiée")]
    p.gpus = nvidia + autres
    declare = parse_declared_gpu(os.environ.get("LUTIN_GPU", ""))
    if declare:
        p.gpus = declare  # la déclaration de l'utilisateur l'emporte sur la détection
    p.disques = list_disks(systeme)
    return p
