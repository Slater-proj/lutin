"""What Lutin learns goes through proposals that the person validates (V2 A-1, ADR 0024, LEARNING-001, MEMORY-007).

One cycle for everything learned: *proposed*, then *validated* or *refused*, then *undone* if needed. A proposal is a row
of the store (`proposals`, migration M-6): its kind, its target, the change, its evidence (where it comes from), its
origin, its confidence and the job that made it. Nothing reaches the memory without a validation, except a kind the
person switched to « automatic » (setting `learning_auto`): written at once, still listed here as validated by
« auto », and undoable. A secret never becomes a proposal; a proposal never targets the rules, the settings or the
code (SECURITY-013). Skills are never automatic (A-2).

Before M-6 there is no table: `ready()` is false and the memory tool writes as in 1.x (and P-2).
"""

from __future__ import annotations

import json
import re
import secrets
import sqlite3
from datetime import datetime

from .i18n import t as _t

# what a proposal may be (A-2 adds the skills, A-3 the curator's archive)
MEMORY_KINDS = ("fact", "preference", "decision", "lesson")
SKILL_ARCHIVE = "skill_archive"  # the curator's (A-3): move a skill nobody uses out of the model's list
SKILL_NEW = "skill_new"  # `/learn` (LEARNING-004): a skill drafted from a document, written when the person accepts
SKILL_MERGE = "skill_merge"  # the curator's (LEARNING-007): two duplicate skills made one, the other archived
KINDS = (*MEMORY_KINDS, SKILL_ARCHIVE, SKILL_NEW, SKILL_MERGE)
AUTOMATIC = MEMORY_KINDS  # the kinds the person may switch to « automatic » (never a skill)
STATES = ("proposed", "validated", "refused", "undone")
ORIGINS = ("observed", "inferred", "correction")
# the files learning never touches (SECURITY-013): Lutin's code, its rules and its settings
FORBIDDEN_PATHS = ("src/lutin/", "lutin/approval", "lutin/security", "reglages.json", "config.json", "policies")


def create_tables(connection: sqlite3.Connection) -> None:
    connection.execute(
        "CREATE TABLE IF NOT EXISTS proposals (id TEXT PRIMARY KEY, kind TEXT NOT NULL, target TEXT NOT NULL,"
        " change TEXT NOT NULL, evidence TEXT NOT NULL DEFAULT '{}', origin TEXT NOT NULL DEFAULT 'inferred',"
        " confidence REAL NOT NULL DEFAULT 0.5, job TEXT NOT NULL DEFAULT '', status TEXT NOT NULL DEFAULT 'proposed',"
        " created TEXT NOT NULL, decided TEXT, decided_by TEXT NOT NULL DEFAULT '', result TEXT NOT NULL DEFAULT '{}')"
    )
    connection.execute("CREATE INDEX IF NOT EXISTS proposals_by_status ON proposals (status, created)")
    # the versions of a skill (A-2): the first is recorded the first time a skill changes through the gate
    connection.execute(
        "CREATE TABLE IF NOT EXISTS skill_versions (skill TEXT NOT NULL, version INTEGER NOT NULL, text TEXT NOT NULL,"
        " author TEXT NOT NULL, source TEXT NOT NULL DEFAULT '', time TEXT NOT NULL, PRIMARY KEY (skill, version))"
    )


def ready() -> bool:
    from . import schema_migrations

    return schema_migrations.has("M-6")


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _as_dict(row) -> dict:
    keys = (
        "id",
        "kind",
        "target",
        "change",
        "evidence",
        "origin",
        "confidence",
        "job",
        "status",
        "created",
        "decided",
        "decided_by",
        "result",
    )
    item = dict(zip(keys, row, strict=True))
    for key in ("target", "change", "evidence", "result"):
        item[key] = json.loads(item[key] or "{}")
    return item


COLUMNS = "id, kind, target, change, evidence, origin, confidence, job, status, created, decided, decided_by, result"


def automatic(kind: str) -> bool:
    """True when the person switched this kind to « automatic » (setting `learning_auto`, a list of kinds)."""
    from .core_proxy import lazy_core as _m

    chosen = _m.settings().get("apprentissage_auto") or []
    return kind in AUTOMATIC and isinstance(chosen, list) and kind in chosen


def _state(status: str) -> str:
    """A state, as the sentences say it."""
    return {
        "proposed": _t("proposée"),
        "validated": _t("validée"),
        "refused": _t("refusée"),
        "undone": _t("défaite"),
    }.get(status, status)


def _check(kind: str, target: dict, change: dict, origin: str) -> None:
    from . import secret_detector

    if kind not in KINDS:
        raise ValueError(_t("Proposition : genre inconnu ({}).").format(kind))
    if origin not in ORIGINS:
        raise ValueError(_t("Proposition : origine inconnue ({}).").format(origin))
    text = json.dumps([target, change], ensure_ascii=False)
    if secret_detector.contains(text):
        raise ValueError(
            _t(
                "Ce texte contient ce qui ressemble à une clé : il ne devient pas une proposition (range-la dans les secrets)."
            )
        )
    skill = str(target.get("skill", ""))
    if kind == SKILL_ARCHIVE and (not re.fullmatch(r"skills/[^/\\]+", skill) or ".." in skill):
        raise ValueError(_t("Seule une skill de skills/ s'archive."))
    if kind == SKILL_NEW:
        from . import storage

        key = str(target.get("skill", ""))
        skill_text = change.get("skill_text")
        if not key.startswith("skills/") or not storage.RE_SKILL.match(key[len("skills/") :]):
            raise ValueError(_t("Une nouvelle skill s'écrit dans skills/, sous un nom de skill valide."))
        if not isinstance(skill_text, str) or not skill_text.strip() or len(skill_text) > 60000:
            raise ValueError(_t("Le texte de la skill est vide ou trop long (60 000 caractères au plus)."))
    if kind == SKILL_MERGE:
        from . import skill_merge

        skill_merge.check_proposal(target, change)
    path = str(target.get("path", "")).replace("\\", "/").lower()
    if path and any(part in path for part in FORBIDDEN_PATHS):
        raise ValueError(_t("Une proposition ne vise jamais les règles, les réglages ni le code de Lutin."))


def propose(
    kind: str,
    target: dict,
    change: dict,
    *,
    evidence: dict | None = None,
    origin: str = "inferred",
    confidence: float = 0.5,
    job: str = "",
    wait: bool = False,
) -> dict:
    """A new proposal; a kind switched to « automatic » is validated at once by « auto » (and stays undoable), unless
    `wait` (a decision that replaces another always waits for the person).
    Raises ValueError for a refused one (secret, unknown kind, forbidden target)."""
    from . import store

    _check(kind, target, change, origin)
    ident = secrets.token_hex(8)
    row = (
        ident,
        kind,
        json.dumps(target, ensure_ascii=False),
        json.dumps(change, ensure_ascii=False),
        json.dumps(evidence or {}, ensure_ascii=False),
        origin,
        float(confidence),
        job,
        "proposed",
        _now(),
    )
    with store.LOCK:
        store.connection().execute(
            "INSERT INTO proposals (id, kind, target, change, evidence, origin, confidence, job, status, created)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            row,
        )
    if automatic(kind) and not wait:
        return accept(ident, by="auto")
    return get(ident)


def get(ident: str) -> dict | None:
    from . import store

    with store.LOCK:
        row = store.connection().execute(f"SELECT {COLUMNS} FROM proposals WHERE id = ?", (ident,)).fetchone()
    return _as_dict(row) if row else None


def listing(status: str = "proposed", limit: int = 200, kind: str | tuple | None = None) -> list[dict]:
    """The proposals in a state, the newest first; `kind` keeps one kind, or a tuple of kinds."""
    from . import store

    kinds = (kind,) if isinstance(kind, str) else tuple(kind or ())
    where = " AND kind IN ({})".format(", ".join("?" * len(kinds))) if kinds else ""
    with store.LOCK:
        rows = (
            store.connection()
            .execute(
                f"SELECT {COLUMNS} FROM proposals WHERE status = ?{where} ORDER BY created DESC, rowid DESC LIMIT ?",
                (status, *kinds, int(limit)),
            )
            .fetchall()
        )
    return [_as_dict(row) for row in rows]


def _decide(ident: str, before: str, after: str, by: str, result: dict | None = None) -> dict:
    from . import store

    with store.LOCK:
        changed = (
            store.connection()
            .execute(
                "UPDATE proposals SET status = ?, decided = ?, decided_by = ?, result = ? WHERE id = ? AND status = ?",
                (after, _now(), by, json.dumps(result or {}, ensure_ascii=False), ident, before),
            )
            .rowcount
        )
    if not changed:
        found = get(ident)
        if found is None:
            raise LookupError(_t("Proposition introuvable."))
        raise ValueError(_t("Cette proposition est déjà {}.").format(_state(found["status"])))
    return get(ident)


def accept(ident: str, *, by: str = "user", text: str | None = None) -> dict:
    """Validate a proposal (its text edited first if `text` is given): the memory is written, its id kept in
    `result`, so that an undo forgets it."""
    from . import memory_store

    found = get(ident)
    if found is None:
        raise LookupError(_t("Proposition introuvable."))
    if found["status"] != "proposed":
        raise ValueError(_t("Cette proposition est déjà {}.").format(_state(found["status"])))
    if found["kind"] == SKILL_ARCHIVE:
        from . import curator

        if text is not None:
            raise ValueError(_t("Un archivage ne se modifie pas : accepte-le ou refuse-le."))
        return _decide(ident, "proposed", "validated", by, curator.archive(found["target"]["skill"]))
    if found["kind"] == SKILL_NEW:
        from . import skill_draft

        if by != "user":
            raise ValueError(_t("Une skill n'est jamais écrite sans ton accord."))
        return _decide(ident, "proposed", "validated", by, skill_draft.adopt(found, text))
    if found["kind"] == SKILL_MERGE:
        from . import skill_merge

        if by != "user":
            raise ValueError(_t("Une skill n'est jamais écrite sans ton accord."))
        return _decide(ident, "proposed", "validated", by, skill_merge.merge(found, text))
    change = dict(found["change"])
    if text is not None:
        _check(found["kind"], found["target"], {"text": text}, found["origin"])
        change["text"] = text
    target = found["target"]
    memory = memory_store.add(
        change.get("text", ""),
        author="user" if by == "user" else "model",
        source="proposal:" + ident,
        scope=target.get("scope", "user"),
        project=target.get("project", ""),
        kind=found["kind"],
        reason=_t("validée") if by == "user" else _t("automatique (réglage)"),
    )
    result = {"memory": memory["id"], "text": memory["text"]}
    if found["kind"] == "decision":
        from . import decision_log

        result.update(decision_log.apply_replacement(found, memory, by) if by == "user" else {})
    return _decide(ident, "proposed", "validated", by, result)


def refuse(ident: str, *, by: str = "user") -> dict:
    return _decide(ident, "proposed", "refused", by)


def undo(ident: str, *, by: str = "user") -> dict:
    """A validated proposal undone: its memory is forgotten (its history stays, and the memory centre can bring it
    back)."""
    from . import memory_store

    found = get(ident)
    if found is None:
        raise LookupError(_t("Proposition introuvable."))
    if found["status"] != "validated":
        raise ValueError(_t("Seule une proposition validée se défait."))
    if found["kind"] == SKILL_ARCHIVE:
        from . import curator

        curator.unarchive(found["target"]["skill"])
        return _decide(ident, "validated", "undone", by, found["result"])
    if found["kind"] == SKILL_NEW:
        from . import skill_draft

        skill_draft.withdraw(found)
        return _decide(ident, "validated", "undone", by, found["result"])
    if found["kind"] == SKILL_MERGE:
        from . import skill_merge

        skill_merge.unmerge(found)
        return _decide(ident, "validated", "undone", by, found["result"])
    memory = found["result"].get("memory")
    if memory and (memory_store.get(memory) or {}).get("status") == "active":
        memory_store.forget(memory, author=by, source="proposal:" + ident, reason=_t("proposition défaite"))
    if found["kind"] == "decision":
        from . import decision_log

        decision_log.undo_replacement(found, by)
    return _decide(ident, "validated", "undone", by, found["result"])
