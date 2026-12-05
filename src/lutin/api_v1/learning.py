"""/api/v1/learning/timeline and /api/v1/skill-archive: what Lutin learned, and the skills the curator archived (V2 A-4,
UI-003, ADR 0024).

The timeline reads the store after the data update M-6 (409 `proposals_not_migrated` before it). The archive is the
folder `skills/archive/` of the work folder: it needs no data update.
"""

from __future__ import annotations

from .. import learning, proposals
from ..i18n import t as _t
from .routing import CONFIGURATOR, ApiError, SESSION, route


@route("GET", "/learning/timeline", SESSION)
def learning_timeline(request):
    """`{events}`, the newest first (`limit`, 1 to 500, 100 by default): each decided proposal (`type` proposal: `id`,
    `kind`, `text`, `status`, `by`) and each skill version (`type` skill_version: `skill`, `version`, `by`, `source`,
    `deleted`), all with their `time`."""
    if not proposals.ready():
        raise ApiError(
            409,
            "proposals_not_migrated",
            _t(
                "Les propositions arrivent avec la mise à jour des données : accepte-la dans Réglages, puis reviens ici."
            ),
        )
    try:
        limit = int(request.query.get("limit", "100"))
    except ValueError:
        limit = 0
    if not 1 <= limit <= 500:
        raise ApiError(400, "invalid_request", _t("« limit » va de 1 à 500."))
    return {"events": learning.timeline(limit)}


@route("GET", "/skill-archive", SESSION)
def skill_archive(request):
    """The archived skills: `{skills: [{name, title}]}`."""
    return {"skills": learning.archived()}


@route("POST", "/skill-archive/{name}/restore", CONFIGURATOR)
def restore_archived_skill(request):
    """An archived skill comes back to the list (its archive proposal, if any, is undone). 404 when it is not in the
    archive, 409 when a skill of that name is there already."""
    if request.body:
        raise ApiError(400, "invalid_request", _t("Champs acceptés : {}.").format("—"))
    try:
        learning.put_back(request.params["name"])
    except LookupError as missing:
        raise ApiError(404, "not_found", str(missing)) from missing
    except ValueError as refused:
        raise ApiError(409, "conflict", str(refused)) from refused
    return {"skills": learning.archived()}
