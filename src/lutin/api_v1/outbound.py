"""What leaves this machine (ADR 0048, ADR 0057): what each project lets leave, and the outbound log."""

from __future__ import annotations

from .. import engines, gate, locality, outbound_log, outbound_policy
from .. import projects as _projects
from ..core_proxy import lazy_core as _m  # core imports this package back: see core_proxy
from ..i18n import t as _t
from .routing import ApiError, CONFIGURATOR, SESSION, route

NO_PROJECT = "-"  # in an address, what belongs to no project
MAX_ENTRIES = 1000


def _names() -> dict:
    """The name of each project, by id. Before the data update that creates the projects, the working folders."""
    from .. import workspaces

    names = {entry["id"]: entry["nom"] for entry in workspaces.entries(_m.read_config())}
    names.update({project["id"]: project["name"] for project in _projects.listing()})
    return names


def _policy_view(project: str, name: str) -> dict:
    policy = outbound_policy.get(project)
    return {"project": project or NO_PROJECT, "name": name, **policy}


@route("GET", "/outbound/policies", SESSION)
def outbound_policies(request):
    """`{policies, engine}`: for what belongs to no project (`-`, first) then for each project, whether its text may go to
    the local network and to the Internet; and where the engine of the settings answers (`this_machine`, `local_network`
    or `internet`, its name and its host), so that a page can say which rule matters today."""
    engine = engines.by_id(_m.settings().get("moteur") or engines.OLLAMA)
    listed = sorted(_names().items(), key=lambda item: item[1].casefold())
    return {
        "policies": [_policy_view(outbound_policy.NO_PROJECT, ""), *(_policy_view(*item) for item in listed)],
        "engine": {
            "name": engine.name,
            "place": gate.place_of(engine),
            "host": locality.host_of(gate.address_of(engine)),
        },
    }


@route("PUT", "/outbound/policies/{project}", CONFIGURATOR)
def set_outbound_policy(request):
    """`{"local_network": true | false, "internet": true | false}` replaces what the project (`-`: no project) lets
    leave; `hide_personal` (optional) says whether what goes to the Internet has its personal data replaced. A paired machine counts as this one and is always allowed. Answers the policy; 404 for an unknown project."""
    wanted = request.params["project"]
    names = {NO_PROJECT: "", **_names()}
    if wanted not in names:
        raise ApiError(404, "not_found", _t("Projet inconnu."))
    if set(request.body) - {"hide_personal"} != {"local_network", "internet"}:
        raise ApiError(400, "invalid_request", _t("Champs attendus : local_network, internet (vrai ou faux)."))
    project = outbound_policy.NO_PROJECT if wanted == NO_PROJECT else wanted
    try:
        outbound_policy.put(project, **request.body)
    except ValueError as error:
        raise ApiError(400, "invalid_request", str(error)) from None
    return _policy_view(project, names[wanted])


@route("GET", "/outbound/log", SESSION)
def outbound_entries(request):
    """`{entries, more}`: what left this machine, most recent first. `?limit=` (200, at most 1000), `?project=` (an id, or
    `-` for none), `?kind=` (model, search, connector, notification, page, extension), `?place=` (paired_machine,
    local_network, internet). `text` says whether the exact text is still kept."""
    query = request.query
    try:
        limit = max(1, min(int(query.get("limit") or 200), MAX_ENTRIES))
    except ValueError:
        raise ApiError(400, "invalid_request", _t("Nombre attendu : limit.")) from None
    kind, place, project = query.get("kind") or "", query.get("place") or "", query.get("project") or None
    if (kind and kind not in outbound_log.KINDS) or (place and place not in locality.PLACES):
        raise ApiError(400, "invalid_request", _t("Filtre inconnu."))
    names = _names()
    found = outbound_log.entries(
        limit + 1, outbound_policy.NO_PROJECT if project == NO_PROJECT else project, kind, place
    )
    return {
        "entries": [dict(entry, project_name=names.get(entry.get("project", ""), "")) for entry in found[:limit]],
        "more": len(found) > limit,
    }


@route("GET", "/outbound/log/{id}/text", SESSION)
def outbound_text(request):
    """`{id, text}`: the exact text of a send, its secrets masked and its pictures replaced by their size and their
    fingerprint. 404 when it is unknown, too old or deleted."""
    text = outbound_log.payload(request.params["id"])
    if text is None:
        raise ApiError(404, "not_found", _t("Ce texte n'est plus gardé."))
    return {"id": request.params["id"], "text": text}


@route("DELETE", "/outbound/texts", CONFIGURATOR)
def delete_outbound_texts(request):
    """Delete the texts that left and keep the lines of the log. Answers `{deleted}`."""
    return {"deleted": outbound_log.delete_texts()}


@route("DELETE", "/outbound/log", CONFIGURATOR)
def clear_outbound_log(request):
    """Delete the whole log: the lines, the texts and the searches."""
    outbound_log.clear()
    return {"cleared": True}
