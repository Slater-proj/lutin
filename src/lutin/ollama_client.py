"""Talk to Ollama (the engine that runs the models) and install it if needed.

Everything that touches the network or the system goes through injectable functions: tests use a fake Ollama and
download nothing.
"""

import json
import os
import re
import shutil
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path

from . import disk_room, model_info, offline
from .config import LONG_WAIT, replace_retrying
from .i18n import t as _t

DEFAULT_URL = "http://127.0.0.1:11434"
URL_DOWNLOAD_WINDOWS = "https://ollama.com/download/OllamaSetup.exe"
COMMAND_LINUX = "curl -fsSL https://ollama.com/install.sh | sh"
# The publisher name in the Authenticode signature of the Windows installer.
EXPECTED_PUBLISHER = "ollama"


# The library refuses a model made for a later Ollama (HTTP 412), or the engine does not know its architecture.
RE_NEWER_NEEDED = re.compile(
    r"requires a newer version of ollama|incompatible with your version of ollama|not supported by your version of ollama"
    r"|(?:unknown|unsupported) model architecture",
    re.IGNORECASE,
)


def needs_newer(detail):
    """Is this error of Ollama a model published for a version later than the one installed?"""
    return bool(RE_NEWER_NEEDED.search(str(detail or "")))


def newer_needed(model):
    """What to say then: the model is fine, the engine is what must follow; Lutin itself has nothing to update."""
    return _t(
        "« {} » demande une version d'Ollama plus récente que la tienne. Mets Ollama à jour (Modèles › Moteurs), puis réessaie. Si Ollama est déjà à jour, télécharge ce modèle à nouveau : son fichier a peut-être changé."
    ).format(model)


class OllamaError(RuntimeError):
    """Ollama could not be reached, refused, or an installation step failed; the message is shown to the user."""


class Ollama:
    """A client of Ollama's HTTP API. `ouvrir` is injectable so that tests use a fake server."""

    def __init__(self, url=None, opener=urllib.request.urlopen):
        self.url = (url or os.environ.get("OLLAMA_URL") or DEFAULT_URL).rstrip("/")
        self.ouvrir = opener
        self._thinkers = {}  # model -> True when it thinks whatever it is asked

    def _request(self, path, body=None, timeout=5, methode=None):
        data = None if body is None else json.dumps(body).encode("utf-8")
        request = urllib.request.Request(
            self.url + path, data=data, method=methode, headers={"Content-Type": "application/json"}
        )
        return self.ouvrir(request, timeout=timeout)

    name = "Ollama"

    def destination(self):
        """The address of this Ollama: the outbound gate decides on it."""
        return self.url

    def chat(self, body, timeout=60):
        """A whole answer; called by the outbound gate only, `json` goes through it."""
        if body.get("think") is False and not body.get("format") and self._always_thinks(body.get("model")):
            body = model_info.with_room_to_think(body)
        return self._call("/api/chat", body, timeout)

    def _always_thinks(self, model):
        if model not in self._thinkers:
            try:
                self._thinkers[model] = model_info.always_thinks(self._call("/api/show", {"model": model}, 5))
            except OllamaError:
                return False
        return self._thinkers[model]

    def json(self, path, body=None, timeout=5, methode=None):
        """Call the API and return the parsed answer. Raises OllamaError, with a clear message, on any failure. A request
        to a model (the benches) goes through the outbound gate, like every other one."""
        if path != "/api/chat":
            return self._call(path, body, timeout, methode)
        from . import gate

        try:
            return gate.chat(self, body, timeout, gate.MEASURING)
        except gate.Refused as error:
            raise OllamaError(str(error)) from error

    def _call(self, path, body=None, timeout=5, methode=None):
        try:
            with self._request(path, body, timeout, methode) as response:
                return json.loads(response.read().decode("utf-8") or "{}")
        except urllib.error.HTTPError as error:
            # Ollama answered, but with an error: say which instead of pretending that it is off.
            try:
                detail = str((json.loads(error.read().decode("utf-8", "replace")) or {}).get("error") or "")[:300]
            except (OSError, ValueError, AttributeError):
                detail = ""
            finally:
                error.close()
            model = (body or {}).get("model") if isinstance(body, dict) else None
            if error.code == 404 and model:
                raise OllamaError(
                    _t(
                        "Le modèle « {} » n'est pas installé dans Ollama. Installe-le (onglet Modèles, ou en ligne de commande : lutin models install {}) ou choisis-en un déjà installé dans le menu des modèles, sous le champ du message."
                    ).format(model, model)
                ) from error
            raise OllamaError(
                _t("Ollama a répondu une erreur (HTTP {}) : {}").format(error.code, detail or error.reason)
            ) from error
        except (OSError, ValueError, urllib.error.URLError) as error:
            raise OllamaError(_t("Ollama ne répond pas ({}) : {}").format(self.url, error)) from error

    def is_active(self):
        """Does Ollama answer?"""
        try:
            self.json("/api/version", timeout=2)
            return True
        except OllamaError:
            return False

    def version(self):
        """The version Ollama reports."""
        return self.json("/api/version", timeout=3).get("version", "")

    def installed(self):
        """{name: {"digest": ..., "taille": bytes}}"""
        return {
            model["name"]: {"digest": model.get("digest", ""), "taille": model.get("size", 0)}
            for model in self.json("/api/tags").get("models", [])
            if model.get("name")
        }

    def model_capabilities(self, model):
        """List of the announced capabilities ("tools", "vision"...), or None if Ollama does not say (old version)."""
        try:
            capabilities = self.json("/api/show", {"model": model}, 8).get("capabilities")
        except OllamaError:
            return None
        return capabilities if isinstance(capabilities, list) else None

    def download(self, model, progression=None):
        """Download a model (Ollama resumes by itself). progression(text, done, total) is called while downloading."""
        offline.require_online(_t("télécharger un modèle"))
        try:
            with self._request("/api/pull", {"model": model, "stream": True}, timeout=3600) as response:
                for raw in response:
                    try:
                        event = json.loads(raw.decode("utf-8"))
                    except ValueError:
                        continue
                    if event.get("error"):
                        if needs_newer(event["error"]):
                            raise OllamaError(newer_needed(model))
                        raise OllamaError(event["error"])
                    if progression:
                        progression(event.get("status", ""), event.get("completed") or 0, event.get("total") or 0)
        except (OSError, urllib.error.URLError) as error:
            raise OllamaError(_t("Téléchargement interrompu : {}").format(error)) from error

    def delete(self, model):
        """Delete a model from Ollama."""
        self.json("/api/delete", {"model": model}, methode="DELETE")


# ---------------------------------------------------------------- installing Ollama


def find_executable(systeme, env=None, quelle=shutil.which):
    """The path of the `ollama` program on this system, or "" if it is not found."""
    env = os.environ if env is None else env
    found = quelle("ollama")
    if found:
        return found
    candidates = []
    if systeme == "windows":
        candidates = [
            Path(env.get("LOCALAPPDATA", "")) / "Programs" / "Ollama" / "ollama.exe",
            Path(env.get("ProgramFiles", "")) / "Ollama" / "ollama.exe",
        ]
    elif systeme == "macos":
        candidates = [
            Path("/Applications/Ollama.app/Contents/Resources/ollama"),
            Path("/usr/local/bin/ollama"),
            Path("/opt/homebrew/bin/ollama"),
        ]
    else:
        candidates = [Path("/usr/local/bin/ollama"), Path("/usr/bin/ollama")]
        if env.get("LUTIN_DOCKER") == "1":
            from . import docker_engines

            # Docker: the one Lutin installed in the engines volume.
            installed = docker_engines.ollama_installed_by_lutin()
            if installed:
                candidates.insert(0, Path(installed))
    for candidate in candidates:
        if candidate.is_file():
            return str(candidate)
    return ""


def variables_server(profil, dossier_modeles=""):
    """Ollama settings suited to THIS machine (instead of those of a given card).

    Fast attention, compressed context cache, unloading after 5 minutes.
    """
    variables = {"OLLAMA_KEEP_ALIVE": "5m"}
    if not profil.sans_gpu():
        variables["OLLAMA_FLASH_ATTENTION"] = "1"
        variables["OLLAMA_KV_CACHE_TYPE"] = "q8_0"
    if dossier_modeles:
        variables["OLLAMA_MODELS"] = str(dossier_modeles)
    return variables


def start_server(exe, variables, systeme, launcher=subprocess.Popen):
    """Start `ollama serve` in the background, with these environment variables, and return the process."""
    env = dict(os.environ)
    env.update(variables)
    options = {"stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL, "stdin": subprocess.DEVNULL, "env": env}
    if systeme == "windows":
        # Not DETACHED_PROCESS: without a console, the programs Ollama starts (one engine per loaded model) would
        # each open a black window.
        options["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000) | getattr(
            subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200
        )
    else:
        options["start_new_session"] = True
    return launcher([exe, "serve"], **options)


# A connection that drops: how long to wait before each new attempt. The count starts again each time something came in,
# since a model of 100 GB meets more cuts in a night than a small file does in a year.
PAUSES_LONG = (3, 8, 30, 60, 120)
LONG = 200_000_000  # from this many bytes received, the network is given the time to come back


def _total_said(headers):
    """The whole size a refusal of the range gives ("Content-Range: bytes */1234"), or None."""
    found = re.search(r"/(\d+)\s*$", str(headers.get("Content-Range") or "") if headers else "")
    return int(found.group(1)) if found else None


def download_file(
    url,
    destination,
    progression=None,
    opener=urllib.request.urlopen,
    taille_min=50_000_000,
    pauses=(3, 8),
    sleeper=None,
):
    """Download `url` to `destination` (a .part file renamed at the end, resumed if interrupted). HTTPS only.

    A file that has changed on the server since the download began is taken again from its start (its `ETag` is kept
    beside the part), a connection closed before the end is not taken for the end, and nothing starts without the room
    for it on the disk."""
    if not url.startswith("https://"):
        raise OllamaError(_t("téléchargement refusé : adresse non sécurisée"))
    offline.guard(url)
    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    part = destination.with_suffix(destination.suffix + ".part")
    mark = destination.with_suffix(destination.suffix + ".etag")

    def held():
        return part.stat().st_size if part.is_file() else 0

    def forget():
        part.unlink(missing_ok=True)
        mark.unlink(missing_ok=True)

    def attempt():
        # Each attempt resumes where the previous one stopped.
        already = held()
        request = urllib.request.Request(url, headers={"Range": f"bytes={already}-"} if already else {})
        with opener(request, timeout=60) as response:
            resumed = already and getattr(response, "status", 200) == 206
            version = str(response.headers.get("ETag") or "")
            if resumed and version and mark.is_file() and mark.read_text(encoding="utf-8") != version:
                forget()
                raise _Changed()
            length = int(response.headers.get("Content-Length") or 0)
            total = length + (already if resumed else 0)
            disk_room.require(part.parent, length - (0 if resumed else already))
            if version:
                mark.write_text(version, encoding="utf-8")
            with open(part, "ab" if resumed else "wb") as stream:
                done = already if resumed else 0
                while True:
                    block = response.read(1 << 20)
                    if not block:
                        break
                    stream.write(block)
                    done += len(block)
                    if progression:
                        progression(_t("téléchargement"), done, total)
            if length and done < total:
                raise ConnectionError(_t("la connexion s'est fermée avant la fin"))

    tries, restarts = 0, 0
    while True:
        before = held()
        try:
            attempt()
            break
        except disk_room.NoRoom as error:
            raise OllamaError(str(error)) from error
        except _Changed:
            restarts += 1
            if restarts > 2:
                raise OllamaError(_t("le fichier change sur le serveur pendant le téléchargement : réessaie")) from None
        except (OSError, urllib.error.URLError) as error:
            if disk_room.is_full(error):
                raise OllamaError(
                    _t(
                        "Le disque {} est plein : le téléchargement s'est arrêté. Libère de la place, puis relance-le : il reprend où il s'est arrêté."
                    ).format(destination.anchor)
                ) from error
            if getattr(error, "code", None) == 416 and before:
                # The part holds everything already (stopped just before the end), or is longer than the file.
                if _total_said(error.headers) == before:
                    break
                forget()
                restarts += 1
                if restarts <= 2:
                    continue
            tries = 0 if held() > before else tries
            waits = PAUSES_LONG if held() >= LONG else pauses
            if tries >= len(waits):
                raise OllamaError(
                    _t("téléchargement interrompu (relance la commande : il reprend où il s'est arrêté) : {}").format(
                        error
                    )
                ) from error
            (sleeper or time.sleep)(waits[tries])
            tries += 1
    if held() < taille_min:
        forget()
        raise OllamaError(_t("fichier téléchargé trop petit : abandon"))
    replace_retrying(part, destination, LONG_WAIT)
    mark.unlink(missing_ok=True)
    return destination


class _Changed(Exception):
    """The file on the server is no longer the one whose part is on the disk."""


def check_signature_windows(path, launcher):
    """(ok, subject): the installer must carry a valid Authenticode signature whose subject contains "Ollama"."""
    output = launcher(
        [
            "powershell",
            "-NoProfile",
            "-Command",
            "$s = Get-AuthenticodeSignature -LiteralPath '{}'; \"$($s.Status)|$($s.SignerCertificate.Subject)\"".format(
                str(path).replace("'", "''")
            ),
        ],
        30,
    )
    status, _, subject = (output or "").strip().partition("|")
    return status == "Valid" and EXPECTED_PUBLISHER in subject.lower(), subject


def windows_uninstaller(env=None):
    """The uninstall program of Ollama (installed for the current user), or None."""
    env = os.environ if env is None else env
    base = env.get("LOCALAPPDATA") or ""
    for candidate in (Path(base) / "Programs" / "Ollama" / "unins000.exe",) if base else ():
        if candidate.is_file():
            return candidate
    return None


def uninstall_windows(executor=subprocess.run, env=None):
    """Uninstall Ollama silently; the downloaded models (in the user's .ollama folder) are not touched."""
    exe = windows_uninstaller(env)
    if exe is None:
        raise OllamaError(
            _t(
                "Le désinstalleur d'Ollama est introuvable (il n'a pas été installé pour cet utilisateur) : utilise « Applications installées » de Windows."
            )
        )
    result = executor([str(exe), "/VERYSILENT", "/NORESTART"], timeout=600)
    if getattr(result, "returncode", 0) != 0:
        raise OllamaError(_t("la désinstallation d'Ollama a échoué (code {})").format(result.returncode))


def install_windows(
    dossier_cache,
    progression=None,
    opener=urllib.request.urlopen,
    lanceur_sortie=None,
    executor=subprocess.run,
    taille_min=50_000_000,
    dossier=None,
):
    """Download, CHECK THE SIGNATURE, then install Ollama silently (for the current user, without admin rights)."""
    from .hardware import launch

    if os.environ.get("LUTIN_TESTS") == "1" and executor is subprocess.run:
        # Safeguard: a test must never install a real program on the machine.
        raise OllamaError("installation réelle d'Ollama interdite pendant les tests : donne un faux `executer`")
    lanceur_sortie = lanceur_sortie or launch
    installer = download_file(
        URL_DOWNLOAD_WINDOWS, Path(dossier_cache) / "OllamaSetup.exe", progression, opener, taille_min
    )
    ok, subject = check_signature_windows(installer, lanceur_sortie)
    if not ok:
        installer.unlink(missing_ok=True)
        raise OllamaError(
            _t("la signature de l'installateur d'Ollama n'est pas valide ({}) : installation annulée").format(
                subject or "aucune signature"
            )
        )
    # /DIR: the install option of Ollama's (Inno Setup) installer.
    result = executor([str(installer), "/SILENT"] + (["/DIR=" + str(dossier)] if dossier else []), timeout=900)
    if getattr(result, "returncode", 0) != 0:
        raise OllamaError(_t("l'installation d'Ollama a échoué (code {})").format(result.returncode))
    exe = find_executable("windows")
    if not exe:
        raise OllamaError(_t("Ollama est installé mais introuvable : relance Lutin dans une nouvelle fenêtre"))
    return exe
