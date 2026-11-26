"""Parler à Ollama (le moteur qui fait tourner les modèles) et l'installer si besoin.

Tout ce qui touche au réseau ou au système passe par des fonctions injectables : les tests utilisent un faux Ollama et ne téléchargent rien.
"""

import json
import os
import shutil
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path

from . import offline
from .i18n import t as _t

DEFAULT_URL = "http://127.0.0.1:11434"
URL_DOWNLOAD_WINDOWS = "https://ollama.com/download/OllamaSetup.exe"
COMMAND_LINUX = "curl -fsSL https://ollama.com/install.sh | sh"
EXPECTED_PUBLISHER = "ollama"  # le nom de l'éditeur dans la signature Authenticode de l'installateur Windows


class OllamaError(RuntimeError):
    pass


class Ollama:
    def __init__(self, url=None, ouvrir=urllib.request.urlopen):
        self.url = (url or os.environ.get("OLLAMA_URL") or DEFAULT_URL).rstrip("/")
        self.ouvrir = ouvrir

    def _requete(self, chemin, corps=None, delai=5, methode=None):
        donnees = None if corps is None else json.dumps(corps).encode("utf-8")
        req = urllib.request.Request(
            self.url + chemin, data=donnees, method=methode, headers={"Content-Type": "application/json"}
        )
        return self.ouvrir(req, timeout=delai)

    def json(self, chemin, corps=None, delai=5, methode=None):
        try:
            with self._requete(chemin, corps, delai, methode) as r:
                return json.loads(r.read().decode("utf-8") or "{}")
        except (
            urllib.error.HTTPError
        ) as e:  # Ollama a répondu, mais par une erreur : on dit laquelle au lieu de prétendre qu'il est éteint
            try:
                detail = str((json.loads(e.read().decode("utf-8", "replace")) or {}).get("error") or "")[:300]
            except (OSError, ValueError, AttributeError):
                detail = ""
            modele = (corps or {}).get("model") if isinstance(corps, dict) else None
            if e.code == 404 and modele:
                raise OllamaError(
                    _t(
                        "Le modèle « {} » n'est pas installé dans Ollama. Installe-le (onglet Modèles, ou en ligne de commande : lutin models install {}) ou choisis-en un déjà installé en haut à gauche."
                    ).format(modele, modele)
                ) from e
            raise OllamaError(
                _t("Ollama a répondu une erreur (HTTP {}) : {}").format(e.code, detail or e.reason)
            ) from e
        except (OSError, ValueError, urllib.error.URLError) as e:
            raise OllamaError(_t("Ollama ne répond pas ({}) : {}").format(self.url, e)) from e

    def actif(self):
        try:
            self.json("/api/version", delai=2)
            return True
        except OllamaError:
            return False

    def version(self):
        return self.json("/api/version", delai=3).get("version", "")

    def installes(self):
        """{nom: {"digest": ..., "taille": octets}}"""
        return {
            m["name"]: {"digest": m.get("digest", ""), "taille": m.get("size", 0)}
            for m in self.json("/api/tags").get("models", [])
            if m.get("name")
        }

    def capacites(self, modele):
        """Liste des capacités annoncées (« tools », « vision »…) ou None si Ollama ne le dit pas (ancienne version)."""
        try:
            c = self.json("/api/show", {"model": modele}, 8).get("capabilities")
        except OllamaError:
            return None
        return c if isinstance(c, list) else None

    def telecharger(self, modele, progression=None):
        """Télécharge un modèle (reprise automatique par Ollama). progression(texte, fait, total) est appelée pendant le téléchargement."""
        offline.require_online(_t("télécharger un modèle"))
        try:
            with self._requete("/api/pull", {"model": modele, "stream": True}, delai=3600) as r:
                for brut in r:
                    try:
                        e = json.loads(brut.decode("utf-8"))
                    except ValueError:
                        continue
                    if e.get("error"):
                        raise OllamaError(e["error"])
                    if progression:
                        progression(e.get("status", ""), e.get("completed") or 0, e.get("total") or 0)
        except (OSError, urllib.error.URLError) as e:
            raise OllamaError(_t("Téléchargement interrompu : {}").format(e)) from e

    def supprimer(self, modele):
        self.json("/api/delete", {"model": modele}, methode="DELETE")


# ---------------------------------------------------------------- installation d'Ollama


def find_executable(systeme, env=None, quelle=shutil.which):
    env = os.environ if env is None else env
    trouve = quelle("ollama")
    if trouve:
        return trouve
    candidats = []
    if systeme == "windows":
        candidats = [
            Path(env.get("LOCALAPPDATA", "")) / "Programs" / "Ollama" / "ollama.exe",
            Path(env.get("ProgramFiles", "")) / "Ollama" / "ollama.exe",
        ]
    elif systeme == "macos":
        candidats = [
            Path("/Applications/Ollama.app/Contents/Resources/ollama"),
            Path("/usr/local/bin/ollama"),
            Path("/opt/homebrew/bin/ollama"),
        ]
    else:
        candidats = [Path("/usr/local/bin/ollama"), Path("/usr/bin/ollama")]
        if env.get("LUTIN_DOCKER") == "1":
            from . import docker_engines

            installe = (
                docker_engines.ollama_installed_by_lutin()
            )  # Docker : celui que Lutin a installé dans le volume des moteurs
            if installe:
                candidats.insert(0, Path(installe))
    for c in candidats:
        if c.is_file():
            return str(c)
    return ""


def variables_server(profil, dossier_modeles=""):
    """Réglages d'Ollama adaptés à CETTE machine (au lieu de ceux d'une carte précise) : attention rapide, cache de contexte compressé, déchargement après 5 min."""
    v = {"OLLAMA_KEEP_ALIVE": "5m"}
    if not profil.sans_gpu():
        v["OLLAMA_FLASH_ATTENTION"] = "1"
        v["OLLAMA_KV_CACHE_TYPE"] = "q8_0"
    if dossier_modeles:
        v["OLLAMA_MODELS"] = str(dossier_modeles)
    return v


def start_server(exe, variables, systeme, lanceur=subprocess.Popen):
    env = dict(os.environ)
    env.update(variables)
    options = {"stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL, "stdin": subprocess.DEVNULL, "env": env}
    if systeme == "windows":
        options["creationflags"] = (
            getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
            | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200)
        )  # pas DETACHED_PROCESS : sans console, les programmes lancés par Ollama (un moteur par modèle chargé) ouvriraient chacun une fenêtre noire
    else:
        options["start_new_session"] = True
    return lanceur([exe, "serve"], **options)


def download_file(
    url, destination, progression=None, ouvrir=urllib.request.urlopen, taille_min=50_000_000, pauses=(3, 8)
):
    """Télécharge `url` vers `destination` (fichier .part renommé à la fin, reprise si interrompu). HTTPS obligatoire."""
    if not url.startswith("https://"):
        raise OllamaError(_t("téléchargement refusé : adresse non sécurisée"))
    offline.guard(url)
    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    part = destination.with_suffix(destination.suffix + ".part")

    def une_fois():
        deja = part.stat().st_size if part.is_file() else 0  # chaque essai reprend là où le précédent s'est arrêté
        req = urllib.request.Request(url, headers={"Range": f"bytes={deja}-"} if deja else {})
        with ouvrir(req, timeout=60) as r:
            reprise = deja and getattr(r, "status", 200) == 206
            total = int(r.headers.get("Content-Length") or 0) + (deja if reprise else 0)
            with open(part, "ab" if reprise else "wb") as f:
                fait = deja if reprise else 0
                while True:
                    bloc = r.read(1 << 20)
                    if not bloc:
                        break
                    f.write(bloc)
                    fait += len(bloc)
                    if progression:
                        progression(_t("téléchargement"), fait, total)

    for pause in (
        *pauses,
        None,
    ):  # GitHub coupe ou tarde parfois : trois essais (3 s, 8 s) avant de demander à l'utilisateur de relancer
        try:
            une_fois()
            break
        except (OSError, urllib.error.URLError) as e:
            if pause is None:
                raise OllamaError(
                    _t("téléchargement interrompu (relance la commande : il reprend où il s'est arrêté) : {}").format(e)
                ) from e
            time.sleep(pause)
    if part.stat().st_size < taille_min:
        part.unlink(missing_ok=True)
        raise OllamaError(_t("fichier téléchargé trop petit : abandon"))
    part.replace(destination)
    return destination


def check_signature_windows(chemin, lanceur):
    """(ok, sujet) : l'installateur doit porter une signature Authenticode valide dont le sujet contient « Ollama »."""
    sortie = lanceur(
        [
            "powershell",
            "-NoProfile",
            "-Command",
            "$s = Get-AuthenticodeSignature -LiteralPath '{}'; \"$($s.Status)|$($s.SignerCertificate.Subject)\"".format(
                str(chemin).replace("'", "''")
            ),
        ],
        30,
    )
    statut, _, sujet = (sortie or "").strip().partition("|")
    return statut == "Valid" and EXPECTED_PUBLISHER in sujet.lower(), sujet


def windows_uninstaller(env=None):
    """Le programme de désinstallation d'Ollama (installé pour l'utilisateur courant), ou None."""
    env = os.environ if env is None else env
    base = env.get("LOCALAPPDATA") or ""
    for c in (Path(base) / "Programs" / "Ollama" / "unins000.exe",) if base else ():
        if c.is_file():
            return c
    return None


def uninstall_windows(executer=subprocess.run, env=None):
    """Désinstalle Ollama en silence ; les modèles téléchargés (dans le dossier .ollama de l'utilisateur) ne sont pas touchés."""
    exe = windows_uninstaller(env)
    if exe is None:
        raise OllamaError(
            _t(
                "Le désinstalleur d'Ollama est introuvable (il n'a pas été installé pour cet utilisateur) : utilise « Applications installées » de Windows."
            )
        )
    r = executer([str(exe), "/VERYSILENT", "/NORESTART"], timeout=600)
    if getattr(r, "returncode", 0) != 0:
        raise OllamaError(_t("la désinstallation d'Ollama a échoué (code {})").format(r.returncode))


def install_windows(
    dossier_cache,
    progression=None,
    ouvrir=urllib.request.urlopen,
    lanceur_sortie=None,
    executer=subprocess.run,
    taille_min=50_000_000,
    dossier=None,
):
    """Télécharge, VÉRIFIE LA SIGNATURE, puis installe Ollama en silence (pour l'utilisateur courant, sans droits administrateur)."""
    from .hardware import launch

    if os.environ.get("LUTIN_TESTS") == "1" and executer is subprocess.run:
        raise OllamaError(
            "installation réelle d'Ollama interdite pendant les tests : donne un faux `executer`"
        )  # garde-fou : un test ne doit jamais installer un vrai programme sur la machine
    lanceur_sortie = lanceur_sortie or launch
    installateur = download_file(
        URL_DOWNLOAD_WINDOWS, Path(dossier_cache) / "OllamaSetup.exe", progression, ouvrir, taille_min
    )
    ok, sujet = check_signature_windows(installateur, lanceur_sortie)
    if not ok:
        installateur.unlink(missing_ok=True)
        raise OllamaError(
            _t("la signature de l'installateur d'Ollama n'est pas valide ({}) : installation annulée").format(
                sujet or "aucune signature"
            )
        )
    r = executer(
        [str(installateur), "/SILENT"] + (["/DIR=" + str(dossier)] if dossier else []), timeout=900
    )  # /DIR : l'option d'installation du programme d'installation (Inno Setup) d'Ollama
    if getattr(r, "returncode", 0) != 0:
        raise OllamaError(_t("l'installation d'Ollama a échoué (code {})").format(r.returncode))
    exe = find_executable("windows")
    if not exe:
        raise OllamaError(_t("Ollama est installé mais introuvable : relance Lutin dans une nouvelle fenêtre"))
    return exe
