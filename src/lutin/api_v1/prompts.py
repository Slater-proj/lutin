"""/api/v1/prompts: the prompt library, texts saved under a name and called with a slash in the Chat.

Reading is `session` (the Chat lists them and `/project-commands/{name}` gives their text); saving and deleting are
`configurator`, for the person at this machine. See `lutin.prompt_library` for the rules."""

from __future__ import annotations

from .. import prompt_library
from ..i18n import t as _t
from .routing import CONFIGURATOR, SESSION, ApiError, route


@route("GET", "/prompts", SESSION)
def list_prompts(request):
    """`{prompts: [{name, description, text}]}`, by name."""
    return {"prompts": prompt_library.listing()}


@route("PUT", "/prompts/{name}", CONFIGURATOR)
def save_prompt(request):
    """`{"text": "..."}` saves the prompt (or replaces it); the name is lower-cased. `$ARGUMENTS` and `$1`, `$2`... are
    filled when it is called. Answers `{name, created}`; 400 `invalid_request` with why."""
    if set(request.body) != {"text"}:
        raise ApiError(400, "invalid_request", _t("Champs acceptés : {}.").format("text"))
    name = request.params["name"].lower()
    try:
        created = prompt_library.write(name, request.body["text"])
    except ValueError as refused:
        raise ApiError(400, "invalid_request", str(refused)) from refused
    return {"name": name, "created": created}


@route("DELETE", "/prompts/{name}", CONFIGURATOR)
def delete_prompt(request):
    """Removes a prompt. 404 for one that does not exist."""
    try:
        prompt_library.delete(request.params["name"].lower())
    except ValueError as refused:
        raise ApiError(404, "not_found", str(refused)) from refused
    return {"ok": True}
