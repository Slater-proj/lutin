"""/api/v1/ephemeral-workspaces: a copy of a working folder for a task (ADR 0026, V2 X-1).

Open one from a project (a working folder already in Lutin's list, never an arbitrary path), read what the task changed (with the
conflicts: files the original changed meanwhile), merge all or chosen files into the original, destroy it. Opening,
merging and destroying are `configurator`: they write files. Reading is `session`.
"""

from __future__ import annotations

from .. import ephemeral as _ephemeral
from .. import workspaces as _workspaces
from ..core_proxy import lazy_core as _m  # core imports this module back: see core_proxy
from ..i18n import t as _t
from .routing import CONFIGURATOR, ApiError, SESSION, route


def _fail(error):
    return 404 if error.code == "not_found" else 400, {"error": {"code": error.code, "message": str(error)}}


@route("GET", "/ephemeral-workspaces", SESSION)
def ephemeral_list(request):
    """{"workspaces": [{id, kind, original, work, branch, label, opened}]}."""
    return {"workspaces": [_ephemeral.describe(meta) for meta in _ephemeral.listing()]}


@route("POST", "/ephemeral-workspaces", CONFIGURATOR)
def ephemeral_open(request):
    """Body {project: id of a project, label?}: 201 and the workspace. A git repository gives a worktree."""
    entry = _workspaces.by_id(_m.read_config(), str(request.body.get("project") or ""))
    if entry is None:
        raise ApiError(400, "unknown_project", _t("Choisis un de tes dossiers de travail."))
    try:
        return 201, _ephemeral.open_workspace(entry["chemin"], str(request.body.get("label") or entry.get("nom") or ""))
    except _ephemeral.EphemeralError as error:
        return _fail(error)


@route("GET", "/ephemeral-workspaces/{id}/changes", SESSION)
def ephemeral_changes(request):
    """{id, added, changed, deleted, conflicts}: relative paths."""
    try:
        return _ephemeral.diff(request.params["id"])
    except _ephemeral.EphemeralError as error:
        return _fail(error)


@route("GET", "/ephemeral-workspaces/{id}/diff", SESSION)
def ephemeral_file_diff(request):
    """`?path=`: {path, how, text, readable}: the lines a changed file gained and lost (`readable` false: not text, or too
    long)."""
    try:
        return _ephemeral.text_diff(request.params["id"], request.query.get("path") or "")
    except _ephemeral.EphemeralError as error:
        return _fail(error)


@route("POST", "/ephemeral-workspaces/{id}/merge", CONFIGURATOR)
def ephemeral_merge(request):
    """Body {files?: [relative paths]} (all the changes without it): {applied, conflicts, refused}."""
    files = request.body.get("files")
    if files is not None and (not isinstance(files, list) or not all(isinstance(f, str) for f in files)):
        raise ApiError(400, "bad_files", _t("« files » est une liste de chemins."))
    try:
        return _ephemeral.merge(request.params["id"], files)
    except _ephemeral.EphemeralError as error:
        return _fail(error)


@route("DELETE", "/ephemeral-workspaces/{id}", CONFIGURATOR)
def ephemeral_destroy(request):
    """Remove the workspace: only what Lutin made; the original is checked before and after."""
    try:
        return _ephemeral.destroy(request.params["id"])
    except _ephemeral.EphemeralError as error:
        return _fail(error)
