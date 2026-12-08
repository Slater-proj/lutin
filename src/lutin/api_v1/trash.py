"""/api/v1/trash: the files Lutin's own tools deleted (V2 SECURITY-004).

Listing is `session`; restoring a file to its place and emptying the trash are `configurator` (they write or remove
files).
"""

from __future__ import annotations

from .. import trash as _trash
from .routing import CONFIGURATOR, ApiError, SESSION, route


def _fail(error):
    if error.code == "not_found":
        raise ApiError(404, "not_found", str(error))
    if error.code == "exists":
        raise ApiError(409, "exists", str(error))
    raise ApiError(400, "path_refused", str(error))


@route("GET", "/trash", SESSION)
def trash_list(request):
    """{"items": [{id, path, root, relative, size, deleted, reason, conversation, occupied}], max_bytes, max_days}."""
    return {"items": _trash.listing(), "max_bytes": _trash.max_bytes(), "max_days": _trash.max_days()}


@route("POST", "/trash/{id}/restore", CONFIGURATOR)
def trash_restore(request):
    """Put the file back where it was: the item. 409 `exists` when a file is there now (never overwritten)."""
    try:
        return _trash.restore(request.params["id"])
    except _trash.TrashError as error:
        _fail(error)


@route("DELETE", "/trash", CONFIGURATOR)
def trash_empty(request):
    """Remove every item for good: {"removed": n}."""
    return {"removed": _trash.empty()}
