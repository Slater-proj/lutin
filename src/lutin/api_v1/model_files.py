"""What a person adds to the models of llama.cpp from this machine: a model file another tool downloaded, the LoRA adapters
of a model, and the small model that guesses its next words. `lutin.llamacpp_engine.local_files` and `lutin.llamacpp_sweep`
do the work. Whatever takes or gives a path of this machine is for the configurator."""

from __future__ import annotations

import math

from .. import engines as _engines
from .. import llamacpp_sweep as _sweep
from .. import llamacpp_tuning as _tuning
from .. import model_sources as _model_sources
from ..core_proxy import lazy_core as _m  # core imports this module back: see core_proxy
from ..i18n import t as _t
from .engine_control import _known_engine
from .engine_tuning import _refused_during_tuning, draft_words
from .routing import CONFIGURATOR, SESSION, ApiError, route

MOST_FILES = 60


def _expected(shape):
    return ApiError(400, "invalid_request", _t("Attendu : {}.").format(shape))


def _asked(action):
    """The answer of the engine, its refusal as a 400 that says why."""
    try:
        return action()
    except (ValueError, OSError) as refused:  # EngineError is a ValueError
        raise ApiError(400, "invalid_request", str(refused)) from None


def _free():
    """409 when a change would stop the server under an answer or a measure."""
    _refused_during_tuning()
    if _m.ACTIVE_TURNS:
        raise ApiError(409, "busy", _t("Une réponse, une mesure ou une recherche est en cours : attends sa fin."))


def _file_view(seen):
    return {
        "path": seen["chemin"],
        "name": seen["nom"],
        "size_bytes": seen["taille"],
        "quantization": seen["precision"],
        "architecture": seen["architecture"],
        "parts": seen["fichiers"],
        "projector": seen["projecteur"],
        "fit": _model_sources.fit_view(seen["adequation"]),
        "problem": seen["probleme"],
        "listed_as": seen["deja"],
    }


@route("POST", "/engines/llamacpp/files/check", CONFIGURATOR)
def model_files_check(request):
    """`{"path": "D:/models/x.gguf"}`, a file or a folder of this machine: what llama.cpp could use there. Only the headers
    of `.gguf` files are read, nothing is kept. `{"folder", "more" (not everything was read), "network" (a disk of another
    machine), "files": [{path, name, size_bytes, quantization, architecture, parts, projector, fit, problem, listed_as}]}`.
    400 for a path that is not a whole path of this machine, or another kind of file."""
    if set(request.body) != {"path"} or not isinstance(request.body["path"], str):
        raise _expected('{"path": "…"}')
    engine = _known_engine("llamacpp")
    seen = _asked(lambda: engine.inspect(request.body["path"]))
    return {
        **{key: bool(seen[key]) for key in ("folder", "more", "network")},
        "files": [*map(_file_view, seen["files"])],
    }


@route("POST", "/engines/llamacpp/files", CONFIGURATOR)
def model_files_add(request):
    """`{"paths": [...]}` adds these models to the list of llama.cpp and uses the files where they are: `{"added": [names]}`.
    With `"copy": true` they are copied to its models folder in the background (202, followed by `GET /activity`). Each is
    checked as by `POST …/files/check` first; one that cannot be used refuses them all (400)."""
    body, copy = request.body, request.body.get("copy", False)
    paths = body.get("paths")
    if (
        set(body) - {"paths", "copy"}
        or not isinstance(copy, bool)
        or not isinstance(paths, list)
        or not 1 <= len(paths) <= MOST_FILES
        or not all(isinstance(path, str) for path in paths)
    ):
        raise _expected('{"paths": ["…"], "copy": false}')
    engine = _known_engine("llamacpp")
    if not copy:
        return {"added": _asked(lambda: engine.add_files(paths)), "copying": False}
    found = _asked(lambda: engine.check_copy(paths))
    name = found[0].stem if len(found) == 1 else _t("{} modèles").format(len(found))
    _asked(
        lambda: _engines.launch_task(
            engine, "copier:" + name[:120], lambda _action, progress: engine.copy_files(found, progress)
        )
    )
    return 202, {"added": [], "copying": True}


def _model_asked(engine, name):
    """The name of an installed model of llama.cpp, 404 otherwise."""
    if not isinstance(name, str) or name not in engine.models()["installes"]:
        raise ApiError(404, "not_found", _t("Ce modèle n'est pas installé."))
    return name


def _adapters_view(engine, model):
    return {
        "model": model,
        "possible": not engine.is_external() and engine.option_available("--lora"),
        "adapters": [
            {
                "path": str(item["fichier"]),
                "name": item["fichier"].stem,
                "strength": item["force"],
                "missing": not item["present"],
            }
            for item in engine.adapters(model)
        ],
    }


@route("GET", "/engines/llamacpp/adapters", CONFIGURATOR)
def model_adapters(request):
    """`?model=`: the LoRA adapters of this model, in the order they are applied: `{"model", "possible" (this version of
    llama.cpp takes some), "adapters": [{path, name, strength, missing}]}`."""
    engine = _known_engine("llamacpp")
    return _adapters_view(engine, _model_asked(engine, request.query.get("model", "")))


@route("PUT", "/engines/llamacpp/adapters", CONFIGURATOR)
def set_model_adapters(request):
    """`{"model", "adapters": [{"path", "strength"}]}`: the whole list, an empty one takes them away (their files stay).
    Each must be a LoRA in a `.gguf` file, made for this model (400 with the reason); a strength goes from 0.05 to 2, 1 being
    what its author meant. Answers as the GET. 409 `busy` during an answer or a measure."""
    body, given = request.body, request.body.get("adapters")

    def number(value):
        return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)

    if (
        set(body) != {"model", "adapters"}
        or not isinstance(given, list)
        or not all(
            isinstance(one, dict)
            and set(one) == {"path", "strength"}
            and isinstance(one["path"], str)
            and number(one["strength"])
            for one in given
        )
    ):
        raise _expected('{"model": "…", "adapters": [{"path": "…", "strength": 1}]}')
    engine = _known_engine("llamacpp")
    model = _model_asked(engine, body["model"])
    _free()
    _asked(lambda: engine.set_adapters(model, given))
    return _adapters_view(engine, model)


def _drafts_view(engine, model):
    reason = _asked(lambda: _sweep.no_draft(engine, model))
    kept = {} if engine.is_external() else _sweep.clean(_sweep.options_kept(engine).get(model))
    sizes = engine.models()["tailles"]
    return {
        "model": model,
        "draft": kept.get("brouillon", ""),
        "words": kept.get("brouillon_max"),
        "in_use": bool(kept.get("brouillon")) and not reason and _sweep.in_use(engine, model),
        "reason": reason,
        "possible": []
        if reason
        else [{"name": name, "size_bytes": sizes[name]} for name in _sweep.drafts(engine, model)],
    }


@route("GET", "/engines/llamacpp/drafts", SESSION)
def model_drafts(request):
    """`?model=`: the small installed models that can guess the next words of this one (the same words, at most half its
    size), the lightest first: `{"model", "draft" (the one kept, or ""), "words", "in_use", "reason" (why none can be used
    here), "possible": [{name, size_bytes}]}`."""
    engine = _known_engine("llamacpp")
    return _drafts_view(engine, _model_asked(engine, request.query.get("model", "")))


@route("PUT", "/engines/llamacpp/drafts", CONFIGURATOR)
def set_model_draft(request):
    """`{"model", "draft": "small model", "words"?}` keeps this draft model without measuring it, `"draft": ""` takes it
    away. `POST /engines/llamacpp/sweep` with `draft` measures it first. 400 when it does not suit, 409 `busy` during an
    answer or a measure."""
    body = request.body
    if not {"model", "draft"} <= set(body) <= {"model", "draft", "words"} or not isinstance(body["draft"], str):
        raise _expected('{"model": "…", "draft": "…"}')
    words = draft_words(body.get("words"))
    engine = _known_engine("llamacpp")
    model = _model_asked(engine, body["model"])
    _free()
    try:
        _sweep.set_draft(engine, model, body["draft"], words)
    except (_tuning.TuningError, ValueError) as refused:
        raise ApiError(400, "invalid_request", str(refused)) from None
    return _drafts_view(engine, model)
