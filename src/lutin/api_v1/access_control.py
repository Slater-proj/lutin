"""Who may use Lutin: the access level (this machine, the network, a proxy), the paired devices and the approval rules
of the tools."""

from __future__ import annotations

import re

from .. import approval_rules as rule_store
from .. import command_safety
from .. import app_context as _context
from ..core_proxy import lazy_core as _m  # core imports this module back: see core_proxy
from .. import security
from ..i18n import t as _t
from .routing import ACCESS_LEVELS, ApiError, CONFIGURATOR, LOCAL, SESSION, route


# --------------------------------------------------------------------------------------------------------------- access
# Who may reach Lutin (lutin.access, lutin.security): the access level, saved for the next start, and the remote
# administration that lets an admitted device configure. Both open the machine, so both are `local`: the person in front
# of this machine (or the `lutin` command), never a paired device and never through the remote administration itself. In
# Docker both come from the container's variables.
LEVEL_NAMES = {name: level for level, name in ACCESS_LEVELS.items()}
LEVEL_IDS = {level: name for name, level in LEVEL_NAMES.items()}  # fixed at import: the names of the three levels


def _access_view(request):
    from .. import access
    from .. import setup_wizard

    running, saved = _m.SECURITY, access.saved_security()
    strict, docker = bool(request.handler._strict_configurator()), access.in_docker()
    return {
        "level": ACCESS_LEVELS.get(running.niveau, running.niveau),
        "port": running.port,
        "public_url": running.url_publique,
        "proxy_ips": list(running.proxy_ips),
        "saved": {
            "level": ACCESS_LEVELS.get(saved.niveau, saved.niveau),
            "public_url": saved.url_publique,
            "proxy_ips": list(saved.proxy_ips),
        },
        "restart_needed": saved != running,
        "address": f"http://{_m.IP_LAN or _m.local_ip()}:{running.port}/",
        "docker": docker,
        "can_change": strict and not docker,
        "can_restart": bool(access.can_restart()),
        "remote_admin": {"active": bool(request.handler._admin_everywhere()), "can_change": strict and not docker},
        "levels": [
            {"id": LEVEL_IDS[level], "title": _t(title), "detail": _t(detail)}
            for level, (_, title, detail) in setup_wizard.LEVELS_TEXT.items()
        ],
        "warnings": {"network": _t(setup_wizard.WARNING_NETWORK), "proxy": _t(setup_wizard.WARNING_PROXY)},
    }


def _not_in_docker(message):
    from .. import access

    if access.in_docker():
        raise ApiError(409, "in_docker", message)


@route("GET", "/access", SESSION)
def access_state(request):
    """The access `level` running (`local`, `network`, `proxy`) with its port, public address and trusted proxies, the
    one `saved` for the next start (`restart_needed` when they differ), the `address` another device opens, whether this
    caller `can_change` it (this machine only, not in Docker), the `remote_admin` and the texts of the `levels` and
    their `warnings`."""
    return _access_view(request)


@route("PATCH", "/access", LOCAL)
def access_change(request):
    """Saves the access level for the next start: `{level, understood, public_url?, proxy_ips?}`. Opening (`network`,
    `proxy`) needs `understood` true; `proxy` needs an https public address and the trusted proxy. 400 `invalid_request`
    with what is wrong, 409 `in_docker` (LUTIN_NIVEAU)."""
    _not_in_docker(
        _t(
            "Dans Docker, le niveau d'accès vient de la variable LUTIN_NIVEAU du conteneur : change-la là (docs/DOCKER.md)."
        )
    )
    from .. import access

    body = request.body
    level = LEVEL_NAMES.get(str(body.get("level") or ""))
    if level is None:
        raise ApiError(400, "invalid_request", _t("Niveau inconnu : {}").format(str(body.get("level") or "")[:20]))
    ips = body.get("proxy_ips") or []
    if not isinstance(ips, list):
        raise ApiError(400, "invalid_request", _t("Le corps de la requête doit être un objet JSON."))
    access.apply(
        {
            "niveau": level,
            "comprend": body.get("understood") is True,
            "url_publique": str(body.get("public_url") or "")[:300],
            "proxy_ips": [str(ip)[:60] for ip in ips[:20]],
        },
        True,
    )
    return _access_view(request)


@route("PATCH", "/access/remote-admin", LOCAL)
def access_remote_admin(request):
    """`{active}`: lets every admitted device configure Lutin (as this machine does), or takes it back. Only this
    machine changes it, never a device through it. 409 `in_docker` (LUTIN_ADMIN_TOUS)."""
    _not_in_docker(
        _t(
            "Dans Docker, l'administration à distance se règle avec la variable LUTIN_ADMIN_TOUS du conteneur (docs/DOCKER.md)."
        )
    )
    active = request.body.get("active")
    if not isinstance(active, bool):
        raise ApiError(400, "invalid_request", _t("Indique true ou false."))
    cfg = _m.read_config()
    cfg["admin_a_distance"] = active
    _m.write_config(cfg)
    _m.log_event("Administration à distance {}.".format("ouverte" if active else "fermée"))
    return _access_view(request)


# --------------------------------------------------------------------------------------------------------- devices
# The devices that were paired with the code shown on this machine (a phone, another computer). Nothing here changes how
# a session is checked: the code, its attempts and the sessions stay in lutin.security. Only the digests of the session
# tokens are stored, and only their first characters are shown.
def _devices_view():
    level = ACCESS_LEVELS.get(_m.SECURITY.niveau, _m.SECURITY.niveau)
    return {
        "devices": [
            {
                "id": item["id"],
                "name": item["nom"],
                "paired_at": int(item["cree"]),
                "seen_at": int(item["vu"]),
                "write": bool(item["ecriture"]),
            }
            for item in _m.DEVICES.liste()
        ],
        "level": level,
        "pairing_possible": level != "local",
        "address": f"http://{_m.IP_LAN or _m.local_ip()}:{_m.SECURITY.port}/",
    }


@route("GET", "/devices", SESSION)
def devices(request):
    """The paired devices, the access level (`local`, `network`, `proxy`) and the address another device opens.
    `pairing_possible` is false at the level `local`: Lutin then listens on this machine only, and no other device can
    reach it."""
    return _devices_view()


@route("POST", "/devices/pairing-code", LOCAL)
def pairing_code(request):
    """A new pairing code, for the person in front of THIS machine only (right `local`: never a paired device, never a
    remote administrator). The code replaces the previous one and is valid a few minutes; it is typed on the other
    device, which opens `address`. `qr` draws that address. {"write": true} lets that device send, approve and change
    things; without it the device only reads (SECURITY-017)."""
    write = _write_field(request.body, required=False)
    view = _devices_view()
    if not view["pairing_possible"]:
        raise ApiError(
            409,
            "local_only",
            _t("Lutin n'écoute que sur cette machine : ouvre d'abord l'accès au réseau (Accès), puis redémarre-le."),
        )
    from .. import qr

    matrix = qr.matrix(view["address"])
    return 201, {
        "code": _m.DEVICES.nouveau_pin(write=write),
        "valid_seconds": security.DURATION_PIN_S,
        "address": view["address"],
        "qr": {"size": len(matrix), "rows": ["".join(map(str, row)) for row in matrix]},
    }


def _write_field(body, required):
    if set(body) - {"write"} or not isinstance(body.get("write", False), bool) or (required and "write" not in body):
        raise ApiError(400, "invalid_request", _t("Champ attendu : {}.").format("write (true / false)"))
    return body.get("write", False)


@route("PATCH", "/devices/{id}", CONFIGURATOR)
def set_device_write(request):
    """{"write": true | false}: gives or takes back the right of one device to send, approve and change things. A
    device without it reads only. 404 when no device has this identifier."""
    write = _write_field(request.body, required=True)
    identifier = request.params["id"]
    if not re.fullmatch(r"[0-9a-f]{10}", identifier) or not _m.DEVICES.set_write(identifier, write):
        raise ApiError(404, "not_found", _t("Appareil inconnu."))
    _m.log_event("Appareil {} : {}.".format(identifier, "écriture permise" if write else "lecture seule"))
    return _devices_view()


@route("DELETE", "/devices/{id}", CONFIGURATOR)
def revoke_device(request):
    """Ends the session of one device: it must be paired again to come back. 404 when no device has this identifier."""
    identifier = request.params["id"]
    if not re.fullmatch(r"[0-9a-f]{10}", identifier) or not _m.DEVICES.revoquer(identifier):
        raise ApiError(404, "not_found", _t("Appareil inconnu."))
    return _devices_view()


@route("DELETE", "/devices", CONFIGURATOR)
def revoke_all_devices(request):
    """Ends the session of every paired device."""
    _m.DEVICES.revoquer(None)
    return _devices_view()


# ------------------------------------------------------------------------------------------------------- approval rules
def _rules_view():
    return {
        "rules": [
            {
                "id": rule["id"],
                "effect": rule["effect"],
                "command": rule["command"],
                "created_at": rule.get("created", 0),
            }
            for rule in rule_store.user_rules()
        ],
        "project_rules": [
            {"effect": rule["effect"], "command": rule["command"]} for rule in rule_store.project_rules(_context.root())
        ],
        "hardline": sorted({command_safety.reason_text(reason) for _, reason in rule_store.HARDLINE}),
    }


@route("GET", "/approval-rules", SESSION)
def approval_rules(request):
    """The rules that decide whether a command is refused (`deny`), asked (`ask`) or run without asking (`allow`);
    deny beats ask beats allow. `project_rules` come from `.lutin/approvals.json` of the working folder and can only
    ask or deny. `hardline` says what always needs a question, whatever the rules say."""
    return _rules_view()


@route("POST", "/approval-rules", CONFIGURATOR)
def add_approval_rule(request):
    """{"effect": "deny" | "ask" | "allow", "command": "git push *"}: a command exactly, or a beginning followed by
    ` *`. An `allow` for a hardline command is refused."""
    if set(request.body) - {"effect", "command"}:
        raise ApiError(400, "invalid_request", _t("Champs acceptés : {}.").format("effect, command"))
    rule_store.add(request.body.get("effect"), request.body.get("command"))
    return 201, _rules_view()


@route("DELETE", "/approval-rules/{id}", CONFIGURATOR)
def remove_approval_rule(request):
    """Removes one approval rule and answers those that remain. 404 when it does not exist."""
    if not rule_store.remove(request.params["id"]):
        raise ApiError(404, "not_found", _t("Règle inconnue."))
    return _rules_view()
