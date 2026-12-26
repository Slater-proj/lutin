"""LM Studio, driven by Lutin without its interface: the official installer of its daemon "llmster", then the `lms`
command (daemon, local server, download and list of models).

What this module does, and only on an explicit click from the user:
  - download the official installer (https://lmstudio.ai/install.sh or install.ps1) and run it; the installer checks
    the SHA-512 sum of what it downloads itself;
  - start the daemon and the local server on 127.0.0.1 (`lms daemon up`, `lms server start`), stop them, update it
    (`lms daemon update`);
  - download a model (`lms get`) and list the ones that are there (`lms ls --json`).
What it does NOT do: uninstall (the models are in LM Studio's folder), nor expose the server on the network (address
127.0.0.1 is forced).
The commands come from the LM Studio documentation (lmstudio.ai/docs/cli); **Lutin has not run them on a real LM
Studio installation**."""

import glob
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

from .i18n import t

URL_SH = "https://lmstudio.ai/install.sh"
URL_PS1 = "https://lmstudio.ai/install.ps1"
# never another address: LM Studio's server does not leave this machine
HOST = "127.0.0.1"
DEFAULT_PORT = 1234
MAX_SCRIPT_SIZE = 400_000
RE_MODEL = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.\-/@:]{1,120}$")


def lms_path():
    """The `lms` command (installed by llmster or by the desktop application), or None."""
    found = shutil.which("lms")
    if found:
        return found
    exe = Path.home() / ".lmstudio" / "bin" / ("lms.exe" if os.name == "nt" else "lms")
    return str(exe) if exe.is_file() else None


def responds(port):
    """True if the local server answers /v1/models with 200 on this port."""
    try:
        with urllib.request.urlopen(f"http://{HOST}:{int(port)}/v1/models", timeout=3) as response:
            return response.status == 200
    except (urllib.error.URLError, OSError, ValueError):
        return False


def _script(url, opener=urllib.request.urlopen):
    """Downloads the installer script, refusing any redirect away from lmstudio.ai and any empty or too big file."""
    req = urllib.request.Request(url, headers={"User-Agent": "Lutin"})
    with opener(req, timeout=30) as response:
        if not str(response.geturl()).startswith("https://lmstudio.ai/"):
            raise ValueError(t("L'installeur de LM Studio a été redirigé ailleurs : refusé."))
        body = response.read(MAX_SCRIPT_SIZE + 1)
    if len(body) > MAX_SCRIPT_SIZE or not body.strip():
        raise ValueError(t("L'installeur de LM Studio est vide ou trop gros : refusé."))
    return body


def installer_command(chemin_script):
    """The command that runs the installer script for this system."""
    if os.name == "nt":
        return ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(chemin_script)]
    return ["bash", str(chemin_script)]


def _follow(proc, dire, annule=lambda: False):
    """Passes on each line written by the command; returns (code, last lines). A cancellation stops the command."""
    last_lines = []
    try:
        for line in proc.stdout:
            line = line.strip()
            if line:
                last_lines = [*last_lines, line][-12:]
                dire(line[:200])
            if annule():
                proc.terminate()
                break
        code = proc.wait()
    finally:
        if proc.poll() is None:
            proc.kill()
    return code, last_lines


# On Linux, llmster needs libatomic (its installer requires it). The package depends on the distribution's manager.
LIBATOMIC_PACKAGES = (
    ("apt-get", "libatomic1"),
    ("dnf", "libatomic"),
    ("yum", "libatomic"),
    ("zypper", "libatomic1"),
    ("apk", "libatomic"),
)


def libatomic_present():
    """True if libatomic is there (or does not matter: only Linux needs it)."""
    if os.name != "posix" or os.uname().sysname != "Linux":
        return True
    return any(
        glob.glob(pattern)
        for pattern in (
            "/usr/lib*/libatomic.so*",
            "/usr/lib/*/libatomic.so*",
            "/lib*/libatomic.so*",
            "/lib/*/libatomic.so*",
            "/usr/local/lib*/libatomic.so*",
        )
    )


def libatomic_commands(trouver=shutil.which):
    """The commands (index update, then installation) for THIS distribution, or [] when it is not recognized."""
    for manager, package in LIBATOMIC_PACKAGES:
        if trouver(manager):
            if manager == "apt-get":
                return [["apt-get", "update"], ["apt-get", "install", "-y", package]]
            if manager == "apk":
                return [["apk", "add", package]]
            if manager == "zypper":
                return [["zypper", "--non-interactive", "install", package]]
            return [[manager, "install", "-y", package]]
    return []


def prepare_dependencies(dire=print, spawn=subprocess.run, present=None, trouver=shutil.which, root=None):
    """Installs libatomic if it is missing (as root, or with sudo without password); otherwise says the exact command
    to run. Nothing is tried anywhere but on Linux."""
    if (present or libatomic_present)():
        return
    commands = libatomic_commands(trouver)
    text = " && ".join(" ".join(c) for c in commands) or "apt-get install -y libatomic1"
    is_root = (os.geteuid() == 0) if root is None and hasattr(os, "geteuid") else bool(root)
    prefix = []
    if not is_root:
        sudo = trouver("sudo")
        if sudo and spawn([sudo, "-n", "true"], capture_output=True, timeout=10).returncode == 0:
            prefix = [sudo, "-n"]
        else:
            commands = []
    if not commands:
        raise ValueError(
            t(
                "LM Studio a besoin de la bibliothèque libatomic, absente de cette machine, et Lutin ne peut pas l'installer lui-même (pas de droits administrateur). Lance cette commande, puis recommence : sudo {}"
            ).format(text)
        )
    dire(t("Installation de la bibliothèque libatomic, demandée par LM Studio…"))
    for command in commands:
        result = spawn(
            prefix + command,
            capture_output=True,
            text=True,
            timeout=600,
            encoding="utf-8",
            errors="replace",
            stdin=subprocess.DEVNULL,
        )
        if result.returncode != 0:
            raise ValueError(
                t("L'installation de libatomic a échoué ({}). Lance toi-même : sudo {}").format(
                    ((result.stdout or "") + (result.stderr or ""))[-200:].strip(), text
                )
            )


def install(dire=print, opener=urllib.request.urlopen, spawn=subprocess.Popen, annule=lambda: False, dependances=None):
    """Downloads then runs the official llmster installer (LM Studio's daemon, without interface).

    Returns the path of `lms`."""
    (dependances or prepare_dependencies)(dire)
    dire(t("Téléchargement de l'installeur officiel de LM Studio…"))
    body = _script(URL_PS1 if os.name == "nt" else URL_SH, opener)
    with tempfile.TemporaryDirectory(prefix="lutin-lmstudio-") as tmp:
        script = Path(tmp) / ("install.ps1" if os.name == "nt" else "install.sh")
        script.write_bytes(body)
        dire(t("Installation de LM Studio (llmster)…"))
        proc = spawn(
            installer_command(script),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        code, last_lines = _follow(proc, dire, annule)
    if code != 0 and not annule():
        if any("libatomic" in line for line in last_lines):
            raise ValueError(
                t(
                    "LM Studio a besoin de la bibliothèque libatomic : installe-la (Debian/Ubuntu : sudo apt-get install -y libatomic1 ; Fedora : sudo dnf install -y libatomic), puis recommence."
                )
            )
        raise ValueError(
            t("L'installeur de LM Studio s'est arrêté (code {}). Fin de son message :\n{}").format(
                code, "\n".join(last_lines[-6:])
            )
        )
    lms = lms_path()
    if not lms:
        raise ValueError(
            t(
                "L'installation s'est terminée mais la commande « lms » est introuvable : ouvre un nouveau terminal ou relance Lutin pour que le PATH soit relu."
            )
        )
    return lms


def _lms(args, delay=120, spawn=subprocess.run):
    """Runs `lms` with these arguments; raises ValueError if it is not installed or cannot be started."""
    lms = lms_path()
    if not lms:
        raise ValueError(t("LM Studio n'est pas installé : installe-le d'abord (Modèles › Moteurs)."))
    try:
        return spawn(
            [lms, *args],
            capture_output=True,
            text=True,
            timeout=delay,
            encoding="utf-8",
            errors="replace",
            stdin=subprocess.DEVNULL,
        )
    except (OSError, subprocess.SubprocessError) as e:
        raise ValueError(t("La commande « lms » a échoué : {}").format(e)) from None


def start(port=DEFAULT_PORT, attente_s=60, spawn=subprocess.run, repond_=responds, sleeper=time.sleep):
    """`lms daemon up` then `lms server start --port N` (127.0.0.1 by default), then waits for /v1/models to answer."""
    if repond_(port):
        return port
    result = _lms(["daemon", "up"], 90, spawn)
    if result.returncode != 0:
        raise ValueError(
            t("Le démon de LM Studio n'a pas démarré : {}").format(
                ((result.stdout or "") + (result.stderr or ""))[-300:]
            )
        )
    result = _lms(["server", "start", "--port", str(int(port))], 90, spawn)
    if result.returncode != 0:
        raise ValueError(
            t("Le serveur de LM Studio n'a pas démarré : {}").format(
                ((result.stdout or "") + (result.stderr or ""))[-300:]
            )
        )
    deadline = time.time() + attente_s
    while time.time() < deadline:
        if repond_(port):
            return port
        sleeper(1)
    raise ValueError(t("LM Studio ne répond pas après {} s sur le port {}.").format(attente_s, port))


def stop(spawn=subprocess.run):
    """`lms server stop` then `lms daemon down`: the server stops and its memory is released."""
    _lms(["server", "stop"], 60, spawn)
    result = _lms(["daemon", "down"], 60, spawn)
    return result.returncode == 0


def update(spawn=subprocess.run):
    """`lms daemon update`: updates LM Studio's daemon. Raises ValueError if the update fails."""
    result = _lms(["daemon", "update"], 600, spawn)
    if result.returncode != 0:
        raise ValueError(
            t("La mise à jour de LM Studio a échoué : {}").format(
                ((result.stdout or "") + (result.stderr or ""))[-300:]
            )
        )
    return True


def download(nom, dire=print, spawn=subprocess.Popen, annule=lambda: False):
    """`lms get <model>`: downloads a model into LM Studio's folder. Only simple names are accepted
    (owner/name, with an optional @quantization)."""
    nom = str(nom or "").strip()
    if not RE_MODEL.match(nom) or nom.startswith("-"):
        raise ValueError(t("Nom de modèle invalide : {}").format(nom[:60]))
    lms = lms_path()
    if not lms:
        raise ValueError(t("LM Studio n'est pas installé : installe-le d'abord (Modèles › Moteurs)."))
    proc = spawn(
        [lms, "get", nom],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        stdin=subprocess.DEVNULL,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    code, last_lines = _follow(proc, dire, annule)
    if code != 0 and not annule():
        raise ValueError(
            t("LM Studio n'a pas pu télécharger ce modèle (code {}). Fin de son message :\n{}").format(
                code, "\n".join(last_lines[-6:])
            )
        )
    return True


def models(spawn=subprocess.run):
    """The models already downloaded: [{nom, taille_go}] from `lms ls --json` (empty list if the output cannot be read)."""
    result = _lms(["ls", "--json"], 60, spawn)
    try:
        data = json.loads(result.stdout or "[]")
    except ValueError:
        return []
    out = []
    for entry in data if isinstance(data, list) else []:
        if isinstance(entry, dict) and entry.get("type", "llm") in ("llm", "vlm"):
            name = str(entry.get("modelKey") or entry.get("path") or entry.get("displayName") or "")
            if name:
                out.append(
                    {
                        "nom": name[:120],
                        "taille_go": round(float(entry.get("sizeBytes") or 0) / 1e9, 1),
                        "chemin": str(entry.get("path") or "")[:300],
                    }
                )
    return out


def models_folder():
    """The folder where LM Studio keeps its models."""
    return Path.home() / ".lmstudio" / "models"


def remove_model(nom, lister=None):
    """Deletes the file of a downloaded model (and the folders it leaves empty).

    The file is looked up in LM Studio's list and must be INSIDE its models folder: nothing else is ever deleted."""
    from . import storage

    found = next((m for m in (lister or models)() if m["nom"] == nom), None)
    root = models_folder().resolve()
    if not found or not found.get("chemin"):
        raise ValueError(t("Ce modèle n'est pas dans la liste de LM Studio."))
    target = (root / found["chemin"]).resolve()
    if root not in target.parents or not target.is_file():
        raise ValueError(
            t("Le fichier de ce modèle n'est pas dans le dossier des modèles de LM Studio : Lutin ne le supprime pas.")
        )
    storage.delete_file(target)
    for folder in (target.parent, target.parent.parent):
        try:
            if folder != root and not any(folder.iterdir()):
                folder.rmdir()
        except OSError:
            break
    return True
