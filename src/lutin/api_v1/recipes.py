"""/api/v1/recipes: saved task templates with typed parameters and checks (V2 E-3, ADR 0025 points 5 and 5b).

List, read (the JSON file as it is shared), save (create or replace; the version follows the saved one), delete, and
start a task from a recipe: a mission in a project, its parameters filled. A check that needs an approval answers 409
`checks_need_approval` with the commands to read, until the request says `approve_checks: true`; a check the rules
refuse answers 409 `check_refused`. Everything is checked by `recipes`; a recipe file never holds an approval.
"""

from __future__ import annotations

from .. import mission as _mission
from .. import ready_recipes as _ready
from .. import recipes as _recipes
from ..i18n import t as _t
from .automation import _mission_view, recipe_failure
from .routing import CONFIGURATOR, ApiError, SESSION, route

_fail = recipe_failure  # the answer for a refused recipe or value: the error, and the checks to read for an approval


def _summary(recipe: dict) -> dict:
    if "error" in recipe:
        return {"name": recipe["name"], "error": recipe["error"]}
    return {
        "name": recipe["name"],
        "title": recipe["title"],
        "version": recipe["version"],
        "goal": recipe["goal"][:300],
        "parameters": recipe["parameters"],
        "checks": recipe["checks"],
        "skills": recipe["skills"],
        "tools": recipe["tools"],
        "attempts": recipe["attempts"],
        "hours": recipe["hours"],
        "steps": recipe["steps"],
    }


@route("GET", "/recipes", SESSION)
def recipe_list(request):
    """{"recipes": [{name, title, version, goal (300 characters), parameters, checks, skills, tools, attempts, hours, steps}],
    "ready": [the whole recipes Lutin offers and that are not saved under that name: `POST /recipes` with one of them adds it]}, by name. A file that
    does not read is listed with its `error`."""
    saved = _recipes.listing()
    return {"recipes": [_summary(recipe) for recipe in saved], "ready": _ready.offered({r["name"] for r in saved})}


@route("GET", "/recipes/{name}", SESSION)
def recipe_read(request):
    """The whole recipe, as it is saved and shared (`format`, `name`, `version`, ... `checks`): no approval in it."""
    try:
        return _recipes.load(request.params["name"])
    except _recipes.RecipeError as error:
        return _fail(error)


@route("POST", "/recipes", CONFIGURATOR)
def recipe_save(request):
    """The recipe as JSON (fields of `GET /recipes/{name}`; `version` is ignored, the saved one goes on). 201 when it
    is new, 200 when it replaces one (the replaced text is kept in its history)."""
    try:
        exists = (
            _recipes.NAME.match(str(request.body.get("name", "")))
            and (_recipes.folder() / f"{request.body['name']}.json").is_file()
        )
        saved = _recipes.save(request.body)
    except _recipes.RecipeError as error:
        return _fail(error)
    return (200 if exists else 201), saved


@route("DELETE", "/recipes/{name}", CONFIGURATOR)
def recipe_delete(request):
    """Removes the recipe (its text joins its history). Answers the list."""
    try:
        _recipes.delete(request.params["name"])
    except _recipes.RecipeError as error:
        return _fail(error)
    return {"recipes": recipe_list(request)["recipes"]}


@route("POST", "/recipes/{name}/tasks", CONFIGURATOR)
def recipe_start(request):
    """{"project": id of a project, "values": {parameter: value} (optional), "hours" (optional, 1 to 72),
    "autonomous" (optional, default true), "approve_checks" (optional, default false)}. Starts the recipe's mission at
    once and answers it (`recipe` names the recipe). Without `approve_checks`, a check that needs an approval answers
    409 `checks_need_approval` with `error.checks` [{name, command, reason}] and starts nothing."""
    body = request.body
    fields = ("project", "values", "hours", "autonomous", "approve_checks")
    if (
        set(body) - set(fields)
        or not isinstance(body.get("project"), str)
        or not isinstance(body.get("values", {}), dict)
        or not isinstance(body.get("autonomous", True), bool)
        or not isinstance(body.get("approve_checks", False), bool)
        or ("hours" in body and (isinstance(body["hours"], bool) or not isinstance(body["hours"], int)))
    ):
        raise ApiError(400, "invalid_request", _t("Champs acceptés : {}.").format(", ".join(fields)))
    if "hours" in body and not 1 <= body["hours"] <= _mission.DURATION_MAX_H:
        raise ApiError(400, "invalid_request", _t("« hours » : de 1 à {}.").format(_mission.DURATION_MAX_H))
    try:
        entry = _recipes.start(
            request.params["name"],
            body.get("values", {}),
            body["project"],
            approve=body.get("approve_checks", False),
            hours=body.get("hours"),
            autonomous=body.get("autonomous", True),
        )
    except _recipes.RecipeError as error:
        return _fail(error)
    return 201, _mission_view(_mission.summary(entry))
