"""The engines: their state, the actions on them and their tasks, the activity bar, and the models of any engine in the
same way (ADR 0020)."""

from __future__ import annotations

import concurrent.futures
import time
import urllib.parse

from ..core_proxy import lazy_core as _m  # core imports this module back: see core_proxy
from .. import engine_updates as _engine_updates
from .. import engines as _engines
from .. import fit_assistant as _fit_assistant
from .. import model_fit as _model_fit
from .. import model_sources as _model_sources
from .. import offline as _offline
from .. import operations as _operations
from ..i18n import t as _t
from .routing import ApiError, CONFIGURATOR, SESSION, route


# -------------------------------------------------------------------------------------------------- models of an engine
# The models of any engine in the same way (ADR 0020, stage 2): what is installed, what this machine would run well, a
# search in the source of the engine, the precisions of one model, a download, a removal. One shape for an entry
# (lutin.model_sources), whatever the engine: `{id, name, revision, size_gb, approximate, fit, installed, in_use,
# summary, download: {possible, reason}, has_variants, incomplete, removable}`. They answer 409 `not_chosen` for an
# engine that is not the one in use.
def _source(request):
    engine = _known_engine(request.params["id"])
    return engine, _model_sources.source_of(engine)


def _unreachable(error):
    """A source that does not answer, in words a person understands."""
    return _t("Pas de connexion à Internet, ou le site ne répond pas ({}).").format(error)


def _sourced(action):
    """Runs an operation of a source: not the engine in use -> 409, a catalogue that cannot be read or an engine that
    refuses -> 502 / 400."""
    try:
        return action()
    except _model_sources.NotChosen as refused:
        raise ApiError(409, "not_chosen", str(refused)) from None
    except _offline.OfflineError:
        raise
    except OSError as failed:
        raise ApiError(502, "unreachable", _unreachable(failed)) from None


def _source_list(action):
    """A list read from the source: a catalogue that cannot be read (a ValueError with its message) -> 502, never a
    crash of the route."""
    try:
        return _sourced(action)
    except ValueError as failed:
        raise ApiError(502, "unreachable", str(failed)) from None


@route("GET", "/engines/{id}/models", SESSION)
def engine_models(request):
    """The models installed with this engine: `{"engine", "models": [entry]}`. With llama.cpp an entry also has
    `in_place`, `missing`, `adapters` [{name, strength, missing}] and `draft` (see `lutin.model_sources`)."""
    engine, source = _source(request)
    return {"engine": engine.id, "models": _source_list(source.installed)}


@route("GET", "/engines/{id}/models/recommended", SESSION)
def engine_models_recommended(request):
    """What this machine runs well with this engine, the largest first, at most five, each with the precision to take
    and its exact size. Can be empty
    (nothing fits, or the engine manages its models itself). `detecting`: the machine is not measured yet, the list
    comes a few seconds later. `outside`: this llama.cpp was started by someone else and reached by its address, Lutin can
    put no model there. `?uncensored=1`: only models whose refusals were removed (never offered otherwise).
    Before, that case was an empty list the page took for « nothing fits » (maintainer, ExLlamaV3, 2026-11-22)."""
    engine, source = _source(request)
    uncensored = request.query.get("uncensored") == "1"
    models = _source_list(
        lambda: source.recommended(uncensored)
    )  # not the engine in use (409) and a catalogue that cannot be read (502) are said first
    detecting = (
        not models and _model_fit.ready_profile() is None
    )  # the machine is being measured (the first visit starts it): the page asks again
    outside = engine.id == _engines.LLAMACPP and engine.is_external()
    return {"engine": engine.id, "models": models, "detecting": detecting, "outside": outside}


@route("GET", "/engines/{id}/models/search", SESSION)
def engine_models_search(request):
    """`?q=&page=1&order=recent|popular&community=1&capability=tools|vision|thinking&uncensored=1`: the models of the source of this
    engine (the catalogue of Lutin, then the library of the engine: ollama.com,
    Hugging Face), each judged for this machine; `more` when another page follows. Without `q`, what the source offers
    first. `order` and `community` (all the
    authors, not only the official ones) are read by the servers Lutin manages (ExLlamaV3, LM Studio); `capability` by
    Ollama (its catalogue and ollama.com); `uncensored` (only the models whose refusals were removed) by all of them."""
    engine, source = _source(request)
    query = request.query
    try:
        page = max(1, int(query.get("page", "1")))
    except ValueError:
        raise ApiError(
            400, "invalid_request", _t("Valeur invalide pour « {} » (attendu : {}).").format("page", "1, 2…")
        ) from None
    order = query.get("order", "recent")
    if order not in _model_sources.ORDERS:
        raise ApiError(
            400,
            "invalid_request",
            _t("Valeur invalide pour « {} » (attendu : {}).").format("order", ", ".join(_model_sources.ORDERS)),
        )
    capability = query.get("capability", "")
    if capability and capability not in _model_sources.CAPABILITIES:
        raise ApiError(
            400,
            "invalid_request",
            _t("Valeur invalide pour « {} » (attendu : {}).").format(
                "capability", ", ".join(_model_sources.CAPABILITIES)
            ),
        )
    community, uncensored = query.get("community") == "1", query.get("uncensored") == "1"
    found = _source_list(
        lambda: source.search(query.get("q", "")[:100], page, order, community, capability, uncensored)
    )
    return {"engine": engine.id, "models": found["models"], "more": found["more"]}


@route("GET", "/engines/{id}/models/variants", SESSION)
def engine_models_variants(request):
    """`?ref=`: the precisions of one model (quantisations, files), each as an entry with its `revision`, size and
    `fit`. 400 for a model that has none to choose."""
    engine, source = _source(request)
    ref = request.query.get("ref", "")[:160]
    if not ref:
        raise ApiError(400, "invalid_request", _t("Champs acceptés : {}.").format("ref"))
    _offline.require_online(
        _t("lire les précisions d'un modèle")
    )  # they come from ollama.com or Hugging Face, whatever the engine
    try:
        found = _sourced(lambda: source.variants(ref))
    except ValueError as invalid:
        raise ApiError(400, "invalid_request", str(invalid)) from None
    return {"engine": engine.id, "ref": ref, "variants": found}


def _figure(request, name, most):
    """A positive whole number of the query, 0 when it is absent."""
    text = request.query.get(name, "").strip()
    if not text:
        return 0
    if not text.isascii() or not text.isdigit() or int(text[:20]) > most:
        raise ApiError(400, "invalid_request", _t("Valeur invalide pour « {} » (attendu : {}).").format(name, "0…"))
    return int(text)


@route("GET", "/engines/{id}/models/plan", SESSION)
def engine_models_plan(request):
    """Where one model would go on this machine and how fast it would answer (`lutin.placement`, ADR 0056), before any
    download: `?ref=&revision=&size=` (bytes, from the list), `&installed=1` for a model that is here, `&context=` the
    length of conversation wanted, `&insist=1` to try a model predicted too slow, `&exact=1` to read the header of the
    remote file (its first megabytes, 409 `offline` when Lutin is offline).

    `{"detected": false}` while the machine is measured, else `{"detected": true, "engine", "model", "plan", "machine",
    "use"}`: every size in bytes, the notes of the plan with their sentence (`text`) and their `ways` out."""
    engine, _source_of_models = _source(request)
    ref = request.query.get("ref", "").strip()[:160]
    if not ref:
        raise ApiError(400, "invalid_request", _t("Champs acceptés : {}.").format("ref, revision, size, context"))
    flags = {name: request.query.get(name, "") == "1" for name in ("installed", "exact", "insist")}
    try:
        found = _sourced(
            lambda: _fit_assistant.full_plan(
                engine,
                ref,
                request.query.get("revision", "").strip()[:200],
                size=_figure(request, "size", 1 << 50),
                context=_figure(request, "context", 1 << 24),
                **flags,
            )
        )
    except ValueError as invalid:
        raise ApiError(400, "invalid_request", str(invalid)) from None
    return {"detected": False} if found is None else dict(found, detected=True, engine=engine.id)


@route("POST", "/engines/{id}/models/check", SESSION)
def engine_models_check(request):
    """`{"scope": "updates" | "new"}`: the newer versions of what ExLlamaV3 downloaded, or new models that fit this
    machine (at most 8), asked now: `{"engine",
    "models": [entry], "errors"}`. For the servers Lutin manages; Ollama and llama.cpp keep their models current with
    the proposals (`POST /models/check`): 400
    `action_impossible`. 400 `invalid_request` for another scope, or « updates » on a server that cannot say them."""
    engine, source = _source(request)
    scope = str(request.body.get("scope") or "")
    try:
        found = _sourced(lambda: source.check(scope))
    except LookupError:
        raise ApiError(
            400, "invalid_request", _t("Valeur invalide pour « {} » (attendu : {}).").format("scope", "updates, new")
        ) from None
    except _model_sources.Unsupported as refused:
        raise ApiError(400, "action_impossible", str(refused)) from None
    except ValueError as failed:
        raise ApiError(502, "unreachable", str(failed)) from None
    return {"engine": engine.id, "models": found["models"], "errors": found["errors"]}


@route("POST", "/engines/{id}/models/downloads", CONFIGURATOR)
def engine_models_download(request):
    """`{"ref", "revision"?, "confirm": true}`: downloads a model as a task of the engine in use (`GET /engines` follows
    it, and so does the bar at the top). Answers 202.
    `confirm` is always needed: several gigabytes."""
    body = request.body
    if set(body) - {"ref", "revision", "confirm"} or not isinstance(body.get("ref"), str) or not body["ref"].strip():
        raise ApiError(400, "invalid_request", _t("Champs acceptés : {}.").format("ref, revision, confirm"))
    if body.get("confirm") is not True:
        raise ApiError(
            400, "confirmation_required", _t("Ce téléchargement peut peser plusieurs Go : confirme pour le lancer.")
        )
    engine, source = _source(request)
    _offline.require_online(_t("télécharger un modèle"))
    try:
        _sourced(lambda: source.download(body["ref"].strip()[:160], str(body.get("revision") or "").strip()[:200]))
    except ValueError as invalid:
        raise ApiError(400, "action_impossible", str(invalid)) from None
    return 202, {"started": True, "engine": engine.id}


@route("DELETE", "/engines/{id}/models/{name}", CONFIGURATOR)
def engine_models_remove(request):
    """Removes an installed model of the engine in use. The model in use may be removed: the answer says which one Lutin
    switched to (`current`)."""
    engine, source = _source(request)
    # a file used where another tool put it only leaves the list: the page must not say that it was deleted
    in_place = engine.id == "llamacpp" and request.params["name"] in engine.added()
    try:
        with _operations.track(
            "model", "{} ({})".format(request.params["name"], engine.name), "forget" if in_place else "remove"
        ):  # seen by the activity bar of every screen
            _sourced(lambda: source.remove(request.params["name"]))
    except ValueError as invalid:
        raise ApiError(400, "invalid_request", str(invalid)) from None
    return {"deleted": True, "engine": engine.id, "current": str(_m.settings().get("modele") or "")}


# -------------------------------------------------------------------------------------------------------------- engines
# The engines (Ollama, llama.cpp, servers compatible with OpenAI…) and what can be done with each: the state, the
# actions that are possible (or why not), the task that runs. It is the machinery of the present page (lutin.engines:
# `actions()`, `lancer_tache`, `annuler_tache`), under English names. An action that changes the machine is not started
# without `{"confirm": true}`: a client must have shown what it does (the reason given by `actions`) and had it
# accepted.
ENGINE_ACTIONS = {
    "install": "installer",
    "uninstall": "desinstaller",
    "reinstall": "reinstaller",
    "start": "demarrer",
    "stop": "arreter",
    "update": "mettre_a_jour",
}
NEEDS_CONFIRMATION = ("install", "uninstall", "reinstall", "update")
NEEDS_NETWORK = ("install", "reinstall", "update")
ENGINE_TASK_STATES = {"en cours": "running", "termine": "done", "erreur": "failed"}


def _task(engine_id):
    task = _engines.task(engine_id)
    if not task:
        return None
    return {
        "action": next(
            (name for name, stored in ENGINE_ACTIONS.items() if stored == task.get("action")), task.get("action", "")
        ),
        "state": ENGINE_TASK_STATES.get(task.get("statut"), task.get("statut", "")),
        "text": task.get("texte") or task.get("dernier", ""),
        "done": int(task.get("fait") or 0),
        "total": int(task.get("total") or 0),
        "error": task.get("erreur", ""),
        "result": task.get("resultat", ""),
    }


def _settled(future, default):
    try:
        return future.result()
    except Exception:  # noqa: BLE001  (an engine that cannot be read is shown as stopped, it must not hide the others)
        return default


def _engine_view(engine, current, state, models, possible, updates=None):
    """`update` is what the daily check of engine_updates knows (null until it ran): an engine known to be up to date is
    not offered an update."""
    sheet = engine.view(engine.id == current)
    actions = {
        name: {
            "possible": bool((possible.get(stored) or {}).get("possible")),
            "reason": (possible.get(stored) or {}).get("raison", ""),
        }
        for name, stored in ENGINE_ACTIONS.items()
    }
    known = (updates or {}).get(engine.id)
    runs, why = engine.compatibility()
    if known and not known.get("disponible") and actions["update"]["possible"]:
        actions["update"] = {
            "possible": False,
            "reason": _t("À jour : {} est la dernière version connue (Réinstaller la remet si besoin).").format(
                known.get("actuelle") or known.get("derniere")
            ),
        }
    return {
        "id": engine.id,
        "name": engine.name,
        "kind": engine.kind,
        "manages_models": bool(engine.manages_models),
        "current": engine.id == current,
        "description": sheet["description"],
        "strengths": sheet["points_forts"],
        "weaknesses": sheet["points_faibles"],
        "installed": bool(state.get("installe")),
        "running": bool(state.get("actif")),
        "version": state.get("version", ""),
        "detail": state.get("detail", ""),
        "models_count": len(models.get("installes") or []),
        "runs_here": {"possible": bool(runs), "reason": "" if runs else str(why)},
        "actions": actions,
        "update": {
            "current": known.get("actuelle", ""),
            "latest": known.get("derniere", ""),
            "available": bool(known.get("disponible")),
        }
        if known
        else None,
        "task": _task(engine.id),
    }


@route("GET", "/engines", SESSION)
def engines(request):
    """Every engine with its state, the actions it allows and its running task: one card per program (ADR 0020), each
    with the same fields. `runs_here` says
    whether it can run on this machine and, when not, why. The engines are read at the same time: one that does not
    answer must not make the others wait."""
    current = _m.current_engine().id
    _engine_updates.in_background(
        bool(_m.read_config().get("verifier_maj", True)) and not _offline.is_active()
    )  # once a day at most, never waited for
    updates = _engine_updates.state()
    listed = [engine for engine in _engines.entries() if not engine.online]  # those have `/online/providers`
    unknown = ({"installe": False, "actif": False, "version": "", "detail": ""}, {"installes": []}, {})
    # Three questions per engine, each of which waits 2 s when the engine does not answer: all asked at the same time,
    # so the whole list costs one wait and not three per engine.
    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, min(24, 3 * len(listed)))) as pool:
        asked = [
            (engine, pool.submit(engine.status), pool.submit(engine.models), pool.submit(engine.actions))
            for engine in listed
        ]
        views = [
            _engine_view(
                engine, current, _settled(a, unknown[0]), _settled(b, unknown[1]), _settled(c, unknown[2]), updates
            )
            for engine, a, b, c in asked
        ]
    return {"current": current, "engines": views}


ACTIVITY_SKIPPED_ACTIONS = ("arreter",)  # stopping a server is over before anyone could read it


def _item(ident, kind, name, action, state, text="", done=0, total=0, finished_at=0, target="", stop=""):
    """One line of GET /activity. `target` is the model as the person asked for it (its card shows the progress), `stop`
    the address a DELETE is sent to in order to stop it, empty when it cannot be stopped."""
    running = state == "running"
    return {
        "id": ident,
        "kind": kind,
        "name": name,
        "action": action,
        "state": state,
        "text": str(text or ""),
        "done": int(done or 0) if running else 0,
        "total": int(total or 0) if running else 0,
        "finished_at": int(finished_at or 0),
        "target": target,
        "stop": stop if running else "",
    }


def _activity_items():
    """What Lutin is downloading or installing right now, whatever started it, in one shape: `{id, kind, name, action,
    state, text, done, total, finished_at, target, stop}` (`state`: `running`,
    `done` or `failed`; `text` is the last line of progress, or the result, or the error). Engine tasks (install,
    download of a model by the engine, start) and the downloads of Ollama
    are read where they are kept; one that ended is kept a moment (`engines.END_RESULT_S`, `END_ERROR_S`) so that
    nothing disappears without saying how it ended."""
    items = []
    for source in (
        _engine_items,
        _pull_items,
        _comfyui_items,
        _copy_items,
        _update_items,
        # what one request does, from any screen
        lambda: [dict(one, target="", stop="") for one in _operations.items()],
    ):
        try:
            items.extend(source())
        except Exception as error:  # noqa: BLE001 - one source that fails must not hide the downloads of the others
            _m.log_event(f"Barre d'activité : une source n'a pas pu être lue ({error!r})")
    return items


def _engine_items():
    items = []
    names = {engine.id: engine.name for engine in _engines.entries()}
    ended = {end["id"]: end for end in _engines.recent_ends()}
    for identifier, task in _engines.all_tasks().items():
        if identifier not in names or task.get("action") in ACTIVITY_SKIPPED_ACTIONS:
            continue
        raw = str(task.get("action", ""))
        verb, _, target = raw.partition(
            ":"
        )  # « telecharger:owner/model@4.0bpw », « preparer:name »: an action on one model of the engine
        action = next(
            (name for name, stored in ENGINE_ACTIONS.items() if stored == raw),
            "download" if verb == "telecharger" else {"preparer": "prepare", "copier": "copy_model"}.get(verb, raw),
        )
        name = names[identifier]
        if target:
            repo, _, revision = target.partition("@")
            # llama.cpp takes one file of a repository: its name says more than the name of the repository
            shown = revision.rpartition("/")[2] if revision.lower().endswith(".gguf") else repo
            name = f"{shown} ({name})"
        ident = "engine:" + identifier
        if task.get("statut") == "en cours":
            text = task.get("texte") or task.get("dernier", "")
            stop = "/engines/" + identifier + "/task"
            items.append(
                _item(
                    ident,
                    "engine",
                    name,
                    action,
                    "running",
                    text,
                    task.get("fait"),
                    task.get("total"),
                    target=target,
                    stop=stop,
                )
            )
        elif identifier in ended:
            end = ended[identifier]
            state = "failed" if end["statut"] == "erreur" else "done"
            items.append(
                _item(ident, "engine", name, action, state, end["texte"], finished_at=end["fin"], target=target)
            )
    return items


def _pull_items():
    items, now = [], time.time()
    for name, stored in sorted(_m.PULLS.items()):
        ident, status, text = "model:" + name, stored.get("statut"), stored.get("texte")
        if status == "en cours":
            stop = "/models/downloads/" + urllib.parse.quote(name, safe="")
            items.append(
                _item(
                    ident,
                    "model",
                    name,
                    "download",
                    "running",
                    text,
                    stored.get("fait"),
                    stored.get("total"),
                    target=name,
                    stop=stop,
                )
            )
        elif status == "erreur":
            items.append(_item(ident, "model", name, "download", "failed", text, target=name))
        elif status == "termine" and now - (stored.get("fin") or 0) < _engines.END_RESULT_S:
            items.append(_item(ident, "model", name, "download", "done", finished_at=stored["fin"], target=name))
    return items


# The long background tasks of the programs Lutin drives besides the engines. Running ones are listed; a failure stays
# until it is closed (as for the downloads of Ollama); one that ended well says so for a moment when it knows when.
def _comfyui_items():
    """A model downloaded into ComfyUI."""
    from .. import addons_comfyui as _comfyui

    items = []
    download = _comfyui.DOWNLOAD
    name = "{} (ComfyUI)".format(download["nom"])
    if download["etat"] == "en cours":
        items.append(
            _item("comfyui:download", "comfyui", name, "download", "running", "", download["fait"], download["total"])
        )
    elif download["etat"] == "erreur":
        items.append(_item("comfyui:download", "comfyui", name, "download", "failed", download["erreur"]))
    elif download["etat"] == "fini" and time.time() - (download.get("fin") or 0) < _engines.END_RESULT_S:
        items.append(_item("comfyui:download", "comfyui", name, "download", "done", finished_at=download["fin"]))
    return items


def _copy_items():
    """The copy of the models of Ollama to another folder."""
    from .. import locations as _locations

    items = []
    copy = _locations.COPY
    if copy["etat"] in ("en cours", "erreur"):
        running = copy["etat"] == "en cours"
        items.append(
            _item(
                "copy:models",
                "copy",
                _t("modèles d'Ollama"),
                "copy",
                "running" if running else "failed",
                copy.get("fichier") if running else copy["erreur"],
                copy["fait"],
                copy["total"],
            )
        )
    return items


def _update_items():
    """The update of Lutin itself."""
    from .. import access as _access

    items = []
    update = _access.UPDATE
    state = {"en cours": "running", "erreur": "failed", "redemarrage": "running"}.get(update["etat"])
    if state:
        items.append(_item("lutin:update", "lutin", "Lutin", "update", state, (update["lignes"] or [""])[-1]))
    return items


@route("GET", "/in-progress", SESSION)
def in_progress(request):
    """`{"items": [...]}`: the bar at the top of every screen. One call answers for every engine, model and
    installation, so that a download is seen wherever the person is. The page reads `/in-progress`: EasyPrivacy, on by
    default in several blockers, cuts any address that ends with `/api/v1/activity` (`tools/blocking_lists.py`)."""
    return {"items": _activity_items()}


@route("GET", "/activity", SESSION)
def activity(request):
    """The first name of `GET /in-progress`, kept for the programs that read it."""
    return in_progress(request)


def _known_engine(identifier):
    engine = _engines.ENGINES.get(identifier)
    if engine is None:
        raise ApiError(404, "not_found", _t("Moteur inconnu."))
    return engine


@route("POST", "/engines/{id}/actions/{action}", CONFIGURATOR)
def engine_action(request):
    """Starts an action in the background: `install`, `uninstall`, `reinstall`, `start`, `stop` or `update`. Answers 202
    with the task; `GET /engines` follows it.
    What changes the machine (all but start and stop) needs `{"confirm": true}`; what needs the network is refused in
    strict offline mode (409 `offline`); one task at a time per engine (409 `task_running`)."""
    engine, name = _known_engine(request.params["id"]), request.params["action"]
    if name not in ENGINE_ACTIONS:
        raise ApiError(
            400,
            "invalid_request",
            _t("Valeur invalide pour « {} » (attendu : {}).").format("action", ", ".join(ENGINE_ACTIONS)),
        )
    if set(request.body) - {"confirm"} or not isinstance(request.body.get("confirm", False), bool):
        raise ApiError(400, "invalid_request", _t("Champs acceptés : {}.").format("confirm"))
    possible = engine.actions().get(ENGINE_ACTIONS[name]) or {}
    if not possible.get("possible"):
        raise ApiError(
            400, "action_impossible", possible.get("raison") or _t("Cette action n'est pas possible avec ce moteur.")
        )
    if name in NEEDS_CONFIRMATION and not request.body.get("confirm"):
        raise ApiError(
            400,
            "confirmation_required",
            possible.get("raison") or _t("Cette action modifie cette machine : elle demande une confirmation."),
        )
    if name in NEEDS_NETWORK and _offline.is_active():
        raise ApiError(
            409,
            "offline",
            _t("Mode hors ligne strict : impossible de {}. Désactive-le pour continuer (lutin offline off).").format(
                name
            ),
        )
    try:
        _engines.launch_task(engine, ENGINE_ACTIONS[name])
    except ValueError as busy:
        raise ApiError(409, "task_running", str(busy)) from None
    return 202, _task(engine.id)


@route("DELETE", "/engines/{id}/task", CONFIGURATOR)
def cancel_engine_task(request):
    """Asks the running task of this engine to stop; what was already downloaded is kept. `cancelled` says whether
    something was running."""
    return {"cancelled": bool(_engines.cancel_task(_known_engine(request.params["id"]).id))}
