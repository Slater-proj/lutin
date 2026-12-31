"""What every part of the llama.cpp engine shares.

Addresses, defaults, the state of the managed server, the error type and the small helpers (missing library hint, free
disk space, operating system, JSON from GitHub or Hugging Face).
"""

import json
import os
import re
import shutil
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

from .. import offline
from ..i18n import t as _t
from .. import app_context as _context

API_RELEASES = "https://api.github.com/repos/ggml-org/llama.cpp/releases?per_page=8"
SHARED_CACHE = {}
API_HF = "https://huggingface.co/api/models"
DEFAULT_PORT = 8089
DEFAULT_CTX = 8192
STARTUP_MAX_S = 180
RE_REPO = re.compile(r"^[A-Za-z0-9][\w.-]*/[A-Za-z0-9][\w.-]*$")
RE_FILE = re.compile(r"^[\w][\w./+-]*\.gguf$", re.I)
# "actifs": answers in progress (the server is never restarted under them).
SERVER = {
    "proc": None,
    "modele": "",
    "ctx": 0,
    "noms": (),
    "verrou": threading.RLock(),
    "actifs": 0,
    # Of those requests, the ones that wait to restart the server: they are not answering, so they hold nobody back.
    "attentes": 0,
    "vu": 0.0,  # when the server was last asked for something (time.monotonic): an idle one is stopped (`stop_if_idle`)
    # Conversations the running server holds at the same time, and how many were asked for (a team at work: `team_room`).
    "places": 1,
    "places_voulues": 1,
    # During the automatic tuning (lutin.llamacpp_tuning): the experts setting being tried instead of the person's
    # (0: Lutin's default placement), and the answers are refused with a message until its end. None otherwise.
    "essai_moe": None,
    "mesures_refuse": frozenset(),  # the models whose measured options the server refused to start with, this session
    # The models a start of this session failed with, for lack of memory or for a reason unknown: how careful the next one is
    # (`command_line.cautious`), the memory there was then, and why: {name: {"etape", "memoire", "cause"}}.
    "prudence": {},
    "essai_options": None,  # the options of the trial under way (`llamacpp_sweep`)
    "essai_fil": None,  # the thread of that search (its own stops of the server are not an interruption)
}
API_VERSION = "https://api.github.com/repos/ggml-org/llama.cpp/releases/tags/"
RE_VERSION = re.compile(r"^b\d{1,7}$")
RE_PRESET_NAME = re.compile(r"^[^\[\]\r\n=#;]{1,200}$")
# Models that embed text instead of chatting (without them, a router would load them as chat models).
EMBEDDING_WORDS = (
    "embed",
    "bge-",
    "bge:",
    "e5-",
    "gte-",
    "minilm",
    "arctic-embed",
)
DEFAULT_MAX_MODELS = 2
ROUTER = "(routeur)"


class EngineError(ValueError):
    """An engine operation failed for a reason the person can act on (the message is shown)."""


DEBIAN_PACKAGES = {
    "libgomp.so.1": "libgomp1",
    "libstdc++.so.6": "libstdc++6",
    "libcurl.so.4": "libcurl4",
    "libvulkan.so.1": "libvulkan1",
    "libgcc_s.so.1": "libgcc-s1",
}


def library_help(text):
    """Return a hint for a server answer "error while loading shared libraries: X": the Debian/Ubuntu package providing it, when known."""
    if "failed to load model" in str(text):
        # The raw log said only « srv load_model: failed to load model » (2.0.0rc1).
        return _t(
            " Le fichier du modèle n'a pas pu être chargé : il est incomplet, trop grand pour la mémoire, d'un format que"
            " cette version de llama.cpp ne lit pas, ou ce n'est pas un modèle complet. Choisis un autre modèle (Modèles"
            " › Installés), ou mets llama.cpp à jour (Modèles › Moteurs)."
        )
    match = re.search(r"error while loading shared libraries: (\S+?):", str(text))
    if not match:
        return ""
    package = DEBIAN_PACKAGES.get(match.group(1))
    return _t(" Bibliothèque manquante : {}.").format(match.group(1)) + (
        _t(" Sous Debian ou Ubuntu : apt install {} (dans Docker : à ajouter à l'image).").format(package)
        if package
        else ""
    )


def free_space(p):
    """Return the free GB on the disk holding this folder, or None if unknown.

    The folder may not exist yet: the first existing parent is used.
    """
    while p is not None and not Path(p).exists() and Path(p) != Path(p).parent:
        p = Path(p).parent
    try:
        return round(shutil.disk_usage(str(p)).free / 1e9, 1) if p is not None else None
    except OSError:
        return None


def _system():
    """Return the operating system: "windows", "macos" or "linux"."""
    import sys

    return "windows" if os.name == "nt" else ("macos" if sys.platform == "darwin" else "linux")


def _http_json(url, timeout=20, pauses=(2, 5)):
    """Return a JSON document from GitHub or Hugging Face.

    A passing failure (502, 503, 504, 429, a dropped connection) is waited out: three attempts before giving up.
    """
    from .. import github

    # Strict offline mode: Hugging Face and GitHub are refused here, before any connection (the old library route
    # checked it, the new family did not).
    offline.guard(url)
    req = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": "Lutin"})
    # The GitHub account (GITHUB_TOKEN variable or settings): only for the GitHub API, where it raises the request limit,
    # and never for the address a redirect gives.
    for name, value in github.headers_for(url).items():
        req.add_unredirected_header(name, value)
    for pause in (*pauses, None):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as response:
                return json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as error:
            if pause is None or not (error.code >= 500 or error.code == 429):
                raise
        except urllib.error.URLError:
            if pause is None:
                raise
        time.sleep(pause)
    return None  # not reached: the last attempt returns or raises


# The state this module keeps, declared for a new context and its conformance test (ADR 0014, stage 3).
_context.register(__name__, SHARED_CACHE)
_context.register(__name__, SERVER, initial=True)
