"""/api/v1/goals: persistent goals judged at every cycle (V2 RUNTIME-014, ADR 0025).

A goal is a node of the task tree (`/api/v1/task-tree` lists it too) with success criteria, a budget (hours worked, cycles) and
a conversation of its own. Reading is `session`; every change is `configurator`. The ids are row ids (`goal-1a2b3c4d`). Before
the data migration M-3 the list is empty with a notice and a change answers 409 `tasks_not_migrated`.
"""

from __future__ import annotations

from .. import goals as _goals
from .. import recipes as _recipes
from .. import task_tree as _tree
from .. import tasks as _tasks
from ..i18n import t as _t
from .automation import recipe_failure
from .routing import CONFIGURATOR, SESSION, ApiError, route
from .task_tree import failure

CREATE_FIELDS = (
    "title",
    "goal",
    "criteria",
    "project",
    "hours",
    "cycles",
    "autonomous",
    "parent",
    "depends",
    "checks",
    "approve_checks",
)
ACTIONS = ("pause", "resume", "continue", "accept", "cancel", "message")


def _one(ident):
    try:
        goal = _goals.find(ident)
    except _tree.TreeError as error:
        raise failure(error) from None
    if goal is None:
        raise ApiError(404, "not_found", _t("Cet objectif n'existe plus."))
    return goal


def _fields(body, allowed):
    if not isinstance(body, dict) or not body or set(body) - set(allowed):
        raise ApiError(400, "invalid_request", _t("Champs acceptés : {}.").format(", ".join(allowed)))
    return body


@route("GET", "/goals", SESSION)
def goals_list(request):
    """`{available, notice, goals}`: every goal with the task fields of `/task-tree` and `criteria` (a list of texts),
    `autonomous`, `cycles` made, `hours_worked`, `verdict` (the last one: DONE, CONTINUE, BLOCKED, WAIT, NEEDS_REVIEW, or
    ACCEPTED when the person validated it), `question` (what it asks the person), `hint` (what the judge found missing),
    `wait_until`, `journal` (the last verdicts with their reasons), `evidence` (how many items it keeps) and its
    `conversation`. Empty, with a notice, before the data migration M-3."""
    available = _tasks.available()
    return {
        "available": available,
        "notice": "" if available else _t("Les objectifs attendent la mise à jour des données (M-3)."),
        "goals": [_goals.view(g) for g in _goals.read()],
    }


@route("POST", "/goals", CONFIGURATOR)
def goals_create(request):
    """`{title, goal, criteria: [1 to 10 texts], project, hours?: 1-72 (8), cycles?: 1-200 (30), autonomous?: false, parent?,
    depends?}`: a persistent goal. `project` is one of the person's working folders; its turns are read-only unless
    `autonomous` is true. `parent` makes it a sub-goal of another goal (or a task of the tree). The criteria are required: a
    goal with none could never be proved done.

    `checks` ([{name, command, timeout?: seconds}], 5 at most) are commands Lutin runs itself in the project's folder when
    the judge says done (RUNTIME-015): a goal is done only when they all pass; a failing one sends the goal on with its
    name and the end of its output. They are decided now, by the rules of the recipes' checks: a refused one answers 409
    `check_refused`; one that needs an approval answers 409 `checks_need_approval` with `error.checks` to read, until
    `approve_checks` is true (the person's approval, given once, here: a model never gives it). The goal lists its
    `checks` with `approved`."""
    body = _fields(request.body, CREATE_FIELDS)
    try:
        goal = _goals.create(
            body.get("title"),
            body.get("goal"),
            body.get("criteria"),
            body.get("project"),
            body.get("hours"),
            body.get("cycles"),
            body.get("autonomous", False) is True,
            body.get("parent", ""),
            body.get("depends", ()),
            checks=body.get("checks"),
            approve_checks=body.get("approve_checks", False),
        )
    except _recipes.RecipeError as error:
        return recipe_failure(error)
    except _tree.TreeError as error:
        raise failure(error) from None
    return 201, _goals.view(_goals.find(_tree.row_id(goal)))


@route("GET", "/goals/{id}", SESSION)
def goals_read(request):
    """One goal with its `history` (events: `created`, `state`, `verdict` with its reason and the evidence it cites,
    `verdict_downgraded`..., `edited`, `accepted`, `recovered`, `budget`), oldest first."""
    ident = request.params["id"]
    goal = _one(ident)
    return dict(_goals.view(goal), history=_tree.history(ident))


@route("PATCH", "/goals/{id}", CONFIGURATOR)
def goals_change(request):
    """Any of `title`, `goal`, `criteria` (a list), `budget` ({hours, cycles}); what is not named stays."""
    ident = request.params["id"]
    body = _fields(request.body, ("title", "goal", "criteria", "budget"))
    _one(ident)
    try:
        return _goals.edit(ident, body)
    except _tree.TreeError as error:
        raise failure(error) from None


@route("POST", "/goals/{id}/action", CONFIGURATOR)
def goals_action(request):
    """`{"action": "pause" | "resume" | "continue" | "accept" | "cancel" | "message", ...}`. `continue` takes `note` (an
    instruction for the next cycle), `add_hours` and `add_cycles` (the way out of a spent budget); `accept` takes `note` (the
    person says the goal is done: the way out of a review); `message` takes `text` (read by the next cycle, before
    anything else). 409 `transition_refused` when the state does not allow it."""
    ident = request.params["id"]
    body = _fields(request.body, ("action", "note", "text", "add_hours", "add_cycles"))
    if body.get("action") not in ACTIONS:
        raise ApiError(400, "invalid_request", _t("Attendu : {}.").format("action: " + " | ".join(ACTIONS)))
    _one(ident)
    try:
        return _goals.action(ident, body["action"], body)
    except _tree.TreeError as error:
        raise failure(error) from None


@route("DELETE", "/goals/{id}", CONFIGURATOR)
def goals_delete(request):
    """Deletes the goal, its sub-goals and their history: `{removed: [ids]}`. Its conversation stays: it is the person's."""
    ident = request.params["id"]
    _one(ident)
    try:
        return {"removed": _goals.remove(ident)}
    except _tree.TreeError as error:
        raise failure(error) from None
