"""/api/v1/openai-endpoint: the switch and the tokens of the OpenAI-compatible endpoint (V2 API-006, ADR 0035).

The endpoint itself (`/v1/chat/completions`, `/v1/models`) is answered by `lutin.server.openai_api`, outside `/api/v1`
because the programs that call it expect that address. What is here is how it is managed: read by a session, changed by
the configurator only (it opens a door to the models, with its own credentials).
"""

from __future__ import annotations

from .. import openai_endpoint as _endpoint
from ..core_proxy import lazy_core as _m  # core imports this module back: see core_proxy
from ..i18n import t as _t
from .routing import CONFIGURATOR, SESSION, ApiError, route


def _base_url(request):
    """The address a program is given: this Lutin's own address, with the host the request came with."""
    handler = request.handler
    host = handler.headers.get("Host") or "127.0.0.1"
    public = str(_m.SECURITY.url_publique or "")
    if public.startswith("https://") and _m.SECURITY.niveau == "proxy":
        return public.rstrip("/") + "/v1"
    return "http://" + host + "/v1"


def _view(request):
    return {
        "enabled": _m.API_TOKENS.enabled,
        "base_url": _base_url(request),
        "routes": [{"method": "POST", "path": "/v1/chat/completions"}, {"method": "GET", "path": "/v1/models"}],
        "can_configure": bool(request.handler._configurator()),
        "limits": {
            "tokens": _endpoint.MAX_TOKENS,
            "days": {"default": _endpoint.DEFAULT_DAYS, "max": _endpoint.MAX_DAYS},
            "messages": _endpoint.MAX_MESSAGES,
            "answer_tokens": _endpoint.MAX_ANSWER_TOKENS,
        },
    }


@route("GET", "/openai-endpoint", SESSION)
def endpoint_state(request):
    """{enabled, base_url, routes, can_configure, limits}: off by default; the tokens are listed apart."""
    return _view(request)


@route("PATCH", "/openai-endpoint", CONFIGURATOR)
def endpoint_switch(request):
    """`{"enabled": true, "understood": true}` turns the endpoint on, `{"enabled": false}` off. Turning it on asks to have
    understood that any program holding a token can use the models of this machine."""
    enabled = request.body.get("enabled")
    if not isinstance(enabled, bool):
        raise ApiError(400, "invalid_request", _t("« enabled » vaut true ou false."))
    if enabled and request.body.get("understood") is not True:
        raise ApiError(
            400,
            "confirmation_required",
            _t(
                "Un programme qui a un jeton peut faire répondre les modèles de cette machine, sans passer par ta page. Confirme que tu l'as compris (« understood »: true)."
            ),
        )
    _m.API_TOKENS.set_enabled(enabled)
    _m.log_event("Point d'accès compatible OpenAI : " + ("activé" if enabled else "désactivé"))
    return _view(request)


@route("GET", "/openai-endpoint/tokens", CONFIGURATOR)
def tokens_list(request):
    """{"tokens": [{id, name, created, expires, last_used, expired}]}, newest first. Never a secret."""
    return {"tokens": _m.API_TOKENS.listing()}


@route("POST", "/openai-endpoint/tokens", CONFIGURATOR)
def tokens_create(request):
    """`{"name": "...", "days": 30}` makes a token: 201 with the token and its `secret`, shown this once (only a fingerprint is
    kept). 400 for a missing name or a duration outside 1 to 365 days; 409 `conflict` when 20 tokens are there."""
    name = request.body.get("name")
    days = request.body.get("days", _endpoint.DEFAULT_DAYS)
    if not isinstance(name, str):
        raise ApiError(400, "invalid_request", _t("Donne un nom au jeton (le programme qui l'utilisera)."))
    if len(_m.API_TOKENS.listing()) >= _endpoint.MAX_TOKENS:
        raise ApiError(
            409,
            "conflict",
            _t("Il y a déjà {} jetons : révoque-en un avant d'en faire un autre.").format(_endpoint.MAX_TOKENS),
        )
    secret, view = _m.API_TOKENS.create(name, days)  # a ValueError is answered 400 by the dispatcher
    _m.log_event(
        "Point d'accès compatible OpenAI : jeton « {} » créé (expire dans {} jours)".format(view["name"], days)
    )
    return 201, dict(view, secret=secret)


@route("DELETE", "/openai-endpoint/tokens/{id}", CONFIGURATOR)
def tokens_revoke(request):
    """Revokes a token at once; the programs that hold it are refused from now on. 404 `not_found` for an unknown id."""
    if not _m.API_TOKENS.revoke(request.params["id"]):
        raise ApiError(404, "not_found", _t("Jeton inconnu."))
    _m.log_event("Point d'accès compatible OpenAI : jeton {} révoqué".format(request.params["id"]))
    return {"revoked": request.params["id"]}
