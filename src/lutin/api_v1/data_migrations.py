"""The data migrations of V2 and the traces of a conversation (docs/v2/MIGRATION_AND_ROLLBACK.md, ADR 0027)."""

from __future__ import annotations

from .. import schema_migrations, traces
from ..i18n import t as _t
from .chat import _read
from .events import EVENTS
from .routing import CONFIGURATOR, SESSION, ApiError, route

TRACE_LEVELS = {"metadonnees": "metadata", "contenu": "content", "aucune": "off"}


@route("GET", "/data-migrations", SESSION)
def data_migrations(request):
    """The schema version of the data, what waits for the person's agreement ({name, version, adds, reads}), what was
    done ({name, done_at, report}), and whether the data folder is on a network share (then nothing is migrated)."""
    return schema_migrations.describe()


@route("POST", "/data-migrations", CONFIGURATOR)
def run_data_migrations(request):
    """The person agrees: a backup first (`backup`, in the data folder's `sauvegardes/`), then every migration that
    waits. `{done, backup, version}`; `done` is empty when nothing waited. 409 `migration_refused` when it cannot run
    here (network share, backup not written): nothing changed."""
    try:
        done = schema_migrations.run("page")
    except schema_migrations.Refused as refused:
        raise ApiError(409, "migration_refused", str(refused)) from None
    return done


@route("GET", "/conversations/{id}/trace", SESSION)
def conversation_trace(request):
    """The events of a conversation kept in the store, under their v1 type ({id, type, seq, time, task, workspace,
    correlation, category, duration, level, payload}), and the level in force. At the « metadata » level a payload
    holds lengths and counts, never the text; an event that no longer reads is a `damaged` stand-in at its place. Empty
    before the data migration M-2."""
    identifier = request.params["id"]
    _read(identifier)
    found = []
    for event in traces.read(identifier):
        known = EVENTS.get(event["type"])
        found.append(dict(event, type=known[0] if known else event["type"]))
    migrated = schema_migrations.has("M-2")
    return {
        "level": TRACE_LEVELS[traces.level()],
        "stored": migrated,
        "notice": "" if migrated else _t("Les traces attendent la mise à jour des données (M-2)."),
        "events": found,
    }
