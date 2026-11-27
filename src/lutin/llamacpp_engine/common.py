"""What every part of the llama.cpp engine shares: addresses, defaults, the state of the managed server, the error type
and the small helpers (missing library hint, free disk space, operating system, JSON from GitHub or Hugging Face)."""

import json
import os
import re
import shutil
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

from .. import offline as _offline
from ..i18n import t as _t


API_RELEASES = "https://api.github.com/repos/ggml-org/llama.cpp/releases?per_page=8"
SHARED_CACHE = {}
API_HF = "https://huggingface.co/api/models"
DEFAULT_PORT = 8089
DEFAULT_CTX = 8192
STARTUP_MAX_S = 180
RE_REPO = re.compile(r"^[A-Za-z0-9][\w.-]*/[A-Za-z0-9][\w.-]*$")
RE_FILE = re.compile(r"^[\w][\w./+-]*\.gguf$", re.I)
RE_SHARD = re.compile(r"-\d{5}-of-\d{5}\.gguf$", re.I)  # modèle coupé en plusieurs fichiers : pas géré
SERVER = {
    "proc": None,
    "modele": "",
    "ctx": 0,
    "noms": (),
    "verrou": threading.RLock(),
    "actifs": 0,
}  # actifs : réponses en cours (on ne redémarre jamais le serveur sous elles)
API_VERSION = "https://api.github.com/repos/ggml-org/llama.cpp/releases/tags/"
RE_VERSION = re.compile(r"^b\d{1,7}$")
RE_PRESET_NAME = re.compile(r"^[^\[\]\r\n=#;]{1,200}$")
EMBEDDING_WORDS = (
    "embed",
    "bge-",
    "bge:",
    "e5-",
    "gte-",
    "minilm",
    "arctic-embed",
)  # les modèles qui vectorisent au lieu de discuter (sans eux, un routeur les chargerait comme des modèles de conversation)
DEFAULT_MAX_MODELS = 2
ROUTER = "(routeur)"


class EngineError(ValueError):
    pass


DEBIAN_PACKAGES = {
    "libgomp.so.1": "libgomp1",
    "libstdc++.so.6": "libstdc++6",
    "libcurl.so.4": "libcurl4",
    "libvulkan.so.1": "libvulkan1",
    "libgcc_s.so.1": "libgcc-s1",
}


def library_help(texte):
    """Le serveur a répondu « error while loading shared libraries: X » : le paquet Debian/Ubuntu qui la fournit, quand on le connaît."""
    m = re.search(r"error while loading shared libraries: (\S+?):", str(texte))
    if not m:
        return ""
    paquet = DEBIAN_PACKAGES.get(m.group(1))
    return _t(" Bibliothèque manquante : {}.").format(m.group(1)) + (
        _t(" Sous Debian ou Ubuntu : apt install {} (dans Docker : à ajouter à l'image).").format(paquet)
        if paquet
        else ""
    )


def free_space(p):
    """Go libres sur le disque qui porte ce dossier (même s'il n'existe pas encore : on remonte au premier dossier existant) ; None si inconnu."""
    while p is not None and not Path(p).exists() and Path(p) != Path(p).parent:
        p = Path(p).parent
    try:
        return round(shutil.disk_usage(str(p)).free / 1e9, 1) if p is not None else None
    except OSError:
        return None


def _system():
    import sys

    return "windows" if os.name == "nt" else ("macos" if sys.platform == "darwin" else "linux")


def _http_json(url, delai=20, pauses=(2, 5)):
    """Un JSON de GitHub / Hugging Face. Une panne passagère (502, 503, 504, 429, coupure) est patientée : trois essais avant de renoncer."""
    entetes = {"Accept": "application/json", "User-Agent": "Lutin"}
    from .. import github as _github

    entetes.update(
        _github.headers_for(url)
    )  # le compte GitHub (variable GITHUB_TOKEN ou réglages) : seulement pour l'API de GitHub, il relève la limite de requêtes
    _offline.guard(
        url
    )  # strict offline mode: Hugging Face and GitHub are refused here, before any connection (the old library route checked it, the new family did not)
    req = urllib.request.Request(url, headers=entetes)
    for pause in (*pauses, None):
        try:
            with urllib.request.urlopen(req, timeout=delai) as r:
                return json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            if pause is None or not (e.code >= 500 or e.code == 429):
                raise
        except urllib.error.URLError:
            if pause is None:
                raise
        time.sleep(pause)
