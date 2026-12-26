"""The health of this machine and of Lutin: the checks, the loaded resources, the self-test, the activity and the
outbound log."""

from __future__ import annotations

import concurrent.futures

from ..core_proxy import lazy_core as _m  # core imports this module back: see core_proxy
from ..i18n import t as _t, translate
from .routing import ApiError, CONFIGURATOR, SESSION, route


# --------------------------------------------------------------------------------------------------------------- health
# What the old Health page showed (docs/modernization/PARITY.md, item 2): the state of memory, graphics card and disk,
# what is loaded and what occupies the machine, the self-test, what the models and tools did, and what left this
# machine. Reading and unloading are `session`, as the old routes; clearing a log is `configurator`, as there.
RECENT_TURNS = 40  # how many latest answers `/health/activity` lists
HEALTH_LEVELS = {"ok": "ok", "attention": "warning", "alerte": "warning", "critique": "critical"}


def _health_item(item):
    # health.py writes its measures in French, some already formatted: they are translated here, template by template
    numbers = item.get("nombres")
    return {
        "id": item.get("id", ""),
        "name": translate(item.get("nom", "")),
        "level": HEALTH_LEVELS.get(item.get("niveau"), item.get("niveau", "")),
        "value": translate(item.get("valeur", "")),
        "advice": translate(item.get("conseil", "")),
        # bytes used out of bytes, for the gauge of the page (the ceiling for the data folder); null when not measured
        "numbers": {"used": numbers["utilise"], "total": numbers["total"]} if numbers else None,
    }


def _loaded(entry):
    return {
        "id": entry.get("id", ""),
        "kind": entry.get("genre", ""),
        "engine": entry.get("moteur", ""),
        "name": entry.get("nom", ""),
        "vram": entry.get("vram"),
        "ram": entry.get("ram"),
        "size": entry.get("taille"),
        "detail": entry.get("detail", ""),
        "warning": entry.get("debordement", ""),
        "unloadable": bool(entry.get("dechargeable")),
        "closable": bool(entry.get("fermable")),
    }


def _resources():
    from .. import loaded_resources

    state = loaded_resources.state()
    ram, vram = state.get("ram") or {}, state.get("vram")
    return {
        "ram": {"total": ram.get("total"), "free": ram.get("libre"), "commit_free": ram.get("engagement_libre")},
        "vram": {
            "name": vram.get("nom", ""),
            "total": vram.get("total"),
            "used": vram.get("utilise"),
            "free": vram.get("libre"),
        }
        if isinstance(vram, dict)
        else None,
        "loaded": [_loaded(entry) for entry in state.get("charges") or []],
        "programs": [
            {
                "name": p.get("nom", ""),
                "label": p.get("libelle", ""),
                "count": p.get("nombre", 0),
                "bytes": p.get("octets", 0),
                "ai": bool(p.get("ia")),
            }
            for p in state.get("programmes") or []
        ],
    }


@route("GET", "/health", SESSION)
def health(request):
    """The state of this machine for the models (memory, graphics card, disk, each with a level, advice and, when
    measured, `numbers: {used, total}` in bytes), what is loaded, and the programs that occupy the most memory."""
    with concurrent.futures.ThreadPoolExecutor(
        max_workers=2
    ) as pool:  # each waits on programs (nvidia-smi, the list of processes): side by side
        state, resources = pool.submit(_m.health_state), pool.submit(_resources)
        state, resources = state.result(), resources.result()
    level = HEALTH_LEVELS.get(state.get("niveau"), state.get("niveau", ""))
    if level == "ok" and any(entry["warning"] for entry in resources["loaded"]):
        level = "warning"  # nothing is short, yet the answers are slow
    return {
        "level": level,
        "items": [_health_item(item) for item in state.get("items") or []],
        "resources": resources,
    }


@route("POST", "/health/unload", SESSION)
def health_unload(request):
    """{"id": "..."} (an entry of `loaded`): unloads it (a model of Ollama, the llama.cpp server, ComfyUI). Answers the
    resources."""
    from .. import loaded_resources

    if set(request.body) != {"id"} or not isinstance(request.body["id"], str) or not request.body["id"]:
        raise ApiError(400, "invalid_request", _t("Champs acceptés : {}.").format("id"))
    done = loaded_resources.unload(request.body["id"])
    return {"message": done.get("message", ""), "resources": _resources()}


@route("POST", "/health/free-graphics-memory", SESSION)
def health_free_graphics_memory(request):
    """Unloads every model Lutin keeps in memory (Ollama's, the llama.cpp server, and the ExLlamaV3, Colibri or LM
    Studio server it manages)."""
    if request.body:
        raise ApiError(400, "invalid_request", _t("Champs acceptés : {}.").format("-"))
    done = _m.free_vram(tout=True)
    return {"message": done.get("message", ""), "resources": _resources()}


@route("POST", "/health/self-test", SESSION)
def health_self_test(request):
    """Checks end to end that everything works: {"deep": true} also makes the real model answer (it loads it: up to a
    minute). Each check says its `kind`: `ok`, `failed`, or `info` (nothing is wrong but the person should know, as a work
    folder that git does not follow: it never makes the report fail). An `info` check may carry `git: {state, folder,
    refusal, platform}`: what the page needs to offer `POST /health/git-init` (`refusal` is empty when it may)."""
    if set(request.body) - {"deep"} or not isinstance(request.body.get("deep", False), bool):
        raise ApiError(400, "invalid_request", _t("Champs acceptés : {}.").format("deep"))
    done = _m.run_selftest(request.body.get("deep", False))
    return {
        "ok": bool(done["ok"]),
        "deep": bool(done["profond"]),
        "checks": [_check(r) for r in done["resultats"]],
    }


def _check(r):
    check = {
        "name": r["nom"],
        "ok": bool(r["ok"]),
        "kind": "info" if r.get("info") else "ok" if r["ok"] else "failed",
        "important": bool(r["important"]),
        "detail": r["detail"],
        "seconds": r["duree"],
    }
    if r.get("git"):
        check["git"] = r["git"]
    return check


@route("POST", "/health/git-init", CONFIGURATOR)
def health_git_init(request):
    """{"folder": "<the work folder>"}: `git init` in the current work folder, after the person confirmed it by name. The
    folder must be the current one (409 `not_current` otherwise), not the home folder, a drive or file-system root, nor
    Lutin's data folder (409 `refused`), git must be installed and the folder not already a repository (409). Nothing is
    committed and no file is touched. For whoever may configure Lutin (as `/git/commit`: it writes in the project).
    Answers `{folder}`; the page then runs the check again."""
    if set(request.body) != {"folder"} or not isinstance(request.body["folder"], str):
        raise ApiError(400, "invalid_request", _t("Champs acceptés : {}.").format("folder"))
    from .. import change_review

    try:
        folder = change_review.git_init(request.body["folder"])
    except ValueError as refused:
        raise ApiError(409, "git_init_refused", str(refused)) from None
    return {"folder": folder}


@route("GET", "/health/activity", SESSION)
def health_activity(request):
    """What the models and the tools did here (names, durations, counts; never the text of a message), and `recent`:
    the latest answers (up to 40, oldest first) as `{at, model, tokens, tokens_per_s, seconds}`."""
    from .. import observatory

    events = observatory.read(400)
    summary = observatory.summary(events)
    turns = [e for e in events if e["type"] == "tour"][:RECENT_TURNS][::-1]  # the latest ones, oldest first
    return {
        # the latest answers in order, for the speed curve: when, which model, how many tokens, how fast and how long
        "recent": [
            {
                "at": e.get("quand", ""),
                "model": str(e.get("modele", "")),
                "tokens": int(e.get("jetons") or 0),
                "tokens_per_s": e.get("tok_s"),
                "seconds": e.get("duree_s"),
            }
            for e in turns
        ],
        "models": [
            {
                "model": m.get("modele", ""),
                "machine": m.get("machine", ""),
                "turns": m.get("tours", 0),
                "tokens": m.get("jetons", 0),
                "tokens_per_s": m.get("tok_s"),
            }
            for m in summary.get("modeles") or []
        ],
        "tools": [
            {
                "tool": o.get("outil", ""),
                "calls": o.get("appels", 0),
                "failures": o.get("echecs", 0),
                "duration_ms": o.get("duree_ms", 0),
            }
            for o in summary.get("outils") or []
        ],
        "retries": summary.get("relances") or {},
        "routed": summary.get("routages") or 0,
    }


@route("DELETE", "/health/activity", CONFIGURATOR)
def clear_health_activity(request):
    """Erases the recorded activity of the models."""
    from .. import observatory

    observatory.clear()
    return {"cleared": True}


@route("GET", "/health/outbound", SESSION)
def health_outbound(request):
    """What left this machine: the searches sent to an outside service (when, which service, the request with what was
    removed from it, whether it worked)."""
    from .. import outbound

    return {
        "entries": [
            {
                "at": e.get("quand", ""),
                "service": e.get("service", ""),
                "request": e.get("requete", ""),
                "removed": list(e.get("retire") or []),
                "ok": bool(e.get("ok")),
            }
            for e in outbound.read(60)
        ]
    }


@route("DELETE", "/health/outbound", CONFIGURATOR)
def clear_health_outbound(request):
    """Erases the recorded outbound connections."""
    from .. import outbound

    outbound.clear()
    return {"cleared": True}
