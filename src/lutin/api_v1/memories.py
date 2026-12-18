"""/api/v1/memories: the memory centre (ADR 0023, UI-002). Browse and search the durable memory, read where each memory
comes from and every version, change, forget, restore an older version, or delete for real.

Everything is written by `memory_store`, the one writer. Until the person agreed to the data update M-4, the memory is
still the notes of MEMOIRE.md (`/notes`): these routes answer 409 `memory_not_migrated`.
"""

from __future__ import annotations

import re

from .. import memory_store, storage
from ..i18n import t as _t
from .routing import ApiError, CONFIGURATOR, SESSION, route

_FIELDS = ("text", "kind", "scope", "project")


def _require() -> None:
    if not storage._memory_in_store():
        raise ApiError(
            409,
            "memory_not_migrated",
            _t(
                "La mémoire avec son historique arrive avec la mise à jour des données : accepte-la dans Réglages, puis reviens ici. En attendant, les notes restent celles de MEMOIRE.md."
            ),
        )


def _view(memory: dict) -> dict:
    return {
        "id": memory["id"],
        "scope": memory["scope"],
        "project": memory["project"],
        "kind": memory["kind"],
        "text": memory["text"],
        "status": memory["status"],
        "importance": memory["importance"],
        "created_at": memory["created"],
        "updated_at": memory["updated"],
        "version": memory["version"],
    }


def _found(request) -> dict:
    _require()
    ident = request.params["id"]
    memory = memory_store.get(ident) if re.fullmatch(r"[0-9a-f]{16}", ident) else None
    if memory is None:
        raise ApiError(404, "not_found", _t("Mémoire introuvable."))
    return memory


def _body(request, allowed: tuple, required: tuple = ()) -> dict:
    body = request.body
    if set(body) - set(allowed) or any(key not in body for key in required):
        raise ApiError(400, "invalid_request", _t("Champs acceptés : {}.").format(", ".join(allowed)))
    if any(not isinstance(body[key], str) for key in body if key in _FIELDS):
        raise ApiError(400, "invalid_request", _t("Champs acceptés : {}.").format(", ".join(allowed)))
    return body


def _write(action):
    try:
        return action()
    except LookupError as missing:
        raise ApiError(404, "not_found", str(missing)) from missing
    except ValueError as refused:
        raise ApiError(400, "invalid_request", str(refused)) from refused


@route("GET", "/memories", SESSION)
def memories(request):
    """The memories of a scope (`scope`, default user; `project`; `all` for every scope and project), the oldest first; `status=deleted` lists the forgotten
    ones, which can be restored; `q` searches them by words (the active ones, or the forgotten ones with `status=deleted`),
    the best first."""
    _require()
    query = request.query
    scope = query.get("scope", "user")
    if (scope != "all" and scope not in memory_store.SCOPES) or query.get("status", "active") not in (
        "active",
        "deleted",
    ):
        raise ApiError(400, "invalid_request", _t("Portée ou état inconnu."))
    if query.get("q", "").strip():
        found = memory_store.search(
            query["q"], scope=None if scope == "all" else scope, limit=50, status=query.get("status", "active")
        )
    elif scope == "all":
        found = memory_store.listing_all(query.get("status", "active"))
    else:
        found = memory_store.listing(scope, query.get("project", ""), query.get("status", "active"))
    return {"memories": [_view(memory) for memory in found]}


@route("GET", "/memories/{id}", SESSION)
def memory(request):
    """One memory and its whole history: each version with its author (user, model, agent, import), its source (a
    conversation, a mission, MEMOIRE.md, another machine), its reason and the fields before and after."""
    found = _found(request)
    return dict(_view(found), history=memory_store.history(found["id"]))


@route("POST", "/memories", SESSION)
def add_memory(request):
    """{"text", "kind"?, "scope"?, "project"?}: a memory written by the person. A text that holds a key or a password
    is refused (400): keep the secret in the secrets and write its name."""
    _require()
    body = _body(request, _FIELDS, ("text",))
    added = _write(
        lambda: memory_store.add(
            body["text"],
            author="user",
            source="page",
            kind=body.get("kind", "fact"),
            scope=body.get("scope", "user"),
            project=body.get("project", ""),
        )
    )
    return 201, _view(added)


@route("PATCH", "/memories/{id}", SESSION)
def change_memory(request):
    """{"text"?, "kind"?, "scope"?, "project"?}: a new version; what is not given stays."""
    found = _found(request)
    body = _body(request, _FIELDS)
    return _view(_write(lambda: memory_store.change(found["id"], author="user", source="page", **body)))


@route("DELETE", "/memories/{id}", SESSION)
def forget_memory(request):
    """Forgets a memory: it leaves the context and MEMOIRE.md, its history stays, and a restore brings it back."""
    found = _found(request)
    return _view(_write(lambda: memory_store.forget(found["id"], author="user", source="page")))


@route("POST", "/memories/{id}/restore", SESSION)
def restore_memory(request):
    """{"version": n}: a new version equal to version n (a forgotten memory comes back)."""
    found = _found(request)
    body = _body(request, ("version",), ("version",))
    if not isinstance(body["version"], int) or isinstance(body["version"], bool):
        raise ApiError(400, "invalid_request", _t("Champs acceptés : {}.").format("version"))
    return _view(_write(lambda: memory_store.restore(found["id"], body["version"], author="user")))


@route("POST", "/memories/{id}/purge", CONFIGURATOR)
def purge_memory(request):
    """{"confirm": true}: deletes the memory and its whole history for real (a secret written by mistake). Configurator
    right: it erases history a paired device could not get back. It cannot be undone; without the confirmation nothing happens (400 `confirmation_needed`)."""
    found = _found(request)
    if request.body != {"confirm": True}:
        raise ApiError(
            400,
            "confirmation_needed",
            _t('Supprimer pour de vrai efface aussi l\'historique, sans retour possible : envoie {"confirm": true}.'),
        )
    _write(lambda: memory_store.purge(found["id"]))
    return {"purged": found["id"]}
