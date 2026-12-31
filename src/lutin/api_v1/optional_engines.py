"""The optional engines for very large models (`lutin.optional_engines`, ADR 0060): what this machine allows, where the
person put them, the server Lutin starts and stops, and a GGUF converted into a separate file."""

from __future__ import annotations

from .. import optional_engines as _optional
from ..core_proxy import lazy_core as _m  # core imports this module back: see core_proxy
from ..i18n import t as _t
from .engine_tuning import _refused_during_tuning
from .routing import ApiError, CONFIGURATOR, SESSION, route


def _known(request, *fields):
    """The engine of the address, once the body holds these text fields and no other."""
    ident = request.params["id"]
    if ident not in _optional.KNOWN:
        raise ApiError(404, "not_found", _t("Ce moteur n'existe pas."))
    if set(request.body or {}) != set(fields) or not all(isinstance(request.body[name], str) for name in fields):
        raise ApiError(400, "invalid_request", _t("Champs acceptés : {}.").format(", ".join(fields) or "—"))
    return ident


def _do(action, *given):
    try:
        action(*given)
    except _optional.OptionalError as error:
        raise ApiError(409, "not_possible", str(error)) from None
    return _optional.view()


@route("GET", "/optional-engines", SESSION)
def optional_engines(request):
    """Strata, Basalt and Basalt-Ada: `possible` here or the `reason`, the `folder` of Basalt and its `packs`, whether it
    `converts` a GGUF, whether Lutin `started` it and why it
    `ended` by itself; what answers at their `address` (`server`: `loaded`, `percent`); the
    conversion (`task`)."""
    return _optional.view()


@route("PATCH", "/optional-engines/{id}", CONFIGURATOR)
def set_optional_engine(request):
    """{"folder": "D:/basalt"}: where the person put it ("" forgets it; nothing is removed). 409 when it is not there."""
    return _do(_optional.set_folder, _known(request, "folder"), request.body["folder"])


@route("POST", "/optional-engines/{id}/start", CONFIGURATOR)
def start_optional_engine(request):
    """{"pack": "name"}: start its server on this machine only, with this model, after freeing the graphics card. The
    model loads behind: `server.loaded` says when it is ready. 409 `busy` during an answer, a measure or a search: they
    use the card it empties."""
    from .. import engine_metrics as _metrics

    ident = _known(request, "pack")
    _refused_during_tuning()
    if _m.ACTIVE_TURNS or _metrics.STATE["en_cours"] or _m.BENCH["en_cours"]:
        raise ApiError(409, "busy", _t("Une réponse, une mesure ou une recherche est en cours : attends sa fin."))
    return _do(_optional.start, ident, request.body["pack"], _m.settings().get("num_ctx") or 0)


@route("POST", "/optional-engines/{id}/stop", CONFIGURATOR)
def stop_optional_engine(request):
    """Stop the server Lutin started. One the person started is left alone."""
    _known(request)
    return _do(_optional.stop)


@route("POST", "/optional-engines/{id}/conversion/plan", CONFIGURATOR)
def plan_optional_conversion(request):
    """{"gguf": path}: what the conversion would write and the room it needs (`bytes`, `free`, `fits`). Nothing is
    written."""
    ident = _known(request, "gguf")
    try:
        return _optional.plan(ident, request.body["gguf"])
    except _optional.OptionalError as error:
        raise ApiError(409, "not_possible", str(error)) from None


@route("POST", "/optional-engines/{id}/conversion", CONFIGURATOR)
def start_optional_conversion(request):
    """{"gguf": path}: convert it into a separate file; the GGUF is never changed. `task` says where it is."""
    return _do(_optional.convert, _known(request, "gguf"), request.body["gguf"])


@route("DELETE", "/optional-engines/{id}/conversion", CONFIGURATOR)
def stop_optional_conversion(request):
    """Stop the conversion: what it wrote is removed."""
    _known(request)
    return _do(_optional.cancel)
