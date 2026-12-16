"""What a person grants to one project ahead of time (2.2 step 7, ADR 0044): exact commands, edits in its main folder."""

from __future__ import annotations

from .. import project_permissions as _permissions
from .. import projects as _projects
from ..i18n import t as _t
from .routing import ApiError, CONFIGURATOR, SESSION, route


def _project(request) -> dict:
    found = _projects.get(request.params["id"])
    if found is None:
        raise ApiError(404, "not_found", _t("Projet inconnu."))
    return found


def _view(project: dict) -> dict:
    granted = _permissions.get(project["id"])
    folder = project["folders"][0] if project["folders"] else None
    proposed = _permissions.proposals(folder)
    return {
        "project": project["id"],
        "commands": granted["commands"],
        "edits": granted["edits"],
        "granted": granted["granted"],
        "applies": bool(granted["commands"] or granted["edits"]) and _permissions.applies(project["id"]),
        "proposed": [command for command in proposed if command not in granted["commands"]],
    }


@route("GET", "/projects/{id}/permissions", SESSION)
def project_permissions(request):
    """`{project, commands, edits, granted, proposed}`: the exact commands that run without asking in the project's main
    folder, whether edits there are allowed, when it was granted (0: never), whether the grant still applies (false
    once the project's main folder is no longer the one it was granted for), and the usual commands its files name that
    are not granted yet. 404 for an unknown project."""
    return _view(_project(request))


@route("PUT", "/projects/{id}/permissions", CONFIGURATOR)
def set_project_permissions(request):
    """`{"commands": [...], "edits": true | false}` replaces what is granted. A command holding a wildcard, a shell
    operator, a line break, or of the hardline list is refused: 400 `invalid_permission`. Answers the permissions."""
    project = _project(request)
    body = request.body
    if set(body) != {"commands", "edits"}:
        raise ApiError(400, "invalid_request", _t("Champs attendus : commands, edits."))
    try:
        _permissions.grant(project["id"], body["commands"], body["edits"])
    except ValueError as error:
        raise ApiError(400, "invalid_permission", str(error)) from None
    return _view(project)


@route("DELETE", "/projects/{id}/permissions", CONFIGURATOR)
def revoke_project_permissions(request):
    """Revoke everything granted to the project. Answers the permissions."""
    project = _project(request)
    _permissions.revoke(project["id"])
    return _view(project)
