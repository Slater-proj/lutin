"""The external programs Lutin uses and many machines lack: **uv** (an isolated Python, MCP servers in Python, the
ExLlamaV3 environment) and **Node.js** (MCP servers in JavaScript).

One click installs them and one click removes them, without touching your system: they live in Lutin's data folder
(tools/uv, tools/node), never on the PATH. If the program is already installed on the machine, Lutin uses it as it
is and does not offer to install a second copy.

Rules that keep it solid:
- the versions are pinned (the ones that were tested), not "the latest";
- each archive is checked against the SHA-256 checksum published by its vendor before it is unpacked; without a
  checksum, nothing is installed;
- unpacking refuses any file that would land outside the folder, and any link that points outside it;
- the old version is replaced only once the new one is complete and checked;
- removing deletes only what Lutin installed itself.
"""

import hashlib
import platform
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import zipfile
from pathlib import Path

from . import config, updates
from .i18n import t as _t
from .engine_replace import replace_folder

UV_VERSION = "0.13.7"
NODE_VERSION = "24.22.2"
UV_REPO = "astral-sh/uv"
TOOLS = {
    "uv": {
        "libelle": "uv",
        "aide": "Python isolé : serveurs MCP en Python (Pages web, Git, Heure, SQLite) et environnement d'ExLlamaV3. https://docs.astral.sh/uv",
    },
    "node": {
        "libelle": "Node.js",
        "aide": "Serveurs MCP en JavaScript (Fichiers, Mémoire en graphe, Raisonnement). https://nodejs.org",
    },
}
RE_CHECKSUM = re.compile(r"^[0-9a-f]{64}$")


def folder(nom=None, folders=None):
    """The tools folder (`tools` in the data folder), or the folder of one program inside it when `nom` is given."""
    base = Path((folders or config.folders())["donnees"]) / "outils"
    return base / nom if nom else base


def _platform(systeme=None, architecture=None):
    """('windows'|'linux'|'macos', 'x64'|'arm64'), or ValueError for an unsupported system."""
    s = (systeme or sys.platform).lower()
    a = (architecture or platform.machine()).lower()
    system = (
        "windows"
        if s.startswith("win")
        else "linux"
        if s.startswith("linux")
        else "macos"
        if s in ("darwin", "macos")
        else ""
    )
    arch = "x64" if a in ("amd64", "x86_64", "x64") else "arm64" if a in ("arm64", "aarch64") else ""
    if not system or not arch:
        raise ValueError(_t("Ce système n'est pas pris en charge ({} {}).").format(s, a))
    return system, arch


def uv_archive(systeme=None, architecture=None):
    """The name of the uv archive for this system (default: this machine)."""
    s, a = _platform(systeme, architecture)
    target = {
        "windows": "{}-pc-windows-msvc.zip",
        "linux": "{}-unknown-linux-gnu.tar.gz",
        "macos": "{}-apple-darwin.tar.gz",
    }[s]
    return "uv-" + target.format("x86_64" if a == "x64" else "aarch64")


def node_archive(systeme=None, architecture=None):
    """The name of the Node.js archive for this system (default: this machine)."""
    s, a = _platform(systeme, architecture)
    end = {"windows": "win-{}.zip", "linux": "linux-{}.tar.xz", "macos": "darwin-{}.tar.gz"}[s].format(a)
    return f"node-v{NODE_VERSION}-{end}"


def _find(root, names):
    """The first file with one of these names under `root`.

    Archives have a subfolder or not, depending on the program.
    """
    root = Path(root)
    if not root.is_dir():
        return ""
    for name in names:
        for f in sorted(root.rglob(name), key=lambda p: len(p.parts)):
            if f.is_file() and "node_modules" not in f.parts:
                return str(f)
    return ""


def path_of(nom, folders=None, chercher=shutil.which):
    """The program to run: the one Lutin installed first, else the one on the machine; '' if there is none.

    `nom` is uv, node or npx.
    """
    own = {"uv": ("uv.exe", "uv"), "node": ("node.exe", "node"), "npx": ("npx.cmd", "npx")}.get(nom, ())
    base = folder("uv" if nom == "uv" else "node", folders)
    found = _find(base / "bin", own) or _find(base, own) if own else ""
    return found or chercher(nom) or ""


def folders_for_path(nom, folders=None):
    """The folders to put first on the PATH of a program Lutin runs: the Node.js installed by Lutin.

    npx looks for `node` on its PATH under Linux.
    """
    if nom != "node":
        return []
    exe = _find(folder("node", folders), ("node.exe", "node"))
    return [str(Path(exe).parent)] if exe else []


def by_lutin(nom, folders=None):
    """True if Lutin installed this program itself."""
    return bool(_find(folder(nom, folders), ("uv.exe", "uv") if nom == "uv" else ("node.exe", "node")))


def version(nom, folders=None, spawn=subprocess.run, chercher=shutil.which):
    """The version of the program (`x.y.z`), or '' if it cannot be run."""
    exe = path_of(nom, folders, chercher)
    if not exe:
        return ""
    try:
        output = (spawn([exe, "--version"], capture_output=True, text=True, timeout=15).stdout or "").strip()
    except (OSError, subprocess.SubprocessError):
        return ""
    m = re.search(r"(\d+\.\d+\.\d+)", output)
    return m.group(1) if m else ""


def state(folders=None, spawn=subprocess.run, chercher=shutil.which):
    """For each program: {nom, libelle, aide, installe, par_lutin, version}."""
    output = []
    for nom, tool in TOOLS.items():
        exe = path_of(nom, folders, chercher)
        output.append(
            {
                "nom": nom,
                "libelle": tool["libelle"],
                "aide": _t(tool["aide"]),
                "installe": bool(exe),
                "par_lutin": by_lutin(nom, folders),
                "version": version(nom, folders, spawn, chercher) if exe else "",
            }
        )
    return output


def checksum_of(fichier):
    """The SHA-256 of a file, read in 1 MiB blocks."""
    h = hashlib.sha256()
    with open(fichier, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def extract_to(archive, cible):
    """Unpacks without ever writing outside `cible`.

    Links (Node.js needs them under Linux, for npx) are accepted only when they stay inside `cible`.
    """
    cible = Path(cible).resolve()
    cible.mkdir(parents=True, exist_ok=True)

    def inside(path_):
        r = Path(path_).resolve()
        return r == cible or cible in r.parents

    archive = str(archive)
    if archive.endswith(".zip"):
        with zipfile.ZipFile(archive) as z:
            for i in z.infolist():
                if not inside(cible / i.filename):
                    raise ValueError(
                        _t("Archive refusée : un fichier sortirait du dossier d'installation ({}).").format(
                            i.filename[:80]
                        )
                    )
            z.extractall(cible)
        return
    with tarfile.open(archive) as tf:
        for m in tf.getmembers():
            if not inside(cible / m.name):
                raise ValueError(
                    _t("Archive refusée : un fichier sortirait du dossier d'installation ({}).").format(m.name[:80])
                )
            if m.islnk() or m.isdev():
                raise ValueError(_t("Archive refusée : lien ou fichier spécial ({}).").format(m.name[:80]))
            if m.issym() and not inside((cible / m.name).parent / m.linkname):
                raise ValueError(_t("Archive refusée : lien ou fichier spécial ({}).").format(m.name[:80]))
        # The lexical checks above run first; the data filter then follows the chained links when writing.
        tf.extractall(cible, **({"filter": "data"} if hasattr(tarfile, "data_filter") else {}))  # noqa: S202


def _published_checksum(name, archive, http):
    """The SHA-256 checksum that the vendor publishes for this archive, or ValueError.

    Without a checksum, nothing is installed.
    """
    if name == "uv":
        url = f"https://github.com/{UV_REPO}/releases/download/{UV_VERSION}/{archive}.sha256"
        status, _, body = http(url, {})
        text = body.decode("utf-8", "replace") if status == 200 else ""
        m = re.match(r"\s*([0-9a-f]{64})\b", text)
    else:
        url = f"https://nodejs.org/dist/v{NODE_VERSION}/SHASUMS256.txt"
        status, _, body = http(url, {})
        m = None
        for line in (body.decode("utf-8", "replace") if status == 200 else "").splitlines():
            parts = line.split()
            if len(parts) == 2 and parts[1] == archive and RE_CHECKSUM.match(parts[0]):
                m = re.match(r"([0-9a-f]{64})", parts[0])
    if not m:
        raise ValueError(
            _t("La somme de contrôle de {} n'a pas pu être lue (HTTP {}) : rien n'est installé.").format(
                archive, status
            )
        )
    return m.group(1)


def install(
    nom,
    folders=None,
    dire=print,
    http=updates.http_get,
    downloader=None,
    systeme=None,
    architecture=None,
    follow=None,
):
    """Downloads, checks and installs uv or Node.js in Lutin's folder. Returns the path of the program.

    `follow(text, done, total)` is told how far the download is (the bar at the top of the page).

    Raises ValueError with a clear reason at each step that fails.
    """
    if nom not in TOOLS:
        raise ValueError(_t("Programme inconnu."))
    from . import offline, ollama_client  # late import: only `install` needs these two modules

    if offline.is_active():
        raise ValueError(_t("Mode hors ligne : aucun téléchargement."))
    downloader = downloader or ollama_client.download_file
    archive = uv_archive(systeme, architecture) if nom == "uv" else node_archive(systeme, architecture)
    url = (
        f"https://github.com/{UV_REPO}/releases/download/{UV_VERSION}/{archive}"
        if nom == "uv"
        else f"https://nodejs.org/dist/v{NODE_VERSION}/{archive}"
    )
    dire(_t("Recherche de la somme de contrôle de {}…").format(TOOLS[nom]["libelle"]))
    expected = _published_checksum(nom, archive, http)
    base = folder(folders=folders)
    base.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="lutin-outil-") as tmp:
        downloaded = Path(tmp) / archive
        dire(_t("Téléchargement de {}…").format(archive))
        try:
            downloader(url, downloaded, follow or (lambda text, done, total: None), taille_min=1_000_000)
        except (OSError, RuntimeError) as e:
            raise ValueError(_t("Téléchargement impossible : {}").format(e)) from e
        if checksum_of(downloaded) != expected:
            raise ValueError(
                _t(
                    "Le fichier téléchargé est corrompu (somme de contrôle différente de celle publiée) : rien n'est installé, réessaie."
                )
            )
        # Unpacked into a ".partiel" folder first: the working copy is replaced only once it is complete.
        partiel = base / (nom + ".partiel")
        shutil.rmtree(partiel, ignore_errors=True)
        try:
            dire(_t("Installation…"))
            extract_to(downloaded, partiel)
        except Exception:
            shutil.rmtree(partiel, ignore_errors=True)
            raise
        if not _find(partiel, ("uv.exe", "uv") if nom == "uv" else ("node.exe", "node")):
            shutil.rmtree(partiel, ignore_errors=True)
            raise ValueError(_t("Le programme est introuvable dans l'archive téléchargée."))
        replace_folder(partiel, base / nom)
    shutil.rmtree(base / (nom + ".partiel"), ignore_errors=True)
    exe = path_of("uv" if nom == "uv" else "node", folders)
    if not exe:
        raise ValueError(_t("Le programme est introuvable dans l'archive téléchargée."))
    if sys.platform != "win32":
        # The .tar archives keep the permissions; a .zip does not.
        for f in Path(base / nom).rglob("*"):
            if f.is_file() and f.name in ("uv", "uvx", "node", "npx"):
                f.chmod(f.stat().st_mode | 0o755)
    return exe


def uninstall(nom, folders=None):
    """Removes what Lutin installed (never a program of the machine)."""
    if nom not in TOOLS:
        raise ValueError(_t("Programme inconnu."))
    if not by_lutin(nom, folders):
        raise ValueError(_t("Lutin ne l'a pas installé : il n'y a rien à retirer ici."))
    shutil.rmtree(folder(nom, folders), ignore_errors=True)


def create_venv(venv, folders=None, dire=print, executor=subprocess.run, installer_uv=None):
    """Creates an isolated Python environment (with pip) in `venv`.

    The "venv" module of Lutin's Python is tried first. If it is missing (the Python bundled with the Windows installer
    does not have it), uv is used instead, installed if needed, and creates the environment with its own Python.
    Raises ValueError with the reason if nothing works.
    """
    venv = Path(venv)
    r = executor(
        [sys.executable, "-m", "venv", str(venv)],
        capture_output=True,
        text=True,
        timeout=300,
        encoding="utf-8",
        errors="replace",
    )
    if r.returncode == 0:
        return
    shutil.rmtree(venv, ignore_errors=True)
    dire(_t("Le module venv manque à ce Python : uv crée l'environnement à sa place…"))
    uv = path_of("uv", folders)
    if not uv:
        dire(_t("Installation de uv…"))
        uv = (installer_uv or install)("uv", folders, dire)
    r = executor(
        [uv, "venv", "--seed", "--python", "3.12", str(venv)],
        capture_output=True,
        text=True,
        timeout=900,
        encoding="utf-8",
        errors="replace",
    )
    if r.returncode != 0:
        shutil.rmtree(venv, ignore_errors=True)
        raise ValueError(
            _t("Impossible de créer l'environnement Python : {}").format(((r.stdout or "") + (r.stderr or ""))[-300:])
        )
