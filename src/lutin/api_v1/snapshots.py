"""/api/v1/snapshots: snapshots of a working folder (V2 EXECUTION-007, ADR 0026 point 6).

Take one of a project or of an ephemeral workspace (never an arbitrary path), list them, read what changed since, and
restore all or chosen files. Listing and reading are `session`; taking and restoring are `configurator` (they write
files, in the data folder or in the project).
"""

from __future__ import annotations

from .. import ephemeral as _ephemeral
from .. import snapshots as _snapshots
from .. import workspaces as _workspaces
from ..core_proxy import lazy_core as _m  # core imports this module back: see core_proxy
from ..i18n import t as _t
from .routing import CONFIGURATOR, ApiError, SESSION, route


def _fail(error):
    if error.code == "not_found":
        raise ApiError(404, "not_found", str(error))
    if error.code == "too_large":
        raise ApiError(413, "too_large", str(error))
    raise ApiError(400, "path_refused", str(error))


@route("GET", "/snapshots", SESSION)
def snapshot_list(request):
    """{"snapshots": [{id, folder, label, reason, taken, partial, files, bytes}], limits}, the most recent first."""
    return {
        "snapshots": _snapshots.listing(),
        "max_files": _snapshots.MAX_FILES,
        "max_bytes": _snapshots.max_bytes(),
        "max_per_folder": _snapshots.max_per_folder(),
        "max_total_bytes": _snapshots.max_total(),
    }


@route("POST", "/snapshots", CONFIGURATOR)
def snapshot_take(request):
    """Body {project: id} or {ephemeral: id}, and `label`: 201 and the snapshot."""
    project, ephemeral = str(request.body.get("project") or ""), str(request.body.get("ephemeral") or "")
    if bool(project) == bool(ephemeral):
        raise ApiError(400, "bad_source", _t("Donne « project » ou « ephemeral » (un des deux)."))
    label = str(request.body.get("label") or "")
    if project:
        entry = _workspaces.by_id(_m.read_config(), project)
        if entry is None:
            raise ApiError(400, "unknown_project", _t("Choisis un de tes dossiers de travail."))
        path = entry["chemin"]
    else:
        try:
            path = _ephemeral.read(ephemeral)["work"]
        except _ephemeral.EphemeralError:
            raise ApiError(404, "not_found", _t("Espace éphémère inconnu.")) from None
    try:
        return 201, _snapshots.take(path, label, reason="manual")
    except _snapshots.SnapshotError as error:
        _fail(error)


@route("GET", "/snapshots/{id}/changes", SESSION)
def snapshot_changes(request):
    """{id, added, changed, deleted}: what changed in the folder since the snapshot."""
    try:
        return _snapshots.changes(request.params["id"])
    except _snapshots.SnapshotError as error:
        _fail(error)


@route("POST", "/snapshots/{id}/restore", CONFIGURATOR)
def snapshot_restore(request):
    """Body {files?: [relative paths]} (everything without it): {id, restored, removed, refused}."""
    files = request.body.get("files")
    if files is not None and (not isinstance(files, list) or not all(isinstance(f, str) for f in files)):
        raise ApiError(400, "bad_files", _t("« files » est une liste de chemins."))
    try:
        return _snapshots.restore(request.params["id"], files)
    except _snapshots.SnapshotError as error:
        _fail(error)
