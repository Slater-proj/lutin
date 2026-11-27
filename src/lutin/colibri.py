"""Colibri (an experimental engine, see docs/EXPERIMENTAL_ENGINES.md): install, start, stop, command line only.

What this module does, and only on an explicit command from the user (`lutin colibri ...`):
  - download the official archive of the latest release of JustVugg/colibri and **check its SHA-256 sum** (the
    release's SHA256SUMS.txt is mandatory);
  - unpack it into Lutin's data folder (nothing is written anywhere else);
  - run `coli serve` (local address 127.0.0.1 only) and `coli stop`, the commands described by Colibri itself.
What it does NOT do: choose or download a model (several dozen GB: `coli setup` / `coli import` of Colibri), nor
expose it on the network.
The commands come from reading the `coli` script of v2.1.0; **Colibri has not been run with a model**: the start-up
is still to be tried (see docs/VALIDATION.md, engines)."""

import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

from . import config, updates
from .engine_replace import replace_folder
from .i18n import t

REPO = "JustVugg/colibri"
PREFIX = f"https://github.com/{REPO}/releases/download/"
RE_NAME = re.compile(r"^colibri-v\d+\.\d+\.\d+-(windows|linux|macos)-[a-z0-9_]+\.(zip|tar\.gz)$")
RE_VERSION = re.compile(r"^\d{1,3}\.\d{1,3}\.\d{1,3}$")
DEFAULT_PORT = 8000
# never another address: Colibri does not leave this machine
HOST = "127.0.0.1"


def archive_name(version, systeme=None, architecture=None):
    """The name of the official archive for this system (the archives listed by the v2.1.0 release), or ValueError."""
    systeme = (systeme or sys.platform).lower()
    architecture = (architecture or __import__("platform").machine()).lower()
    x86 = architecture in ("amd64", "x86_64", "x64")
    if systeme.startswith("win") and x86:
        end = "windows-x86_64.zip"
    elif systeme.startswith("linux") and x86:
        end = "linux-x86_64.tar.gz"
    elif systeme in ("darwin", "macos") and architecture in ("arm64", "aarch64"):
        end = "macos-arm64.tar.gz"
    else:
        raise ValueError(t("Colibri ne publie pas d'archive pour ce système ({} {}).").format(systeme, architecture))
    return f"colibri-v{version}-{end}"


def latest_version(http=updates.http_get):
    """The number (X.Y.Z) of the latest Colibri release, through the GitHub API.

    OSError without a network, ValueError if it cannot be read."""
    cause = ""
    try:
        status, _, body = http(
            f"https://api.github.com/repos/{REPO}/releases/latest", {"Accept": "application/vnd.github+json"}
        )
        if status == 200:
            version = str(json.loads(body.decode("utf-8")).get("tag_name", "")).lstrip("v")
            if not RE_VERSION.match(version):
                raise ValueError(t("Numéro de version de Colibri illisible : {}").format(version[:30]))
            return version
        cause = f"HTTP {status}"
    except OSError as e:
        cause = str(e)
    # the GitHub API refuses (request limit: HTTP 403) or does not answer: the public releases page says the same
    try:
        version = (updates.version_from_page(REPO, http) or "").lstrip("v")
        if RE_VERSION.match(version):
            return version
    except OSError:
        pass
    raise ValueError(
        t("Impossible de lire la dernière version de Colibri ({}). {}").format(cause, updates.followup_error(cause))
    )


def folder_colibri(dossiers=None):
    """The folder where Colibri is installed, inside Lutin's data folder."""
    from . import docker_engines

    return docker_engines.base_engines((dossiers or config.folders())["donnees"]) / "colibri"


def extract(archive, cible):
    """Unpacks without ever writing outside `cible` (a malicious file name such as "../x" is refused)."""
    cible = Path(cible).resolve()
    cible.mkdir(parents=True, exist_ok=True)

    def inside(name):
        dest = (cible / name).resolve()
        if cible != dest and cible not in dest.parents:
            raise ValueError(
                t("Archive refusée : un fichier sortirait du dossier d'installation ({}).").format(name[:80])
            )
        return dest

    archive = str(archive)
    if archive.endswith(".zip"):
        with zipfile.ZipFile(archive) as z:
            for info in z.infolist():
                inside(info.filename)
            z.extractall(cible)
    else:
        with tarfile.open(archive) as tf:
            for member in tf.getmembers():
                inside(member.name)
                if member.issym() or member.islnk() or member.isdev():
                    raise ValueError(t("Archive refusée : lien ou fichier spécial ({}).").format(member.name[:80]))
            # every name was checked above; the filter checks each member when it is written
            tf.extractall(cible, **({"filter": "data"} if hasattr(tarfile, "data_filter") else {}))  # noqa: S202


def archive_root(cible):
    """The folder that holds `coli` (at the root of the archive, or in a single sub-folder)."""
    cible = Path(cible)
    if (cible / "coli").is_file():
        return cible
    for sub in cible.iterdir():
        if sub.is_dir() and (sub / "coli").is_file():
            return sub
    raise ValueError(t("Le script « coli » est introuvable dans l'archive de Colibri."))


def install(
    version=None,
    dossiers=None,
    http=updates.http_get,
    ouvrir=urllib.request.urlopen,
    systeme=None,
    architecture=None,
    dire=print,
):
    """Downloads, checks and unpacks Colibri. Returns (version, folder holding `coli`).

    Does nothing if this version is already there."""
    version = (version or latest_version(http)).lstrip("v")
    if not RE_VERSION.match(version):
        raise ValueError(t("Numéro de version invalide (exemple : 2.1.0)."))
    name = archive_name(version, systeme, architecture)
    base = folder_colibri(dossiers)
    target = base / ("v" + version)
    if (target / "coli").is_file() or (target.is_dir() and any(target.glob("*/coli"))):
        dire(t("Colibri {} est déjà installé.").format(version))
    else:
        url = f"{PREFIX}v{version}/{name}"
        with tempfile.TemporaryDirectory(prefix="lutin-colibri-") as tmp:
            dire(t("Téléchargement de {} …").format(name))
            archive, _ = updates.download_verified_wheel(
                url, tmp, http=http, ouvrir=ouvrir, nom_valide=RE_NAME, exiger_sommes=True, prefixe=PREFIX
            )
            dire(t("✔ Somme SHA-256 vérifiée."))
            partial = base / ("v" + version + ".partiel")
            shutil.rmtree(partial, ignore_errors=True)
            try:
                extract(archive, partial)
                archive_root(partial)
            except (ValueError, OSError, zipfile.BadZipFile, tarfile.TarError):
                shutil.rmtree(partial, ignore_errors=True)
                raise
            # the same robust replacement as llama.cpp (antivirus, open files on Windows)
            replace_folder(partial, target)
    (base / "actuelle.txt").write_text(version, encoding="utf-8")
    return version, archive_root(target)


def installed(dossiers=None):
    """(version, folder holding `coli`), or None."""
    base = folder_colibri(dossiers)
    try:
        version = (base / "actuelle.txt").read_text(encoding="utf-8").strip()
        return version, archive_root(base / ("v" + version))
    except (OSError, ValueError):
        return None


def command_server(racine, modele, port=DEFAULT_PORT, python=None):
    """Colibri's command (`coli serve`), always on 127.0.0.1."""
    return [
        python or sys.executable,
        str(Path(racine) / "coli"),
        "serve",
        "--host",
        HOST,
        "--port",
        str(int(port)),
        "--model",
        str(modele),
    ]


def responds(port):
    """Does Colibri's server answer on /v1/models? (plain HTTP, on the local loop only)"""
    try:
        with urllib.request.urlopen(f"http://{HOST}:{int(port)}/v1/models", timeout=3) as response:
            return response.status == 200
    except (urllib.error.URLError, OSError, ValueError):
        return False


def start(
    modele, port=DEFAULT_PORT, dossiers=None, attente_s=90, lancer=subprocess.Popen, repond_=responds, dormir=time.sleep
):
    """Starts `coli serve` on a model folder already prepared by Colibri (`coli setup` or `coli import`), then waits
    for it to answer. Raises ValueError with the end of the log if it stops."""
    found = installed(dossiers)
    if not found:
        raise ValueError(t("Colibri n'est pas installé : lance d'abord « lutin colibri install »."))
    if not Path(modele).is_dir():
        raise ValueError(
            t(
                "Le dossier de modèle n'existe pas : {} (prépare-le avec « coli setup » ou « coli import » de Colibri)."
            ).format(modele)
        )
    _, root = found
    journal = folder_colibri(dossiers) / "colibri.log"
    journal.parent.mkdir(parents=True, exist_ok=True)
    extra = (
        {
            "creationflags": getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
            | getattr(subprocess, "DETACHED_PROCESS", 0)
        }
        if sys.platform.startswith("win")
        else {"start_new_session": True}
    )
    with open(journal, "wb") as output:
        proc = lancer(
            command_server(root, modele, port),
            cwd=str(root),
            stdout=output,
            stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL,
            **extra,
        )
    deadline = time.time() + attente_s
    while time.time() < deadline:
        if proc.poll() is not None:
            journal_tail = journal.read_text(encoding="utf-8", errors="replace")[-600:] if journal.exists() else ""
            raise ValueError(t("Colibri s'est arrêté au démarrage. Fin de son journal :\n{}").format(journal_tail))
        if repond_(port):
            return port
        dormir(1)
    raise ValueError(t("Colibri ne répond pas après {} s (son journal : {}).").format(attente_s, journal))


def setup_home():
    """Where `coli setup` keeps its configuration (the same rule as Colibri: COLI_SETUP_HOME, otherwise the user's
    data folder)."""
    import os

    explicit = os.environ.get("COLI_SETUP_HOME")
    if explicit:
        return Path(explicit).expanduser()
    if sys.platform == "win32":
        return Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local")) / "colibri"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "colibri"
    return Path(os.environ.get("XDG_DATA_HOME") or (Path.home() / ".local" / "share")) / "colibri"


def model_of_setup():
    """The model folder that `coli setup` prepared (read from its setup.json, without running anything), or ''.

    Lutin can then start Colibri without being told the folder."""
    try:
        data = json.loads((setup_home() / "setup.json").read_text(encoding="utf-8"))
        model = str(data.get("model_dir") or "")
    except (OSError, ValueError, AttributeError):
        return ""
    return model if model and Path(model).is_dir() else ""


RE_CATALOGUE_LINE = re.compile(r"^\s+([a-z0-9][a-z0-9._-]{1,40})\s+(\d+(?:\.\d+)?) GB\s+(\S+)\s*(.*)$")


def catalogue(dossiers=None, lancer=subprocess.run):
    """The models that Colibri can prepare, judged for THIS machine by Colibri itself (`coli setup --list --all`):
    [{id, go, ok, statut, raison}].

    `ok`: the model fits (memory and disk). Read only: nothing is downloaded. ValueError if Colibri is not installed
    or does not answer."""
    found = installed(dossiers)
    if not found:
        raise ValueError(t("Colibri n'est pas installé : installe-le d'abord (Réglages > Moteur)."))
    try:
        result = lancer(
            [
                sys.executable,
                str(Path(found[1]) / "coli"),
                "setup",
                "--list",
                "--all",
                "--dir",
                str(folder_models(dossiers)),
            ],
            cwd=str(found[1]),
            capture_output=True,
            text=True,
            timeout=90,
            encoding="utf-8",
            errors="replace",
        )
    except (OSError, subprocess.SubprocessError) as e:
        raise ValueError(t("Colibri n'a pas pu lister ses modèles : {}").format(e)) from None
    models = []
    for line in (result.stdout or "").splitlines():
        matched = RE_CATALOGUE_LINE.match(line)
        if matched:
            models.append(
                {
                    "id": matched.group(1),
                    "go": float(matched.group(2)),
                    "ok": not matched.group(3).startswith("needs"),
                    "statut": matched.group(3),
                    "raison": matched.group(4).strip(),
                }
            )
    if not models:
        raise ValueError(
            t("Colibri n'a rendu aucun modèle (version trop différente ?). Sa réponse : {}").format(
                ((result.stdout or "") + (result.stderr or ""))[-300:]
            )
        )
    return models


def folder_models(dossiers=None):
    """Where Colibri downloads the models it is asked to prepare: Colibri's folder inside Lutin's data."""
    return folder_colibri(dossiers) / "modeles"


def _size_folder(folder, max_files=20000):
    """Gigabytes taken by a folder (bounded walk: a Colibri model weighs hundreds of GB, but not millions of files)."""
    total, seen = 0, 0
    for root, _, files in os.walk(folder):
        for name in files:
            seen += 1
            if seen > max_files:
                return round(total / 1e9, 1)
            try:
                total += os.path.getsize(os.path.join(root, name))
            except OSError:
                pass
    return round(total / 1e9, 1)


def installed_models(dossiers=None, modele=""):
    """The models already prepared: [{nom, chemin, taille_go, supprimable}].

    The sub-folders of Lutin's models folder (deletable), and, if it is elsewhere, the folder set or prepared by
    `coli setup` (never deleted by Lutin)."""
    root = folder_models(dossiers)
    out, seen = [], set()
    try:
        subfolders = sorted(p for p in root.iterdir() if p.is_dir())
    except OSError:
        subfolders = []
    for path in subfolders:
        out.append({"nom": path.name, "chemin": str(path), "taille_go": _size_folder(path), "supprimable": True})
        seen.add(os.path.normcase(str(path)))
    if modele and Path(modele).is_dir() and os.path.normcase(str(Path(modele))) not in seen:
        out.append(
            {"nom": Path(modele).name, "chemin": str(modele), "taille_go": _size_folder(modele), "supprimable": False}
        )
    return out


def remove_model(nom, dossiers=None):
    """Deletes a model prepared in Lutin's folder (a direct sub-folder of the models folder, nothing else)."""
    nom = str(nom or "")
    root = folder_models(dossiers)
    target = root / nom
    if (
        not nom
        or nom in (".", "..")
        or "/" in nom
        or "\\" in nom
        or not target.is_dir()
        or target.parent.resolve() != root.resolve()
    ):
        raise ValueError(
            t(
                "Ce modèle n'est pas dans le dossier des modèles de Colibri : Lutin ne supprime que ce qu'il a téléchargé."
            )
        )
    shutil.rmtree(target)
    return True


def prepare(ident, port=DEFAULT_PORT, dossiers=None, dire=print, lancer=subprocess.Popen, annule=lambda: False):
    """`coli setup --model ID --yes --background`: Colibri checks the machine, takes the suitable engine, downloads
    the model (resumable if it is interrupted) and starts its server on 127.0.0.1.

    The model weighs from a few dozen to several hundred GB. Only the models of Colibri's catalogue are accepted.
    Each line that Colibri writes is passed on to `dire`."""
    models = {entry["id"]: entry for entry in catalogue(dossiers)}
    if ident not in models:
        raise ValueError(t("Modèle inconnu de Colibri : {}").format(str(ident)[:40]))
    if not models[ident]["ok"]:
        raise ValueError(t("Ce modèle ne tient pas sur cette machine : {}").format(models[ident]["raison"]))
    _, root = installed(dossiers)
    folder = folder_models(dossiers)
    folder.mkdir(parents=True, exist_ok=True)
    cmd = [
        sys.executable,
        str(Path(root) / "coli"),
        "setup",
        "--model",
        ident,
        "--yes",
        "--no-browser",
        "--background",
        "--host",
        HOST,
        "--port",
        str(int(port)),
        "--dir",
        str(folder),
    ]
    proc = lancer(
        cmd,
        cwd=str(root),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        stdin=subprocess.DEVNULL,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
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
    if code != 0 and not annule():
        raise ValueError(
            t("Colibri s'est arrêté (code {}). Fin de son message :\n{}").format(code, "\n".join(last_lines[-6:]))
        )
    return True


def stop(port=DEFAULT_PORT, dossiers=None, lancer=subprocess.run):
    """`coli stop --port N`: Colibri stops its server and its engine."""
    found = installed(dossiers)
    if not found:
        raise ValueError(t("Colibri n'est pas installé : lance d'abord « lutin colibri install »."))
    result = lancer(
        [sys.executable, str(Path(found[1]) / "coli"), "stop", "--port", str(int(port))],
        cwd=str(found[1]),
        capture_output=True,
        text=True,
        timeout=60,
    )
    return result.returncode == 0
