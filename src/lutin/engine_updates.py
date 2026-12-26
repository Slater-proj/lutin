"""Is there a newer version of an engine (llama.cpp, Ollama) than the one installed?

Same spirit as the check of Lutin itself: never blocking (background thread), at most once per 24 hours, silent offline
or without network, can be disabled (setting `verifier_maj`), and NOTHING is installed without a click. But no
notification at the top of the page: the information appears on the engine's card, in Settings > Engines, with an
update button.

The only data sent: an anonymous GET request to the engine's GitHub releases. The result is kept in `moteurs_maj.json`
of the data folder.
"""

import json
import re
import threading
import time
import urllib.error
from pathlib import Path

from . import engines
from . import app_context as _context

INTERVAL_S = 24 * 3600
API_OLLAMA = "https://api.github.com/repos/ollama/ollama/releases/latest"
LOCK = threading.Lock()
RUNNING = {"actif": False}


def numbers(version):
    """The numbers of a version, to compare them.

    "b12167 (cuda)" -> (12167,); "v0.12.3" -> (0, 12, 3); () if unreadable.
    """
    match = re.search(r"(\d+(?:\.\d+)*)", str(version or ""))
    return tuple(int(part) for part in match.group(1).split(".")) if match else ()


def latest(derniere, actuelle):
    """True if `derniere` is strictly newer than `actuelle`.

    Never an "update" to an older or unreadable version.
    """
    newest, current = numbers(derniere), numbers(actuelle)
    return bool(newest) and bool(current) and newest > current


def _file():
    data_folder = engines.CONTEXT["donnees"]()
    return Path(data_folder) / "moteurs_maj.json" if data_folder else None


def load():
    """The result kept by the last check ({engine: {actuelle, derniere, verifie}}); {} if none or unreadable."""
    path = _file()
    try:
        data = json.loads(path.read_text(encoding="utf-8")) if path else {}
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _write(data):
    path = _file()
    if path is None:
        return
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    except OSError:
        pass


def _latest_llamacpp(engine, http_json):
    """(installed version, latest published version with the files of THIS machine) for llama.cpp installed by Lutin.

    None otherwise.
    """
    from . import llamacpp_engine

    if engine.is_external() or engine.server_installed() is None or engine.config().get("version_epinglee"):
        # A pinned version is wanted: never offer an "update".
        return None
    import platform

    current = engine.version()
    variant = str(engine.config().get("variante_installee") or "cpu")
    choice = llamacpp_engine.choose_files(
        (http_json or llamacpp_engine._http_json)(llamacpp_engine.API_RELEASES),
        llamacpp_engine._system(),
        platform.machine().lower(),
        variant,
        # Whatever the version of CUDA: when the driver is too old for it, the update says so, instead of an engine that
        # stops being updated without a word.
        cuda={"driver": (999, 0), "card": None},
    )
    return (current, choice[0]) if choice else None


def _latest_colibri(engine):
    """(installed version, latest published version) for Colibri installed by Lutin; None otherwise."""
    if not hasattr(engine, "is_colibri_chosen") or not engine.is_colibri_chosen() or not engine.version():
        return None
    from . import colibri

    return engine.version(), colibri.latest_version()


def _latest_exllamav3(engine):
    """(installed ExLlamaV3 version, latest published) for ExLlamaV3 installed by Lutin; None otherwise.

    TabbyAPI has no releases: the library sets the pace.
    """
    if not hasattr(engine, "is_exllamav3_chosen") or not engine.is_exllamav3_chosen() or not engine.version():
        return None
    from . import exllamav3

    return engine.version(), exllamav3.latest_lib_version()


def _latest_server(engine):
    """Colibri or ExLlamaV3 installed by Lutin (LM Studio updates through its own command)."""
    return _latest_colibri(engine) or _latest_exllamav3(engine)


def _latest_ollama(http_json):
    """(installed version, latest published version) for a local, running Ollama; None otherwise.

    Docker: the image updates with docker compose.
    """
    if engines.CONTEXT["en_docker"]():
        from . import docker_engines

        if not docker_engines.ollama_installed_by_lutin():
            # Ollama of the image or of another container: it updates with docker compose.
            return None
        try:
            newest = ((http_json or docker_engines._http_json)(docker_engines.API_OLLAMA) or {}).get("tag_name", "")
            current = (docker_engines.ollama_folder() / "version.txt").read_text(encoding="utf-8").strip()
        except (OSError, ValueError, urllib.error.URLError):
            return None
        return (current, newest) if current and newest else None
    from . import ollama_client

    try:
        current = ollama_client.Ollama().version()
    except (OSError, ValueError, urllib.error.URLError):
        return None
    from . import llamacpp_engine

    newest = ((http_json or llamacpp_engine._http_json)(API_OLLAMA) or {}).get("tag_name", "")
    return (current, newest) if current and newest else None


def check(force=False, http_json=None, now=time.time):
    """Check each engine managed by Lutin (at most once per 24 h, unless `force`) and keep the result.

    Returns the whole state. Network failures are silent: the old result stays.
    """
    if engines.CONTEXT["hors_ligne"]():
        return state()
    with LOCK:
        data = load()
        for engine in engines.entries():
            previous = data.get(engine.id) or {}
            if not force and now() - float(previous.get("verifie") or 0) < INTERVAL_S:
                continue
            try:
                if engine.id == "llamacpp":
                    found = _latest_llamacpp(engine, http_json)
                elif engine.id == "ollama":
                    found = _latest_ollama(http_json)
                elif engine.id in (engines.COLIBRI, engines.EXLLAMAV3):
                    found = _latest_server(engine)
                else:
                    found = None
            except (urllib.error.URLError, OSError, ValueError, KeyError):
                # No network, GitHub limits the requests...: we will try again later.
                continue
            data[engine.id] = {
                "actuelle": found[0] if found else "",
                "derniere": found[1] if found else "",
                "verifie": now(),
            }
        _write(data)
    return state()


def state():
    """{identifier: {actuelle, derniere, disponible, verifie}} from the last check.

    `disponible` is recomputed with the version installed NOW (after an update, the notice disappears without waiting).
    """
    result = {}
    for ident, entry in load().items():
        if not isinstance(entry, dict) or not entry.get("derniere"):
            continue
        engine = engines.ENGINES.get(ident)
        current = (
            engine.version() if engine is not None and ident in ("llamacpp", engines.COLIBRI, engines.EXLLAMAV3) else ""
        ) or entry.get("actuelle", "")
        result[ident] = {
            "actuelle": current,
            "derniere": entry["derniere"],
            "disponible": latest(entry["derniere"], current),
            "verifie": entry.get("verifie", 0),
        }
    return result


def forget(ident):
    """After an update (or a reinstallation), the kept result is no longer true: the next check will redo it."""
    with LOCK:
        data = load()
        if data.pop(ident, None) is not None:
            _write(data)


def in_background(activer=True):
    """Start a check in a thread if the last one is older than 24 h (and none is running).

    Never blocking, never noisy.
    """
    if not activer or RUNNING["actif"]:
        return
    data = load()
    if data and all(
        time.time() - float((data.get(engine.id) or {}).get("verifie") or 0) < INTERVAL_S
        for engine in engines.entries()
        if engine.id in ("llamacpp", "ollama")
    ):
        return
    RUNNING["actif"] = True

    def work():
        try:
            check()
        except Exception:  # noqa: BLE001  (never blocking)
            pass
        finally:
            RUNNING["actif"] = False

    threading.Thread(target=work, daemon=True, name="verification-moteurs").start()


# The state this module keeps, declared for a new context and its conformance test (ADR 0014, stage 3).
_context.register(__name__, RUNNING, initial=True)
