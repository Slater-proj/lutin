"""/api/v1/workflows: workflows written as dependencies of the task tree (RUNTIME-019, ADR 0025).

A workflow is a root task and its steps in the tree (`/tasks` shows them, `/board` hands the steps to workers). Reading is
`session`; writing one, and passing or refusing a checkpoint, are `configurator`: a checkpoint is the person's decision.
"""

from __future__ import annotations

from .. import task_tree as _tree
from .. import workflows as _workflows
from ..i18n import t as _t
from .routing import CONFIGURATOR, SESSION, ApiError, route

STATUS = {"not_found": 404, "not_ready": 409}


def _guard(call):
    try:
        return call()
    except _workflows.WorkflowError as error:
        raise ApiError(STATUS.get(error.code, 400), error.code, str(error)) from None
    except _tree.TreeError as error:
        raise ApiError(
            409 if error.code in ("transition_refused", "tasks_not_migrated") else 400, error.code, str(error)
        ) from None


def _body(request, allowed):
    body = request.body if request.body is not None else {}
    if not isinstance(body, dict) or set(body) - set(allowed):
        raise ApiError(400, "invalid_request", _t("Champs acceptés : {}.").format(", ".join(allowed) or "-"))
    return body


@route("GET", "/workflows", SESSION)
def workflows_list(request):
    """`{workflows: [...]}`: each with its state (`pending`, `running`, `waiting_checkpoint`, `blocked`, `completed`), its
    progress and its steps."""
    return {"workflows": _guard(_workflows.listing)}


@route("POST", "/workflows", CONFIGURATOR)
def workflows_create(request):
    """`{title, goal?, mode?: sequential|parallel, steps: [{id, title?, goal?, after?, when?, checkpoint?, fan_out?, budget?}]}`:
    201 and the workflow. `when` is `{step, contains}` or `{step, equals}` (the step is skipped when the condition is false);
    `fan_out` is `{items: [text]}` (one copy per item, the step itself joins them). Nothing is written when a step is refused
    (400 `invalid_workflow`)."""
    body = _body(request, ("title", "goal", "mode", "steps"))
    return 201, _guard(lambda: _workflows.create(body))


@route("GET", "/workflows/{id}", SESSION)
def workflows_one(request):
    """One workflow, as `GET /workflows` shows it."""
    return _guard(lambda: _workflows.view(request.params["id"]))


@route("POST", "/workflows/{id}/steps/{step}/approve", CONFIGURATOR)
def workflows_approve(request):
    """The person passes a checkpoint (`step` is the step's task id): what waits for it goes on."""
    _body(request, ())
    return _guard(lambda: _workflows.approve(request.params["step"], request.params["id"]))


@route("POST", "/workflows/{id}/steps/{step}/refuse", CONFIGURATOR)
def workflows_refuse(request):
    """`{reason?}`: the person refuses a checkpoint: it is cancelled and what waits for it is blocked."""
    body = _body(request, ("reason",))
    return _guard(lambda: _workflows.refuse(request.params["step"], body.get("reason", ""), request.params["id"]))
