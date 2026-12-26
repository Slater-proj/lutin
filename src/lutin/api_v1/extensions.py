"""What extends Lutin: the shipped add-ons and their panels, the MCP connectors and their catalogue, the demonstration
connector and the helper
programs (uv, Node.js) that some connectors and skills need."""

from __future__ import annotations

import re
from pathlib import Path

from .. import addons as _addons
from .. import mcp as _mcp
from .. import mcp_catalog as _mcp_catalog
from .. import offline as _offline
from .. import operations as _operations
from .. import secret_detector
from ..i18n import t as _t
from .routing import ApiError, CONFIGURATOR, SESSION, route
from .skill_library import _require_online


# -------------------------------------------------------------------------------------------------------------- add-ons
# An add-on connects Lutin to a service (mail, Telegram, X, ComfyUI, a voice studio). Each one describes itself (its
# steps, the settings it asks for, the hosts it talks to): this is all a page needs to draw it. The value of a secret is
# never given back, only whether it is set. Not in v1 yet: the live panel of an add-on (the pairing code of Telegram,
# the drafts), its actions, and the editor of its calls.
def _addon_view(identifier):
    entry = _addons.describe(identifier)
    settings = []
    for entry_field in entry["reglages"]:
        item = {
            "key": entry_field["cle"],
            "secret": bool(entry_field.get("secret")),
            "multiline": bool(entry_field.get("texte")),
            "label": entry_field.get("libelle") or "",
            "help": entry_field.get("aide") or "",
            "default": entry_field.get("defaut") or "",
            "choices": [{"value": choice[0], "label": choice[1]} for choice in entry_field["choix"]]
            if entry_field.get("choix")
            else None,
        }
        if item["secret"]:
            item["set"] = bool(entry_field.get("defini"))
        else:
            item["value"] = entry_field.get("valeur") or ""
        settings.append(item)
    check = entry["verification"]
    return {
        "id": entry["id"],
        "name": entry["nom"],
        "description": entry["description"],
        "doc": entry["doc"],
        "hosts": entry["hotes"],
        "steps": [{"title": step.get("titre", ""), "text": step.get("texte", "")} for step in entry["etapes"]],
        "settings": settings,
        "missing": entry["a_configurer"],
        "active": entry["actif"],
        "state": entry["etat"],
        "stream_modified": bool(entry["flux_modifie"]),
        "check": None
        if not check
        else {
            "ok": bool(check["ok"]),
            "at": check["date"],
            "steps": [
                {"call": step["appel"], "ok": bool(step["ok"]), "message": step["message"]} for step in check["etapes"]
            ],
        },
    }


def _addons_view():
    return {
        "addons": [_addon_view(identifier) for identifier in _addons.ids()],
        "alerts": [{"id": alert["id"], "name": alert["nom"]} for alert in _addons.alerts()],
    }


def _addon_one(identifier):
    if identifier not in _addons.ids():
        raise ApiError(404, "not_found", _t("Cet addon n'existe pas."))


@route("GET", "/addons", SESSION)
def addons(request):
    """The add-ons: what each does (`steps`, `hosts` it talks to), the `settings` it asks for (a secret says only
    whether it is `set`), what is `missing` before it can start, `active`, the last `check`, and the `alerts` (active
    add-ons whose last check failed)."""
    return _addons_view()


@route("PATCH", "/addons/{id}", CONFIGURATOR)
def change_addon(request):
    """{"settings": {key: value}} saves settings (an empty secret keeps the old one; an unknown key is refused), and/or
    {"active": true|false} starts or stops the add-on: starting runs a check first and is refused (400) with the reason
    when it fails."""
    body, identifier = request.body, request.params["id"]
    _addon_one(identifier)
    if (
        set(body) - {"settings", "active"}
        or not body
        or not isinstance(body.get("settings", {}), dict)
        or not isinstance(body.get("active", True), bool)
    ):
        raise ApiError(400, "invalid_request", _t("Champs acceptés : {}.").format("settings, active"))
    try:
        if "settings" in body:
            _addons.save_settings(identifier, body["settings"])
        if "active" in body:
            _addons.activate(identifier, body["active"])
    except _addons.AddonError as refused:
        raise ApiError(400, "invalid_request", str(refused)) from None
    return _addons_view()


@route("POST", "/addons/{id}/check", CONFIGURATOR)
def check_addon(request):
    """Checks the add-on (the settings are there, then each call of its check: the add-on contacts its own hosts).
    Answers the check and keeps it."""
    identifier = request.params["id"]
    _addon_one(identifier)
    _addons.check(identifier)
    return _addon_view(identifier)["check"]


# The live panel of an add-on: what it holds while it runs (the pairing code and the paired phones of Telegram, the
# drafts of replies waiting for a yes, the posts of X) and the actions on it. Each add-on keeps its own French names
# inside; the translators below give them English ones. An add-on without a translator has no panel here (`panel` is
# null).
def _panel_drafts(items, keys):
    return [{new: item.get(old, default) for new, (old, default) in keys.items()} for item in items]


def _telegram_panel(raw):
    return {
        "listening": bool(raw["ecoute"]),
        "error": raw["erreur"] or "",
        "pairing_code": raw["code"],
        "third_parties": raw["tiers"] == "oui",
        "devices": [{"id": str(device["id"]), "name": device.get("nom", "")} for device in raw["autorises"]],
        "drafts": _panel_drafts(
            raw["brouillons"],
            {
                "id": ("id", ""),
                "device": ("chat_id", ""),
                "from": ("de", ""),
                "request": ("demande", ""),
                "text": ("texte", ""),
                "at": ("date", 0),
            },
        ),
    }


def _mail_panel(raw):
    return {
        "listening": bool(raw["ecoute"]),
        "error": raw["erreur"] or "",
        "last_check_at": raw["derniere"] or 0,
        "address": raw["adresse"],
        "drafts": _panel_drafts(
            raw["brouillons"],
            {
                "id": ("id", ""),
                "from": ("de", ""),
                "address": ("adresse", ""),
                "subject": ("sujet", ""),
                "excerpt": ("extrait", ""),
                "text": ("texte", ""),
                "at": ("date", 0),
            },
        ),
    }


X_POST_STATES = {"brouillon": "draft", "programme": "scheduled", "publie": "published"}


def _x_panel(raw):
    posts = [
        {
            "id": post["id"],
            "text": post.get("texte", ""),
            "state": X_POST_STATES.get(post.get("etat"), post.get("etat", "")),
            "at": post.get("date", 0),
            "scheduled_for": post.get("quand", 0),
            "detail": post.get("detail", ""),
        }
        for post in raw["publications"]
    ]
    return {
        "listening": bool(raw["ecoute"]),
        "error": raw["erreur"] or "",
        "handle": raw["pseudo"],
        "mentions": bool(raw["mentions"]),
        "published_today": raw["publies"],
        "daily_limit": raw["plafond"],
        "posts": posts,
        "replies": _panel_drafts(
            raw["reponses"],
            {
                "id": ("id", ""),
                "from": ("de", ""),
                "name": ("nom", ""),
                "to_post": ("a", ""),
                "excerpt": ("extrait", ""),
                "text": ("texte", ""),
                "at": ("date", 0),
            },
        ),
    }


COMFY_DOWNLOAD_STATES = {"": "idle", "en cours": "running", "fini": "done", "erreur": "failed"}
COMFY_MODEL_SOURCES = {"api": "api", "dossier": "folder", "aucune": "none"}


def _comfyui_panel(raw):
    """ComfyUI: where it is installed, the models it holds by kind (the names of ComfyUI's own model folders), what
    Lutin can make with them, and the download in progress."""
    models = raw["modeles"]
    download = raw["telechargement"]
    return {
        "running": bool(raw["tourne"]),
        "error": raw["erreur"] or "",
        "version": raw["version"],
        "gpu": raw["gpu"],
        "folder": raw["dossier"] or "",
        "folder_set": bool(raw["dossier_regle"]),
        "folder_valid": bool(raw["valide"]),
        "folder_problem": raw["raison"] or "",
        "can_launch": bool(raw["lancement"]),
        "models": {"source": COMFY_MODEL_SOURCES.get(models["source"], models["source"]), "by_kind": models["modeles"]},
        "families": raw["familles"],
        "family_labels": raw["libelles_familles"],
        "workflows": raw["workflows"],
        "engines": {"image": raw["moteurs"]["image"], "video": raw["moteurs"]["video"], "sound": raw["moteurs"]["son"]},
        "unusable_models": raw["inutilisables"],
        "download": {
            "state": COMFY_DOWNLOAD_STATES.get(download["etat"], "failed"),
            "name": download["nom"],
            "done_bytes": download["fait"],
            "total_bytes": download["total"],
            "error": download["erreur"],
        },
        "download_kinds": raw["genres"],
    }


ADDON_PANELS = {"telegram": _telegram_panel, "mail": _mail_panel, "x": _x_panel, "comfyui": _comfyui_panel}
# The actions that download something: they also take `confirm`, which must be true, and are refused offline.
ADDON_DOWNLOADS = {("comfyui", "download")}
# The actions of each panel: {English name: (French name, {English field: French field})}. A field that is not listed is
# refused.
ADDON_ACTIONS = {
    "telegram": {
        "forget_device": ("oublier", {"device": "chat_id"}),
        "new_pairing_code": ("nouveau_code", {}),
        "send_draft": ("envoyer", {"draft": "brouillon", "text": "texte"}),
        "discard_draft": ("rejeter", {"draft": "brouillon"}),
    },
    "mail": {
        "send_draft": ("envoyer", {"draft": "brouillon", "text": "texte"}),
        "discard_draft": ("rejeter", {"draft": "brouillon"}),
    },
    "x": {
        "write_posts": ("rediger", {"brief": "brief", "count": "nombre"}),
        "edit_post": ("modifier", {"post": "publication", "text": "texte"}),
        "publish_post": ("publier", {"post": "publication", "text": "texte"}),
        "schedule_post": ("programmer", {"post": "publication", "text": "texte", "at": "quand"}),
        "delete_post": ("supprimer", {"post": "publication"}),
        "send_reply": ("envoyer", {"draft": "brouillon", "text": "texte"}),
        "discard_reply": ("rejeter", {"draft": "brouillon"}),
    },
    "comfyui": {
        "detect": ("detecter", {}),
        "refresh_models": ("modeles", {}),
        "use_folder": ("utiliser_dossier", {"folder": "dossier"}),
        "download": ("telecharger", {"url": "url", "kind": "genre"}),
        "cancel_download": ("annuler_telechargement", {}),
    },
}


def _panel_view(identifier):
    translate = ADDON_PANELS.get(identifier)
    try:
        return {"panel": translate(_addons.alive_state(identifier)) if translate else None}
    except _addons.AddonError as refused:
        raise ApiError(400, "invalid_request", str(refused)) from None


@route("GET", "/addons/{id}/panel", CONFIGURATOR)
def addon_panel(request):
    """What the add-on shows while it runs, in English names, or `{"panel": null}` for an add-on that has none here.
    Telegram: `pairing_code`, `devices`, `drafts` of replies; mail: `drafts`; X: `posts` and `replies`. For the machine
    itself only: the pairing code is the key to the add-on."""
    _addon_one(request.params["id"])
    return _panel_view(request.params["id"])


@route("POST", "/addons/{id}/panel/{action}", CONFIGURATOR)
def addon_panel_action(request):
    """An action on the panel, with the fields of that action in the body (`send_draft` {draft, text}, `discard_draft`
    {draft}, `forget_device` {device}, `new_pairing_code`, X: `write_posts` {brief, count}, `edit_post`, `publish_post`,
    `schedule_post` {post, at: epoch seconds}, `delete_post`, `send_reply`, `discard_reply`). Answers the panel again;
    refused (400) with the reason when the add-on says no (nothing to send, service unreachable)."""
    identifier, name = request.params["id"], request.params["action"]
    _addon_one(identifier)
    known = ADDON_ACTIONS.get(identifier, {})
    if name not in known:
        raise ApiError(404, "not_found", _t("Action inconnue."))
    french_name, fields = known[name]
    body = dict(request.body)
    if (identifier, name) in ADDON_DOWNLOADS:
        confirm = body.pop("confirm", False)
        if not isinstance(confirm, bool) or set(body) - set(fields):
            raise ApiError(
                400, "invalid_request", _t("Champs acceptés : {}.").format(", ".join([*list(fields), "confirm"]))
            )
        if not confirm:
            raise ApiError(
                400, "confirmation_required", _t("Ce téléchargement peut peser plusieurs Go : confirme pour le lancer.")
            )
        _require_online(_t("télécharger un modèle"))
    elif set(body) - set(fields):
        raise ApiError(400, "invalid_request", _t("Champs acceptés : {}.").format(", ".join(fields) or "-"))
    try:
        _addons.action(identifier, french_name, {fields[key]: value for key, value in body.items()})
    except _addons.AddonError as refused:
        raise ApiError(400, "invalid_request", str(refused)) from None
    return _panel_view(identifier)


# The flow of an add-on: the list of calls it makes to its service (addresses, methods, fields). It is a JSON document
# in the add-on's own format, given and taken as it is. A flow is checked before it is kept (same structure, only the
# hosts the add-on declares), the old one is kept in a history, and the one shipped with Lutin can always be put back.
def _flow_view(identifier):
    try:
        return {
            "flow": _addons.stream(identifier),
            "shipped": _addons.shipped_stream(identifier),
            "modified": bool(_addons.modified_stream(identifier)),
        }
    except _addons.AddonError as refused:
        raise ApiError(400, "invalid_request", str(refused)) from None


@route("GET", "/addons/{id}/flow", CONFIGURATOR)
def addon_flow(request):
    """`{"flow", "shipped", "modified"}`: the flow in force, the one shipped with Lutin, and whether the one in force is
    the person's own."""
    _addon_one(request.params["id"])
    return _flow_view(request.params["id"])


@route("PATCH", "/addons/{id}/flow", CONFIGURATOR)
def change_addon_flow(request):
    """{"flow": object}: keeps this flow after checking it (a flow that is badly formed or aims at a host the add-on
    does not declare is refused, nothing changes). Answers like GET."""
    identifier = request.params["id"]
    _addon_one(identifier)
    if set(request.body) != {"flow"} or not isinstance(request.body["flow"], dict):
        raise ApiError(400, "invalid_request", _t("Champs acceptés : {}.").format("flow"))
    try:
        _addons.apply_stream(identifier, request.body["flow"])
    except _addons.AddonError as refused:
        raise ApiError(400, "invalid_request", str(refused)) from None
    return _flow_view(identifier)


@route("POST", "/addons/{id}/flow/restore", CONFIGURATOR)
def restore_addon_flow(request):
    """Puts back the flow shipped with Lutin (the person's own is dropped). Answers like GET."""
    _addon_one(request.params["id"])
    _addons.restore_stream(request.params["id"])
    return _flow_view(request.params["id"])


@route("POST", "/addons/{id}/correction", CONFIGURATOR)
def propose_addon_correction(request):
    """After a failed check: asks the model for a corrected flow from the documentation of the service. Nothing is kept:
    `{"flow", "diff", "explanation"}`, a proposal to read and then
    send to `PATCH /addons/{id}/flow`. The proposal is checked first like any flow. Reads the documentation page, so
    refused offline (409)."""
    _addon_one(request.params["id"])
    _require_online(_t("chercher une correction de flux"))
    try:
        proposal = _addons.propose_fix(request.params["id"])
    except _addons.AddonError as refused:
        raise ApiError(400, "invalid_request", str(refused)) from None
    return {"flow": proposal["flux"], "diff": proposal["diff"], "explanation": proposal["explication"]}


# ------------------------------------------------------------------------------------------------------- MCP connectors
# A connector lends Lutin the tools of another program (started by a command) or of a server (an address). Nothing is
# started by adding one: the tools are asked for by `refresh`, and a tool is given to the model only once it is
# `allowed`. Starting a program is for the machine itself, hence the right `configurator` for all writes. The values of
# the environment variables and headers are secrets: they are never given back, only their names.
# A command or an address may hold a key too (an address often is one): only a caller who can change the connectors reads
# them whole, the others see the program or the server (`_masked`).
def _masked(entry):
    """`entry` for a caller who cannot configure: the program without its arguments, the server without the rest of its
    address."""
    command = entry["commande"] or []
    address = re.match(r"(https?://)(?:[^/?#]*@)?([^/?#]*)(.?)", entry["url"], re.I | re.S)
    return {
        **entry,
        "commande": command[:1] + ["…"] * (len(command) > 1),
        "url": address.group(1) + address.group(2) + ("/…" if address.group(3) else "") if address else "",
        "erreur": secret_detector.redact(entry["erreur"]),
    }


def _connectors_view(request):
    whole = request.handler._configurator()
    connectors = [
        {
            "id": entry["id"],
            "name": entry["nom"],
            "kind": "http" if entry["type"] == "http" else "command",
            "command": entry["commande"] or [],
            "url": entry["url"],
            "active": bool(entry["actif"]),
            "read_only": bool(entry["lecture_seule"]),
            "connected": bool(entry["connecte"]),
            "refreshed_at": entry["vu"],
            "error": entry["erreur"],
            "env_names": entry["cles_env"],
            "header_names": entry["cles_entetes"],
            "tools": [
                {
                    "name": tool["nom"],
                    "description": tool["description"],
                    "read_only": bool(tool["lecture"]),
                    "allowed": bool(tool["autorise"]),
                }
                for tool in entry["outils"]
            ],
        }
        for entry in (_mcp.view() if whole else map(_masked, _mcp.view()))
    ]
    return {"connectors": connectors, "tool_limit": _mcp.limit_tools()}


def _connector_one(identifier):
    if identifier not in _mcp.read()["serveurs"]:
        raise ApiError(404, "not_found", _t("Connecteur introuvable."))


def _text_map(value, field):
    if value is not None and (
        not isinstance(value, dict)
        or not all(isinstance(key, str) and isinstance(item, str) for key, item in value.items())
    ):
        raise ApiError(
            400, "invalid_request", _t("Valeur invalide pour « {} » (attendu : {}).").format(field, "object")
        )
    return value


@route("GET", "/mcp-connectors", SESSION)
def mcp_connectors(request):
    """The connectors with their tools (`allowed` is what the model may call) and `tool_limit`: how many allowed tools
    the model would receive and how many are left out because there are too many. A caller who cannot configure reads the
    program and the server only: the arguments and the rest of the address are replaced by `…`."""
    return _connectors_view(request)


@route("POST", "/mcp-connectors", CONFIGURATOR)
def add_mcp_connector(request):
    """{"name", "command": "program arg" or ["program", "arg"], "env": {NAME: value}} for a program, or {"name", "url":
    "https://...", "headers": {Name: value}} for a server (one of the two, not both).
    The connector is added with no tool allowed and read-only; nothing is started."""
    body = request.body
    unknown = sorted(set(body) - {"name", "command", "url", "env", "headers"})
    if (
        unknown
        or not isinstance(body.get("name"), str)
        or not isinstance(body.get("url", ""), str)
        or not isinstance(body.get("command", []), (str, list))
    ):
        raise ApiError(400, "invalid_request", _t("Champs acceptés : {}.").format("name, command, url, env, headers"))
    _mcp.add(
        body["name"],
        body.get("command"),
        body.get("url", ""),
        _text_map(body.get("env"), "env"),
        _text_map(body.get("headers"), "headers"),
    )
    return 201, _connectors_view(request)


@route("PATCH", "/mcp-connectors/{id}", CONFIGURATOR)
def change_mcp_connector(request):
    """Any of `active`, `read_only` (booleans); `tool` + `allowed` (gives or takes back one tool: refresh the list
    first); `env` or `headers` REPLACE the secrets ({} removes them)."""
    body, identifier = request.body, request.params["id"]
    unknown = sorted(set(body) - {"active", "read_only", "tool", "allowed", "env", "headers"})
    if unknown or not body or ("tool" in body) != ("allowed" in body):
        raise ApiError(
            400,
            "invalid_request",
            _t("Champs acceptés : {}.").format("active, read_only, tool + allowed, env, headers"),
        )
    _connector_one(identifier)
    for flag in ("active", "read_only", "allowed"):
        if flag in body and not isinstance(body[flag], bool):
            raise ApiError(
                400, "invalid_request", _t("Valeur invalide pour « {} » (attendu : {}).").format(flag, "boolean")
            )
    if "tool" in body and not isinstance(body["tool"], str):
        raise ApiError(
            400, "invalid_request", _t("Valeur invalide pour « {} » (attendu : {}).").format("tool", "string")
        )
    _mcp.set_value(
        identifier,
        body.get("active"),
        body.get("read_only"),
        body.get("tool"),
        body.get("allowed"),
        _text_map(body.get("env"), "env"),
        _text_map(body.get("headers"), "headers"),
    )
    return _connectors_view(request)


@route("DELETE", "/mcp-connectors/{id}", CONFIGURATOR)
def remove_mcp_connector(request):
    """Removes the connector and closes it. The program it started is stopped; nothing else is touched."""
    _connector_one(request.params["id"])
    _mcp.remove(request.params["id"])
    return _connectors_view(request)


@route("POST", "/mcp-connectors/{id}/refresh", CONFIGURATOR)
def refresh_mcp_connector(request):
    """Starts the connector if needed and asks it for its tools (the ones already allowed stay allowed). Answers
    `{"tool_count"}`; refused (400) with the reason when it does not start or answer."""
    _connector_one(request.params["id"])
    return {"tool_count": _mcp.refresh(request.params["id"])}


# The catalogue of connectors shipped with Lutin: known servers, each pinned to an exact version, plugged in with a few
# values (a folder, an address, a token). Installing one starts a program, hence `configurator`; if the program that
# runs the server is missing, Lutin downloads it first, which asks for `{"confirm": true}`.
CATALOG_FIELD_TYPES = {"dossier": "folder", "fichier": "file", "url": "url", "secret": "secret"}


def _catalog_view():
    entries = [
        {
            "id": entry["id"],
            "name": entry["nom"],
            "description": entry["description"],
            "category": entry["categorie"],
            "popular": entry["populaire"],
            "online": entry["en_ligne"],
            "source": entry["source"],
            "runner": entry["execution"],
            "version": entry["version"],
            "installed": bool(entry["installe"]),
            "prerequisite": entry["manque"],
            "fields": [
                {
                    "key": field["cle"],
                    "type": CATALOG_FIELD_TYPES.get(field["type"], field["type"]),
                    "required": field["obligatoire"],
                    "multiple": field["multiple"],
                    "label": field["libelle"],
                    "example": field["exemple"],
                }
                for field in entry["champs"]
            ],
        }
        for entry in _mcp_catalog.entries()
    ]
    return {"entries": entries}


@route("GET", "/mcp-catalog", SESSION)
def mcp_catalog(request):
    """The connectors of the catalogue, in the language shown. `prerequisite` is empty when the program that runs the
    server is there, else the sentence that says Lutin will
    download it first; `popular` marks the ones picked by hand to start with, `online` the ones that talk to a service
    on the internet, `source` where the server is published (a link, never fetched); `installed` says a connector made
    from the entry already exists; `fields` are the values to give (`folder`, `file`, `url`, `secret`; `multiple` takes a
    list)."""
    return _catalog_view()


@route("POST", "/mcp-catalog/{id}/install", CONFIGURATOR)
def install_mcp_catalog_entry(request):
    """{"input": {field: value or [values]}, "confirm": true}. The values are checked first, the connector is tried at
    once and removed if it does not answer, and only the tools
    that declare themselves read-only are allowed. `confirm` is needed when `prerequisite` is not empty (a download).
    Answers `{"connector", "tool_count", "allowed_count"}`."""
    body = request.body
    if (
        set(body) - {"input", "confirm"}
        or not isinstance(body.get("input", {}), dict)
        or not isinstance(body.get("confirm", False), bool)
    ):
        raise ApiError(400, "invalid_request", _t("Champs acceptés : {}.").format("input, confirm"))
    entry = next((e for e in _mcp_catalog.entries() if e["id"] == request.params["id"]), None)
    if entry is None:
        raise ApiError(404, "not_found", _t("Connecteur du catalogue introuvable."))
    if entry["manque"] and not body.get("confirm"):
        raise ApiError(400, "confirmation_required", entry["manque"])
    with _operations.track("connector", entry["nom"], "install") as follow:
        done = _mcp_catalog.install(entry["id"], body.get("input") or {}, follow=follow)
    return {"connector": done["id"], "tool_count": done["outils"], "allowed_count": done["autorises"]}


# ----------------------------------------------------------------------------------------------------------- small gaps
# Gaps of PARITY.md (item 18) that need the server: the demonstration MCP connector and the helper programs (uv,
# Node.js) installed or removed. The other two live with their domain: one message pinned (chat.py) and « Verify », a
# web search shown without the model (configuration.py).
@route("POST", "/mcp-connectors/demo", CONFIGURATOR)
def add_demo_connector(request):
    """Adds the demonstration connector shipped with Lutin (a small MCP server in Python, to see how a connector works).
    201 with the connectors."""
    import sys

    _mcp.add(
        _t("Démonstration"),
        [sys.executable, "-m", "lutin.mcp_demo"],
        "",
        {"PYTHONPATH": str(Path(__file__).resolve().parent.parent.parent)},
    )
    return 201, _connectors_view(request)


def _helpers_view():
    from .. import external_programs as _helpers

    return {
        "programs": [
            {
                "name": p["nom"],
                "label": p["libelle"],
                "help": p["aide"],
                "installed": bool(p["installe"]),
                "by_lutin": bool(p["par_lutin"]),
                "version": p["version"],
            }
            for p in _helpers.state()
        ]
    }


@route("GET", "/helper-programs", SESSION)
def helper_programs(request):
    """The programs some connectors and skills need (uv, Node.js): installed or not, by Lutin or on the machine, their
    version."""
    return _helpers_view()


@route("POST", "/helper-programs/{name}/install", CONFIGURATOR)
def install_helper_program(request):
    """Installs that program in Lutin's folder (a download checked against its digest). 409 `offline`."""
    from .. import external_programs as _helpers

    _offline.require_online(_t("installer un programme"))
    name = request.params["name"]
    label = _helpers.TOOLS.get(name, {}).get("libelle", name)
    with _operations.track("program", label, "install") as follow:  # seen by the bar of every screen
        _helpers.install(name, follow=follow)
    return _helpers_view()


@route("DELETE", "/helper-programs/{name}", CONFIGURATOR)
def uninstall_helper_program(request):
    """Removes that program, when Lutin installed it (one installed on the machine is never touched)."""
    from .. import external_programs as _helpers

    _helpers.uninstall(request.params["name"])
    return _helpers_view()
