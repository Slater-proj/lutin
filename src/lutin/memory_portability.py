"""Export and import of durable memory (MEMORY-018, ADR 0023): the memory of one project, or of the person, as one JSON
bundle that carries its whole history and an integrity hash, and comes back identical on another machine.

- `export_bundle(scope, project)` reads the memories of one scope and project (the forgotten ones too) with every
  version (author, source, reason, time), and seals them with a SHA-256 hash. A memory whose text, or any of whose
  versions, holds a secret (`secret_detector`) is left out and counted; a memory may name a secret, never contain one,
  and no secret value lives in the memory tables, so none is exported. The bundle holds no folder, no instruction and no
  setting of the project, only its name.
- `import_bundle(bundle, dry_run=True)` checks the format and the hash first, then each memory (columns, metadata, no secret,
  a provenance, a complete history), then reconciles with what is here: a memory already here and identical is left; a
  memory here that differs is a *conflict*, reported with who is newer and **never overwritten**; the rest comes in with
  its versions as they were written, in one transaction. The same text under another id is flagged (`same_text`), not
  merged: the memory doctor shows it. A dry run (the default) writes nothing.
- The hash does not depend on how a number is written: a file saved through JavaScript turns `1.0` into `1`, so integral
  floats are hashed as integers (`seal`). A bundle sealed before that (every number written as Python wrote it) is still
  accepted (`_legacy_seal`).
- Nothing is sent anywhere and nothing is synchronised: the bundle is a file the person carries and chooses to import.
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime

from . import memory_metadata, memory_store, secret_detector, store
from .i18n import t as _t

FORMAT = "lutin-memory"
VERSION = 1
MAX_MEMORIES = 100_000
_HASH_SKIPS = ("sha256", "exported")  # the hash covers the memory, not the moment of the export


def _canonical(value):
    """The value with every integral float written as an integer, whatever its depth: 1.0 and 1 are one number.

    JSON has one kind of number; Python keeps 1.0 and 1 apart, and JavaScript writes 1.0 as 1, so a hash over the Python
    text of a bundle that went through a JavaScript save would not match. Anything else is left as it is."""
    if isinstance(value, float):
        return int(value) if value.is_integer() else value
    if isinstance(value, dict):
        return {key: _canonical(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_canonical(item) for item in value]
    return value


def _digest(body) -> str:
    return hashlib.sha256(json.dumps(body, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()


def _body(bundle: dict) -> dict:
    return {key: value for key, value in bundle.items() if key not in _HASH_SKIPS}


def seal(bundle: dict) -> str:
    """The SHA-256 of the bundle without its hash and its export time, numbers in their canonical form (1.0 is 1)."""
    return _digest(_canonical(_body(bundle)))


def _legacy_seal(bundle: dict) -> str:
    """The hash as it was made before the numbers were canonical (the text Python wrote, 1.0 kept): bundles exported by
    an earlier Lutin carry it and must still be imported."""
    return _digest(_body(bundle))


def _loads(text):
    return json.loads(text) if text else None


def _version_texts(version: dict) -> list[str]:
    """Every free text of one version: the memory's text before and after, the source, the reason."""
    texts = [str(version.get("source", "")), str(version.get("reason", ""))]
    for side in ("before", "after"):
        state = version.get(side)
        if isinstance(state, dict):
            texts.append(str(state.get("text", "")))
    return texts


def _has_secret(memory: dict, versions: list[dict]) -> bool:
    texts = [str(memory.get("text", "")), *(t for v in versions for t in _version_texts(v))]
    return any(secret_detector.contains(text) for text in texts)


def export_bundle(scope: str, project: str = "") -> dict:
    """The bundle of one scope (and project). ValueError for an unknown scope, or a project scope without a project."""
    if scope not in memory_store.SCOPES or (scope == "project") != bool(project):
        raise ValueError(_t("Portée à exporter inconnue : dis « user » ou « project » avec un projet."))
    from . import projects

    with store.LOCK:
        connection = store.connection()
        cursor = connection.execute(
            "SELECT {} FROM memories WHERE scope = ? AND project = ? ORDER BY created, rowid".format(
                ", ".join(memory_store.COLUMNS)
            ),
            (scope, project),
        )
        rows = [dict(zip(memory_store.COLUMNS, row, strict=True)) for row in cursor.fetchall()]
        by_memory: dict[str, list[dict]] = {row["id"]: [] for row in rows}
        for ident in by_memory:
            cursor = connection.execute(
                "SELECT {} FROM memory_versions WHERE memory = ? ORDER BY version".format(
                    ", ".join(memory_store.VERSION_COLUMNS)
                ),
                (ident,),
            )
            for values in cursor.fetchall():
                version = dict(zip(memory_store.VERSION_COLUMNS, values, strict=True))
                version["before"], version["after"] = _loads(version["before"]), _loads(version["after"])
                by_memory[ident].append(version)
    kept, versions, left_out = [], [], 0
    for row in rows:
        if _has_secret(row, by_memory[row["id"]]):
            left_out += 1
            continue
        kept.append(row)
        versions.extend(by_memory[row["id"]])
    found = projects.get(project) if project else None
    bundle = {
        "format": FORMAT,
        "version": VERSION,
        "exported": datetime.now().isoformat(timespec="seconds"),
        "scope": scope,
        "project": project,
        "project_name": found["name"] if found else "",
        "memories": kept,
        "versions": versions,
        "secrets_left_out": left_out,
    }
    bundle["sha256"] = seal(bundle)
    return bundle


def _check_bundle(bundle) -> None:
    """The format and the hash, before anything is read. ValueError otherwise."""
    if not isinstance(bundle, dict) or bundle.get("format") != FORMAT:
        raise ValueError(_t("Ce fichier n'est pas une mémoire exportée par Lutin."))
    if bundle.get("version") != VERSION:
        raise ValueError(
            _t("Cette version de l'export de mémoire n'est pas connue ({}).").format(bundle.get("version"))
        )
    memories, versions = bundle.get("memories"), bundle.get("versions")
    if (
        not isinstance(memories, list)
        or not isinstance(versions, list)
        or len(memories) > MAX_MEMORIES
        or bundle.get("scope") not in memory_store.SCOPES
        or not isinstance(bundle.get("project"), str)
    ):
        raise ValueError(_t("Ce fichier de mémoire est incomplet."))
    if bundle.get("sha256") not in (seal(bundle), _legacy_seal(bundle)):
        raise ValueError(
            _t("Ce fichier de mémoire a été modifié ou abîmé (son empreinte ne correspond pas) : il n'est pas importé.")
        )


def _problem(bundle: dict, row, history: list[dict]) -> str:
    """Why a memory of the bundle is refused ('' when it is fine)."""
    if not isinstance(row, dict) or set(row) != set(memory_store.COLUMNS):
        return "columns"
    if not isinstance(row["id"], str) or not re.fullmatch(r"[0-9a-f]{16}", row["id"]):
        return "columns"
    if (row["scope"], row["project"]) != (bundle["scope"], bundle["project"]):
        return "scope"
    if not isinstance(row["text"], str) or not row["text"].strip() or len(row["text"]) > memory_store.WRITTEN_MAX:
        return "text"
    if not isinstance(row["version"], int) or isinstance(row["version"], bool) or row["version"] < 1:
        return "history"
    if not isinstance(row["created"], str) or not isinstance(row["updated"], str):
        return "columns"
    if memory_metadata.problems({key: row[key] for key in memory_metadata.SCHEMA}):
        return "metadata"
    if [v.get("version") for v in history] != list(range(1, row["version"] + 1)):
        return "history"
    if any(set(v) != set(memory_store.VERSION_COLUMNS) or not isinstance(v.get("author"), str) for v in history):
        return "history"
    try:
        memory_metadata.require_provenance(history[0]["author"], history[0]["source"])
    except ValueError:
        return "provenance"
    if _has_secret(row, history):
        return "secret"
    return ""


def _dump(state):
    return None if state is None else json.dumps(state, ensure_ascii=False)


def _moved(bundle: dict, project: str) -> dict:
    """The bundle of a project scope given to another project (the export of a project imported on another machine,
    where its id differs, `project_transfer`): the scope's project in every memory and in the state each version keeps,
    so a restore later stays in the project it came into. Called after the hash was checked on the bundle as made."""
    moved = dict(bundle, project=project)
    moved["memories"] = [dict(row, project=project) if isinstance(row, dict) else row for row in bundle["memories"]]
    versions = []
    for version in bundle["versions"]:
        if isinstance(version, dict):
            version = dict(version)
            for side in ("before", "after"):
                if isinstance(version.get(side), dict) and "project" in version[side]:
                    version[side] = dict(version[side], project=project)
        versions.append(version)
    moved["versions"] = versions
    return moved


def import_bundle(bundle, dry_run: bool = True, project: str | None = None) -> dict:
    """Reconciles a bundle with this store and, unless `dry_run`, brings in what is new. Returns
    {dry_run, imported, would_import, identical, conflicts: [{memory, reason}], refused: [{memory, reason}], same_text}.
    ValueError (nothing read) for a bundle that is not one, was altered, or has an unknown version. `project`: the
    project a bundle of a project scope goes into, when it is not the one it was exported from."""
    _check_bundle(bundle)
    if project is not None and bundle["scope"] == "project" and project != bundle["project"]:
        bundle = _moved(bundle, project)
    history: dict[str, list[dict]] = {}
    for version in bundle["versions"]:
        if isinstance(version, dict) and isinstance(version.get("memory"), str):
            history.setdefault(version["memory"], []).append(version)
    for versions in history.values():
        versions.sort(key=lambda v: v["version"] if isinstance(v.get("version"), int) else 0)
    fresh, identical, conflicts, refused, same_text = [], 0, [], [], []
    taken = {memory_store._same(m["text"]): m["id"] for m in memory_store.listing(bundle["scope"], bundle["project"])}
    for row in bundle["memories"]:
        ident = row.get("id") if isinstance(row, dict) else None
        why = _problem(bundle, row, history.get(ident, []))
        if why:
            refused.append({"memory": ident, "reason": why})
            continue
        local = memory_store.get(ident)
        if local is None:
            fresh.append(row)
            if memory_store._same(row["text"]) in taken and row["status"] == "active":
                same_text.append({"memory": ident, "local": taken[memory_store._same(row["text"])]})
        elif all(local[column] == row[column] for column in memory_store.COLUMNS):
            identical += 1
        else:
            newer = "local_newer" if local["version"] > row["version"] else "bundle_newer"
            conflicts.append({"memory": ident, "reason": newer if local["version"] != row["version"] else "diverged"})
    report = {
        "dry_run": dry_run,
        "imported": 0,
        "would_import": len(fresh),
        "identical": identical,
        "conflicts": conflicts,
        "refused": refused,
        "same_text": same_text,
    }
    if not dry_run and fresh:
        records = [
            dict(version, before=_dump(version["before"]), after=_dump(version["after"]))
            for row in fresh
            for version in history[row["id"]]
        ]
        report["imported"] = memory_store.import_records(fresh, records)
    return report
