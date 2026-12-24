"""/api/v1/team: team mode, a planner and workers in ephemeral workspaces judged by the project's checks (ADR 0028).

Off by default (setting `team_mode`): every route then answers 404 `team_mode_off`. Reading and answering a worker's question
are `session`, and so are the pause and the profiles; starting a run, approving or refusing its plan (which approves the exact check texts), retrying or dropping a
worker, changing its budget, merging into the project and discarding are `configurator`. Stop is `session`, like a mission's.
Ids are the row ids of the task tree (`team-1a2b3c4d`); the history of a run is `GET /tasks/{id}/events`.
"""

from __future__ import annotations

from .. import agent_profiles as _profiles
from .. import external_agents as _external
from .. import task_tree as _tree
from .. import team as _team
from .. import team_room as _room
from ..i18n import t as _t
from .routing import CONFIGURATOR, SESSION, ApiError, route

START_FIELDS = (
    "project",
    "goal",
    "checks",
    "plan",
    "hours",
    "steps",
    "machines",
    "agents",
    "helpers",
    "review",
)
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
    """`{project, goal, checks?: [{name, command, timeout?}], plan?, hours?: 1-72 (4), steps?: 1-5000 (300), machines?: 0-8 (0),
    agents?: 1-4 (1), helpers?: 0-4 (0), review?: false}`: 201 and the run. `agents` is how many may work together, as far as
    the machine holds them (`GET /team-room`); `helpers`, how many others an agent may ask for; `review`, the person reads the
    work of each agent before it joins the result. Without `plan` the planner proposes one (a read-only turn); the plan then
    waits for approval. A plan given is validated the same way. One run at a time; no check, no run."""
    _off()
    body = _body(request, START_FIELDS, ("project", "goal"))
    if not isinstance(body.get("review") or False, bool):
        raise ApiError(400, "invalid_request", _t("« {} » attend vrai ou faux.").format("review"))
    return 201, _guard(
        lambda: _team.start(
            body["project"],
            body["goal"],
            checks=body.get("checks"),
            plan=body.get("plan"),
            hours=body.get("hours"),
            steps=body.get("steps"),
            machines=body.get("machines"),
            agents=body.get("agents"),
            helpers=body.get("helpers"),
            review=body.get("review") is True,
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
    """`{hours?, steps?, agents?, helpers?}`: raises (or lowers) the budget of a run and how many agents work together; a run
    blocked by its budget goes on."""
    _off()
    body = _body(request, ("hours", "steps", "agents", "helpers"))
    return _guard(lambda: _team.set_limits(request.params["id"], **body))


@route("POST", "/team/{id}/pause", SESSION)
def team_pause(request):
    """`{worker?}`: pauses one agent, the others go on; without it, the whole team. Nothing is lost."""
    _off()
    body = _body(request, ("worker",))
    return _guard(lambda: _team.pause(request.params["id"], body.get("worker")))


@route("POST", "/team/{id}/resume", CONFIGURATOR)
def team_resume(request):
    """`{worker?}`: one agent, or the whole team, goes on from where it was paused."""
    _off()
    body = _body(request, ("worker",))
    return _guard(lambda: _team.resume(request.params["id"], body.get("worker")))


@route("POST", "/team/{id}/accept", CONFIGURATOR)
def team_accept(request):
    """`{worker}`: the person read the work of this agent, it joins the result (a run started with `review`). `retry` sends
    it back with a hint."""
    _off()
    body = _body(request, ("worker",), ("worker",))
    return _guard(lambda: _team.accept(request.params["id"], body["worker"]))


@route("GET", "/team-room", SESSION)
def team_room(request):
    """`?agents=1-4&context=`: how many agents this machine really holds at once with the model in use, and why:
    `{agents, wanted, why, text, model, context, one_more, alone, shorter}` (sizes in bytes)."""
    try:
        agents, context = int(request.query.get("agents") or 1), int(request.query.get("context") or 0)
    except (TypeError, ValueError):
        raise ApiError(400, "invalid_request", _t("Champs acceptés : {}.").format("agents, context")) from None
    if not 1 <= agents <= _room.MOST:
        raise ApiError(
            400, "invalid_request", _t("« {} » : une valeur de {} à {} est attendue.").format("agents", 1, _room.MOST)
        )
    return _room.room(agents, context=max(0, min(context, 4_000_000)))


@route("GET", "/agent-profiles", SESSION)
def profiles(request):
    """`{profiles: [{id, name, instructions, model, tools, steps, criteria, program, budget, builtin, changed}]}`: who the
    agents of a team may be."""
    return {"profiles": _profiles.listing()}


@route("GET", "/agent-programs", SESSION)
def programs(request):
    """`{programs: [{id, name, page, installed, version, key, provider, local, models}]}`: the coding programs of other makers
    an agent may work with (`program` of a profile), installed by the person: is it here, is the key of its provider (`key`),
    may it use a model of this machine (`local`), and the online models it can be given."""
    return {"programs": _external.listing()}


@route("PUT", "/agent-profiles/{id}", CONFIGURATOR)
def save_profile(request):
    """`{name, instructions?, model?, tools?: ["read", "files", "commands"], steps?: 0-200, criteria?, program?, budget?}`: writes
    a profile; with the id of a built-in one, replaces it. `program`: `aider`, `claude` or `codex` does the work, and may
    spend `budget` dollars per run."""
    try:
        return _profiles.save(request.params["id"], request.body)
    except ValueError as error:
        raise ApiError(400, "invalid_request", str(error)) from None


@route("DELETE", "/agent-profiles/{id}", CONFIGURATOR)
def remove_profile(request):
    """Removes a profile the person wrote; a built-in one comes back as it was."""
    try:
        removed = _profiles.remove(request.params["id"])
    except ValueError as error:
        raise ApiError(400, "invalid_request", str(error)) from None
    if not removed:
        raise ApiError(404, "not_found", _t("Ce profil n'existe pas."))
    return {"removed": True}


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
