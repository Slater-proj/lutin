"""Freeing the memory the engines hold: what each keeps loaded, and the unloading of Ollama's models, of Lutin's llama.cpp
server and of the OpenAI-compatible servers it manages.

Re-exported by `core` under the same names. Every shared name (OLLAMA, ollama_json...) is read from `core` at call time:
the tests patch it there.
"""

import json
import socket
import urllib.error
import urllib.parse
import urllib.request

from .core_proxy import lazy_core as _m  # core imports this module back: see core_proxy
from .i18n import t as _t


def _free_other_engines(all_engines, except_engine=None):
    """Stop Lutin's llama.cpp server if it runs (it restarts by itself at the next message).

    With `all_engines`, also stop the OpenAI-compatible server Lutin manages (ExLlamaV3, Colibri, LM Studio: to restart
    by hand), except the one of the engine `except_engine`. Returns the names of what was freed. Before, "Free the
    VRAM" only looked at Ollama and answered "no model in memory" with a 22 GB llama.cpp model loaded.
    """
    freed = []
    try:
        from . import engines, optional_engines

        llama = engines.ENGINES.get("llamacpp")
        if llama is not None and llamacpp_runs():
            llama.stop()
            freed.append("llama.cpp")
        # ExLlamaV3, LM Studio, Colibri: each has its own engine (ADR 0020).
        managed_ids = [i for i in engines.MANAGED_SERVERS if i != except_engine] if all_engines else []
        for managed in [engines.ENGINES.get(i) for i in managed_ids]:
            # A loop, not a comprehension: what was already stopped stays reported if a later stop raises.
            if managed is not None and managed.stop_managed():
                freed.append(managed.name)  # noqa: PERF401
        if all_engines and (stopped := optional_engines.stop()):  # Basalt, when Lutin started it (ADR 0060)
            freed.append(stopped)
    # Freeing is a convenience: never one more error.
    except Exception as e:  # noqa: BLE001
        _m.log_event(f"Libération des autres moteurs impossible : {e!r}")
    return freed


def llamacpp_runs():
    """Is the llama.cpp server started by Lutin running, with what it holds in memory?"""
    from . import llamacpp_engine

    process = llamacpp_engine.SERVER.get("proc")
    return process is not None and process.poll() is None


KEPT_MINUTES = 30  # what « automatic » means for the engine Lutin runs itself: long enough to read, think and come back


def minutes_kept():
    """How long a model nobody asks anything stays in memory, in minutes: the setting, or `KEPT_MINUTES`. 0: until the end
    of the answer."""
    chosen = _m.settings().get("garde_min")
    return KEPT_MINUTES if chosen is None else chosen


def unload_when_idle():
    """Stop Lutin's llama.cpp server once nobody asked it anything for `minutes_kept`. Ollama does it by itself, told with
    each request (`agent.ollama.keep_alive_duration`). The servers that do not start again alone (ExLlamaV3, LM Studio,
    Colibri) are left to the person. Returns True when something was unloaded."""
    from . import engine_metrics, engines

    llama = engines.ENGINES.get("llamacpp")
    if llama is None or not hasattr(llama, "stop_if_idle"):
        return False
    if _m.ACTIVE_TURNS or engine_metrics.STATE["en_cours"] or _m.BENCH["en_cours"]:
        return False
    minutes = minutes_kept()
    if not llama.stop_if_idle(minutes):
        return False
    _m.log_event(f"llama.cpp arrêté : aucune demande depuis {minutes} min. Il redémarre tout seul au prochain message.")
    return True


def _ollama_listens():
    """False if Ollama is on this machine and nobody listens on its port, seen in 0.3 s at most.

    (On Windows, a request to a closed port waits about 2 s.)
    """
    url_parts = urllib.parse.urlsplit(_m.OLLAMA)
    if url_parts.hostname not in ("127.0.0.1", "localhost", "::1"):
        return True
    try:
        with socket.create_connection((url_parts.hostname, url_parts.port or 11434), timeout=0.3):
            return True
    except OSError:
        return False


def kept_models(sauf=None):
    """What Lutin's engines keep loaded on this machine, for display.

    The Ollama models, Lutin's llama-server, and the ExLlamaV3, LM Studio or Colibri servers that run, except the one of
    the engine `sauf` (the current request needs it, and it does not restart by itself). What
    `free_vram(tout=True, sauf=...)` would free.
    """
    names = []
    if _m._ollama_listens():
        try:
            names += [
                m.get("name") or m.get("model", "?") for m in _m.ollama_json("/api/ps", None, 3).get("models", [])
            ]
        except (urllib.error.URLError, OSError, ValueError):
            pass
    try:
        from . import engines, llamacpp_engine, optional_engines

        if llamacpp_runs():
            names.append("llama.cpp")
        for i in engines.MANAGED_SERVERS:
            managed = engines.ENGINES.get(i)
            if i != sauf and managed is not None and llamacpp_engine.OpenAIEngine.is_active(managed):
                names.append(managed.name)
        if here := optional_engines.running_here():  # Basalt, when Lutin started it (ADR 0060)
            names.append(optional_engines.KNOWN[here]["name"])
    # A convenience list: never one more error.
    except Exception as e:  # noqa: BLE001
        _m.log_event(f"Liste des modèles retenus impossible : {e!r}")
    return names


def free_vram(tout=False, sauf=None):
    """Unload the models loaded in memory: Ollama's, Lutin's llama.cpp server.

    With `tout` (the "Free the VRAM" button), also the ExLlamaV3, Colibri or LM Studio server it manages, except the one
    of the engine `sauf`.
    """
    others = _m._free_other_engines(tout, sauf)
    try:
        loaded = _m.ollama_json("/api/ps", None, 3).get("models", [])
        ollama_ok = True
    except (urllib.error.URLError, OSError, ValueError):
        loaded, ollama_ok = [], False
    if not loaded:
        if others:
            return {"ok": True, "message": _t("Mémoire libérée : {}").format(", ".join(others))}
        return {
            "ok": True,
            "message": _t("Aucun modèle en mémoire, VRAM déjà libre.")
            if ollama_ok
            else _t("Aucun modèle de Lutin en mémoire (Ollama n'est pas lancé), VRAM déjà libre."),
        }
    unloaded = list(others)
    for m in loaded:
        name = m.get("name") or m.get("model", "?")
        try:
            req = urllib.request.Request(
                _m.OLLAMA + "/api/generate",
                data=json.dumps({"model": name, "prompt": "x", "keep_alive": 0}).encode(),
                method="POST",
            )
            urllib.request.urlopen(req, timeout=60)
            unloaded.append(name)
        except (urllib.error.URLError, OSError) as e:
            unloaded.append(_t("{} (échec : {})").format(name, str(e)[:60]))
    return {"ok": True, "message": _t("Mémoire libérée : {}").format(", ".join(unloaded))}
