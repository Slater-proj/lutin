"""/api/v1/proposals: what Lutin learned and waits for the person's validation (V2 A-1, ADR 0024, LEARNING-001).

List the proposals by state, accept one (its text edited first if wanted), refuse it, or undo one already accepted.
Everything is written by `proposals`, which writes the memory through `memory_store`. Until the data update M-6, there
are no proposals: these routes answer 409 `proposals_not_migrated`.
"""

from __future__ import annotations

import re

from .. import curator, proposals
from ..i18n import t as _t
from .routing import CONFIGURATOR, ApiError, SESSION, route


def _require() -> None:
    if not proposals.ready():
        raise ApiError(
            409,
            "proposals_not_migrated",
            _t(
                "Les propositions arrivent avec la mise à jour des données : accepte-la dans Réglages, puis reviens ici."
            ),
        )


def _view(found: dict) -> dict:
    return {
        "id": found["id"],
        "kind": found["kind"],
        "target": found["target"],
        "text": found["change"].get("text", ""),
        "evidence": found["evidence"],
        "origin": found["origin"],
        "confidence": found["confidence"],
        "job": found["job"],
        "status": found["status"],
        "created_at": found["created"],
        "decided_at": found["decided"],
        "decided_by": found["decided_by"],
        "memory_id": found["result"].get("memory"),
    }


def _decide(request, action, allowed=()) -> dict:
    _require()
    ident = request.params["id"]
    body = request.body
    if set(body) - set(allowed):
        raise ApiError(400, "invalid_request", _t("Champs acceptés : {}.").format(", ".join(allowed) or "—"))
    if not re.fullmatch(r"[0-9a-f]{16}", ident):
        raise ApiError(404, "not_found", _t("Proposition introuvable."))
    try:
        return _view(action(ident, body))
    except LookupError as missing:
        raise ApiError(404, "not_found", str(missing)) from missing
    except ValueError as refused:
        raise ApiError(409, "conflict", str(refused)) from refused


@route("GET", "/proposals", SESSION)
def proposal_list(request):
    """The proposals in a state (`status`: proposed by default, validated, refused, undone), the newest first, and how
    many wait; `kind` keeps some kinds (comma-separated: the memory centre asks for the memory kinds, the skills for
    `skill_archive`)."""
    _require()
    status = request.query.get("status", "proposed")
    if status not in proposals.STATES:
        raise ApiError(400, "invalid_request", _t("État inconnu : {}.").format(", ".join(proposals.STATES)))
    kinds = tuple(item for item in request.query.get("kind", "").split(",") if item)
    if set(kinds) - set(proposals.KINDS):
        raise ApiError(400, "invalid_request", _t("Genre inconnu : {}.").format(", ".join(proposals.KINDS)))
    return {
        "proposals": [_view(found) for found in proposals.listing(status, kind=kinds)],
        "waiting": len(proposals.listing("proposed", kind=kinds)),
        "automatic": [kind for kind in proposals.AUTOMATIC if proposals.automatic(kind)],
    }


@route("POST", "/proposals/{id}/accept", SESSION)
def accept_proposal(request):
    """Validates a proposal; `{"text": "..."}` accepts it edited. The memory is written (409 when it was decided
    already, 400 when the edited text holds a secret)."""

    def action(ident, body):
        text = body.get("text")
        if text is not None and (not isinstance(text, str) or not text.strip()):
            raise ApiError(400, "invalid_request", _t("Le texte est vide."))
        try:
            return proposals.accept(ident, by="user", text=text)
        except ValueError as refused:
            if text is not None and proposals.get(ident) and proposals.get(ident)["status"] == "proposed":
                raise ApiError(400, "invalid_request", str(refused)) from refused
            raise

    return _decide(request, action, ("text",))


@route("POST", "/proposals/{id}/refuse", SESSION)
def refuse_proposal(request):
    """Refuses a proposal: nothing is written."""
    return _decide(request, lambda ident, body: proposals.refuse(ident, by="user"))


@route("POST", "/proposals/{id}/undo", SESSION)
def undo_proposal(request):
    """Undoes a validated proposal: its memory is forgotten (its history stays in the memory centre)."""
    return _decide(request, lambda ident, body: proposals.undo(ident, by="user"))


@route("POST", "/curator/run", CONFIGURATOR)
def run_curator(request):
    """The curator looks now (V2 A-3): `{"dry_run": true}` says what it would propose and changes nothing. Answers
    `{dry_run, found: [{skill, name, title, idle_days, last_used}], skipped: [{skill, reason}], proposals: [id]}`."""
    _require()
    body = request.body
    if set(body) - {"dry_run"} or not isinstance(body.get("dry_run", False), bool):
        raise ApiError(400, "invalid_request", _t("Champs acceptés : {}.").format("dry_run"))
    return curator.run(dry_run=body.get("dry_run", False))
