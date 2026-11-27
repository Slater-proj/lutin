"""Installing llama.cpp: choosing the official release that fits the machine (CUDA, Vulkan, CPU, Metal), extracting
its archives safely, and the install, update and uninstall steps of `LlamaCppEngine`."""

import os
import re
import shutil
import tarfile
import urllib.error
import zipfile
from pathlib import Path

from .. import engines
from .. import offline as _offline
from ..engine_replace import free_process, replace_folder
from ..i18n import t as _t
from . import common
from .common import API_RELEASES, API_VERSION, EngineError, _http_json
from .config_file import read_config, write_config


def auto_variant(profil, systeme):
    """cuda (carte NVIDIA), vulkan (autre vraie carte graphique), cpu (aucune : les puces graphiques intégrées au processeur ne comptent pas), metal (Mac)."""
    if systeme == "macos":
        return "metal"
    gpus = [g for g in (getattr(profil, "gpus", None) or []) if getattr(g, "vram_go", 0) >= 3]
    if any(getattr(g, "fabricant", "") == "nvidia" for g in gpus):
        return "cuda"
    return "vulkan" if any(getattr(g, "fabricant", "") in ("amd", "intel") for g in gpus) else "cpu"


def expected_names(systeme, arch, variante):
    """Les motifs (expressions régulières) du ou des fichiers à télécharger, du programme puis des bibliothèques d'exécution éventuelles."""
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
    """(étiquette, [assets]) : la plus récente version qui a tous les fichiers voulus (ou, si une version est épinglée, seulement celle-là), ou None."""
    motifs = expected_names(systeme, arch, variante)
    if not motifs:
        return None
    for r in releases or []:
        if epinglee and r.get("tag_name", "") != epinglee:
            continue
        assets = r.get("assets") or []
        choisis = []
        for m in motifs:
            trouves = sorted((a for a in assets if re.match(m, a.get("name", ""))), key=lambda a: a["name"])
            if not trouves:
                break
            choisis.append(trouves[0])
        else:
            return r.get("tag_name", ""), choisis
    return None


def extract(archive, destination):
    """Décompresse un .zip ou un .tar.gz dans `destination`, en refusant tout fichier qui sortirait du dossier."""
    destination = Path(destination).resolve()
    destination.mkdir(parents=True, exist_ok=True)

    def sur(nom):
        cible = (destination / nom).resolve()
        if destination != cible and destination not in cible.parents:
            raise EngineError(_t("Archive refusée : un fichier sortirait du dossier d'installation."))

    archive = Path(archive)
    if archive.name.lower().endswith(".zip"):
        with zipfile.ZipFile(archive) as z:
            for nom in z.namelist():
                sur(nom)
            z.extractall(destination)
    else:
        with tarfile.open(archive) as t:
            for m in t.getmembers():
                sur(m.name)
                if m.issym() or m.islnk():
                    sur(os.path.join(os.path.dirname(m.name), m.linkname))
            t.extractall(
                destination, **({"filter": "data"} if hasattr(tarfile, "data_filter") else {})
            )  # the checks above are lexical: the filter checks each member as it is written (chained links)


def find_server_in(dossier):
    nom = "llama-server.exe" if os.name == "nt" else "llama-server"
    for f in sorted(Path(dossier).rglob(nom)):
        return f
    return None


class LlamaCppInstallMixin:
    """Installs, updates and uninstalls the official llama.cpp program for `LlamaCppEngine`."""

    def installer(self, progression, reinstaller=False, http_json=None, telecharger=None):
        if engines.CONTEXT["hors_ligne"]():
            raise EngineError(_t("Mode hors ligne : aucun téléchargement."))
        import platform

        systeme, arch = common._system(), platform.machine().lower()
        config = read_config()
        voulue = config.get(self.id, {}).get("variante", "auto")
        variante = (
            voulue
            if voulue in ("cuda", "vulkan", "cpu", "metal")
            else auto_variant((engines.CONTEXT.get("profil_attendu") or engines.CONTEXT["profil"])(), systeme)
        )
        epinglee = str(config.get(self.id, {}).get("version_epinglee") or "")
        progression(
            _t("Recherche de la version {}…").format(epinglee) if epinglee else _t("Recherche de la dernière version…"),
            0,
            0,
        )
        try:
            releases = (
                [(http_json or _http_json)(API_VERSION + epinglee)]
                if epinglee
                else (http_json or _http_json)(API_RELEASES)
            )
        except _offline.OfflineError:
            raise
        except (urllib.error.URLError, OSError, ValueError) as e:
            releases = None
            if (
                http_json is None
            ):  # l'API de GitHub refuse (limite de requêtes, HTTP 403) : les pages publiques des publications donnent les mêmes fichiers
                try:
                    from .. import updates

                    releases = updates.releases_from_page("ggml-org/llama.cpp", r"b\d+", 4, epinglee)
                except (OSError, ValueError):
                    releases = None
            if releases is None:
                raise EngineError(_t("GitHub ne répond pas : {}").format(e))
        choix = choose_files(releases, systeme, arch, variante, epinglee)
        if choix is None and variante != "cpu":
            variante = "cpu"
            choix = choose_files(releases, systeme, arch, variante, epinglee)
        if choix is None:
            raise EngineError(
                _t(
                    "Aucun programme llama.cpp publié pour ce système ({} {}). Installe-le à la main : https://github.com/ggml-org/llama.cpp/releases"
                ).format(systeme, arch)
            )
        etiquette, assets = choix
        base = self.dossier()
        telechargement = base / "telechargement"
        neuf = base / "bin.neuf"
        for d in (telechargement, neuf):
            shutil.rmtree(d, ignore_errors=True)
        total_octets = sum(int(a.get("size") or 0) for a in assets)
        deja = 0
        from .. import ollama_client

        for a in assets:
            progression(_t("Téléchargement de {}").format(a["name"]), deja, total_octets)
            url = a["browser_download_url"]
            try:
                f = (telecharger or ollama_client.download_file)(
                    url,
                    telechargement / a["name"],
                    lambda t, fait, tot, d=deja: progression(
                        _t("Téléchargement de {}").format(a["name"]), d + fait, total_octets
                    ),
                    taille_min=100_000,
                )
            except (RuntimeError, OSError) as e:
                raise EngineError(str(e))
            self._verifier_empreinte(f, a)
            deja += int(a.get("size") or 0)
            progression(_t("Installation…"), deja, total_octets)
            extract(f, neuf)
        exe = find_server_in(neuf)
        if exe is None:
            shutil.rmtree(neuf, ignore_errors=True)
            raise EngineError(_t("llama-server est introuvable dans l'archive téléchargée."))
        if (
            exe.parent != neuf
        ):  # le programme est dans un sous-dossier : les bibliothèques de l'autre archive (CUDA) arrivées à la racine doivent l'y rejoindre
            for f in list(neuf.glob("*.dll")) + list(neuf.glob("*.so*")):
                if not (exe.parent / f.name).exists():
                    shutil.copy2(f, exe.parent / f.name)
        if os.name != "nt":
            for f in neuf.rglob("llama-*"):
                try:
                    f.chmod(f.stat().st_mode | 0o111)
                except OSError:
                    pass
        self.arreter()
        progression(_t("Remplacement de l'ancienne version…"), deja, total_octets)
        replace_folder(neuf, base / "bin", liberer=lambda: free_process(base))
        shutil.rmtree(telechargement, ignore_errors=True)
        (base / "version.txt").write_text(f"{etiquette} ({variante})", encoding="utf-8")
        config = read_config()
        config.setdefault(self.id, {})["variante_installee"] = variante
        write_config(config)
        progression(_t("Installé : {} ({}).").format(etiquette, variante), 1, 1)

    @staticmethod
    def _verifier_empreinte(fichier, asset):
        """GitHub publie l'empreinte sha256 de chaque fichier : on la vérifie quand elle est donnée."""
        attendu = str(asset.get("digest") or "")
        if not attendu.startswith("sha256:"):
            return
        import hashlib

        h = hashlib.sha256()
        with open(fichier, "rb") as f:
            for bloc in iter(lambda: f.read(1 << 20), b""):
                h.update(bloc)
        if h.hexdigest() != attendu[7:]:
            Path(fichier).unlink(missing_ok=True)
            raise EngineError(
                _t("Le fichier téléchargé est corrompu (empreinte différente de celle publiée) : réessaie.")
            )

    def desinstaller(self):
        self.arreter()
        base = self.dossier()
        if base is None or not (base / "bin").is_dir():
            raise EngineError(_t("llama.cpp n'a pas été installé par Lutin : il n'y a rien à supprimer ici."))
        shutil.rmtree(base / "bin", ignore_errors=True)
        (base / "version.txt").unlink(missing_ok=True)
