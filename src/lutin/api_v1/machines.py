"""The paired machines (ADR 0016): the other computers whose engine Lutin may use, and this machine as a node, what it
lends to the others."""

from __future__ import annotations

from ..core_proxy import lazy_core as _m  # core imports this module back: see core_proxy
from .. import machines as machine_registry
from .. import power
from .. import security
from ..i18n import t as _t
from .routing import ApiError, CONFIGURATOR, LOCAL, SESSION, route


# ----------------------------------------------- paired machines (ADR 0016): other computers whose engine Lutin may use

MACHINE_STATES = {
    "inconnu": "unknown",
    "injoignable": "unreachable",
    "reveil_envoye": "wake_sent",
    "joignable": "reachable",
    "operationnel": "operational",
}
MACHINE_STEPS = {
    "eteinte": "off",
    "reveil": "waking",
    "allumee": "powered_on",
    "lutin": "lutin_started",
    "synchro": "syncing",
    "pret": "ready",
    "extinction": "shutting_down",
    "maj": "updating",
}
MACHINE_RIGHTS = {"piloter": "lead", "maj": "update", "extinction": "shutdown"}


def _multi_machine():
    return machine_registry.cluster_active(_m.settings().get("cluster"))


def _remote_models():
    """The models of the paired machines that answer (probed in the last 40 s), for the model selector; empty while the
    multi-machine mode is off."""
    if not _multi_machine():
        return []
    return [
        {
            "machine": entry["id"],
            "machine_name": entry["nom"],
            "state": MACHINE_STATES.get(entry["etat"], "unknown"),
            "models": list(entry["modeles"]),
        }
        for entry in machine_registry.remote_models()
    ]


def _load(stored):
    if not isinstance(stored, dict):
        return None
    ram, vram = stored.get("ram"), stored.get("vram")
    return {
        "busy_here": bool(stored.get("locale_occupee")),
        "remote_turns": int(stored.get("distantes") or 0),
        "ram": {"total": ram.get("total"), "free": ram.get("libre")} if isinstance(ram, dict) else None,
        "vram": {"total": vram.get("total"), "free": vram.get("libre"), "name": vram.get("nom", "")}
        if isinstance(vram, dict)
        else None,
    }


def _machine(stored):
    """A paired machine under its v1 names: what `machines.view` and the last probe say, never its token."""
    allowed, shares = stored.get("agir") or {}, stored.get("droits") or {}
    return {
        "id": stored["id"],
        "name": stored.get("nom", ""),
        "address": stored.get("adresse", ""),
        "mac": stored.get("mac", ""),
        "mac_auto": bool(stored.get("mac_auto")),
        "added": stored.get("ajoutee", ""),
        "warnings": list(stored.get("avertissements") or []),
        "state": MACHINE_STATES.get(stored.get("etat"), "unknown"),
        "detail": stored.get("detail", ""),
        "step": MACHINE_STEPS.get(stored.get("etape")),
        "shutdown_in_s": stored.get("dans_s")
        if stored.get("etape") == "extinction"
        else None,  # `dans_s` is 0 in every other step
        "wake_failed": bool(stored.get("reveil_echec")),
        "models": list(stored.get("modeles") or []),
        "load": _load(stored.get("charge")),
        "version": stored.get("version", ""),
        "update_available": bool(stored.get("maj_disponible")),
        "allowed": {english: bool(allowed.get(french)) for french, english in MACHINE_RIGHTS.items()},
        "requested": [MACHINE_RIGHTS[right] for right in stored.get("demandes") or [] if right in MACHINE_RIGHTS],
        "shares": {"skills": bool(shares.get("skills")), "memory": bool(shares.get("memoire"))},
    }


@route("GET", "/machines", SESSION)
def paired_machines(request):
    """The paired machines and who answers. Never waits for the network: each machine comes with its last known state,
    and a stale one is probed again in the background (`unknown` until a first answer). `answering` is the machine of
    the setting `machine` ("" for this one)."""
    settings = _m.settings()
    answering = str(settings.get("machine") or "")
    return {
        "enabled": _multi_machine(),
        "answering": answering,
        "machines": [
            _machine(stored)
            for stored in machine_registry.states_without_waiting(settings.get("modele", ""), answering)
        ],
        "log": machine_registry.read_log(),
    }


# The actions on a paired machine (ADR 0016, stage 2): the right is `configurator` for all of them, as on the old
# Machines tab; what this machine grants to the others (the node) is stage 3. Who answers by default stays the setting
# `machine` (`PATCH /settings`). A refusal comes before any effect: the functions of `lutin.machines` check the machine
# and the values first, and write nothing when the other machine says no or does not answer.
MACHINE_ERRORS = (
    (machine_registry.UnknownMachine, 404, "not_found"),
    (machine_registry.MachineRefused, 409, "machine_refused"),
    (machine_registry.MachineUnreachable, 503, "machine_unreachable"),
    (machine_registry.MachineError, 502, "machine_error"),
)
MACHINE_ACTIONS = ("wake", "shutdown", "cancel-shutdown", "update")
MACHINE_IMPORTS = ("skills", "memory")


def _on_machine(action, *args, **kwargs):
    """Runs an action of `lutin.machines` and gives its refusal a status: 404 unknown machine, 409 the other machine
    said no (code refused, right not granted), 503 it does not answer, 502 it answered something unexpected. Any other
    ValueError is a value of the request: 400, as everywhere."""
    try:
        return action(*args, **kwargs)
    except ValueError as failed:
        for kind, status, code in MACHINE_ERRORS:
            if isinstance(failed, kind):
                raise ApiError(status, code, str(failed)) from None
        raise


def _paired(identifier):
    """One machine as `GET /machines` shows it."""
    settings = _m.settings()
    found = next(
        (
            stored
            for stored in machine_registry.states_without_waiting(
                settings.get("modele", ""), str(settings.get("machine") or "")
            )
            if stored["id"] == identifier
        ),
        None,
    )
    if found is None:
        raise ApiError(404, "not_found", _t("Machine inconnue."))
    return _machine(found)


@route("POST", "/machines", CONFIGURATOR)
def pair_machine(request):
    """{"address": "http://192.168.1.20:8777", "code": "12345678", "name"?, "mac"?}: pairs the machine with the one-time
    code it shows. 201 and the machine (`unknown` until its first probe). Nothing is written when a field is wrong
    (400), the code is refused (409) or the machine does not answer (503)."""
    body = request.body
    fields = ("address", "code", "name", "mac")
    if (
        set(body) - set(fields)
        or not all(isinstance(body.get(name, ""), str) for name in fields)
        or not body.get("address", "").strip()
        or not body.get("code", "").strip()
    ):
        raise ApiError(400, "invalid_request", _t("Champs acceptés : {}.").format(", ".join(fields)))
    paired = _on_machine(
        machine_registry.add, body["address"], body["code"].strip(), body.get("name", ""), body.get("mac", "")
    )
    return 201, _paired(paired["id"])


@route("PATCH", "/machines/{id}", CONFIGURATOR)
def update_machine(request):
    """{"mac": "00:1A:2B:3C:4D:5E"} ("" clears it): the address of the network card that wakes the machine. Answers the
    machine."""
    if set(request.body) != {"mac"} or not isinstance(request.body["mac"], str):
        raise ApiError(400, "invalid_request", _t("Champs acceptés : {}.").format("mac"))
    _on_machine(machine_registry.set_mac, request.params["id"], request.body["mac"])
    return _paired(request.params["id"])


@route("DELETE", "/machines/{id}", CONFIGURATOR)
def unpair_machine(request):
    """Forgets the machine (its token included). If it was the one answering by default, this machine answers again.
    Answers `GET /machines`."""
    identifier = request.params["id"]
    _on_machine(machine_registry.remove, identifier)
    if str(_m.settings().get("machine") or "") == identifier:
        _m.save_settings({"machine": ""})
    return paired_machines(request)


@route("POST", "/machines/{id}/actions/{action}", CONFIGURATOR)
def machine_action(request):
    """`wake` sends the Wake-on-LAN packet (the machine needs its MAC address) and says what may keep it from working;
    `shutdown` asks the machine to shut down in 30 s, `cancel-shutdown` cancels that, `update` asks it to update Lutin.
    These three need the right the machine grants (`allowed` in `GET /machines`), else 409 `machine_refused`. 202: the
    machine goes on by itself and `GET /machines` follows it (`step`); 200 for a cancel."""
    identifier, name = request.params["id"], request.params["action"]
    if name not in MACHINE_ACTIONS:
        raise ApiError(
            400,
            "invalid_request",
            _t("Valeur invalide pour « {} » (attendu : {}).").format("action", ", ".join(MACHINE_ACTIONS)),
        )
    if request.body:
        raise ApiError(400, "invalid_request", _t("Champs acceptés : {}.").format("-"))
    if name == "wake":
        sent = _on_machine(
            machine_registry.wake, identifier, envoyer=power.send_wake
        )  # looked up now, not when machines.py was loaded: the tests replace it
        return 202, {
            "mac": sent["mac"],
            "sent": sent["envois"],
            "interfaces": list(sent["cartes"]),
            "warnings": list(sent["avertissements"]),
        }
    if name == "update":
        _on_machine(machine_registry.update_remote, identifier)
        return 202, {}
    answer = _on_machine(machine_registry.shut_down, identifier, name == "cancel-shutdown")
    answer = answer if isinstance(answer, dict) else {}
    if name == "cancel-shutdown":
        return {"cancelled": bool(answer.get("annulee"))}
    return 202, {"shutdown_in_s": answer.get("dans_s")}


@route("POST", "/machines/{id}/rights-requests", CONFIGURATOR)
def request_machine_right(request):
    """{"right": "lead" | "update" | "shutdown"}: asks the machine to grant this right; its owner answers on it, nothing
    is granted by itself. `requested` in `GET /machines` shows it while it waits."""
    words = {english: french for french, english in MACHINE_RIGHTS.items()}
    right = request.body.get("right")
    if set(request.body) != {"right"} or not isinstance(right, str) or right not in words:
        raise ApiError(
            400, "invalid_request", _t("Valeur invalide pour « {} » (attendu : {}).").format("right", ", ".join(words))
        )
    _on_machine(machine_registry.request_right, request.params["id"], words[right])
    return 202, {"right": right}


@route("POST", "/machines/{id}/imports/{kind}", CONFIGURATOR)
def import_from_machine(request):
    """Adds to this machine what the other one shares (`shares` in `GET /machines`, else 409 `machine_refused`):
    `skills` (a skill already here is never overwritten, unless it came from that machine and was not changed since) or
    `memory` (the notes this machine does not have; the profile only when it is empty here). Answers the counts."""
    kind = request.params["kind"]
    if kind not in MACHINE_IMPORTS:
        raise ApiError(
            400,
            "invalid_request",
            _t("Valeur invalide pour « {} » (attendu : {}).").format("kind", ", ".join(MACHINE_IMPORTS)),
        )
    if request.body:
        raise ApiError(400, "invalid_request", _t("Champs acceptés : {}.").format("-"))
    if kind == "skills":
        counts = _on_machine(machine_registry.import_skills, request.params["id"])
        return {"added": counts["ajoutes"], "updated": counts["mis_a_jour"], "already_there": counts["deja_la"]}
    counts = _on_machine(machine_registry.import_memory, request.params["id"])
    return {
        "notes_added": counts["notes_ajoutees"],
        "notes_skipped": counts["notes_ignorees"],
        "profile_copied": counts["profil_copie"],
        "profile_truncated": counts["profil_coupe"],
    }


# ---------------------------------------------- this machine as a node (ADR 0016, stage 3): what it lends to the others
# The rights are those of the old Machines tab, read in lutin.server: lending, the pairing code and revoking need
# `configurator`; what this machine grants (shares, rights, autostart), the answer to a rights request and cancelling a
# shutdown another machine asked for need `local`. The protocol between machines (/api/noeud/*) is not part of this: it
# changes with /node/v1 (step 3 of the plan).
NODE_SHARES = {"skills": "skills", "memoire": "memory"}
NODE_ALLOW = {
    "piloter": machine_registry.node_allow_control,
    "maj": machine_registry.node_allow_update,
    "extinction": machine_registry.node_allow_shutdown,
}


def _node():
    view = machine_registry.node_view()
    pending = view["extinction_en_attente"]
    startup = power.startup_state_memo()
    return {
        "lending": bool(view["actif"]),
        "id": view["id"],
        "shares": {english: bool(view["droits"].get(french)) for french, english in NODE_SHARES.items()},
        "allow": {english: bool(view.get(french)) for french, english in MACHINE_RIGHTS.items()},
        "pending_shutdown": {"in_s": pending["dans_s"], "by": pending["par"]} if pending else None,
        "requests": [
            {
                "machine": waiting.get("machine", ""),
                "right": MACHINE_RIGHTS[waiting["droit"]],
                "date": waiting.get("date", ""),
            }
            for waiting in view["demandes"]
            if waiting.get("droit") in MACHINE_RIGHTS
        ],
        "authorized": [{"name": allowed["nom"], "date": allowed["date"]} for allowed in view["autorisees"]],
        "startup": {
            "installed": bool(startup.get("installe")),
            "possible": bool(startup.get("possible")),
            "limits": startup.get("limites", ""),
        },
    }


@route("GET", "/node", SESSION)
def node(request):
    """This machine as a node: whether it lends its engine (`lending`), its id, what it shares with and allows to the
    paired machines, a shutdown one of them asked for (`pending_shutdown`, null when none), the rights requests waiting
    for an answer, the machines that may use it, and autostart."""
    return _node()


@route("PATCH", "/node", CONFIGURATOR)
def update_node(request):
    """{"lending": true | false}: lends the engine of this machine to the machines paired with it, or stops. Refused at
    the level « this machine only » (409 `local_only`): no other machine could reach it. Answers `GET /node`."""
    lending = request.body.get("lending")
    if set(request.body) != {"lending"} or not isinstance(lending, bool):
        raise ApiError(400, "invalid_request", _t("Champs acceptés : {}.").format("lending"))
    try:
        machine_registry.node_enable(
            lending, niveau_local=_m.SECURITY.niveau == security.LOCAL
        )  # raises before writing anything
    except ValueError as refused:
        raise ApiError(409, "local_only", str(refused)) from None
    return _node()


def _flags(body, name, words):
    """The {english: bool} object `name` of a body, as {french: bool}; 400 for anything else."""
    given, french = body[name], {english: word for word, english in words.items()}
    if (
        not isinstance(given, dict)
        or not given
        or set(given) - set(french)
        or not all(isinstance(value, bool) for value in given.values())
    ):
        raise ApiError(
            400, "invalid_request", _t("Valeur invalide pour « {} » (attendu : {}).").format(name, ", ".join(french))
        )
    return {french[key]: value for key, value in given.items()}


@route("PATCH", "/node/permissions", LOCAL)
def update_node_permissions(request):
    """{"shares"?: {"skills"?, "memory"?}, "allow"?: {"lead"?, "update"?, "shutdown"?}, "autostart"?: bool}: what this
    machine grants to the paired machines, from this machine only. Everything is checked before anything is written;
    autostart comes first, being the one step the system may refuse (400 with its reason, and nothing else is written).
    Answers `GET /node`."""
    body, fields = request.body, ("shares", "allow", "autostart")
    if not body or set(body) - set(fields):
        raise ApiError(400, "invalid_request", _t("Champs acceptés : {}.").format(", ".join(fields)))
    shares = _flags(body, "shares", NODE_SHARES) if "shares" in body else {}
    allow = _flags(body, "allow", MACHINE_RIGHTS) if "allow" in body else {}
    autostart = body.get("autostart")
    if "autostart" in body and not isinstance(autostart, bool):
        raise ApiError(
            400, "invalid_request", _t("Valeur invalide pour « {} » (attendu : {}).").format("autostart", "true, false")
        )
    if autostart is not None:
        (power.install_startup if autostart else power.remove_startup)()  # looked up now: the tests replace them
    for right, granted in allow.items():
        NODE_ALLOW[right](granted)
    for share, granted in shares.items():
        machine_registry.node_right(share, granted)
    return _node()


@route("POST", "/node/pairing-code", CONFIGURATOR)
def node_pairing_code(request):
    """A one-time code (shown « 1234-5678 », valid `valid_seconds`) that another machine types to pair with this one
    (`POST /machines` there). 409 `not_lending` while this machine does not lend its engine: the code could not be
    used."""
    if request.body:
        raise ApiError(400, "invalid_request", _t("Champs acceptés : {}.").format("-"))
    if not machine_registry.node_active():
        raise ApiError(409, "not_lending", _t("Cette machine ne prête pas son moteur : active d'abord le prêt."))
    code = machine_registry.node_new_code()
    return 201, {"code": code["code"], "valid_seconds": code["expire_dans"]}


@route("DELETE", "/node/authorized/{name}", CONFIGURATOR)
def revoke_node_machine(request):
    """Revokes a machine that may use this one: its token stops working at once. 404 for a name no authorized machine
    has. Answers `GET /node`."""
    name = request.params["name"]
    if name not in [allowed["nom"] for allowed in machine_registry.node_view()["autorisees"]]:
        raise ApiError(404, "not_found", _t("Machine inconnue."))
    machine_registry.node_revoke(name)
    return _node()


@route("PATCH", "/node/authorized/{name}", CONFIGURATOR)
def rename_node_machine(request):
    """{"name": "PC du bureau"}: a clear name for a machine that may use this one (the one it sent is often its
    computer's technical name). Cleaned as at pairing; its token keeps working and its waiting requests follow it. 404
    unknown, 409 `conflict` when another machine has that name."""
    body = request.body
    if set(body) != {"name"} or not isinstance(body["name"], str) or not machine_registry.machine_name(body["name"]):
        raise ApiError(400, "invalid_request", _t("Champs acceptés : {}.").format("name"))
    try:
        machine_registry.node_rename(request.params["name"], body["name"])
    except LookupError:
        raise ApiError(404, "not_found", _t("Machine inconnue.")) from None
    except FileExistsError:
        raise ApiError(409, "conflict", _t("Une autre machine porte déjà ce nom.")) from None
    return _node()


@route("POST", "/node/requests/{machine}/{right}", LOCAL)
def answer_node_request(request):
    """{"accept": true | false}: answers the request of a paired machine for a right (`requests` in `GET /node`), from
    this machine only. Accepting grants the right (`allow`, which can be unticked at any time); refusing forgets the
    request. 404 when it is no longer there. Answers `GET /node`."""
    words = {english: french for french, english in MACHINE_RIGHTS.items()}
    machine, right, accept = request.params["machine"], request.params["right"], request.body.get("accept")
    if right not in words:
        raise ApiError(
            400, "invalid_request", _t("Valeur invalide pour « {} » (attendu : {}).").format("right", ", ".join(words))
        )
    if set(request.body) != {"accept"} or not isinstance(accept, bool):
        raise ApiError(400, "invalid_request", _t("Champs acceptés : {}.").format("accept"))
    if not any(
        waiting.get("machine") == machine and waiting.get("droit") == words[right]
        for waiting in machine_registry.node_view()["demandes"]
    ):
        raise ApiError(404, "not_found", _t("Cette demande n'existe plus."))
    machine_registry.node_answer_request(machine, words[right], accept)
    return _node()


@route("POST", "/node/shutdown/cancel", LOCAL)
def cancel_node_shutdown(request):
    """Cancels a shutdown of this machine that a paired machine asked for (`pending_shutdown` in `GET /node`).
    `cancelled` is false when none was pending."""
    if request.body:
        raise ApiError(400, "invalid_request", _t("Champs acceptés : {}.").format("-"))
    return {"cancelled": power.cancel_shutdown(machine_registry.log_event)}
