"""/api/v1 observability: the replay of a stored conversation (OBS-002) and the local metrics (OBS-003).

Both read the events and traces the store keeps (ADR 0027) and change nothing: no tool is run, nothing is sent
anywhere. What they show is what the trace level kept (metadata: lengths and counts, never the text).
"""

from __future__ import annotations

from .. import replay, schema_migrations, traces
from ..i18n import t as _t
from .chat import _read
from .routing import SESSION, ApiError, route


def _stored() -> dict:
    migrated = schema_migrations.has("M-2")
    return {
        "stored": migrated,
        "notice": "" if migrated else _t("Les traces attendent la mise à jour des données (M-2)."),
    }


@route("GET", "/conversations/{id}/replay", SESSION)
def conversation_replay(request):
    """What the person saw in a conversation, turn by turn and step by step, rebuilt from the stored events:
    `{conversation, level, events, turns: [{turn, outcome, duration, failure, never_completed, steps}], stored,
    notice}`. `turn=N` keeps one turn (404 `not_found` past the last, 400 `invalid_request` for a bad number). Read-only:
    nothing is run again, a tool call without a result stays « never completed ». At the metadata level the steps hold
    lengths and counts, not the text. Empty before the data migration M-2; 404 for an unknown conversation."""
    identifier = request.params["id"]
    _read(identifier)
    wanted = request.query.get("turn")
    if wanted is not None and not (wanted.isdigit() and int(wanted) >= 1):
        raise ApiError(400, "invalid_request", _t("« turn » doit être un nombre entier positif."))
    built = replay.build(traces.read(identifier), identifier)
    if wanted is not None:
        built["turns"] = [item for item in built["turns"] if item["turn"] == int(wanted)]
        if not built["turns"]:
            raise ApiError(404, "not_found", _t("Ce tour n'existe pas dans la conversation."))
    return {**built, **_stored()}
