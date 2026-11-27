"""Finding the ComfyUI installation folder and the command that starts it."""

import os
import re
import subprocess
from pathlib import Path

from .. import addons
from ..i18n import t as _t
from .common import IDENT


# --------------------------------------------------------------------------- détection
def _absolute_argv(r):
    """Le chemin de main.py annoncé par ComfyUI lui-même (system_stats), s'il est absolu."""
    argv = ((r.get("donnees") or {}).get("system") or {}).get("argv") or []
    for a in argv:
        if str(a).lower().endswith("main.py") and os.path.isabs(str(a)):
            return str(a)
    return ""


def _from_process():
    """La ligne de commande des processus qui lancent ComfyUI (best effort : Windows via PowerShell, Linux/macOS via ps)."""
    try:
        if os.name == "nt":
            sortie = subprocess.run(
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
            sortie = subprocess.run(["ps", "-eo", "args"], capture_output=True, text=True, timeout=10).stdout
    except (OSError, subprocess.SubprocessError):
        return ""
    for ligne in sortie.splitlines():
        m = re.search(r'((?:[A-Za-z]:)?[\\/][^"\n]*?main\.py)', ligne)
        if m and "comfy" in ligne.lower():
            return m.group(1).strip()
    return ""


def _usual():
    base = Path.home()
    for c in (
        base / "ComfyUI",
        base / "Documents" / "ComfyUI",
        base / "Desktop" / "ComfyUI",
        base / "Downloads" / "ComfyUI",
        Path("C:/ComfyUI"),
        Path("D:/ComfyUI"),
        Path("/opt/ComfyUI"),
    ):
        yield c


def valid_folder(c):
    c = Path(c)
    return c.is_dir() and (c / "main.py").is_file() and (c / "models").is_dir()


def find_folder(argv="", profond=True):
    """Le dossier d'installation de ComfyUI, ou ''. Ordre : ce qu'annonce ComfyUI, la ligne de commande du processus (seulement si profond : lent), les emplacements usuels."""
    for source in (argv, _from_process() if profond else ""):
        if source:
            c = Path(source).parent
            if valid_folder(c):
                return str(c)
    for c in _usual():
        if valid_folder(c):
            return str(c)
    return ""


def normalize_folder(chemin):
    """Le dossier qui contient main.py : celui qu'on a donné, ou ComfyUI/ dedans (la version portable range ComfyUI dans un sous-dossier)."""
    p = Path(str(chemin or "").strip())
    for c in (p, p / "ComfyUI", p / "ComfyUI_windows_portable" / "ComfyUI"):
        if valid_folder(c):
            return str(c)
    return str(p)


def folder_diagnosis(dossier):
    """(valide, raison) : ce dossier est-il bien celui de ComfyUI, et sinon pourquoi."""
    if not dossier:
        return False, _t("Dossier de ComfyUI non défini.")
    p = Path(dossier)
    if not p.is_dir():
        return False, _t("Ce dossier n'existe pas.")
    if not (p / "main.py").is_file():
        return False, _t(
            "Il n'y a pas de main.py dans ce dossier : choisis celui de ComfyUI (il contient main.py et models)."
        )
    if not (p / "models").is_dir():
        return False, _t("Il n'y a pas de dossier models ici : ce n'est pas une installation de ComfyUI.")
    return True, ""


def folder_comfy():
    """Le dossier de ComfyUI à utiliser : celui qui est réglé s'il est valide, sinon celui qu'on trouve tout seul."""
    regle = addons.settings(IDENT).get("dossier") or ""
    if regle and valid_folder(regle):
        return regle
    return find_folder("", profond=False) or ""


def candidate_pythons(dossier):
    d = Path(dossier)
    racine = d.parent
    candidats = [racine / "python_embeded" / "python.exe", d / "python_embeded" / "python.exe"]
    for v in (".venv", "venv"):
        for base in (d, racine):
            candidats += [base / v / "Scripts" / "python.exe", base / v / "bin" / "python"]
    return candidats


def launch_command(dossier, port):
    """La commande qui démarre ComfyUI avec SON Python (celui de la version portable ou de son environnement virtuel), sans ouvrir de navigateur. [] si on ne trouve pas ce Python."""
    for py in candidate_pythons(dossier):
        if py.is_file():
            commande = [str(py), "-s", "main.py", "--port", str(port), "--disable-auto-launch"]
            if "python_embeded" in str(py):
                commande.append("--windows-standalone-build")
            return commande
    return []
