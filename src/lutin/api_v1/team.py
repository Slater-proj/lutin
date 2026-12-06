"""/api/v1/team: team mode, a planner and workers in ephemeral workspaces judged by the project's checks (ADR 0028).

Off by default (setting `team_mode`): every route then answers 404 `team_mode_off`. Reading and answering a worker's question
are `session`; starting a run, approving or refusing its plan (which approves the exact check texts), retrying or dropping a
worker, changing its budget, merging into the project and discarding are `configurator`. Stop is `session`, like a mission's.
Ids are the row ids of the task tree (`team-1a2b3c4d`); the history of a run is `GET /tasks/{id}/events`.
"""

from __future__ import annotations

from .. import task_tree as _tree
from .. import team as _team
from ..i18n import t as _t
from .routing import CONFIGURATOR, SESSION, ApiError, route

START_FIELDS = ("project", "goal", "checks", "plan", "hours", "steps", "machines")
STATUS = {
    "not_found": 404,
    "team_mode_off": 404,
    "wrong_phase": 409,
    "team_running": 409,
    "busy": 409,
    "tasks_not_migrated": 409,
}


def _guard(call):
    """Runs `call`; a refusal of the team module becomes the API's error with its code."""
    try:
        return call()
    except _team.TeamError as error:
        raise ApiError(STATUS.get(error.code, 400), error.code, str(error)) from None
    except _tree.TreeError as error:
        raise ApiError(
            409 if error.code in ("transition_refused", "tasks_not_migrated") else 400, error.code, str(error)
        ) from None


def _off():
    if not _team.enabled():
        raise ApiError(404, "team_mode_off", _t("Le mode équipe est désactivé (Réglages)."))


def _body(request, allowed, required=()):
    body = request.body if request.body is not None else {}
    if not isinstance(body, dict) or set(body) - set(allowed) or any(name not in body for name in required):
        raise ApiError(400, "invalid_request", _t("Champs acceptés : {}.").format(", ".join(allowed) or "-"))
    return body


@route("GET", "/team", SESSION)
def team_list(request):
    """`{teams: [...]}`: every run with its phase, state, plan, workers (state, machine, steps, attempts, merged and held
    files), budgets used against limits, check results and what waits for the person."""
    _off()
    return {"teams": _guard(_team.listing)}


@route("POST", "/team", CONFIGURATOR)
def team_start(request):
    """`{project, goal, checks?: [{name, command, timeout?}], plan?, hours?: 1-72 (4), steps?: 1-5000 (300), machines?: 0-8 (0)}`:
    201 and the run. Without `plan` the planner proposes one (a read-only turn); the plan then waits for approval. A plan
    given is validated the same way. One run at a time; no check, no run."""
    _off()
    body = _body(request, START_FIELDS, ("project", "goal"))
    return 201, _guard(
        lambda: _team.start(
            body["project"],
            body["goal"],
            checks=body.get("checks"),
            plan=body.get("plan"),
            hours=body.get("hours"),
            steps=body.get("steps"),
            machines=body.get("machines"),
        )
    )


@route("GET", "/team/{id}", SESSION)
def team_one(request):
    """One run, as `GET /team` shows it."""
    _off()
    return _guard(lambda: _team.view(request.params["id"]))


@route("POST", "/team/{id}/approve", CONFIGURATOR)
def team_approve(request):
    """`{plan?}`: the person approves the plan as proposed, or as edited (`plan`). Its exact text and SHA-256 are kept and
    the commands of its checks are approved as written. A check or command the rules refuse refuses it (400 `plan_refused`)."""
    _off()
    body = _body(request, ("plan",))
    return _guard(lambda: _team.approve_plan(request.params["id"], body.get("plan")))


@route("POST", "/team/{id}/refuse", CONFIGURATOR)
def team_refuse(request):
    """The person refuses the plan: the run is cancelled and nothing was opened."""
    _off()
    _body(request, ())
    return _guard(lambda: _team.refuse_plan(request.params["id"]))


@route("POST", "/team/{id}/stop", SESSION)
def team_stop(request):
    """Stop: every worker stops, nothing is merged, the workspaces stay until `discard`."""
    _off()
    _body(request, ())
    return _guard(lambda: _team.stop(request.params["id"]))


@route("POST", "/team/{id}/answer", SESSION)
def team_answer(request):
    """`{text}`: the answer to the question of a worker that waits; the run goes on."""
    _off()
    body = _body(request, ("text",), ("text",))
    return _guard(lambda: _team.answer(request.params["id"], body["text"]))


@route("POST", "/team/{id}/retry", CONFIGURATOR)
def team_retry(request):
    """`{worker, hint?}`: a worker that failed gets new attempts, with the hint in its brief."""
    _off()
    body = _body(request, ("worker", "hint"), ("worker",))
    return _guard(lambda: _team.retry(request.params["id"], body["worker"], body.get("hint", "")))


@route("POST", "/team/{id}/drop", CONFIGURATOR)
def team_drop(request):
    """`{worker}`: removes a worker; what waits for it is blocked."""
    _off()
    body = _body(request, ("worker",), ("worker",))
    return _guard(lambda: _team.drop(request.params["id"], body["worker"]))


@route("POST", "/team/{id}/limits", CONFIGURATOR)
def team_limits(request):
    """`{hours?, steps?}`: raises (or lowers) the budget of a run; a run blocked by its budget goes on."""
    _off()
    body = _body(request, ("hours", "steps"))
    return _guard(lambda: _team.set_limits(request.params["id"], body.get("hours"), body.get("steps")))


@route("POST", "/team/{id}/merge", CONFIGURATOR)
def team_merge(request):
    """`{files?: [paths], worker?}`: merges the result into the project, all or the chosen files (the only write of the
    original; what it overwrites is snapshotted first). With `worker`, takes files that worker's workspace held back into the
    integration workspace. `{merged: {applied, conflicts, refused}, view}`."""
    _off()
    body = _body(request, ("files", "worker"))
    files = body.get("files")
    if files is not None and (not isinstance(files, list) or not all(isinstance(f, str) for f in files)):
        raise ApiError(400, "bad_files", _t("« files » est une liste de chemins."))
    return _guard(lambda: _team.merge(request.params["id"], files, body.get("worker")))


@route("POST", "/team/{id}/discard", CONFIGURATOR)
def team_discard(request):
    """Throws the run away: stops it if needed and removes its workspaces. The project was never written."""
    _off()
    _body(request, ())
    return _guard(lambda: _team.discard(request.params["id"]))
