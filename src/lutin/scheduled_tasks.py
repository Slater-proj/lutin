"""Scheduled tasks: a request that Lutin handles on its own at a fixed time ("each morning, summarise the
repository changes").

Nobody is there to accept anything, so the task runs read-only, as in the dry run (real reading and search,
everything else simulated). The result is ONE conversation "⏰ name" per task, found in the list: each run adds its
request (dated) and its reply to it. A problem (engine missing, memory full...) is written there, never passed
over in silence.
A notification channel (Gotify, ntfy, Telegram, webhook: see notifications.py) can be attached to a task: the result is
sent to it when the task has finished. A task starts only if no reply is in progress (there is a single graphics card).

A task comes back every week on the days chosen, on a cron rule (`cron.py`), or every N minutes; or it happens only ONCE
on a given date (it then pauses itself). It can be changed, stopped while it works, and deleted (with or without its
conversation). Deleting a running task stops it. Each run is noted (the last ten), including the runs that could not
start: nothing fails silently.

What happens to the runs that fell while Lutin was off (LEARNING-010) is a policy of each task (`manquee`):
- `ignorer` (the default of a new task): at start-up the missed runs are not run; ONE entry of the history says how many
  there were (state `manquee`), the log and the task's channel say so, and the next planned moment is the normal one;
- `une_fois`: one run catches up for all of them, its request says how many it stands for. A task stored before the
  policy existed has no `manquee` and behaves so (a weekly task catches up the same day).
Only a start of Lutin counts as « off »: a task that waits for the machine to be free is late, not missed.

A run that ends in an error can be retried (`essais_max`, 0 to 5, none by default): after a wait that doubles from one
minute up to thirty (`backoff`), the task shows `nouvel_essai` meanwhile and nobody is notified until the last attempt.
The states of a run are explicit: `TERMINAL_STATES` end a run, `OPEN_STATES` are still going on.

A task can name a recipe (`recette`, LEARNING-011; see recipes.py): each run then starts the recipe's mission instead of
a read-only turn. The checks were decided and, where needed, approved when the task was created; the exact approved
commands are kept in the task (`approuvees`) and are the only ones the run lets through, so a recipe or a rule changed
since stops the run (an error, retried like any other) instead of running what nobody read. The mission is a dry run
unless the person asked for an autonomous one when creating the task. A run does not start while the mission of the run
before is unfinished.
"""

import re
import secrets
import threading
from datetime import datetime, timedelta

from . import cron, scheduler, secret_detector, storage
from . import tasks as _tasks
from .i18n import t as _t
from .core_proxy import lazy_core as _m  # core imports this module back: see core_proxy
from . import turn_runner
from . import app_context as _context

MAX_TASKS = 20
MAX_HISTORY = 10
TRIGGERS = ("semaine", "cron", "intervalle")
POLICIES = ("ignorer", "une_fois")
CATCH_UP = timedelta(days=8)  # a weekly task has its last planned day in it
INTERVAL_MIN, INTERVAL_MAX = 5, 44640  # minutes: five minutes to thirty-one days
RETRIES_MAX = 5
BACKOFF_FIRST, BACKOFF_MAX = 60, 1800  # seconds
MISSED_COUNT_LIMIT = 100
# What a run leaves in `derniere_etat` (and in each history entry): it ended, or it is still going on.
TERMINAL_STATES = ("ok", "erreur", "arretee", "manquee", "interrompue")
OPEN_STATES = ("en_cours", "nouvel_essai")
RE_HOUR = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")
# Task id -> stop event, while the task works.
RUNNING = {}
# Conversations of tasks deleted while they worked: erased when the turn ends (otherwise the turn would write them
# back).
TO_REMOVE = set()
LOCK = threading.Lock()
PERIOD = 30  # seconds between two looks at the clock
LOOP = {"fil": None, "stop": threading.Event()}  # the scheduler's thread, and what stops it (ADR 0014, stage 4)


def path():
    """The file of the tasks, in the data folder."""
    return _m.DATA / "planifie.json"


def read():
    """The tasks, as stored: in the task table once M-3 is done (ADR 0025), in their file before. Entries that are not
    dictionaries or have no id are dropped."""
    tasks = _tasks.records("scheduled")
    if tasks is None:
        tasks = storage.read_json(path(), [])
    return [t for t in tasks if isinstance(t, dict) and t.get("id")] if isinstance(tasks, list) else []


def _write(tasks):
    """Writes the whole list of tasks: the task table first (after M-3), then the file of 1.x (dual write)."""
    import json

    _tasks.save("scheduled", tasks)
    storage.write_atomic(path(), json.dumps(tasks, ensure_ascii=False, indent=1))


def _now():
    """The clock of the scheduler (a seam for the tests)."""
    return datetime.now()


def trigger_of(task):
    """`semaine` (weekly, or once on a date), `cron` or `intervalle`. A task stored before the triggers is weekly."""
    return task.get("declencheur") or "semaine"


def policy_of(task):
    """What to do with the runs missed while Lutin was off. A task stored before the policy existed catches up."""
    return task.get("manquee") or "une_fois"


def backoff(retries_done):
    """The seconds to wait before the next retry: one minute, doubled each time, thirty minutes at most."""
    return min(BACKOFF_FIRST * 2 ** max(0, int(retries_done)), BACKOFF_MAX)


def _bounded_int(value, low, high, message):
    if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
        raise ValueError(message)
    return value


def _validate(
    name,
    prompt,
    hour,
    days,
    folder,
    notifier,
    date,
    now=None,
    *,
    trigger="semaine",
    cron_text="",
    interval=0,
    missed=None,
    retries=0,
    recipe_name="",
):
    """Checks the settings of a task and returns the fields to store. Raises ValueError with a message for the user.

    `manquee` is returned only when `missed` is given (a change keeps what the task has). A task with a recipe may leave
    the request empty: it then names the recipe."""
    name, prompt = " ".join(str(name or "").split())[:60], str(prompt or "").strip()
    if recipe_name and not prompt:
        prompt = _t("Recette « {} »").format(recipe_name)
    if not name or not prompt:
        raise ValueError(_t("Donne un nom et la demande à traiter."))
    if len(prompt) > 4000:
        raise ValueError(_t("La demande est trop longue (4 000 caractères au plus)."))
    secret_detector.refuse(name, prompt)
    if trigger not in TRIGGERS:
        raise ValueError(_t("Déclencheur inconnu : {}.").format(", ".join(TRIGGERS)))
    now = now or _now()
    rule_text, minutes = "", 0
    if trigger == "cron":
        rule = cron.parse(cron_text)  # a CronError is a ValueError with its message
        gap = rule.smallest_gap(now)
        if gap is not None and gap < timedelta(minutes=INTERVAL_MIN):
            raise ValueError(
                _t(
                    "Cette règle lance la tâche plus d'une fois toutes les {} minutes : choisis-en une moins fréquente."
                ).format(INTERVAL_MIN)
            )
        rule_text, hour, days, date = rule.text, "", [], ""
    elif trigger == "intervalle":
        minutes = _bounded_int(
            interval,
            INTERVAL_MIN,
            INTERVAL_MAX,
            _t("L'intervalle va de {} minutes à {} minutes.").format(INTERVAL_MIN, INTERVAL_MAX),
        )
        hour, days, date = "", [], ""
    else:
        if not RE_HOUR.match(str(hour or "")):
            raise ValueError(_t("L'heure doit être au format HH:MM (par exemple 08:30)."))
        date = str(date or "").strip()
        if date:
            try:
                day = datetime.strptime(date, "%Y-%m-%d")
            except ValueError:
                raise ValueError(_t("La date doit être au format AAAA-MM-JJ.")) from None
            h, m = (int(x) for x in hour.split(":"))
            if day.replace(hour=h, minute=m) <= now:
                raise ValueError(_t("Cette date et cette heure sont déjà passées."))
            days = [day.weekday()]
        else:
            try:
                days = sorted({int(j) for j in (days or [])})
            except (TypeError, ValueError):
                days = []
            if not days or any(j < 0 or j > 6 for j in days):
                raise ValueError(_t("Choisis au moins un jour de la semaine."))
    if missed is not None and missed not in POLICIES:
        raise ValueError(_t("Exécutions manquées : « ignorer » ou « une_fois »."))
    retries = _bounded_int(retries, 0, RETRIES_MAX, _t("Les nouveaux essais vont de 0 à {}.").format(RETRIES_MAX))
    notifier = str(notifier or "")
    if notifier:
        from . import notifications

        if notifications.find(notifier) is None:
            raise ValueError(_t("Ce canal de notification n'existe plus."))
    fields = {
        "nom": name,
        "prompt": prompt,
        "heure": hour,
        "jours": days,
        "date": date,
        "travail": str(folder or "")[:80],
        "notifier": notifier,
        "declencheur": trigger,
        "cron": rule_text,
        "intervalle": minutes,
        "essais_max": retries,
    }
    if missed is not None:
        fields["manquee"] = missed
    return fields


def _recipe_record(recipe, folder):
    """What a task keeps of its recipe, decided now (`recipes.prepare`), or None when it names none."""
    if recipe is None:
        return None
    from . import recipes

    fields = {"name", "values", "autonomous", "approve_checks"}
    if (
        not isinstance(recipe, dict)
        or set(recipe) - fields
        or not isinstance(recipe.get("name"), str)
        or not isinstance(recipe.get("autonomous", False), bool)
        or not isinstance(recipe.get("approve_checks", False), bool)
    ):
        raise ValueError(_t("La recette d'une tâche : {}.").format(", ".join(sorted(fields))))
    info = recipes.prepare(
        recipe["name"],
        recipe.get("values", {}),
        str(folder or ""),
        autonomous=recipe.get("autonomous", False),
        approve=recipe.get("approve_checks", False),
    )
    return {
        "name": info["name"],
        "version": info["version"],
        "valeurs": info["values"],
        "autonome": info["autonomous"],
        "approuvees": info["approved"],
        "controles": info["checks"],
    }


def add(
    nom,
    prompt,
    heure,
    jours,
    travail="",
    notifier="",
    date="",
    *,
    trigger="semaine",
    cron_text="",
    interval=0,
    missed="ignorer",
    retries=0,
    recipe=None,
):
    """Creates a task and returns it. Raises ValueError when the list is full or the settings are wrong.

    `recipe`: {"name", "values", "autonomous", "approve_checks"} to run a recipe (see `_recipe_record`); a RecipeError
    (a ValueError) says what is refused, and `checks_need_approval` lists the commands to read."""
    record = _recipe_record(recipe, travail)
    fields = _validate(
        nom,
        prompt,
        heure,
        jours,
        travail,
        notifier,
        date,
        trigger=trigger,
        cron_text=cron_text,
        interval=interval,
        missed=missed,
        retries=retries,
        recipe_name=record["name"] if record else "",
    )
    if record:
        fields["recette"] = record
    with LOCK:
        tasks = read()
        if len(tasks) >= MAX_TASKS:
            raise ValueError(_t("Déjà {} tâches planifiées : supprime-en une d'abord.").format(MAX_TASKS))
        task = dict(
            fields,
            id=secrets.token_hex(4),
            derniere_notif="",
            actif=True,
            cree=_now().isoformat(timespec="seconds"),
            derniere_exec="",
            derniere_conv="",
            derniere_etat="",
            derniere_erreur="",
            essais_faits=0,
            essai_a="",
            historique=[],
        )
        tasks.append(task)
        _write(tasks)
    return task


def _moment(task):
    """What decides WHEN a task runs, in a form that compares a stored task with new settings."""
    return (
        trigger_of(task),
        task.get("heure") or "",
        tuple(task.get("jours") or ()),
        task.get("date") or "",
        task.get("cron") or "",
        task.get("intervalle") or 0,
    )


def change(ident, nom, prompt, heure, jours, travail="", notifier="", date="", **options):
    """Changes a task (everything that can be set at creation). `options` are the keyword arguments of `add`
    (`trigger`, `cron_text`, `interval`, `missed`, `retries`); what is not given stays as the task has it.

    If the moment changes, the task starts again from now: it does not "catch up" with an hour that has just passed.
    """
    unknown = sorted(set(options) - {"trigger", "cron_text", "interval", "missed", "retries", "recipe"})
    if unknown:
        raise ValueError(_t("Réglage inconnu : {}.").format(", ".join(unknown)))
    current = next((t for t in read() if t["id"] == ident), None)
    if current is None:
        raise ValueError(_t("Cette tâche planifiée n'existe plus."))
    # The approval was given for a folder: a task that moves to another one gives its recipe again.
    if current.get("recette") and "recipe" not in options and str(travail or "")[:80] != current.get("travail", ""):
        raise ValueError(
            _t("La tâche change de dossier de travail : donne sa recette de nouveau pour approuver ses contrôles.")
        )
    record = _recipe_record(options.pop("recipe"), travail) if "recipe" in options else current.get("recette")
    settings = {
        "trigger": trigger_of(current),
        "cron_text": current.get("cron", ""),
        "interval": current.get("intervalle", 0),
        "missed": None,
        "retries": current.get("essais_max", 0),
    }
    settings.update(options)
    fields = _validate(
        nom, prompt, heure, jours, travail, notifier, date, recipe_name=record["name"] if record else "", **settings
    )
    with LOCK:
        tasks = read()
        for t in tasks:
            if t["id"] == ident:
                moment_changed = _moment(t) != _moment(fields)
                t.update(fields)
                if record:
                    t["recette"] = record
                else:
                    t.pop("recette", None)
                if moment_changed:
                    t["cree"] = _now().isoformat(timespec="seconds")
                    t["actif"] = True
                    t["repere"] = ""
                    t["essai_a"], t["essais_faits"] = "", 0
                _write(tasks)
                return t
    raise ValueError(_t("Cette tâche planifiée n'existe plus."))


def modify(ident, **champs):
    """Sets some stored fields of a task (keyword arguments are the stored keys). Returns the task."""
    with LOCK:
        tasks = read()
        for t in tasks:
            if t["id"] == ident:
                t.update(champs)
                _write(tasks)
                return t
    raise ValueError(_t("Cette tâche planifiée n'existe plus."))


def switch(ident, on):
    """Pauses a task or lets it go on. One that goes on starts again from now, as when its moment changes: what was
    planned while it was paused is not caught up."""
    task = next((t for t in read() if t["id"] == ident), None)
    fields = {"actif": on}
    if on and task is not None and not task.get("actif"):
        fields.update(repere=_now().isoformat(timespec="seconds"), essai_a="", essais_faits=0)
        if task.get("derniere_etat") == "nouvel_essai":
            fields["derniere_etat"] = "erreur"  # the retry it waited for is given up
    return modify(ident, **fields)


def remove(ident, conversation=False):
    """Deletes the task for good (it will not run again). A task at work is stopped.

    `conversation` also deletes its "⏰ ..." conversation (kept by default).
    """
    with LOCK:
        tasks = read()
        task = next((t for t in tasks if t["id"] == ident), None)
        if task is None:
            raise ValueError(_t("Cette tâche planifiée n'existe plus."))
        _write([t for t in tasks if t["id"] != ident])
    stop_event = RUNNING.get(ident)
    if stop_event is not None:
        stop_event.set()
    conv = task.get("derniere_conv")
    if conversation and conv:
        if stop_event is not None:
            TO_REMOVE.add(conv)
        else:
            _m.conv_delete(conv)
    _m.log_event(
        "Tâche planifiée « {} » supprimée{}.".format(
            task.get("nom", ""), " (et sa conversation)" if conversation and conv else ""
        )
    )
    return {"ok": True}


def stop_task(ident):
    """Stops the task while it works (it stays scheduled for the next time)."""
    stop_event = RUNNING.get(ident)
    if stop_event is None:
        raise ValueError(_t("Cette tâche ne travaille pas en ce moment."))
    stop_event.set()
    return {"ok": True}


def _moments(task, key):
    """The stored dates of the task named by `key`s, as datetimes (an empty or unreadable one is left out)."""
    found = []
    for name in key:
        try:
            if task.get(name):
                found.append(datetime.fromisoformat(task[name]))
        except (TypeError, ValueError):
            continue
    return found


def _anchor(task):
    """The latest of the creation, the last run and the last moment dealt with (a skipped one): what is planned
    after it has not been handled yet."""
    dates = _moments(task, ("cree", "derniere_exec", "repere"))
    return max(dates) if dates else datetime.min


def _rule(task):
    """The cron rule of a task, or None when what is stored does not read (a file edited by hand)."""
    try:
        return cron.parse(task.get("cron", ""))
    except cron.CronError:
        return None


def due(task, now):
    """The date of the last planned run if it has passed and is not handled yet, else None.

    Weekly: today at the set hour; a task created after that hour of the day waits for the next day. One that catches up
    (`une_fois`, chosen) also has the last planned day, a former one, for a week: a reminder of last spring does not run
    out of the blue, it is reported. Cron: the last moment of the rule at or before
    `now`. Interval: the last start (or the creation) plus the interval.
    """
    planned = _last_planned(task, now)
    if planned is None or planned.date() == now.date() or trigger_of(task) != "semaine":
        return planned
    return planned if task.get("manquee") == "une_fois" and now - planned < CATCH_UP else None


def _last_planned(task, now):
    """The last planned moment at or before `now` that is not handled yet, today or on a former day, else None."""
    if not task.get("actif"):
        return None
    kind = trigger_of(task)
    if kind == "cron":
        rule = _rule(task)
        planned = rule.previous(now) if rule else None
    elif kind == "intervalle":
        planned = _anchor(task) + timedelta(minutes=int(task.get("intervalle") or 0))
        if planned > now or not task.get("intervalle"):
            return None
    else:
        h, m = (int(x) for x in task["heure"].split(":"))
        if task.get("date"):
            days = [datetime.strptime(task["date"], "%Y-%m-%d")]
        else:
            days = [now - timedelta(days=back) for back in range(8)]
            days = [day for day in days if day.weekday() in task.get("jours", [])]
        moments = [day.replace(hour=h, minute=m, second=0, microsecond=0) for day in days]
        planned = next((moment for moment in moments if moment <= now), None)
    if planned is None:
        return None
    if any(date >= planned for date in _moments(task, ("cree", "derniere_exec", "repere"))):
        return None
    return planned


def retry_due(task, now):
    """True when the task waits for a retry whose time has come."""
    if not task.get("actif") or not task.get("essai_a"):
        return False
    return any(date <= now for date in _moments(task, ("essai_a",)))


def missed_count(task, now):
    """How many planned moments have fallen since the task was last handled, up to MISSED_COUNT_LIMIT."""
    kind = trigger_of(task)
    if kind == "cron":
        rule = _rule(task)
        return len(rule.between(_anchor(task), now, MISSED_COUNT_LIMIT)) if rule else 0
    if kind == "intervalle" and task.get("intervalle"):
        return min(MISSED_COUNT_LIMIT, int((now - _anchor(task)) / timedelta(minutes=task["intervalle"])))
    count, moment = 1, _last_planned(task, now)
    while moment and not task.get("date") and count < MISSED_COUNT_LIMIT:  # weekly: the planned days before that one
        moment -= timedelta(days=1)
        if moment <= _anchor(task):
            break
        count += moment.weekday() in task.get("jours", [])
    return count


def next_one(task, now):
    """The ISO text of the next planned run, for the display."""
    if not task.get("actif"):
        return ""
    if task.get("essai_a"):
        return task["essai_a"][:16]
    kind = trigger_of(task)
    planned = due(task, now)
    if kind == "cron":
        rule = _rule(task)
        moment = planned or (rule.next_after(now) if rule else None)
        return moment.isoformat(timespec="minutes") if moment else ""
    if kind == "intervalle":
        moment = planned or _anchor(task) + timedelta(minutes=int(task.get("intervalle") or 0))
        return moment.isoformat(timespec="minutes")
    h, m = (int(x) for x in task["heure"].split(":"))
    if task.get("date"):
        day = datetime.strptime(task["date"], "%Y-%m-%d").replace(hour=h, minute=m)
        return day.isoformat(timespec="minutes") if day > now or planned else ""
    if planned:
        return planned.isoformat(timespec="minutes")
    for ahead in range(8):
        day = (now + timedelta(days=ahead)).replace(hour=h, minute=m, second=0, microsecond=0)
        if day.weekday() in task["jours"] and day > now:
            return day.isoformat(timespec="minutes")
    return ""


def state():
    """The tasks, with their next run and whether they work now, for the page."""
    now = _now()
    tasks = []
    for t in read():
        task_state = t.get("derniere_etat", "")
        if task_state == "en_cours" and t["id"] not in RUNNING:
            task_state = "interrompue"  # Lutin stopped while it was working
        tasks.append(dict(t, derniere_etat=task_state, prochaine=next_one(t, now), en_cours=t["id"] in RUNNING))
    return {"taches": tasks}


def _conversation(task):
    """(conversation, new): always the SAME conversation for a task (created at its first run).

    Not a new one each time.
    """
    if task.get("derniere_conv"):
        try:
            return _m.conv_read(task["derniere_conv"]), False
        except (OSError, ValueError):
            pass
    conv = _m.conv_new()
    conv["titre"] = "⏰ " + task["nom"]
    return conv, True


def _latest_reply(conv):
    """The last assistant reply after the last user message, or '' when there is none."""
    for msg in reversed(conv.get("messages", [])):
        if msg.get("role") == "assistant" and isinstance(msg.get("content"), str) and msg["content"].strip():
            return msg["content"].strip()
        if msg.get("role") == "user":
            break
    return ""


def _note(ident, **fields):
    """Updates a task, and never fails if it was deleted meanwhile. True if it still exists."""
    try:
        modify(ident, **fields)
        return True
    except ValueError:
        return False


def _record(ident, final_state, start, error="", seconds=None):
    """Adds this run to the last ten runs of the task (date, result, duration, error)."""
    with LOCK:
        tasks = read()
        for t in tasks:
            if t["id"] == ident:
                entry = {
                    "date": start.isoformat(timespec="seconds"),
                    "etat": final_state,
                    "duree_s": int((_now() - start).total_seconds()) if seconds is None else seconds,
                    "erreur": str(error)[:300],
                }
                t["historique"] = ([entry, *list(t.get("historique") or [])])[:MAX_HISTORY]
                _write(tasks)
                return


def _failure_startup(task, text):
    """The task could not start (its working folder has gone...). This is written on the task, in the log and in the
    notification, and the task is not retried every 30 seconds.
    """
    start = _now()
    _m.log_event("Tâche planifiée « {} » : impossible de démarrer ({}).".format(task["nom"], text[:200]))
    if _note(
        task["id"],
        derniere_exec=start.isoformat(timespec="seconds"),
        derniere_etat="erreur",
        derniere_erreur=text[:300],
        essai_a="",  # a task that cannot start is not retried: what is wrong stays wrong
    ):
        _record(task["id"], "erreur", start, text)
        _notify(task, "erreur", "⚠ " + text)


def execute(ident, retry=False):
    """Runs a task now. Returns the id of ITS conversation (the same at every run).

    Raises ValueError if the machine is already busy or the task already works. A task that cannot start (its working
    folder has gone) writes this on itself and returns ''. `retry`: this run is a retry of a failed one (the series of
    retries goes on); any other run starts a new series.
    """
    task = next((t for t in read() if t["id"] == ident), None)
    if task is None:
        raise ValueError(_t("Cette tâche planifiée n'existe plus."))
    with _m.TURNS_LOCK:
        if ident in RUNNING:
            raise ValueError(_t("Cette tâche travaille déjà."))
    if task.get("recette"):
        return _execute_recipe(task, retry)  # a mission is started: no reply seat needed
    if turn_runner.full():
        raise ValueError(_t("Une réponse est déjà en cours : la tâche attend."))
    conv, new = _conversation(task)

    def in_turn(stop):
        # Under the turn lock, with the seat: two launches of the same task cannot both pass.
        if ident in RUNNING:
            raise ValueError(_t("Cette tâche travaille déjà."))
        RUNNING[ident] = stop

    try:
        # A conversation where someone is typing has no second turn (ADR 0015).
        seat = turn_runner.reserve(conv, work=task.get("travail", "") if new else None, also=in_turn)
    except turn_runner.TurnRefused as refusal:
        if refusal.code == turn_runner.WORKSPACE_CONFLICT:
            storage.conv_delete(conv["id"])
            _failure_startup(task, refusal.message)
            return ""
        if new:
            storage.conv_delete(conv["id"])
        raise ValueError(_t("Une réponse est déjà en cours : la tâche attend.")) from None
    stop = seat.stop
    start = _now()
    retries_done = int(task.get("essais_faits") or 0) + 1 if retry else 0
    missed = int(task.get("manquees") or 0)
    _note(
        ident,
        derniere_exec=start.isoformat(timespec="seconds"),
        derniere_conv=conv["id"],
        derniere_etat="en_cours",
        derniere_erreur="",
        essai_a="",
        essais_faits=retries_done,
        manquees=0,
    )
    final_state, problems = "ok", []

    def collect(event):
        # The errors of the turn arrive as events: they are kept to be written in the conversation.
        if event.get("type") == "erreur":
            problems.append(str(event.get("texte", "")))

    request = (
        _t("(Tâche planifiée « {} » lancée le {} à {}.)").format(
            task["nom"], start.strftime("%d/%m/%Y"), start.strftime("%H:%M")
        )
        + " "
        + (
            _t("(Rattrapage : cette exécution remplace {} exécutions manquées.)").format(_count_text(missed)) + " "
            if missed > 1
            else ""
        )
        + task["prompt"]
    )
    try:
        _m.log_event("Tâche planifiée « {} » : démarrage (conversation {}).".format(task["nom"], conv["id"]))
        seat.run(request, collect, _m.settings(), identity="planifié", read_only=True)
    except Exception as error:  # noqa: BLE001
        final_state = "erreur"
        problems.append(_t("Erreur inattendue : {}").format(str(error)[:300]))
        _m.log_event("Tâche planifiée « {} » en erreur : {!r}".format(task["nom"], error))
    finally:
        seat.release()
        with _m.TURNS_LOCK:
            RUNNING.pop(ident, None)
    stopped = stop.is_set()
    result = ""
    try:
        final = _m.conv_read(conv["id"])
        result = _latest_reply(final)
        # A task that produced nothing says so in its conversation: never "nothing done" without an explanation.
        if (problems or not result) and not stopped:
            final_state = "erreur"
            text = (
                problems[-1]
                if problems
                else _t(
                    "Aucune réponse n'a été écrite : le moteur n'a rien répondu. Vérifie qu'un moteur est démarré (Modèles › Moteurs) puis lance la tâche de nouveau."
                )
            )
            if not result or problems:
                final["messages"].append(
                    {"role": "assistant", "content": "⚠ " + text, "ts": datetime.now().isoformat(timespec="seconds")}
                )
                _m.conv_write(final)
            result = result if (result and not problems) else "⚠ " + text
            _m.log_event("Tâche planifiée « {} » sans résultat : {}".format(task["nom"], text[:200]))
    except (OSError, ValueError):
        pass
    if conv["id"] in TO_REMOVE:
        # Its task was deleted with its conversation while it worked: the end-of-turn write is undone.
        TO_REMOVE.discard(conv["id"])
        try:
            _m.conv_delete(conv["id"])
        except (OSError, ValueError):
            pass
    if stopped:
        final_state = "arretee"
    error_text = "" if final_state == "ok" else (result if final_state == "erreur" else "")
    return _end_run(task, conv["id"], start, retries_done, final_state, result, error_text)


def _end_run(task, conv_id, start, retries_done, final_state, result, error_text):
    """What follows a run, whatever it was: a retry is planned when the failure has some left, the state and the entry
    of the history are written, the channel is told (not for a stop, nor between two attempts). Returns `conv_id`."""
    ident = task["id"]
    # A failure with retries left is not the end: the task says so, and waits the backoff.
    again = final_state == "erreur" and retries_done < int(task.get("essais_max") or 0)
    run_state = final_state  # what this run was, for its entry in the history
    wait = 0
    if again:
        wait = backoff(retries_done)
        final_state = "nouvel_essai"
        _m.log_event(
            "Tâche planifiée « {} » : nouvel essai dans {} s ({} sur {}).".format(
                task["nom"], wait, retries_done + 1, task.get("essais_max")
            )
        )
    exists = _note(
        ident,
        derniere_etat=final_state,
        derniere_erreur=error_text[:300],
        essai_a=(_now() + timedelta(seconds=wait)).isoformat(timespec="seconds") if again else "",
        **({"actif": False} if task.get("date") and final_state not in ("arretee", "nouvel_essai") else {}),
    )
    if not exists:
        return conv_id  # deleted while it ran: nothing to note, nobody to tell
    _record(ident, run_state, start, error_text)
    if final_state not in ("arretee", "nouvel_essai"):
        _notify(task, final_state, result)
    return conv_id


def _execute_recipe(task, retry):
    """A run of a task with a recipe: starts the recipe's mission with the commands approved at the task's creation.

    No model turn is asked here, the mission has its own. What happened is written in the task's conversation, like any
    other run. Returns the id of that conversation."""
    from . import mission, recipes

    ident = task["id"]
    with _m.TURNS_LOCK:
        if ident in RUNNING:
            raise ValueError(_t("Cette tâche travaille déjà."))
        RUNNING[ident] = threading.Event()
    start = _now()
    retries_done = int(task.get("essais_faits") or 0) + 1 if retry else 0
    conv, _new = _conversation(task)
    _note(
        ident,
        derniere_exec=start.isoformat(timespec="seconds"),
        derniere_conv=conv["id"],
        derniere_etat="en_cours",
        derniere_erreur="",
        essai_a="",
        essais_faits=retries_done,
        manquees=0,
    )
    wanted = task["recette"]
    final_state, text = "ok", ""
    try:
        before = mission.find(task.get("derniere_mission", "")) if task.get("derniere_mission") else None
        if before is not None and before.get("etat") in ("en_cours", "pause", "bloquee"):
            raise ValueError(_t("La mission du lancement précédent n'est pas finie : cette exécution n'a pas démarré."))
        started = recipes.start(
            wanted["name"],
            wanted["valeurs"],
            task.get("travail", ""),
            approved=wanted.get("approuvees", ()),
            autonomous=bool(wanted.get("autonome")),
        )
        _note(ident, derniere_mission=started["id"])
        text = _t("Recette « {} » lancée : mission « {} ».").format(wanted["name"], started["nom"])
        version = (started.get("recette") or {}).get("version")
        if version != wanted.get("version"):
            text += " " + _t(
                "(La recette est passée de la version {} à la version {} depuis la création de la tâche.)"
            ).format(wanted.get("version"), version)
        _m.log_event("Tâche planifiée « {} » : {}".format(task["nom"], text))
    except recipes.RecipeError as error:
        final_state, text = "erreur", _recipe_refusal(error)
    except ValueError as error:
        final_state, text = "erreur", str(error)
    finally:
        with _m.TURNS_LOCK:
            RUNNING.pop(ident, None)
    if final_state == "erreur":
        _m.log_event("Tâche planifiée « {} » en erreur : {}".format(task["nom"], text[:200]))
    try:
        final = _m.conv_read(conv["id"])
        final["messages"] += [
            {
                "role": "user",
                "content": _t("(Tâche planifiée « {} » lancée le {} à {}.)").format(
                    task["nom"], start.strftime("%d/%m/%Y"), start.strftime("%H:%M")
                )
                + " "
                + task["prompt"],
                "ts": start.isoformat(timespec="seconds"),
            },
            {
                "role": "assistant",
                "content": text if final_state == "ok" else "⚠ " + text,
                "ts": _now().isoformat(timespec="seconds"),
            },
        ]
        _m.conv_write(final)
    except (OSError, ValueError):
        pass
    return _end_run(task, conv["id"], start, retries_done, final_state, text, "" if final_state == "ok" else text)


def _recipe_refusal(error):
    """What a recipe that cannot start says, with the commands that were not approved."""
    if error.code == "checks_need_approval":
        commands = ", ".join(check["command"] for check in error.checks)
        return _t(
            "Le contrôle de la recette n'est plus celui que tu as approuvé : modifie la tâche pour l'approuver de nouveau ({})."
        ).format(commands)
    return error.message


def _count_text(count):
    """« 4 », or « 100+ » when the count stopped at its limit."""
    return f"{count}+" if count >= MISSED_COUNT_LIMIT else str(count)


def _skip(task, count, now):
    """Reports ONE missed entry for the runs of `task` that fell while Lutin was off, and does not run them: in the
    history, on the task, in the log and in its channel. The next moment is the normal one."""
    text = _t("Lutin était éteint : {} exécution(s) planifiée(s) manquée(s), sans rattrapage.").format(
        _count_text(count)
    )
    _m.log_event("Tâche planifiée « {} » : {}".format(task["nom"], text))
    if _note(
        task["id"],
        repere=now.isoformat(timespec="seconds"),
        derniere_etat="manquee",
        derniere_erreur=text,
        essai_a="",
        **({"actif": False} if task.get("date") else {}),  # its only moment is gone: paused, as after its run
    ):
        _record(task["id"], "manquee", now, text, seconds=0)
        _tasks.note("scheduled", task["id"], "missed", {"count": count, "policy": "ignorer"})
        _notify(task, "manquee", "⚠ " + text)


def reconcile_missed(now=None):
    """The runs that fell while Lutin was off, dealt with by each task's policy (see the head of this file). Called at
    start-up, before the loop runs anything. Returns the ids of the tasks whose missed runs were skipped.

    A task that works, is paused, or has nothing due is left alone; a task that catches up (`une_fois`) is not touched:
    the loop runs it once, and its request says how many runs it stands for. A task stored before the policy existed
    catches up the same day only: what it missed on a former day is reported."""
    now = now or _now()
    skipped = []
    for task in read():
        if task["id"] in RUNNING:
            continue
        if _last_planned(task, now) is None:
            continue
        count = missed_count(task, now)
        if policy_of(task) == "ignorer" or due(task, now) is None:
            _skip(task, count, now)
            skipped.append(task["id"])
        elif count > 1:
            _note(task["id"], manquees=count)
    return skipped


def _notify(task, final_state, result):
    """Sends the result through the channel attached to the task, if there is one.

    The outcome of the sending is kept for the page.
    """
    if not task.get("notifier"):
        return
    from . import notifications

    title = "⏰ " + task["nom"] + ("" if final_state == "ok" else " — " + _t("problème"))
    try:
        notifications.send(task["notifier"], title, result or _t("(pas de réponse)"))
        outcome = "ok"
    except ValueError as error:
        outcome = str(error)[:200]
        _m.log_event("Tâche planifiée « {} » : notification impossible ({}).".format(task["nom"], outcome))
    try:
        modify(task["id"], derniere_notif=outcome)
    except ValueError:
        pass


def run_first_due(now=None):
    """Starts the first due task if the machine is free. Returns its id, or None."""
    now = now or _now()
    for task in read():
        if task["id"] in RUNNING or _m.ACTIVE_TURNS:
            continue
        retrying = False
        if due(task, now) is None:
            retrying = retry_due(task, now)
            if not retrying:
                continue
        try:
            execute(task["id"], **({"retry": True} if retrying else {}))
        except ValueError:
            return None
        return task["id"]
    return None


def _look():
    """One look at the clock, every PERIOD seconds: the first task that is due, then the curator once a day. False: a task
    that follows another one waits for the next look, so that the person's own turns pass first."""
    try:
        run_first_due()
    except Exception as error:  # noqa: BLE001 — the curator has its turn whatever a task did
        _m.log_event(f"Planification : {error!r}")
    try:
        from . import curator

        curator.daily()  # once a day when the person turned it on (A-3)
    except Exception as error:  # noqa: BLE001
        _m.log_event(f"Curateur : {error!r}")
    return False


def start():
    """Starts the scheduler. The tasks that were running when Lutin stopped are marked "interrompue" first."""
    reconcile_missed()
    for t in read():
        if t.get("derniere_etat") == "en_cours":
            _note(
                t["id"],
                derniere_etat="interrompue",
                derniere_erreur=_t("Lutin s'est arrêté pendant que la tâche travaillait."),
            )
            # read-only: nothing to check; the run is not done again, the next one comes at its time
            _tasks.note("scheduled", t["id"], "recovered", {"resumed": False, "run": "interrompue"})
    if LOOP["fil"] is not None and LOOP["fil"].is_alive():
        return
    LOOP["stop"].clear()
    LOOP["fil"] = scheduler.join(
        "scheduled", _look, PERIOD, LOOP["stop"], lambda error: _m.log_event(f"Planification : {error!r}")
    )


# The state this module keeps, declared for a new context and its conformance test (ADR 0014, stage 3).
_context.register(__name__, RUNNING, TO_REMOVE)
_context.register(__name__, LOOP, initial=True, close=lambda: _context.stopping(LOOP["stop"].set, LOOP["fil"]))
