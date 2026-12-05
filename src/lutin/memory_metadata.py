"""The metadata of a memory, checked at the write path (MEMORY-005, ADR 0023).

A memory carries: its id, kind, text, status, version, dates (`memories`), and the rest of its metadata: scope, project,
confidence, importance, validity (`valid_until`), last use (`last_used`), owner agent (`owner`). Its provenance (who wrote it
and from where: author and source) is recorded in the first row of `memory_versions`, so that it is never rewritten with
the value.

Rules:

- `SCHEMA` lists each metadata field with its check; `problems` returns what is wrong, `memory_store` refuses a write
  with a problem. The schema names columns that all exist: no migration.
- A memory without provenance (no known author, no source) is refused. The memories written before the rule, with an empty
  source, are only reported (`without_provenance`): nothing is rewritten.
- What a model or an agent says about its own memory is never taken as exact: its confidence is capped at
  `GENERATED_CONFIDENCE` and its importance is not kept, so that a generated note never outranks what the person decided
  in the core read at every request (`memory_core`). A person's value is kept as given.
"""

from __future__ import annotations

import re
from datetime import datetime

from .i18n import t as _t

SCOPES = ("user", "project", "agent", "shared")
KINDS = ("fact", "preference", "decision", "lesson", "procedure", "reference")
AUTHORS = ("user", "model", "agent", "import")
STATUSES = ("active", "deleted")
GENERATED = ("model", "agent")  # the authors whose metadata is an estimate, never an exact value
GENERATED_CONFIDENCE = 0.8
IMPORTANCE_MAX = 10
OWNER_MAX = 80
SOURCE_MAX = 200


def _one_of(allowed: tuple):
    return lambda value: isinstance(value, str) and value in allowed


def _is_number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _confidence(value) -> bool:
    return _is_number(value) and 0 <= value <= 1


def _importance(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= IMPORTANCE_MAX


def _date(value) -> bool:
    """'' (none) or an ISO date, with or without a time."""
    if value == "":
        return True
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}(T\d{2}:\d{2}(:\d{2})?)?", value):
        return False
    try:
        datetime.fromisoformat(value)
    except ValueError:
        return False
    return True


def _text(limit: int):
    return lambda value: isinstance(value, str) and len(value) <= limit


SCHEMA = {
    "scope": _one_of(SCOPES),
    "kind": _one_of(KINDS),
    "status": _one_of(STATUSES),
    "project": _text(200),
    "confidence": _confidence,
    "importance": _importance,
    "valid_until": _date,
    "last_used": _date,
    "owner": _text(OWNER_MAX),
}


def problems(fields: dict) -> list[tuple[str, str]]:
    """What is wrong in the metadata `fields` (only the given ones are checked): [(field, sentence)]."""
    found = []
    for name, value in fields.items():
        check = SCHEMA.get(name)
        if check is None:
            found.append((name, _t("champ de mémoire inconnu : {}").format(name)))
        elif not check(value):
            found.append((name, _t("valeur refusée pour « {} »").format(name)))
    return found


def validate(fields: dict) -> None:
    """Raises ValueError, naming the fields, when `problems` finds any."""
    found = problems(fields)
    if found:
        raise ValueError(
            _t("Métadonnées de mémoire refusées : {}.").format(", ".join(sentence for _, sentence in found))
        )


def require_provenance(author, source) -> None:
    """A memory says who wrote it and from where: a known author and a source (a conversation, « page », a proposal,
    « MEMOIRE.md », another machine). Raises ValueError otherwise."""
    if author not in AUTHORS or not isinstance(source, str) or not source.strip() or len(source) > SOURCE_MAX:
        raise ValueError(
            _t("Cette mémoire n'a pas de provenance (qui l'a écrite, et d'où elle vient) : elle n'est pas gardée.")
        )


def generated_values(author: str, confidence, importance) -> tuple[float, int]:
    """The confidence and the importance to store. A person's are kept (1.0 and 0 by default); what a model or an agent
    gives is capped (confidence), or dropped (importance), and without a value its confidence is the cap."""
    if author not in GENERATED:
        return (1.0 if confidence is None else confidence), (0 if importance is None else importance)
    if confidence is None:
        return GENERATED_CONFIDENCE, 0
    return min(confidence, GENERATED_CONFIDENCE), 0


def provenance_of(ident: str) -> dict | None:
    """The author and the source of a memory: those of its first version. None when the memory does not exist."""
    from . import store

    with store.LOCK:
        row = (
            store.connection()
            .execute("SELECT author, source FROM memory_versions WHERE memory = ? AND version = 1", (ident,))
            .fetchone()
        )
    return {"author": row[0], "source": row[1]} if row else None


def without_provenance() -> list[dict]:
    """The memories (active or forgotten) whose first version has no source: written before the rule. Only reported."""
    from . import store

    with store.LOCK:
        cursor = store.connection().execute(
            "SELECT m.* FROM memories m JOIN memory_versions v ON v.memory = m.id AND v.version = 1"
            " WHERE trim(v.source) = '' ORDER BY m.created, m.rowid"
        )
        names = [column[0] for column in cursor.description]
        return [dict(zip(names, row, strict=True)) for row in cursor.fetchall()]
