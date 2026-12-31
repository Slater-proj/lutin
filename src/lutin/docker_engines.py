"""The engines in Docker: Lutin's image is light (Lutin alone), the engines are installed from the page and live in a
volume.

The image used to hold Ollama (more than 1.5 GB): each image update downloaded it again, and llama.cpp or an
OpenAI-compatible server could not be installed at all. Now:
  - Lutin installs the chosen engine (Ollama, llama.cpp) in the engines folder, as it does outside Docker;
  - this folder is `/engines` when the compose file mounts it (a volume or a host folder), otherwise `engines/` in the
    data volume `/data`: in both cases an image update does not erase it;
  - the models stay in `/models`.
This module holds only what is specific to Docker for Ollama (llama.cpp is handled in llamacpp_engine.py, with the same
folder). No dependency."""

import hashlib
import json
import os
import platform
import shutil
import signal
import subprocess
import tarfile
import time
import urllib.error
import urllib.request
from pathlib import Path

from . import engines, locality
from .i18n import t
from . import app_context as _context

API_OLLAMA = "https://api.github.com/repos/ollama/ollama/releases/latest"
MOUNT = "/engines"
PROCESS = {"proc": None}


def in_docker(env=None):
    """True when Lutin runs in its Docker image (LUTIN_DOCKER=1)."""
    return (os.environ if env is None else env).get("LUTIN_DOCKER") == "1"


def is_mounted(dossier, mountinfo="/proc/self/mountinfo"):
    """Is the folder a mount point (a volume or a host folder)? Otherwise it would vanish with the container."""
    try:
        for line in Path(mountinfo).read_text(errors="replace").splitlines():
            fields = line.split()
            if len(fields) > 4 and fields[4] == str(dossier):
                return True
    except OSError:
        pass
    return False


def setting_folder_engines():
    """The engines folder chosen on the page (Settings > Engines), or ''."""
    data = engines.CONTEXT["donnees"]()
    if not data:
        return ""
    try:
        value = json.loads((Path(data) / "moteurs.json").read_text(encoding="utf-8")).get("dossier_moteurs", "")
    except (OSError, ValueError, AttributeError):
        return ""
    return value.strip() if isinstance(value, str) else ""


def default_folder(data):
    """The engines folder in Lutin's data: `engines/`.

    The old French name `moteurs/` is renamed on the way (nothing is lost). If the rename fails (a program is
    running), the old name stays in use."""
    new, old = Path(data) / "engines", Path(data) / "moteurs"
    if new.exists() or not old.is_dir():
        return new
    try:
        old.rename(new)
        return new
    except OSError:
        return old


def detail_folder_engines(env=None, monte=is_mounted, ecriture=None):
    """{dossier, source, probleme}: where the engines are installed, and why there.

    Outside Docker: the folder chosen on the page, otherwise `engines/` in the data.
    In Docker: `LUTIN_ENGINES` (or the old `LUTIN_MOTEURS`), otherwise the folder chosen on the page, otherwise
    `/engines` if it is mounted AND writable, otherwise `engines/` in the data volume.
    source: env, reglage, montage, donnees. probleme (Docker, source "donnees" only): non_monte (no volume on
    /engines) or non_modifiable (mounted, but user 1000 cannot write there)."""
    env = os.environ if env is None else env
    ecriture = ecriture or (lambda d: os.access(d, os.W_OK))
    chosen = (env.get("LUTIN_ENGINES") or env.get("LUTIN_MOTEURS") or "").strip() if in_docker(env) else ""
    if chosen:
        return {"dossier": Path(chosen), "source": "env", "probleme": ""}
    setting = setting_folder_engines()
    if setting:
        return {"dossier": Path(setting), "source": "reglage", "probleme": ""}
    docker = in_docker(env)
    probleme = ""
    if docker:
        if monte(MOUNT):
            if ecriture(MOUNT):
                return {"dossier": Path(MOUNT), "source": "montage", "probleme": ""}
            probleme = "non_modifiable"
        else:
            probleme = "non_monte"
    donnees = engines.CONTEXT["donnees"]() or (env.get("LUTIN_HOME") if docker else None)
    if not donnees:
        return {"dossier": None, "source": "donnees", "probleme": probleme}
    return {"dossier": default_folder(donnees), "source": "donnees", "probleme": probleme}


def folder_engines(env=None, monte=is_mounted):
    """Where the engines are installed in Docker (see detail_folder_engines). None outside Docker."""
    env = os.environ if env is None else env
    if not in_docker(env):
        return None
    return detail_folder_engines(env, monte)["dossier"]


def base_engines(data=None):
    """The folder that holds one sub-folder per engine (`ollama`, `llamacpp`, `colibri`), everywhere: Docker or not.

    `donnees`: another data folder than Lutin's own (tests, Colibri from the command line)."""
    if data is not None and not in_docker():
        setting = setting_folder_engines()
        return Path(setting) if setting else default_folder(data)
    return detail_folder_engines()["dossier"]


def ollama_folder():
    """The folder of Ollama inside the engines folder, or None."""
    folder = folder_engines()
    return folder / "ollama" if folder else None


def ollama_installed_by_lutin():
    """The `ollama` program installed by Lutin in the engines folder, or ''."""
    folder = ollama_folder()
    exe = folder / "bin" / "ollama" if folder else None
    return str(exe) if exe and exe.is_file() else ""


def path_ollama():
    """The `ollama` program to run in Docker: the one of the engines folder, otherwise an `ollama` on the PATH
    (old full image)."""
    return ollama_installed_by_lutin() or (shutil.which("ollama") or "")


def external_ollama(env=None):
    """Does OLLAMA_URL point to another container (Compose profile "ollama")? Then Lutin installs and starts nothing."""
    address = ((os.environ if env is None else env).get("OLLAMA_URL") or "").strip()
    return bool(address) and not locality.is_loopback(address)


# --------------------------------------------------------------------------- installing Ollama


def _http_json(url, delay=20):
    """Reads a JSON document from GitHub, with the same patience as for llama.cpp (three tries on a passing outage)."""
    from .llamacpp_engine import _http_json as read_json

    return read_json(url, delay)


def files_ollama(release, arch, rocm=False):
    """The files of this release for Linux: the program (+ the ROCm library for AMD cards). [] if nothing matches."""
    arch = {"x86_64": "amd64", "amd64": "amd64", "aarch64": "arm64", "arm64": "arm64"}.get(arch.lower())
    if not arch:
        return []
    wanted = [f"ollama-linux-{arch}.tar.zst"] + (
        [f"ollama-linux-{arch}-rocm.tar.zst"] if rocm and arch == "amd64" else []
    )
    by_name = {a.get("name"): a for a in release.get("assets", [])}
    return [by_name[n] for n in wanted if n in by_name] if all(n in by_name for n in wanted) else []


def _check_digest(file_path, asset):
    """Checks the SHA-256 of a downloaded file against the digest GitHub publishes; deletes the file if it differs."""
    expected = str(asset.get("digest") or "")
    if not expected.startswith("sha256:"):
        return
    digest = hashlib.sha256()
    with open(file_path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            digest.update(chunk)
    if digest.hexdigest() != expected[7:]:
        Path(file_path).unlink(missing_ok=True)
        raise ValueError(t("Le fichier téléchargé est corrompu (empreinte différente de celle publiée) : réessaie."))


class _Zstd:
    """Reads a .tar.zst file with the `zstd` program (absent from Python before 3.14).

    It is a stream: nothing is unpacked on disk."""

    def __init__(self, path):
        exe = shutil.which("zstd")
        if not exe:
            raise ValueError(t("Le programme « zstd » manque dans l'image : mets l'image de Lutin à jour."))
        self.process = subprocess.Popen([exe, "-dc", str(path)], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        self.stdout = self.process.stdout

    def read(self, n=-1):
        return self.process.stdout.read(n)

    def close(self):
        self.process.stdout.close()
        self.process.wait(30)


def extract_tar(flux, destination):
    """Extracts a tar stream, refusing anything that would leave the folder (absolute paths or ones with "..", links
    pointing outside, special files)."""
    destination = Path(destination)
    destination.mkdir(parents=True, exist_ok=True)
    root = destination.resolve()
    with tarfile.open(fileobj=flux, mode="r|") as archive:
        for member in archive:
            target = (root / member.name).resolve()
            if root not in target.parents and target != root:
                raise ValueError(t("Archive refusée : un fichier sortirait du dossier d'installation."))
            if member.issym() or member.islnk():
                link = (
                    (target.parent / member.linkname).resolve()
                    if member.issym()
                    else (root / member.linkname).resolve()
                )
                if root not in link.parents and link != root:
                    raise ValueError(t("Archive refusée : un lien sortirait du dossier d'installation."))
            elif not (member.isfile() or member.isdir()):
                continue
            archive.extract(member, str(root), set_attrs=False) if not hasattr(
                tarfile, "data_filter"
            ) else archive.extract(member, str(root), set_attrs=False, filter="data")
            if member.isfile() and (member.mode & 0o111):
                try:
                    target.chmod(target.stat().st_mode | 0o755)
                except OSError:
                    pass


def install_ollama(progression, rocm=False, http_json=None, downloader=None, ouvrir_archive=None):
    """Downloads the latest Ollama release (checked against its digest) and installs it in `<engines>/ollama/`.

    The models are not touched: they are in /models."""
    base = ollama_folder()
    if base is None:
        raise ValueError(t("Aucun dossier pour les moteurs."))
    from . import ollama_client

    progression(t("Recherche de la dernière version…"), 0, 0)
    try:
        release = (http_json or _http_json)(API_OLLAMA)
    except (urllib.error.URLError, OSError, ValueError) as e:
        raise ValueError(t("GitHub ne répond pas : {}").format(e)) from e
    files = files_ollama(release, platform.machine(), rocm)
    if not files:
        raise ValueError(t("Aucun programme Ollama publié pour cette machine ({}).").format(platform.machine()))
    cache, fresh = base / "telechargement", base / "neuf"
    shutil.rmtree(fresh, ignore_errors=True)
    total = sum(int(a.get("size") or 0) for a in files)
    already = 0
    for asset in files:
        name = asset["name"]
        try:
            file_path = (downloader or ollama_client.download_file)(
                asset["browser_download_url"],
                cache / name,
                lambda _label, done, _size, already=already, file_name=name: progression(
                    t("Téléchargement de {}").format(file_name), already + done, total
                ),
                taille_min=100_000,
            )
        except (RuntimeError, OSError) as e:
            raise ValueError(str(e)) from e
        _check_digest(file_path, asset)
        already += int(asset.get("size") or 0)
        progression(t("Installation…"), already, total)
        stream = (ouvrir_archive or _Zstd)(file_path)
        try:
            extract_tar(stream, fresh)
        finally:
            if hasattr(stream, "close"):
                stream.close()
        # the archive is no longer useful: the disk is precious
        Path(file_path).unlink(missing_ok=True)
    exe = fresh / "bin" / "ollama"
    if not exe.is_file():
        shutil.rmtree(fresh, ignore_errors=True)
        raise ValueError(t("Le programme « ollama » est introuvable dans l'archive téléchargée."))
    stop_ollama()
    for sub in ("bin", "lib"):
        shutil.rmtree(base / sub, ignore_errors=True)
        if (fresh / sub).exists():
            (fresh / sub).replace(base / sub)
    shutil.rmtree(fresh, ignore_errors=True)
    shutil.rmtree(cache, ignore_errors=True)
    (base / "version.txt").write_text(str(release.get("tag_name") or ""), encoding="utf-8")
    progression(t("Installé : {}.").format(release.get("tag_name") or "Ollama"), 1, 1)


def uninstall_ollama():
    """Removes the Ollama program installed by Lutin (the models stay in /models)."""
    base = ollama_folder()
    if base is None or not ollama_installed_by_lutin():
        raise ValueError(t("Ollama n'a pas été installé par Lutin : il n'y a rien à supprimer ici."))
    stop_ollama()
    for sub in ("bin", "lib"):
        shutil.rmtree(base / sub, ignore_errors=True)
    (base / "version.txt").unlink(missing_ok=True)


# --------------------------------------------------------------------------- starting and stopping


def variables_ollama(env=None):
    """The environment variables that Lutin gives to `ollama serve`."""
    env = os.environ if env is None else env
    return {
        "OLLAMA_HOST": env.get("OLLAMA_HOST") or "127.0.0.1:11434",
        "OLLAMA_MODELS": env.get("OLLAMA_MODELS") or "/models",
        "OLLAMA_KEEP_ALIVE": env.get("OLLAMA_KEEP_ALIVE") or "5m",
    }


def start_ollama(attendre=lambda: False, timeout=30, launcher=subprocess.Popen):
    """Starts `ollama serve` (log: <data>/ollama.log) and waits for it to answer.

    `attendre()` returns true once it answers."""
    exe = path_ollama()
    if not exe:
        raise ValueError(t("Ollama n'est pas installé."))
    if attendre():
        return
    data = engines.CONTEXT["donnees"]() or os.environ.get("LUTIN_HOME") or "/data"
    # the log stays open for as long as the server runs: it is its stdout
    journal = open(Path(data) / "ollama.log", "ab")  # noqa: SIM115
    env = dict(os.environ, **variables_ollama())
    PROCESS["proc"] = launcher(
        [exe, "serve"], env=env, stdout=journal, stderr=journal, stdin=subprocess.DEVNULL, start_new_session=True
    )
    for _ in range(int(timeout * 2)):
        time.sleep(0.5)
        if attendre():
            return
    raise ValueError(
        t("Ollama ne répond pas après son démarrage : regarde le journal ollama.log dans le dossier des données.")
    )


def _pids_ollama():
    """The processes named "ollama" (read from /proc: `pkill` does not exist in the light image)."""
    out = []
    try:
        out.extend(
            int(path.name)
            for path in Path("/proc").iterdir()
            if path.name.isdigit() and (path / "comm").read_text(errors="replace").strip() == "ollama"
        )
    except OSError:
        pass
    return out


def stop_ollama():
    """Stops the Ollama server Lutin started, then any process named "ollama"."""
    proc = PROCESS.get("proc")
    PROCESS["proc"] = None
    if proc is not None and proc.poll() is None:
        try:
            proc.terminate()
            proc.wait(10)
        except (OSError, subprocess.TimeoutExpired):
            pass
    for pid in _pids_ollama():
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            pass
    time.sleep(0.5)


# --------------------------------------------------------------------------- what the page can do with Ollama in Docker


def actions_ollama(installe, actif, hors_ligne):
    """For each Ollama action: {possible, raison}, what the page shows for it.

    `installe`: installed; `actif`: running; `hors_ligne`: offline mode (no download)."""
    not_installed, already = t("Pas installé."), t("Déjà installé.")
    if external_ollama():
        reason = t("Cet Ollama est un autre conteneur (OLLAMA_URL) : il se gère avec docker compose.")
        return {a: {"possible": False, "raison": reason} for a in engines.ACTIONS}
    by_lutin = bool(ollama_installed_by_lutin())
    offline = t("Mode hors ligne : aucun téléchargement.")
    location = ollama_folder()
    return {
        "installer": {
            "possible": not installe and not hors_ligne,
            "raison": already
            if installe
            else (
                offline
                if hors_ligne
                else t(
                    "Télécharge Ollama (environ 1,5 Go) dans {} : il reste là quand l'image de Lutin est mise à jour."
                ).format(location)
            ),
        },
        "mettre_a_jour": {
            "possible": by_lutin and not hors_ligne,
            "raison": (offline if hors_ligne else t("Télécharge la dernière version ; tes modèles sont gardés."))
            if by_lutin
            else (t("Ollama fait partie de l'image : mets l'image à jour.") if installe else not_installed),
        },
        "desinstaller": {
            "possible": by_lutin,
            "raison": t("Supprime le programme (tes modèles restent dans /models).")
            if by_lutin
            else (t("Ollama fait partie de l'image : il ne se supprime pas ici.") if installe else not_installed),
        },
        "reinstaller": {
            "possible": by_lutin and not hors_ligne,
            "raison": (
                offline if hors_ligne else t("Télécharge de nouveau la dernière version, en gardant tes modèles.")
            )
            if by_lutin
            else (t("Ollama fait partie de l'image : mets l'image à jour.") if installe else not_installed),
        },
        "demarrer": {"possible": installe and not actif, "raison": t("Démarre Ollama.") if installe else not_installed},
        "arreter": {
            "possible": actif,
            "raison": t("Arrête Ollama et libère la mémoire.") if actif else t("Il n'est pas démarré."),
        },
    }


def do_ollama(action, progression, attendre, rocm=False):
    """Does one Ollama action in Docker (called by MoteurOllama.faire, once the action is known to be possible)."""
    if action == "demarrer":
        progression(t("Démarrage d'Ollama…"), 0, 0)
        return start_ollama(attendre)
    if action == "arreter":
        return stop_ollama()
    if action == "desinstaller":
        progression(t("Désinstallation…"), 0, 0)
        return uninstall_ollama()
    install_ollama(progression, rocm=rocm)
    progression(t("Démarrage d'Ollama…"), 0, 0)
    start_ollama(attendre)
    return None


# The state this module keeps, declared for a new context and its conformance test (ADR 0014, stage 3).
_context.register(__name__, PROCESS, initial=True)
