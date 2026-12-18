"""The store of secrets (ADR 0046): names any session reads, values only the configurator writes and nobody reads back.
The last four characters of each value, to tell two keys apart, have a route of their own declared `configurator`: no
handler here asks the right itself (tests/test_api_v1_contract.py)."""

from __future__ import annotations

from .. import secret_vault as _vault
from ..i18n import t as _t
from .routing import ApiError, CONFIGURATOR, SESSION, route


def _view(request) -> dict:
    return {"protection": _vault.protection(), "secrets": _vault.listing(), "missing": _vault.missing()}


@route("GET", "/secrets", SESSION)
def secrets_listing(request):
    """`{protection, secrets: [{name, updated, protection, readable}], missing: [{name, projects}]}`. Never a value.
    `protection` is `dpapi` (sealed for this Windows account) or `plain` (a file only its owner reads). `missing`: the
    names projects list that the store lacks, to be typed again (after a restore, on another machine)."""
    return _view(request)


@route("GET", "/secrets/ends", CONFIGURATOR)
def secret_ends(request):
    """`{ends: {name: last four characters}}`: to tell two keys apart, never more of a value. ('' for a value that
    cannot be read here.)"""
    return {"ends": {item["name"]: item["end"] for item in _vault.listing(ends=True)}}


@route("PUT", "/secrets/{name}", CONFIGURATOR)
def save_secret(request):
    """`{"value": text}` saves or replaces the secret: the value is never given back. 400 `invalid_secret` for a name
    that is not an environment variable, a reserved one, or a value refused (4 to 8000 characters, one line)."""
    body = request.body
    if set(body) != {"value"}:
        raise ApiError(400, "invalid_request", _t("Champ attendu : value."))
    try:
        _vault.put(request.params["name"], body["value"])
    except ValueError as error:
        raise ApiError(400, "invalid_secret", str(error)) from None
    return _view(request)


@route("DELETE", "/secrets/{name}", CONFIGURATOR)
def delete_secret(request):
    """Forget the secret. The projects that list it keep its name (shown as missing). 404 when it is not there."""
    if not _vault.delete(request.params["name"]):
        raise ApiError(404, "not_found", _t("Secret inconnu."))
    return _view(request)
