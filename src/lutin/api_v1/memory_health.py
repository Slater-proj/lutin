"""/api/v1/memory-doctor: the diagnosis of the durable memory, and its reorganisation on the person's request (MEMORY-016);
/api/v1/memory-export and /memory-import: the memory of a project or of the person as one file (MEMORY-018).

Reading the diagnosis and its plan is SESSION. Running the plan, even as a dry run, and the rollback are CONFIGURATOR: they
change what the model reads. The diagnosis is deterministic (no model call). A real run takes a backup first and forgets
by versions, so nothing is lost; the rollback brings the memories back to the backup. Until M-4 there is no store: 409.
"""

from __future__ import annotations

from .. import memory_doctor as doctor
from .. import memory_portability as portability
from ..i18n import t as _t
from .memories import _require
from .routing import CONFIGURATOR, SESSION, ApiError, route


def _int(value, name: str) -> int:
    try:
        return max(0, int(value))
    except (TypeError, ValueError) as error:
        raise ApiError(400, "invalid_request", _t("Valeur inconnue pour « {} ».").format(name)) from error


@route("GET", "/memory-doctor", SESSION)
def memory_diagnosis(request):
    """`{diagnosis, plan, backups}`: the size, the duplicates, the contradictions, the broken references, the notes never
    used, the stale ones, what is read at every request, and what the doctor offers to forget (`num_ctx`: the window the
    always-loaded core is sized for). Nothing is changed."""
    _require()
    report = doctor.diagnose(num_ctx=_int(request.query.get("num_ctx", 0), "num_ctx"))
    return {"diagnosis": report, "plan": doctor.plan(report), "backups": doctor.backups()}


@route("POST", "/memory-doctor/apply", CONFIGURATOR)
def apply_memory_plan(request):
    """{"operations": [ids of the plan], "dry_run"?: true}: forgets what the person chose. `dry_run` is true unless the
    request says `false`: then the diff only. A real run writes the backup first and answers its name, the diff and
    what was forgotten (400 for an operation that is not in the plan)."""
    _require()
    body = request.body
    operations = body.get("operations")
    if (
        set(body) - {"operations", "dry_run"}
        or not isinstance(operations, list)
        or not all(isinstance(item, str) for item in operations)
        or not isinstance(body.get("dry_run", True), bool)
    ):
        raise ApiError(400, "invalid_request", _t("Champs acceptés : {}.").format("operations, dry_run"))
    try:
        return doctor.apply(operations, dry_run=body.get("dry_run", True))
    except ValueError as refused:
        raise ApiError(400, "invalid_request", str(refused)) from refused
    except doctor.BackupFailed as failed:
        raise ApiError(500, "backup_failed", str(failed)) from failed


@route("POST", "/memory-doctor/rollback", CONFIGURATOR)
def rollback_memory_plan(request):
    """{"backup": name}: brings the memories back to the state of a backup, by new versions."""
    _require()
    body = request.body
    if set(body) != {"backup"} or not isinstance(body["backup"], str):
        raise ApiError(400, "invalid_request", _t("Champs acceptés : {}.").format("backup"))
    try:
        return doctor.rollback(body["backup"])
    except ValueError as refused:
        raise ApiError(404, "not_found", str(refused)) from refused
    except doctor.BackupFailed as failed:
        raise ApiError(500, "backup_failed", str(failed)) from failed


@route("GET", "/memory-export", SESSION)
def export_memory(request):
    """The bundle of one memory: `?project=<id>` (the memory of that project) or nothing (the person's own). It holds
    every memory of it, the forgotten ones too, with its whole history and a hash; a text that holds a secret is left out
    and counted (`secrets_left_out`). Nothing is changed or sent."""
    _require()
    if set(request.query) - {"project"}:
        raise ApiError(400, "invalid_request", _t("Champs acceptés : {}.").format("project"))
    project = request.query.get("project", "")
    try:
        return portability.export_bundle("project" if project else "user", project)
    except ValueError as refused:
        raise ApiError(400, "invalid_request", str(refused)) from refused


@route("POST", "/memory-import", CONFIGURATOR)
def import_memory(request):
    """{"bundle": {...}, "dry_run"?: true}: reconciles an exported memory with this one. A dry run (the default) says what
    would come in, what is identical, what conflicts (never overwritten) and what is refused; `"dry_run": false` brings in the
    new memories with their history. 400 for a file that is not a memory export or was altered."""
    _require()
    body = request.body
    if set(body) - {"bundle", "dry_run"} or "bundle" not in body or not isinstance(body.get("dry_run", True), bool):
        raise ApiError(400, "invalid_request", _t("Champs acceptés : {}.").format("bundle, dry_run"))
    try:
        return portability.import_bundle(body["bundle"], dry_run=body.get("dry_run", True))
    except ValueError as refused:
        raise ApiError(400, "invalid_request", str(refused)) from refused
