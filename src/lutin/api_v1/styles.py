"""/api/v1/styles: the styles of answer kept under a name, to be used in another conversation (`lutin.answer_style`).

Reading is `session` (the Chat lists them); keeping and deleting are `configurator`, for the person at this machine. A
conversation takes a style with `PATCH /conversations/{id}/options` `{"style": {...}}`: it holds its own copy."""

from __future__ import annotations

from .. import answer_style
from .routing import CONFIGURATOR, SESSION, ApiError, route


@route("GET", "/styles", SESSION)
def list_styles(request):
    """`{styles: [{name, instruction?, model?, effort?, sampling?}], limits}`, by name; `limits`: the lowest and the
    highest value of each number of `sampling`."""
    return {
        "styles": answer_style.listing(),
        "limits": {name: list(bounds) for name, bounds in answer_style.NUMBERS.items()},
    }


@route("PUT", "/styles/{name}", CONFIGURATOR)
def keep_style(request):
    """`{instruction?, model?, effort?, sampling?}` keeps a style under this name, in place of the one that had it. Answers
    the style; 400 `invalid_request` with why."""
    try:
        return answer_style.write(request.params["name"], request.body)
    except ValueError as refused:
        raise ApiError(400, "invalid_request", str(refused)) from refused


@route("DELETE", "/styles/{name}", CONFIGURATOR)
def delete_style(request):
    """Removes a kept style; the conversations that use it keep their copy. 404 for one that does not exist."""
    try:
        answer_style.delete(request.params["name"])
    except ValueError as refused:
        raise ApiError(404, "not_found", str(refused)) from refused
    return {"ok": True}
