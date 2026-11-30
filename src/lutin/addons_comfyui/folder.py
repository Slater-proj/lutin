"""Finding the ComfyUI installation folder and the command that starts it."""

import os
import re
import subprocess
from pathlib import Path

from .. import addons
from ..i18n import t as _t
from .common import IDENT


# --------------------------------------------------------------------------- detection
def _absolute_argv(info):
    """Return the path of main.py announced by ComfyUI itself (system_stats), if it is absolute."""
    argv = ((info.get("donnees") or {}).get("system") or {}).get("argv") or []
    for arg in argv:
        if str(arg).lower().endswith("main.py") and os.path.isabs(str(arg)):
            return str(arg)
    return ""


def _from_process():
    """Return the command line of the processes that run ComfyUI (best effort: PowerShell on Windows, ps on Linux/macOS)."""
    try:
        if os.name == "nt":
            output = subprocess.run(
                [
                    "powershell",
                    "-NoProfile",
                    "-Command",
                    "Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -match 'main\\.py' } | ForEach-Object { $_.CommandLine }",
                ],
                capture_output=True,
                text=True,
                timeout=20,
            ).stdout
        else:
            output = subprocess.run(["ps", "-eo", "args"], capture_output=True, text=True, timeout=10).stdout
    except (OSError, subprocess.SubprocessError):
        return ""
    for line in output.splitlines():
        match = re.search(r'((?:[A-Za-z]:)?[\\/][^"\n]*?main\.py)', line)
        if match and "comfy" in line.lower():
            return match.group(1).strip()
    return ""


def _usual():
    """Yield the usual installation folders of ComfyUI."""
    base = Path.home()
    yield from (
        base / "ComfyUI",
        base / "Documents" / "ComfyUI",
        base / "Desktop" / "ComfyUI",
        base / "Downloads" / "ComfyUI",
        Path("C:/ComfyUI"),
        Path("D:/ComfyUI"),
        Path("/opt/ComfyUI"),
    )


def valid_folder(c):
    """Tell whether this folder is a ComfyUI installation (main.py and a models folder)."""
    c = Path(c)
    return c.is_dir() and (c / "main.py").is_file() and (c / "models").is_dir()


def find_folder(argv="", profond=True):
    """Return the installation folder of ComfyUI, or "".

    Order: what ComfyUI announces, the command line of the process (only if `profond`: slow), the usual places.
    """
    for source in (argv, _from_process() if profond else ""):
        if source:
            candidate = Path(source).parent
            if valid_folder(candidate):
                return str(candidate)
    for candidate in _usual():
        if valid_folder(candidate):
            return str(candidate)
    return ""


def normalize_folder(raw_path):
    """Return the folder that holds main.py: the one given, or ComfyUI/ inside it (the portable version nests it)."""
    path = Path(str(raw_path or "").strip())
    for candidate in (path, path / "ComfyUI", path / "ComfyUI_windows_portable" / "ComfyUI"):
        if valid_folder(candidate):
            return str(candidate)
    return str(path)


def folder_diagnosis(dossier):
    """Return (valid, reason): whether this folder is really ComfyUI's, and if not why."""
    if not dossier:
        return False, _t("Dossier de ComfyUI non défini.")
    path = Path(dossier)
    if not path.is_dir():
        return False, _t("Ce dossier n'existe pas.")
    if not (path / "main.py").is_file():
        return False, _t(
            "Il n'y a pas de main.py dans ce dossier : choisis celui de ComfyUI (il contient main.py et models)."
        )
    if not (path / "models").is_dir():
        return False, _t("Il n'y a pas de dossier models ici : ce n'est pas une installation de ComfyUI.")
    return True, ""


def folder_comfy():
    """Return the ComfyUI folder to use: the configured one if valid, else the one found by itself."""
    configured = addons.settings(IDENT).get("dossier") or ""
    if configured and valid_folder(configured):
        return configured
    return find_folder("", profond=False) or ""


def candidate_pythons(dossier):
    """Return the places where the Python of ComfyUI may be (portable build, virtual environments)."""
    folder = Path(dossier)
    root = folder.parent
    candidates = [root / "python_embeded" / "python.exe", folder / "python_embeded" / "python.exe"]
    for venv_name in (".venv", "venv"):
        for base in (folder, root):
            candidates += [base / venv_name / "Scripts" / "python.exe", base / venv_name / "bin" / "python"]
    return candidates


def launch_command(dossier, port):
    """Return the command that starts ComfyUI with ITS Python (the portable build's or its virtual environment's).

    No browser is opened. [] if that Python is not found.
    """
    for py in candidate_pythons(dossier):
        if py.is_file():
            command = [str(py), "-s", "main.py", "--port", str(port), "--disable-auto-launch"]
            if "python_embeded" in str(py):
                command.append("--windows-standalone-build")
            return command
    return []
