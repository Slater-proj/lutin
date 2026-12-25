"""Installing llama.cpp.

Choosing the official release that fits the machine (CUDA, Vulkan, CPU, Metal), extracting its archives safely, and the
install, update and uninstall steps of `LlamaCppEngine`.
"""

import os
import re
import shutil
import tarfile
import urllib.error
import zipfile
from pathlib import Path

from .. import engines, offline
from ..engine_replace import free_process, replace_folder
from ..i18n import t as _t
from . import common
from .command_line import HELP_CACHE
from .common import API_RELEASES, API_VERSION, EngineError, _http_json
from .config_file import read_config, write_config


def auto_variant(profil, systeme):
    """Return the build to install: cuda (NVIDIA card), vulkan (another real graphics card), cpu (none), metal (Mac).

    The graphics chips built into the processor do not count.
    """
    if systeme == "macos":
        return "metal"
    gpus = [gpu for gpu in (getattr(profil, "gpus", None) or []) if getattr(gpu, "vram_go", 0) >= 3]
    if any(getattr(gpu, "fabricant", "") == "nvidia" for gpu in gpus):
        return "cuda"
    return "vulkan" if any(getattr(gpu, "fabricant", "") in ("amd", "intel") for gpu in gpus) else "cpu"


def expected_names(systeme, arch, variante):
    """Return the patterns (regular expressions) of the file(s) to download: the program, then any runtime libraries."""
    x64 = arch in ("x86_64", "amd64", "x64")
    if systeme == "windows":
        if not x64:
            return [r"^llama-b\d+-bin-win-cpu-arm64\.zip$"]
        if variante == "cuda":
            return [r"^llama-b\d+-bin-win-cuda-12\.\d+-x64\.zip$", r"^cudart-llama-bin-win-cuda-12\.\d+-x64\.zip$"]
        if variante == "vulkan":
            return [r"^llama-b\d+-bin-win-vulkan-x64\.zip$"]
        return [r"^llama-b\d+-bin-win-cpu-x64\.zip$"]
    if systeme == "linux":
        if not x64:
            return [r"^llama-b\d+-bin-ubuntu-arm64\.tar\.gz$"]
        if variante == "cuda":
            return [
                r"^llama-b\d+-bin-ubuntu-cuda-12\.\d+-x64\.tar\.gz$",
                r"^cudart-llama-b\d+-bin-ubuntu-cuda-12\.\d+-x64\.tar\.gz$",
            ]
        if variante == "vulkan":
            return [r"^llama-b\d+-bin-ubuntu-vulkan-x64\.tar\.gz$"]
        return [r"^llama-b\d+-bin-ubuntu-x64\.tar\.gz$"]
    if systeme == "macos":
        return [r"^llama-b\d+-bin-macos-arm64\.tar\.gz$"] if not x64 else [r"^llama-b\d+-bin-macos-x64\.tar\.gz$"]
    return []


def choose_files(releases, systeme, arch, variante, epinglee=""):
    """Return (tag, [assets]): the most recent release that has all the wanted files, or None.

    If a release is pinned (`epinglee`), only that one is considered.
    """
    patterns = expected_names(systeme, arch, variante)
    if not patterns:
        return None
    for release in releases or []:
        if epinglee and release.get("tag_name", "") != epinglee:
            continue
        assets = release.get("assets") or []
        chosen = []
        for pattern in patterns:
            found = sorted(
                (asset for asset in assets if re.match(pattern, asset.get("name", ""))), key=lambda asset: asset["name"]
            )
            if not found:
                break
            chosen.append(found[0])
        else:
            return release.get("tag_name", ""), chosen
    return None


def extract(archive, destination):
    """Extract a .zip or .tar.gz into `destination`, refusing any file that would land outside the folder."""
    destination = Path(destination).resolve()
    destination.mkdir(parents=True, exist_ok=True)

    def check(name):
        target = (destination / name).resolve()
        if destination != target and destination not in target.parents:
            raise EngineError(_t("Archive refusée : un fichier sortirait du dossier d'installation."))

    archive = Path(archive)
    if archive.name.lower().endswith(".zip"):
        with zipfile.ZipFile(archive) as archive_zip:
            for name in archive_zip.namelist():
                check(name)
            archive_zip.extractall(destination)
    else:
        with tarfile.open(archive) as archive_tar:
            for member in archive_tar.getmembers():
                check(member.name)
                if member.issym() or member.islnk():
                    check(os.path.join(os.path.dirname(member.name), member.linkname))
            archive_tar.extractall(
                destination, **({"filter": "data"} if hasattr(tarfile, "data_filter") else {})
            )  # the checks above are lexical: the filter checks each member as it is written (chained links)


def find_server_in(dossier):
    """Return the path of the llama-server program found under `dossier`, or None."""
    name = "llama-server.exe" if os.name == "nt" else "llama-server"
    for path in sorted(Path(dossier).rglob(name)):
        return path
    return None


class LlamaCppInstallMixin:
    """Installs, updates and uninstalls the official llama.cpp program for `LlamaCppEngine`."""

    def install(self, progress, reinstall=False, http_json=None, download=None):
        """Download and install the official program that fits this machine, replacing the previous version."""
        if engines.CONTEXT["hors_ligne"]():
            raise EngineError(_t("Mode hors ligne : aucun téléchargement."))
        import platform

        systeme, arch = common._system(), platform.machine().lower()
        config = read_config()
        wanted = config.get(self.id, {}).get("variante", "auto")
        variante = (
            wanted
            if wanted in ("cuda", "vulkan", "cpu", "metal")
            else auto_variant((engines.CONTEXT.get("profil_attendu") or engines.CONTEXT["profil"])(), systeme)
        )
        pinned = str(config.get(self.id, {}).get("version_epinglee") or "")
        progress(
            _t("Recherche de la version {}…").format(pinned) if pinned else _t("Recherche de la dernière version…"),
            0,
            0,
        )
        try:
            releases = (
                [(http_json or _http_json)(API_VERSION + pinned)] if pinned else (http_json or _http_json)(API_RELEASES)
            )
        except offline.OfflineError:
            raise
        except (urllib.error.URLError, OSError, ValueError) as error:
            releases = None
            # The GitHub API refuses (request limit, HTTP 403): the public release pages give the same files.
            if http_json is None:
                try:
                    from .. import updates

                    releases = updates.releases_from_page("ggml-org/llama.cpp", r"b\d+", 4, pinned)
                except (OSError, ValueError):
                    releases = None
            if releases is None:
                raise EngineError(_t("GitHub ne répond pas : {}").format(error)) from error
        choice = choose_files(releases, systeme, arch, variante, pinned)
        if choice is None and variante != "cpu":
            variante = "cpu"
            choice = choose_files(releases, systeme, arch, variante, pinned)
        if choice is None:
            raise EngineError(
                _t(
                    "Aucun programme llama.cpp publié pour ce système ({} {}). Installe-le à la main : https://github.com/ggml-org/llama.cpp/releases"
                ).format(systeme, arch)
            )
        label, assets = choice
        base = self.folder()
        download_dir = base / "telechargement"
        new_dir = base / "bin.neuf"
        for folder in (download_dir, new_dir):
            shutil.rmtree(folder, ignore_errors=True)
        total_bytes = sum(int(asset.get("size") or 0) for asset in assets)
        done_bytes = 0
        from .. import ollama_client

        for asset in assets:
            progress(_t("Téléchargement de {}").format(asset["name"]), done_bytes, total_bytes)
            url = asset["browser_download_url"]
            try:
                path = (download or ollama_client.download_file)(
                    url,
                    download_dir / asset["name"],
                    lambda unused, fait, tot, previous=done_bytes, asset=asset: progress(
                        _t("Téléchargement de {}").format(asset["name"]), previous + fait, total_bytes
                    ),
                    taille_min=100_000,
                )
            except (RuntimeError, OSError) as error:
                raise EngineError(str(error)) from error
            self._verify_digest(path, asset)
            done_bytes += int(asset.get("size") or 0)
            progress(_t("Installation…"), done_bytes, total_bytes)
            extract(path, new_dir)
        exe = find_server_in(new_dir)
        if exe is None:
            shutil.rmtree(new_dir, ignore_errors=True)
            raise EngineError(_t("llama-server est introuvable dans l'archive téléchargée."))
        # The program is in a subfolder: the libraries of the other archive (CUDA) that landed at the root must join it.
        if exe.parent != new_dir:
            for path in list(new_dir.glob("*.dll")) + list(new_dir.glob("*.so*")):
                if not (exe.parent / path.name).exists():
                    shutil.copy2(path, exe.parent / path.name)
        if os.name != "nt":
            for path in new_dir.rglob("llama-*"):
                try:
                    path.chmod(path.stat().st_mode | 0o111)
                except OSError:
                    pass
        self.stop()
        progress(_t("Remplacement de l'ancienne version…"), done_bytes, total_bytes)
        replace_folder(new_dir, base / "bin", liberer=lambda: free_process(base))
        shutil.rmtree(download_dir, ignore_errors=True)
        common.SERVER["prudence"] = {}  # another version: what the former one refused is tried again
        common.SERVER.pop("plan_refuse", None)
        HELP_CACHE.clear()  # its options are its own: the ones of the former version may be gone
        (base / "version.txt").write_text(f"{label} ({variante})", encoding="utf-8")
        config = read_config()
        config.setdefault(self.id, {})["variante_installee"] = variante
        write_config(config)
        progress(_t("Installé : {} ({}).").format(label, variante), 1, 1)

    @staticmethod
    def _verify_digest(file_path, asset):
        """GitHub publishes the sha256 digest of every file: check it when it is given."""
        expected = str(asset.get("digest") or "")
        if not expected.startswith("sha256:"):
            return
        import hashlib

        hasher = hashlib.sha256()
        with open(file_path, "rb") as handle:
            for block in iter(lambda: handle.read(1 << 20), b""):
                hasher.update(block)
        if hasher.hexdigest() != expected[7:]:
            Path(file_path).unlink(missing_ok=True)
            raise EngineError(
                _t("Le fichier téléchargé est corrompu (empreinte différente de celle publiée) : réessaie.")
            )

    def uninstall(self):
        """Remove the program installed by Lutin (the models stay where they are)."""
        self.stop()
        base = self.folder()
        if base is None or not (base / "bin").is_dir():
            raise EngineError(_t("llama.cpp n'a pas été installé par Lutin : il n'y a rien à supprimer ici."))
        shutil.rmtree(base / "bin", ignore_errors=True)
        (base / "version.txt").unlink(missing_ok=True)
