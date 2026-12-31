"""/api/v1 observability: the replay of a stored conversation (OBS-002), the local metrics (OBS-003) and the diagnostics
of jobs and workspaces (OBS-004) and the optional OTLP export of the traces (OBS-006).

Both read the events and traces the store keeps (ADR 0027) and change nothing: no tool is run, nothing is sent
anywhere. What they show is what the trace level kept (metadata: lengths and counts, never the text).
"""

from __future__ import annotations

from datetime import datetime

from .. import metrics, otlp_export, replay, schema_migrations, traces, workspace_doctor
from ..i18n import t as _t
from .chat import _read
from .routing import CONFIGURATOR, SESSION, ApiError, route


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


# What the page reads: the blockers cut any address that holds `/api/v1/metrics`.
@route("GET", "/local-figures", SESSION)
def local_figures(request):
    """Counts and durations computed from the stored events (nothing else is collected, nothing is sent): `{events,
    conversations, turns: {count, by_outcome, seconds}, tools: {name: {calls, completed, never_completed, failed, seconds}},
    models, engines, failures: {category: {count, by_event}}, tokens: {generated, context_peak, model_calls}, model_seconds,
    stored, notice}`; `seconds` is `{count, total, mean, max}` (no mean when nothing was measured). `conversation=` keeps
    one conversation (404 when unknown), `since=` (an ISO date or time) the turns that started at or after it (400 when it
    is not one). Tokens are the engine's own figures, absent for an engine that gives none; cost, RAM, CPU, GPU, workers
    and workspace times are not events yet. Empty before the data migration M-2."""
    since = request.query.get("since", "")
    if since:
        try:
            datetime.fromisoformat(since)
        except ValueError:
            raise ApiError(400, "invalid_request", _t("« since » doit être une date ou une heure ISO.")) from None
    identifier = request.query.get("conversation", "")
    if identifier:
        _read(identifier)
    events = traces.read(identifier) if identifier else traces.read_all(since)
    return {**metrics.compute(events, since), **_stored()}


@route("GET", "/metrics", SESSION)
def local_metrics(request):
    """The first name of `GET /local-figures`, with the same `conversation=` and `since=`, kept for the programs that
    read it."""
    return local_figures(request)


@route("GET", "/diagnostics", SESSION)
def diagnostics(request):
    """What runs or waits outside the conversation, read-only: `{jobs, ephemeral, docker, leftovers}`. `jobs`: the followed
    jobs (`count`, `running`, `finished`, `lost`, `log_bytes`, `items: [{id, state, seconds, exit, reason, log_bytes}]`);
    `ephemeral`: the ephemeral workspaces (`count`, `bytes`, `items: [{id, kind, bytes, size_complete, age_days,
    original_present, work_present}]`); `docker`: whether Docker answers (`available`, `reason`), the workspace records and,
    when it answers, the containers that carry Lutin's labels (`containers: [{id, workspace, state, size}]`). Each group
    has its `leftovers: [{kind, id}]` (a job whose state was never closed, an output without a state, an ephemeral workspace
    whose original is gone or whose copy is missing, a Docker record whose folder is gone, a container without its
    record, a damaged record); `leftovers` is their total. Nothing is stopped, removed or repaired, and no command, folder
    or label is reported. Docker is asked only to list (never when there is neither a record nor a Docker program)."""
    return workspace_doctor.diagnose()


@route("POST", "/conversations/{id}/otlp-export", CONFIGURATOR)
def export_conversation_traces(request):
    """Sends the turns of a conversation, now, to the OTLP collector the person configured (`otlp_endpoint`): `{"turn"?: N}`
    for one turn. `{spans, requests, turns}`. The export is off by default and needs `otlp_export` and an address (settings of
    whoever can configure Lutin); refused with 409 `otlp_off`, `otlp_offline` (strict offline mode, always),
    `otlp_bad_endpoint` or `otlp_remote_not_allowed` (the address is not this machine and `otlp_allow_remote` is off); 502
    `otlp_unreachable` when the collector cannot be reached or answers an error; 404 for an unknown conversation. The
    messages are never sent unless `otlp_content` is on, and then only what the trace level kept. Redirections are not
    followed."""
    body = request.body
    turn = body.get("turn")
    if set(body) - {"turn"} or not (
        turn is None or (isinstance(turn, int) and not isinstance(turn, bool) and turn >= 1)
    ):
        raise ApiError(400, "invalid_request", _t("Champs acceptés : {}.").format("turn"))
    identifier = request.params["id"]
    _read(identifier)
    try:
        return otlp_export.export(identifier, turn)
    except otlp_export.Refused as refused:
        raise ApiError(409, "otlp_" + refused.code, str(refused)) from None
    except (OSError, ValueError) as failed:
        raise ApiError(
            502, "otlp_unreachable", _t("Le collecteur OTLP n'a pas reçu l'export ({}).").format(failed)
        ) from None
