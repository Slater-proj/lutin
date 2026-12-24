"""The tree of summaries of a project, its Map tab (2.2 step 2, ADR 0038): what it holds, its state, « run now » and
« regenerate »."""

from __future__ import annotations

from .. import map_jobs, map_store
from .. import projects as _projects
from ..i18n import t as _t
from .routing import ApiError, CONFIGURATOR, SESSION, route


def _project(request) -> str:
    ident = request.params["id"]
    if not map_store.ready():
        raise ApiError(409, "map_not_migrated", _t("La carte attend la mise à jour des données (M-7)."))
    if _projects.get(ident) is None:
        raise ApiError(404, "not_found", _t("Projet inconnu."))
    return ident


def _view(ident: str) -> dict:
    found = map_jobs.tree(ident)
    return {
        "project": ident,
        "state": found["state"],
        "pending": found["pending"],
        "nodes": [
            {
                "id": node["id"],
                "level": node["level"],
                "parent": node["parent"],
                "title": node["title"],
                "summary": node["summary"],
                "sources": node["source_ids"],
                "model": node["model"],
                "updated": node["updated"],
                "fresh": node["fresh"],
            }
            for node in found["nodes"]
        ],
    }


@route("GET", "/projects/{id}/map", SESSION)
def project_map(request):
    """The tree of summaries of a project: `{project, state: "off" | "paused" | "on", pending, nodes: [{id, level, parent,
    title, summary, sources, model, updated, fresh}]}`. `sources`: the conversations and message ranges a node was
    written from. 404 for an unknown project, 409 `map_not_migrated` before M-7."""
    return _view(_project(request))


@route("PUT", "/projects/{id}/map/state", CONFIGURATOR)
def set_project_map_state(request):
    """`{"state": "off" | "paused" | "on"}`: off by default; `paused` keeps the tree and stops the work; `off` keeps the
    tree and no longer offers the tool `carte`. Answers the map."""
    ident = _project(request)
    value = request.body.get("state")
    if set(request.body) != {"state"} or value not in map_jobs.STATES:
        raise ApiError(400, "invalid_request", _t("Champ attendu : state ({}).").format(", ".join(map_jobs.STATES)))
    map_jobs.set_state(ident, value)
    return _view(ident)


@route("POST", "/projects/{id}/map/run", SESSION)
def run_project_map(request):
    """Run the map's work now, without waiting for the rest; never during an answer. 409 `map_off` when the map is off.
    Answers 202 `{started}`; `started` is false when the runner does not run in this Lutin (no background work)."""
    ident = _project(request)
    if map_jobs.state(ident) == map_jobs.OFF:
        raise ApiError(409, "map_off", _t("La carte de ce projet est désactivée."))
    map_jobs.run_now(ident)
    return 202, {"started": map_jobs.RUNNER["runner"] is not None}


@route("POST", "/projects/{id}/map/nodes/{node}/regenerate", SESSION)
def regenerate_project_map_node(request):
    """Write a node again, then what is above it, at the next work (run now when the map is not off). 404 for a node the
    project does not have. Answers the map."""
    ident = _project(request)
    try:
        map_jobs.regenerate(ident, request.params["node"])
    except KeyError:
        raise ApiError(404, "not_found", _t("Nœud inconnu.")) from None
    if map_jobs.state(ident) != map_jobs.OFF:
        map_jobs.run_now(ident)
    return _view(ident)


@route("GET", "/projects/{id}/decisions", SESSION)
def project_decisions(request):
    """The decisions of a project (ADR 0040): `{project, replaced: bool, decisions: [{id, text, date, source, replaces}]}`;
    with `?replaced=1` the replaced ones, each with `replaced_by` and `replaced_on`. `source` names the conversation and
    the messages a decision was drawn from (`{conversation, first, last}`; empty for a decision written by hand).
    404 for an unknown project, 409 `map_not_migrated` before M-7."""
    from .. import decision_log

    ident = _project(request)
    replaced = request.query.get("replaced") == "1"
    return {"project": ident, "replaced": replaced, "decisions": decision_log.listing(ident, replaced)}


@route("GET", "/projects/{id}/files", SESSION)
def project_changed_files(request):
    """The files the conversations of a project changed, for its map: `{project, more, files: [{path, date, changed_by:
    [{conversation, date}]}]}`, the last one changed first; `more`: how many were left out. Read from the requests that can
    still be undone. 404 for an unknown project, 409 `map_not_migrated` before M-7."""
    from .. import map_files

    ident = _project(request)
    files, more = map_files.listing(ident)
    return {"project": ident, "more": more, "files": files}
