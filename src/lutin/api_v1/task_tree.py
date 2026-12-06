"""/api/v1/task-tree: the task tree (V2 RUNTIME-007, ADR 0025): tasks with a parent, dependencies, a budget, attempts, a
result and a history, in the one `tasks` table (the same rows `/tasks` lists).

Reading is `session`; every change is `configurator`. The ids are row ids (`task-1a2b3c4d`, `goal-...`); a parent or a
dependency may also name a row of another kind (`mission-...`). Before the data migration M-3 the list is empty with a
notice, and a change answers 409 `tasks_not_migrated` and writes nothing.
"""

from __future__ import annotations

from .. import task_tree as _tree
from .. import tasks as _tasks
from ..i18n import t as _t
from .routing import CONFIGURATOR, SESSION, ApiError, route

_STATUS = {
    "invalid": (400, "invalid_request"),
    "not_found": (404, "not_found"),
    "conflict": (409, "conflict"),
    "transition_refused": (409, "transition_refused"),
    "dependency_not_met": (409, "dependency_not_met"),
    "children_unfinished": (409, "children_unfinished"),
    "tasks_not_migrated": (409, "tasks_not_migrated"),
}
CREATE_FIELDS = ("title", "goal", "criteria", "parent", "depends", "budget", "workspace")


def failure(error):
    """The answer for a refused change of the tree."""
    status, code = _STATUS.get(error.code, (400, "invalid_request"))
    return ApiError(status, code, str(error))


def _fields(body, allowed):
    if not isinstance(body, dict) or not body or set(body) - set(allowed):
        raise ApiError(400, "invalid_request", _t("Champs acceptés : {}.").format(", ".join(allowed)))
    return body


def _one(ident):
    try:
        node = _tree.find(ident)
    except _tree.TreeError as error:
        raise failure(error) from None
    if node is None:
        raise ApiError(404, "not_found", _t("Cette tâche n'existe plus."))
    return node


def _view(ident):
    nodes = _tree.read()
    return _tree.view(nodes, _tree.find(ident))


@route("GET", "/task-tree", SESSION)
def tree_list(request):
    """`{available, notice, states, nodes, runnable}`: every node of the tree (`id`, `kind`, `title`, `goal`, `criteria`,
    `parent`, `depends`, `waiting_for` (the dependencies not completed yet), `children`, `progress` {done, total}, `state`,
    `reason`, `budget` {attempts, hours}, `attempts`, `result`, `workspace`, `owner`, `created`, `updated`) and `runnable`,
    the ids that can start now. Empty, with a notice, before the data migration M-3."""
    available = _tasks.available()
    return {
        "available": available,
        "notice": "" if available else _t("L'arbre des tâches attend la mise à jour des données (M-3)."),
        "states": list(_tasks.STATES),
        "nodes": _tree.listing() if available else [],
        "runnable": [_tree.row_id(n) for n in _tree.runnable()] if available else [],
    }


@route("POST", "/task-tree", CONFIGURATOR)
def tree_create(request):
    """`{title, goal?, criteria?, parent?, depends?, budget?: {attempts: 1-10, hours: 0-72}, workspace?}`: a new node,
    `waiting_dependency` while a dependency is not completed, else `pending`. 400, 404 (an unknown parent or dependency)
    or 409 (a loop, or a task waiting for what contains it)."""
    body = _fields(request.body, CREATE_FIELDS)
    try:
        node = _tree.create(
            body.get("title"),
            body.get("goal", ""),
            body.get("criteria", ""),
            body.get("parent", ""),
            body.get("depends", ()),
            body.get("budget"),
            body.get("workspace", ""),
        )
    except _tree.TreeError as error:
        raise failure(error) from None
    return 201, _view(_tree.row_id(node))


@route("GET", "/task-tree/{id}", SESSION)
def tree_read(request):
    """One node with its `history` (events: `created`, `state`, `attempt` with its error, `budget`, `edited`,
    `recovered`), oldest first."""
    ident = request.params["id"]
    _one(ident)
    return dict(_view(ident), history=_tree.history(ident))


@route("PATCH", "/task-tree/{id}", CONFIGURATOR)
def tree_change(request):
    """Any of `title`, `goal`, `criteria`, `budget`, `workspace`, `parent`, `depends`; what is not named stays. Moving a node
    or changing its dependencies is checked as at creation."""
    ident = request.params["id"]
    body = _fields(request.body, ("title", "goal", "criteria", "budget", "workspace", "parent", "depends"))
    try:
        _tree.update(ident, **body)
    except _tree.TreeError as error:
        raise failure(error) from None
    return _view(ident)


@route("POST", "/task-tree/{id}/state", CONFIGURATOR)
def tree_state(request):
    """`{state, reason?, result?}`: moves the node when the transition table allows it. `running` begins an attempt (counted,
    held to the budget: a spent budget fails the node, it never completes it); starting needs the dependencies completed and
    nothing held above; `completed` needs the children completed; `cancelled` cancels what is left below. 409
    `transition_refused`, `dependency_not_met`, `children_unfinished`."""
    ident = request.params["id"]
    body = _fields(request.body, ("state", "reason", "result"))
    if "state" not in body or not isinstance(body["state"], str):
        raise ApiError(400, "invalid_request", _t("Champs acceptés : {}.").format("state, reason, result"))
    _one(ident)
    try:
        _tree.transition(ident, body["state"], body.get("reason", ""), body.get("result"))
    except _tree.TreeError as error:
        raise failure(error) from None
    return _view(ident)


@route("POST", "/task-tree/{id}/fail", CONFIGURATOR)
def tree_fail(request):
    """`{error?}`: an attempt failed. The node is `retrying` while attempts remain in its budget, `failed` after the last;
    the error is in its history."""
    ident = request.params["id"]
    body = request.body if request.body else {"error": ""}
    _fields(body, ("error",))
    _one(ident)
    try:
        _tree.fail(ident, body.get("error", ""))
    except _tree.TreeError as error:
        raise failure(error) from None
    return _view(ident)


@route("DELETE", "/task-tree/{id}", CONFIGURATOR)
def tree_delete(request):
    """Deletes the node, what is below it and their history: `{removed: [ids]}`. 409 `conflict` while another task waits for
    one of them."""
    try:
        return {"removed": _tree.remove(request.params["id"])}
    except _tree.TreeError as error:
        raise failure(error) from None
