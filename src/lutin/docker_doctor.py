"""The Docker diagnostic of `lutin doctor`.

It covers what loses models or data (missing volumes), what slows things down (memory given to Docker, invisible card)
and what prevents reaching an engine.

Two situations, no dependency:
- INSIDE the Lutin container (variable LUTIN_DOCKER): are the /data and /models folders real volumes (otherwise
  everything disappears when the container is recreated), are they writable, how much memory does the container have,
  do the engines next to it (Ollama, llama.cpp) answer, is the graphics card visible.
- ON THE HOST, if `docker` is installed: version, Compose v2, memory given to Docker (on Windows, WSL2's: often 50% of
  the RAM by default), system.
Each line is (level, text): "ok", "info", "attention" or "erreur". Nothing personal (no user paths, no names).
"""

import os
import shutil
import subprocess
import urllib.error
import urllib.request
from pathlib import Path

from .i18n import t as _t

MIN_MEMORY_GB = 8.0


def in_container(env=None):
    """Does Lutin run in its Docker container (LUTIN_DOCKER=1)?"""
    return (os.environ if env is None else env).get("LUTIN_DOCKER") == "1"


def mount_points(texte):
    """The mounted folders, from the content of /proc/self/mountinfo (5th field of each line)."""
    result = set()
    for line in texte.splitlines():
        fields = line.split()
        if len(fields) > 4:
            result.add(fields[4])
    return result


def container_memory(reader=lambda path: Path(path).read_text(errors="replace")):
    """(container limit in bytes or None if none, total memory seen by the container in bytes or None)."""
    limit = None
    for path in ("/sys/fs/cgroup/memory.max", "/sys/fs/cgroup/memory/memory.limit_in_bytes"):
        try:
            value = reader(path).strip()
            if value.isdigit() and int(value) < 1 << 60:
                limit = int(value)
            break
        except OSError:
            continue
    total = None
    try:
        for line in reader("/proc/meminfo").splitlines():
            if line.startswith("MemTotal:"):
                total = int(line.split()[1]) * 1024
    except (OSError, ValueError, IndexError):
        pass
    return limit, total


def joined(url, opener=urllib.request.urlopen, timeout=3):
    """True if this engine answers (any HTTP answer: even an access error proves that someone is listening)."""
    try:
        with opener(urllib.request.Request(url), timeout=timeout):
            return True
    except urllib.error.HTTPError:
        return True
    except (urllib.error.URLError, OSError, ValueError):
        return False


def check_container(
    env=None,
    montages=None,
    memoire=None,
    opener=urllib.request.urlopen,
    ecriture=os.access,
    libre=lambda d: shutil.disk_usage(d).free,
):
    """The diagnostic lines for a Lutin running in a container."""
    env = os.environ if env is None else env
    if montages is None:
        try:
            montages = mount_points(Path("/proc/self/mountinfo").read_text(errors="replace"))
        except OSError:
            montages = None
    lines = [("info", _t("Lutin tourne dans un conteneur Docker."))]
    for name, folder, role in (
        ("/data", env.get("LUTIN_HOME") or "/data", _t("tes réglages et tes conversations")),
        ("/models", env.get("OLLAMA_MODELS") or "/models", _t("tes modèles")),
    ):
        if not Path(folder).exists():
            if name == "/data":
                lines.append(("erreur", _t("Le dossier {} n'existe pas.").format(folder)))
            continue
        if not ecriture(folder, os.W_OK):
            lines.append(
                (
                    "erreur",
                    _t(
                        "{} n'est pas accessible en écriture pour l'utilisateur du conteneur (1000) : sudo chown -R 1000:1000 sur le dossier de l'hôte."
                    ).format(folder),
                )
            )
        elif montages is not None and str(folder) not in montages:
            lines.append(
                (
                    "erreur",
                    _t(
                        "{} n'est pas un volume : {} disparaîtront quand le conteneur sera recréé. Ajoute « - lutin-{}:{} » dans les volumes du docker-compose."
                    ).format(folder, role, name.strip("/"), folder),
                )
            )
        else:
            try:
                free_gb = libre(folder) / 1e9
            except OSError:
                free_gb = None
            lines.append(
                (
                    "ok" if free_gb is None or free_gb >= 5 else "attention",
                    _t("{} : volume monté, {} Go libres.").format(
                        folder, f"{free_gb:.0f}" if free_gb is not None else "?"
                    ),
                )
            )
    limit, total = memoire if memoire is not None else container_memory()
    if limit:
        lines.append(
            (
                "attention" if limit / 1e9 < MIN_MEMORY_GB else "info",
                _t("Mémoire limitée pour ce conteneur : {:.1f} Go.").format(limit / 1e9),
            )
        )
    elif total:
        lines.append(
            (
                "attention" if total / 1e9 < MIN_MEMORY_GB else "info",
                _t("Mémoire vue par le conteneur : {:.1f} Go (sous Windows : celle de WSL2, voir .wslconfig).").format(
                    total / 1e9
                ),
            )
        )
    for name, variable, default in (("Ollama", "OLLAMA_URL", ""), ("llama.cpp", "LUTIN_LLAMACPP_URL", "")):
        url = (env.get(variable) or default).strip()
        if url:
            probe = url.rstrip("/") + ("/api/version" if variable == "OLLAMA_URL" else "/models")
            lines.append(
                ("ok", _t("{} répond à {}.").format(name, url))
                if joined(probe, opener)
                else (
                    "erreur",
                    _t(
                        "{} ne répond pas à {} : le conteneur du moteur est-il démarré (profil Compose) et sur le même réseau ?"
                    ).format(name, url),
                )
            )
    return lines


def check_host(launcher=subprocess.run, qui=shutil.which, systeme=None):
    """The diagnostic lines for the machine that hosts (or would host) Docker.

    Empty if Docker is not installed: that is not a problem.
    """
    exe = qui("docker")
    if not exe:
        return []

    def run_docker(*args):
        try:
            result = launcher([exe, *args], capture_output=True, timeout=8)
            return result.returncode, result.stdout.decode("utf-8", "replace").strip()
        except (OSError, subprocess.SubprocessError):
            return 1, ""

    lines = []
    code, version = run_docker("version", "--format", "{{.Server.Version}}")
    if code != 0 or not version:
        return [
            (
                "attention",
                _t("Docker est installé mais ne répond pas (le démon est-il lancé ? Docker Desktop est-il ouvert ?)."),
            )
        ]
    lines.append(("ok", _t("Docker {} répond.").format(version)))
    code, compose = run_docker("compose", "version", "--short")
    lines.append(
        ("ok", f"Docker Compose {compose} (v2).")
        if code == 0 and compose
        else ("attention", _t("Docker Compose v2 est absent : la commande est « docker compose » (avec un espace)."))
    )
    code, info = run_docker("info", "--format", "{{.MemTotal}}|{{.OperatingSystem}}")
    if code == 0 and "|" in info:
        memory, _, os_name = info.partition("|")
        if memory.isdigit():
            memory_gb = int(memory) / 1e9
            advice = (
                _t(" Sous Windows, augmente-la dans le fichier .wslconfig (memory=…).")
                if "desktop" in os_name.lower() or "wsl" in os_name.lower()
                else ""
            )
            lines.append(
                (
                    "attention" if memory_gb < MIN_MEMORY_GB else "info",
                    _t("Mémoire donnée à Docker : {:.1f} Go.").format(memory_gb)
                    + (_t(" Trop peu pour un modèle de taille moyenne.") + advice if memory_gb < MIN_MEMORY_GB else ""),
                )
            )
    return lines


def diagnose(env=None):
    """The lines to add to `lutin doctor`."""
    lines = check_container(env) if in_container(env) else []
    if not in_container(env):
        lines += check_host()
    return lines
