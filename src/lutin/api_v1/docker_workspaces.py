"""/api/v1/docker-workspaces: the optional Docker workspace (ADR 0026, V2 X-2).

Reading is `session`: whether Docker is usable (and why not), the image and network settings in force, the Docker
workspaces and the containers that carry Lutin's labels. Opening one (from a project, or from an ephemeral workspace),
destroying one and cleaning up leftovers change what runs on the machine: `configurator`. Nothing is pulled: a missing
image is an error that says so.
"""

from __future__ import annotations

from .. import docker_workspace as _docker
from .. import ephemeral as _ephemeral
from .. import workspaces as _workspaces
from ..core_proxy import lazy_core as _m  # core imports this module back: see core_proxy
from ..i18n import t as _t
from .routing import CONFIGURATOR, SESSION, ApiError, route

_STATUS = {"not_found": 404, "unavailable": 503}


def _fail(error):
    return _STATUS.get(error.code, 400), {"error": {"code": error.code, "message": str(error)}}


@route("GET", "/docker-workspaces", SESSION)
def docker_list(request):
    """{"docker": {available, reason, message, version}, "image", "network", "workspaces": [...], "containers": [{id}]}.
    The containers are listed only when Docker answers."""
    status = _docker.detect()
    try:
        image, network = _docker.settings()
    except _docker.DockerError:
        image, network = "", False
    containers = []
    if status["available"]:
        try:
            containers = _docker.containers()
        except _docker.DockerError:
            containers = []
    return {
        "docker": dict(status, message=_docker.message(status)),
        "image": image,
        "network": network,
        "workspaces": [_docker.describe(record) for record in _docker.listing()],
        "containers": containers,
    }


@route("POST", "/docker-workspaces", CONFIGURATOR)
def docker_open(request):
    """Body {project: id of a project} or {ephemeral: id of an ephemeral workspace}, and `label`: 201 and the
    workspace. Its commands then run in a container (made at the first one)."""
    project, ephemeral = str(request.body.get("project") or ""), str(request.body.get("ephemeral") or "")
    if bool(project) == bool(ephemeral):
        raise ApiError(400, "bad_source", _t("Donne « project » ou « ephemeral » (un des deux)."))
    label = str(request.body.get("label") or "")
    try:
        if project:
            entry = _workspaces.by_id(_m.read_config(), project)
            if entry is None:
                raise ApiError(400, "unknown_project", _t("Choisis un de tes dossiers de travail."))
            return 201, _docker.open_workspace(entry["chemin"], "project", label or entry.get("nom") or "")
        meta = _ephemeral.read(ephemeral)
        return 201, _docker.open_workspace(meta["work"], "ephemeral", label or meta.get("label") or "")
    except _ephemeral.EphemeralError as error:
        return (404 if error.code == "not_found" else 400), {"error": {"code": error.code, "message": str(error)}}
    except _docker.DockerError as error:
        return _fail(error)


@route("POST", "/docker-workspaces/cleanup", CONFIGURATOR)
def docker_cleanup(request):
    """Remove the leftover containers (Lutin's labels, one of this installation's workspaces, not in use): {removed}."""
    try:
        return _docker.cleanup()
    except _docker.DockerError as error:
        return _fail(error)


@route("DELETE", "/docker-workspaces/{id}", CONFIGURATOR)
def docker_destroy(request):
    """Remove the workspace and its container; the folder itself is never touched."""
    try:
        return _docker.destroy(request.params["id"])
    except _docker.DockerError as error:
        return _fail(error)
