"""The store of secrets (ADR 0046): names any session reads, values only the configurator writes and nobody reads back.
The last four characters of each value, to tell two keys apart, have a route of their own declared `configurator`: no
handler here asks the right itself (tests/test_api_v1_contract.py)."""

from __future__ import annotations

from .. import sealed_store as _sealed, secret_files as _files, secret_migration as _migration, secret_vault as _vault
from ..core_proxy import lazy_core as _m
from ..i18n import t as _t
from .routing import ApiError, CONFIGURATOR, SESSION, route


def _view(request) -> dict:
    store = _files.store(_m.DATA)
    return {
        "protection": _vault.protection(),
        "secrets": _vault.listing(),
        "missing": _vault.missing(),
        "store": {**store.view(), "text": store.explain()},
        "migration": _migration.preview(_m.DATA),
    }


def _password(request) -> str:
    if set(request.body) != {"password"} or not isinstance(request.body["password"], str):
        raise ApiError(400, "invalid_request", _t("Champ attendu : password."))
    return request.body["password"]


@route("GET", "/secrets", SESSION)
def secrets_listing(request):
    """`{protection, secrets: [{name, updated, protection, readable}], missing: [{name, projects}], store, migration}`.
    Never a value. `protection`: who holds the key of the store (`dpapi`, `keychain`, `secret_service`, `password`,
    `file`), or `plain` for the values of 2.2 in a file only its owner reads. `missing`: the names projects list that
    the store lacks, to be typed again (after a restore, on another machine). `store`: `{state, kind, protected, in_use,
    text}` (`state`: absent, ready, locked, unreadable, damaged, unavailable). `migration`: `{needed, secrets, files:
    [{file, secrets}], unreadable}`, the secrets of 2.2 still in clear (ADR 0061)."""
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


@route("POST", "/secret-store/migrate", CONFIGURATOR)
def migrate_secrets(request):
    """`{}`: put the secrets of 2.2 in the encrypted store, after an encrypted backup (S-1, ADR 0061). The listing, with
    `report: {moved, files, unreadable, backup}`. 409 `store_closed` when the store does not open or a value cannot be
    read back: the files are then as they were."""
    try:
        report = _migration.run(_m.DATA)
    except _sealed.SealedError as error:
        raise ApiError(409, "store_closed", str(error)) from None
    except OSError as error:
        raise ApiError(
            500, "not_written", _t("L'écriture a échoué ({}) : relance, rien n'est perdu.").format(error)
        ) from None
    _m.log_event(
        _t("Coffre des secrets : {} secret(s) chiffré(s), sauvegarde {}").format(report["moved"], report["backup"])
    )
    return {**_view(request), "report": report}


@route("POST", "/secret-store/unlock", CONFIGURATOR)
def unlock_secrets(request):
    """`{"password": text}` opens a store kept by a password, until Lutin stops. 403 `wrong_password`."""
    try:
        opened = _files.store(_m.DATA).unlock(_password(request))
    except _sealed.SealedError as error:
        raise ApiError(409, "store_closed", str(error)) from None
    if not opened:
        raise ApiError(403, "wrong_password", _t("Ce mot de passe n'ouvre pas le coffre."))
    return _view(request)


@route("PUT", "/secret-store/password", CONFIGURATOR)
def change_store_password(request):
    """`{"password": text}` keeps the key of the store with this password; '' gives it back to the system. The store has
    to be open. 409 while secrets of 2.2 wait for the migration."""
    password = _password(request)
    store = _files.store(_m.DATA)
    if not store.in_use() and _files.old_secrets(_m.DATA):
        raise ApiError(409, "migrate_first", _t("Chiffre d'abord les secrets de la version précédente."))
    try:
        store.set_password(password)
    except _sealed.Locked as error:
        raise ApiError(409, "store_closed", str(error)) from None
    except _sealed.SealedError as error:
        raise ApiError(400, "invalid_password", str(error)) from None
    return _view(request)


@route("POST", "/secret-store/reset", CONFIGURATOR)
def reset_store(request):
    """`{"confirm": true}`: set aside a store that does not open here, and open a new one, empty. The old file is kept
    under another name. 409 `store_open` when it opens: nothing would be gained."""
    if request.body != {"confirm": True}:
        raise ApiError(400, "invalid_request", _t("Champ attendu : confirm."))
    store = _files.store(_m.DATA)
    if store.state() not in ("locked", "unreadable", "damaged"):
        raise ApiError(409, "store_open", _t("Le coffre s'ouvre : il n'y a rien à remplacer."))
    aside = store.set_aside()
    store.create()
    _m.log_event(
        _t("Coffre des secrets : nouveau coffre, l'ancien est gardé sous {}").format(aside.name if aside else "?")
    )
    return _view(request)
