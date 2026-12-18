"""What runs without the person: the scheduled tasks, the notification channels they write to, the missions (the long
jobs) and the background
jobs on documents."""

from __future__ import annotations

import threading

from ..core_proxy import lazy_core as _m  # core imports this module back: see core_proxy
from .. import mission as _mission
from .. import notifications as _notifications
from .. import recipes as _recipes
from .. import scheduled_tasks as _scheduled_tasks
from ..i18n import t as _t
from .routing import ApiError, CONFIGURATOR, SESSION, route


# ------------------------------------------------------------------------------------------------------ scheduled tasks
# A request that Lutin carries out by itself at a time of the week (or once, on a date), on a cron rule or every N
# minutes, in the same conversation each time.
TASK_RUN_STATES = {
    "": "never",
    "ok": "ok",
    "erreur": "failed",
    "arretee": "stopped",
    "en_cours": "running",
    "interrompue": "interrupted",
    "manquee": "missed",
    "nouvel_essai": "retrying",
}
TRIGGER_NAMES = {"weekly": "semaine", "cron": "cron", "interval": "intervalle"}
MISSED_NAMES = {"skip": "ignorer", "once": "une_fois"}


def _recipe_of(task):
    """The recipe a task runs: its name and version, the values, whether the mission is autonomous, and the checks with
    what was approved when the task was created; None for a task without one."""
    wanted = task.get("recette")
    if not wanted:
        return None
    return {
        "name": wanted["name"],
        "version": wanted["version"],
        "values": wanted["valeurs"],
        "autonomous": bool(wanted.get("autonome")),
        "checks": wanted.get("controles") or [],
    }


def _scheduled_view(task):
    state = TASK_RUN_STATES.get(task.get("derniere_etat", ""), task.get("derniere_etat", ""))
    history = [
        {
            "at": item.get("date", ""),
            "state": TASK_RUN_STATES.get(item.get("etat", ""), item.get("etat", "")),
            "seconds": item.get("duree_s", 0),
            "error": item.get("erreur", ""),
        }
        for item in task.get("historique") or []
    ]
    return {
        "id": task["id"],
        "name": task["nom"],
        "request": task["prompt"],
        "time": task["heure"],
        "days": task.get("jours") or [],
        "date": task.get("date") or "",
        "project": task.get("travail") or "",
        "notify": task.get("notifier") or "",
        "trigger": {v: k for k, v in TRIGGER_NAMES.items()}[_scheduled_tasks.trigger_of(task)],
        "cron": task.get("cron") or "",
        "interval_minutes": task.get("intervalle") or 0,
        "missed": {v: k for k, v in MISSED_NAMES.items()}[_scheduled_tasks.policy_of(task)],
        "retries": task.get("essais_max") or 0,
        "retry_at": task.get("essai_a") or "",
        "recipe": _recipe_of(task),
        "mission": task.get("derniere_mission") or "",
        "active": bool(task.get("actif")),
        "next_run": task.get("prochaine") or "",
        "running": bool(task.get("en_cours")),
        "last_run_at": task.get("derniere_exec") or "",
        "last_state": state,
        "last_error": task.get("derniere_erreur") or "",
        "conversation": task.get("derniere_conv") or "",
        "history": history,
    }


def _scheduled_list():
    return {"tasks": [_scheduled_view(task) for task in _scheduled_tasks.state()["taches"]]}


def _scheduled_one(identifier):
    task = next((task for task in _scheduled_tasks.state()["taches"] if task["id"] == identifier), None)
    if task is None:
        raise ApiError(404, "not_found", _t("Cette tâche planifiée n'existe plus."))
    return task


@route("GET", "/scheduled-tasks", SESSION)
def scheduled_tasks(request):
    """The scheduled tasks, with the next run, the state of the last one (`never`, `running`, `ok`, `failed`, `stopped`,
    `interrupted`) and the ten last runs."""
    return _scheduled_list()


SCHEDULED_FIELDS = {
    "name": "nom",
    "request": "prompt",
    "time": "heure",
    "days": "jours",
    "date": "date",
    "project": "travail",
    "notify": "notifier",
}


# What the task does at the moments and after them (LEARNING-010): the API says it in English, the file in French.
SCHEDULED_SETTINGS = ("trigger", "cron", "interval_minutes", "missed", "retries", "recipe")

_RECIPE_STATUS = {"not_found": 404, "checks_need_approval": 409, "check_refused": 409, "too_many": 409}


def recipe_failure(error):
    """The answer for a refused recipe or value: the error, and the checks to read for an approval."""
    body = {"error": {"code": error.code, "message": error.message}}
    if error.checks:
        body["error"]["checks"] = error.checks
    return _RECIPE_STATUS.get(error.code, 400), body


def _scheduled_settings(body):
    """The keyword arguments of `scheduled_tasks.add` and `change` that the body names (and only those)."""
    settings = {}
    if "trigger" in body:
        if body["trigger"] not in TRIGGER_NAMES:
            raise ApiError(400, "invalid_request", _t("Déclencheur : {}.").format(", ".join(TRIGGER_NAMES)))
        settings["trigger"] = TRIGGER_NAMES[body["trigger"]]
    if "cron" in body:
        settings["cron_text"] = body["cron"]
    if "interval_minutes" in body:
        settings["interval"] = body["interval_minutes"]
    if "missed" in body:
        if body["missed"] not in MISSED_NAMES:
            raise ApiError(400, "invalid_request", _t("Exécutions manquées : {}.").format(", ".join(MISSED_NAMES)))
        settings["missed"] = MISSED_NAMES[body["missed"]]
    if "retries" in body:
        settings["retries"] = body["retries"]
    if "recipe" in body:
        settings["recipe"] = body["recipe"]  # None removes it; the shape is checked by `scheduled_tasks`
    return settings


@route("POST", "/scheduled-tasks", CONFIGURATOR)
def add_scheduled_task(request):
    """{"name", "request", "time": "08:30", "days": [0..6] (Monday is 0) or "date": "2026-12-31" for a single run,
    "project" (optional), "notify" (optional channel)}. Besides the weekly trigger: `"trigger": "cron"` with
    `"cron": "30 8 * * 1-5"` (five fields, at most one run every five minutes) or `"trigger": "interval"` with
    `"interval_minutes"` (5 to 44640), neither takes `time` or `days`. `"missed"`: what to do with the runs that fell
    while Lutin was off, `"skip"` (the default: they are reported, not run) or `"once"` (one run catches up).
    `"retries"` (0 to 5, default 0): retries of a failed run, after a wait that doubles from one minute to thirty.
    `"recipe": {"name", "values", "autonomous", "approve_checks"}` runs a recipe's mission at each moment (`project`
    is then required; `request` is optional): the checks are decided now, a refused one answers 409 `check_refused`,
    one that needs an approval answers 409 `checks_need_approval` with `error.checks` until `approve_checks` is true;
    the approved commands belong to the task. The mission is a dry run unless `autonomous` is true."""
    body = request.body
    unknown = sorted(set(body) - set(SCHEDULED_FIELDS) - set(SCHEDULED_SETTINGS))
    if unknown:
        raise ApiError(
            400,
            "invalid_request",
            _t("Champs acceptés : {}.").format(", ".join([*SCHEDULED_FIELDS, *SCHEDULED_SETTINGS])),
        )
    try:
        task = _scheduled_tasks.add(
            body.get("name"),
            body.get("request"),
            body.get("time"),
            body.get("days"),
            body.get("project", ""),
            body.get("notify", ""),
            body.get("date", ""),
            **_scheduled_settings(body),
        )
    except _recipes.RecipeError as error:
        return recipe_failure(error)
    return 201, _scheduled_view(_scheduled_one(task["id"]))


@route("PATCH", "/scheduled-tasks/{id}", CONFIGURATOR)
def change_scheduled_task(request):
    """Any of the fields of the creation, and `active` (false pauses the task). Changing the moment starts the task
    again from now: it does not catch up an hour that has just passed."""
    body, identifier = request.body, request.params["id"]
    unknown = sorted(set(body) - set(SCHEDULED_FIELDS) - set(SCHEDULED_SETTINGS) - {"active"})
    if unknown or not body:
        raise ApiError(
            400,
            "invalid_request",
            _t("Champs acceptés : {}.").format(", ".join([*SCHEDULED_FIELDS, *SCHEDULED_SETTINGS, "active"])),
        )
    current = _scheduled_one(identifier)
    if "active" in body and not isinstance(body["active"], bool):
        raise ApiError(
            400, "invalid_request", _t("Valeur invalide pour « {} » (attendu : {}).").format("active", "boolean")
        )
    if set(body) - {"active"}:
        merged = {name: body.get(name, current.get(key)) for name, key in SCHEDULED_FIELDS.items()}
        settings = _scheduled_settings(body)
        try:
            _scheduled_tasks.change(
                identifier,
                merged["name"],
                merged["request"],
                merged["time"],
                merged["days"],
                merged["project"],
                merged["notify"],
                merged["date"],
                **settings,
            )
        except _recipes.RecipeError as error:
            return recipe_failure(error)
    if "active" in body:
        _scheduled_tasks.modify(identifier, actif=body["active"])
    return _scheduled_view(_scheduled_one(identifier))


@route("DELETE", "/scheduled-tasks/{id}", CONFIGURATOR)
def delete_scheduled_task(request):
    """Deletes the task for good (a task at work is stopped). `?conversation=1` also deletes the conversation it wrote
    in."""
    _scheduled_one(request.params["id"])
    _scheduled_tasks.remove(request.params["id"], request.query.get("conversation") == "1")
    return _scheduled_list()


@route("POST", "/scheduled-tasks/{id}/run", CONFIGURATOR)
def run_scheduled_task(request):
    """Runs the task now, in the background (202). Refused (409) while it is already at work or while the machine is
    busy with as many answers as it allows."""
    identifier = request.params["id"]
    _scheduled_one(identifier)
    if identifier in _scheduled_tasks.RUNNING:
        raise ApiError(409, "busy", _t("Cette tâche travaille déjà."))
    if len(_m.ACTIVE_TURNS) >= _m.CONCURRENT_TURNS:
        raise ApiError(409, "busy", _t("Une réponse est déjà en cours : attends sa fin."))
    threading.Thread(target=lambda: _scheduled_tasks.execute(identifier), daemon=True, name="scheduled-run").start()
    return 202, {"started": True}


@route("POST", "/scheduled-tasks/{id}/stop", CONFIGURATOR)
def stop_scheduled_task(request):
    """Asks the task at work to stop (it stays scheduled for the next time). Refused with the reason when it is not at
    work."""
    _scheduled_one(request.params["id"])
    _scheduled_tasks.stop_task(request.params["id"])
    return {"stopped": True}


# ------------------------------------------------------------------------------------------------ notification channels
# Where Lutin sends a message when a scheduled task is done (Gotify, ntfy, Telegram, a webhook). A secret (token,
# webhook address) is never given back: only whether it is set.
def _channels_view():
    types = [
        {
            "id": kind["id"],
            "name": kind["nom"],
            "fields": [
                {
                    "key": field["cle"],
                    "label": field["libelle"],
                    "required": field["obligatoire"],
                    "secret": field["secret"],
                }
                for field in kind["champs"]
            ],
        }
        for kind in _notifications.channel_types()
    ]
    channels = [
        {
            "id": channel["id"],
            "name": channel["nom"],
            "type": channel["type"],
            "type_name": channel["type_nom"],
            "params": channel["params"],
            "secrets_set": channel["secrets_definis"],
        }
        for channel in _notifications.list_channels()
    ]
    return {"types": types, "channels": channels}


def _channel_one(identifier):
    if _notifications.find(identifier) is None:
        raise ApiError(404, "not_found", _t("Ce canal n'existe plus."))


@route("GET", "/notification-channels", SESSION)
def notification_channels(request):
    """The channels (without their secrets: `secrets_set` names the ones that are set) and the kinds that can be added,
    with the fields each one asks for."""
    return _channels_view()


@route("POST", "/notification-channels", CONFIGURATOR)
def add_notification_channel(request):
    """{"name", "type": "gotify" | "ntfy" | "telegram" | "webhook", "params": {field: value}}: adds a channel. Refused
    (400) with what to correct. At most ten channels."""
    body = request.body
    if (
        not isinstance(body.get("name"), str)
        or not isinstance(body.get("type"), str)
        or not isinstance(body.get("params", {}), dict)
    ):
        raise ApiError(400, "invalid_request", _t("Champs acceptés : {}.").format("name, type, params"))
    _notifications.add(body["name"], body["type"], body.get("params", {}))
    return 201, _channels_view()


@route("DELETE", "/notification-channels/{id}", CONFIGURATOR)
def remove_notification_channel(request):
    """Removes the channel. A scheduled task that named it keeps working and simply stops notifying."""
    _channel_one(request.params["id"])
    _notifications.remove(request.params["id"])
    return _channels_view()


@route("POST", "/notification-channels/{id}/test", CONFIGURATOR)
def test_notification_channel(request):
    """Sends a test message through the channel. Refused (400) with the reason when the service does not answer or
    refuses it."""
    _channel_one(request.params["id"])
    return _notifications.test_channel(request.params["id"])


# ------------------------------------------------------------------------------------------------------------- missions
# A mission is a long job given to Lutin (hours of work in a project, with all its tools), carried on turn after turn in
# a conversation of its own. It ends when the model says it is done, when it asks a question (`blocked`: it waits for an
# answer), or when a limit is reached. Starting one is a choice for the machine itself (`configurator`): it writes in a
# project.
MISSION_STATES = {"en_cours": "running", "pause": "paused", "bloquee": "blocked", "terminee": "done"}


def _mission_state(entry):
    """The state the page reads. One state per way to end: `done` (the model finished its work), `stopped` (the person
    stopped it: a state of its own since 2.0.0rc1, it used to read `done`) and `failed` (its budget or an error ended it
    before it finished). `end_reason` says which in every case."""
    if entry.get("etat") == "terminee":
        reason = _mission.end_reason(entry)
        if reason in ("budget", "error"):
            return "failed"
        if reason == "stopped":
            return "stopped"
    return MISSION_STATES.get(entry.get("etat"), entry.get("etat"))


def _mission_view(entry):
    return {
        "id": entry["id"],
        "name": entry["nom"],
        "brief": entry.get("cahier") or "",
        "project_path": entry.get("dossier") or "",
        "hours": entry.get("duree_h"),
        "autonomous": bool(entry.get("autonome")),
        "state": _mission_state(entry),
        "conversation": entry.get("conv") or "",
        "turns": entry.get("tours") or 0,
        "actions": entry.get("actions") or 0,
        "started_at": entry.get("debut") or 0,
        "ended_at": entry.get("fin") or 0,
        "end_reason": _mission.end_reason(entry),
        "report": entry.get("bilan") or "",
        "question": entry.get("question") or "",
        "message": entry.get("message") or "",
        "log": list(entry.get("journal") or []),
        "recipe": _recipe_view(entry),
        # the snapshot of its folder taken before its first turn (ADR 0026), or why there is none
        "snapshot": entry.get("instantane") or "",
        "snapshot_note": entry.get("instantane_note") or "",
    }


def _recipe_view(entry):
    """The recipe a mission comes from (E-3), or None: its name and version, the checks, the attempts used."""
    if not entry.get("recette"):
        return None
    return {
        "name": entry["recette"].get("name", ""),
        "version": entry["recette"].get("version", 0),
        "checks": list(entry.get("controles") or []),
        "attempts": entry.get("tentatives") or 0,
        "max_attempts": entry.get("tentatives_max") or 0,
        "checking": bool(entry.get("verifier")),
    }


def _missions_view():
    return {"missions": [_mission_view(entry) for entry in _mission.state()["liste"]]}


def _mission_one(identifier):
    if _mission.find(identifier) is None:
        raise ApiError(404, "not_found", _t("Cette mission n'existe plus."))


@route("GET", "/missions", SESSION)
def missions(request):
    """The missions with their state (`running`, `paused`, `blocked` = waits for an answer in `question`, `done` =
    finished, `stopped` = stopped by the person, `failed` = ended by its budget or an error; an ended one has its
    `report`), turns, actions, the last lines of `log`, and the conversation they are written in.
    `brief` is cut at 300 characters."""
    return _missions_view()


@route("POST", "/missions", CONFIGURATOR)
def add_mission(request):
    """{"name", "brief", "project": id of a project, "hours" (optional, 1 to 72), "autonomous" (optional, default
    true)}. Autonomous: writes and commands are carried out without asking, in the project, with the usual
    safeguards. Not autonomous: nothing is written or run, the model shows what it would do. Starts at once."""
    body = request.body
    unknown = sorted(set(body) - {"name", "brief", "project", "hours", "autonomous"})
    if (
        unknown
        or not isinstance(body.get("name"), str)
        or not isinstance(body.get("brief"), str)
        or not isinstance(body.get("project"), str)
        or not isinstance(body.get("autonomous", True), bool)
        or not isinstance(body.get("hours", _mission.DURATION_DEFAULT_H), int)
        or isinstance(body.get("hours"), bool)
    ):
        raise ApiError(
            400, "invalid_request", _t("Champs acceptés : {}.").format("name, brief, project, hours, autonomous")
        )
    entry = _mission.create(
        body["name"],
        body["brief"],
        body["project"],
        body.get("hours", _mission.DURATION_DEFAULT_H),
        body.get("autonomous", True),
    )
    return 201, _mission_view(_mission.summary(entry))


@route("POST", "/missions/{id}/pause", SESSION)
def pause_mission(request):
    """Pauses the mission (the turn at work stops). Resume it with `resume`."""
    _mission_one(request.params["id"])
    _mission.action("pause", {"id": request.params["id"]})
    return _missions_view()


@route("POST", "/missions/{id}/resume", SESSION)
def resume_mission(request):
    """Starts a paused mission again (the count of errors in a row starts again from zero)."""
    _mission_one(request.params["id"])
    _mission.action("reprendre", {"id": request.params["id"]})
    return _missions_view()


@route("POST", "/missions/{id}/reply", SESSION)
def reply_to_mission(request):
    """{"text"}: the answer to the question of a `blocked` mission, or one more instruction given on the way; a blocked
    or paused mission starts again."""
    text = request.body.get("text")
    if set(request.body) - {"text"} or not isinstance(text, str):
        raise ApiError(400, "invalid_request", _t("Champs acceptés : {}.").format("text"))
    _mission_one(request.params["id"])
    _mission.action("repondre", {"id": request.params["id"], "texte": text})
    return _missions_view()


@route("POST", "/missions/{id}/stop", SESSION)
def stop_mission(request):
    """Ends the mission now. The work already done stays in the project and in the conversation."""
    _mission_one(request.params["id"])
    _mission.action("arreter", {"id": request.params["id"]})
    return _missions_view()


@route("DELETE", "/missions/{id}", CONFIGURATOR)
def delete_mission(request):
    """Removes the mission from the list (a running one is stopped). Its conversation stays in the list of
    conversations."""
    _mission_one(request.params["id"])
    _mission.action("supprimer", {"id": request.params["id"]})
    return _missions_view()


# ------------------------------------------------------------------------------------------------------ background work
# Documents processed in the background (docs/modernization/PARITY.md, item 13; lutin.background_jobs): a folder, the
# kinds of files, an instruction applied to each document while nobody talks to Lutin; a trial stops after the first
# documents until the person validates them. Reading is `session`; creating and acting is `configurator`, as on the old
# page.
JOB_STATES = {
    "attente": "waiting",
    "en_cours": "running",
    "a_valider": "to_validate",
    "termine": "done",
    "erreur": "failed",
    "pause": "paused",
}
JOB_ACTIONS = {"pause": "pause", "resume": "reprendre", "restart": "relancer", "validate": "valider"}


def _job_view(job):
    return {
        "id": job["id"],
        "name": job["nom"],
        "folder": job["dossier"],
        "patterns": list(job["motifs"]),
        "instruction": job["consigne"],
        "regular": bool(job["regulier"]),
        "interval_hours": job["intervalle_h"],
        "paused": bool(job["pause"]),
        "validated": bool(job["valide"]),
        "state": JOB_STATES.get(job["etat"], job["etat"]),
        "total": job["total"],
        "done": job["faits"],
        "failed": job["erreurs"],
        "message": job["dernier_message"],
        "started_at": job["debut"],
        "ended_at": job["fin"],
        "has_report": bool(job["rapport"]),
        "kind": "batch" if job.get("type") == "lot" else "folder",
        "output": job.get("sortie", ""),
        "files": job.get("fichiers", 0),
        "parallel": job.get("paralleles", 1),
        "per_minute": job.get("par_minute", 0),
        "format": job.get("format", "text"),
    }


def _jobs_view():
    from .. import background_jobs as _jobs

    return {"jobs": [_job_view(job) for job in _jobs.list_works()]}


@route("GET", "/background-jobs", SESSION)
def background_jobs(request):
    """The documents processed in the background: each job with its folder, its kinds of files, its instruction, its
    state (`waiting`, `running`,
    `to_validate` after a trial, `done`, `failed`, `paused`) and how many documents are done or failed."""
    return _jobs_view()


@route("POST", "/background-jobs", CONFIGURATOR)
def add_background_job(request):
    """`{name, folder, patterns: "*.pdf, *.docx", instruction, regular?, interval_hours?, trial?}`: 201 with the jobs. A
    trial stops after the first
    documents and waits for « validate ». 400 with what is wrong (a folder outside the allowed ones, a pattern, too many
    jobs)."""
    from .. import background_jobs as _jobs

    body = request.body
    _jobs.create(
        body.get("name"),
        body.get("folder"),
        body.get("patterns"),
        body.get("instruction"),
        bool(body.get("regular")),
        body.get("interval_hours", 24),
        bool(body.get("trial")),
    )
    return 201, _jobs_view()


@route("POST", "/batches", CONFIGURATOR)
def add_batch(request):
    """A batch for scripts (ADR 0043): `{name, instruction, output, files: [paths] | folder + patterns, parallel?: 1-4,
    per_minute?: 0-600, format?: "text" | "json", model?}`. Inputs and output inside the working folders, through the
    guard of the file tools; the output holds no input. 201 with the job; it is then a background job (pause, resume,
    restart, delete, report). 400 with what is wrong."""
    from .. import background_jobs as _jobs
    from .. import batches

    body = request.body
    try:
        work = batches.create(
            body.get("name"),
            body.get("instruction"),
            body.get("output"),
            files=body.get("files"),
            folder=body.get("folder"),
            patterns=body.get("patterns"),
            parallel=body.get("parallel"),
            per_minute=body.get("per_minute"),
            answer_format=body.get("format"),
            model=body.get("model") or "",
        )
    except ValueError as wrong:
        raise ApiError(400, "invalid_batch", str(wrong)) from None
    return 201, {"job": _job_view(_jobs.progression(work))}


@route("GET", "/batches/{id}", SESSION)
def batch(request):
    """One batch, as in the list of background jobs: its state, how many inputs are done or failed, its output folder."""
    from .. import background_jobs as _jobs

    try:
        work = _jobs.find(request.params["id"])
    except ValueError as missing:
        raise ApiError(404, "not_found", str(missing)) from None
    return {"job": _job_view(_jobs.progression(work))}


@route("POST", "/background-jobs/{id}/{action}", CONFIGURATOR)
def act_on_background_job(request):
    """`{action}`: `pause`, `resume` (the documents in error are tried again), `restart` (everything is done again) or
    `validate` (the trial was right:
    the rest is processed). 404 for a job that no longer exists."""
    from .. import background_jobs as _jobs

    action = JOB_ACTIONS.get(request.params["action"])
    if action is None:
        raise ApiError(404, "not_found", _t("Action inconnue."))
    try:
        _jobs.find(request.params["id"])
    except ValueError as missing:
        raise ApiError(404, "not_found", str(missing)) from None
    _jobs.action(request.params["id"], action)
    return _jobs_view()


@route("DELETE", "/background-jobs/{id}", CONFIGURATOR)
def delete_background_job(request):
    """Deletes the job and its results (the documents themselves are never touched)."""
    from .. import background_jobs as _jobs

    try:
        _jobs.find(request.params["id"])
    except ValueError as missing:
        raise ApiError(404, "not_found", str(missing)) from None
    _jobs.action(request.params["id"], "supprimer")
    return _jobs_view()


@route("GET", "/background-jobs/{id}/report", SESSION)
def background_job_report(request):
    """The report of a job in Markdown (one title per document, its answer below): `{text}`."""
    from .. import background_jobs as _jobs

    try:
        job = _jobs.find(request.params["id"])
    except ValueError as missing:
        raise ApiError(404, "not_found", str(missing)) from None
    return {"text": _jobs.report(job)}


# -------------------------------------------------------------------------------------------------------------- tasks
# The three kinds above in one list (ADR 0025, migration M-3): what the mission centre reads.
@route("GET", "/tasks", SESSION)
def task_list(request):
    """Every mission, scheduled task and background job with the shared states: `{available, notice, tasks: [{id, kind,
    ref, title, goal, state, reason, owner, workspace, conversation, result, attempts, budget, rights, created,
    updated}]}`. `ref` is the id the routes of its kind use. Empty, with a notice, before the data migration M-3."""
    from .. import tasks

    available = tasks.available()
    return {
        "available": available,
        "notice": "" if available else _t("La liste unique des tâches attend la mise à jour des données (M-3)."),
        "states": list(tasks.STATES),
        "tasks": tasks.listing(),
    }


@route("GET", "/tasks/{id}/events", SESSION)
def task_events(request):
    """The history of a task, oldest first: `{events: [{id, time, type, from_state, to_state, detail}]}`. Types:
    `imported` (M-3), `created`, `state`, `state_unexpected` (a change the transition table does not allow, applied
    anyway), `run` (a run of a scheduled task). 404 for an unknown task."""
    from .. import tasks

    if tasks.find(request.params["id"]) is None:
        raise ApiError(404, "not_found", _t("Cette tâche n'existe plus."))
    return {"events": tasks.events(request.params["id"])}
