"""Scheduled tasks: a request that Lutin handles on its own at a fixed time ("each morning, summarise the
repository changes").

Nobody is there to accept anything, so the task runs read-only, as in the dry run (real reading and search,
everything else simulated). The result is ONE conversation "⏰ name" per task, found in the list: each run adds its
request (dated) and its reply to it. A problem (engine missing, memory full...) is written there, never passed
over in silence.
A notification channel (Gotify, ntfy, Telegram, webhook: see notifications.py) can be attached to a task: the result is
sent to it when the task has finished. A task starts only if no reply is in progress (there is a single graphics card).

A task comes back every week on the days chosen, or happens only ONCE on a given date (it then pauses itself). It can be
changed, stopped while it works, and deleted (with or without its conversation). Deleting a running task stops it. Each
run is noted (the last ten), including the runs that could not start: nothing fails silently.
"""

import re
import secrets
import threading
from datetime import datetime

from . import storage
from . import tasks as _tasks
from .i18n import t as _t
from .core_proxy import lazy_core as _m  # core imports this module back: see core_proxy
from . import turn_runner
from . import app_context as _context

MAX_TASKS = 20
MAX_HISTORY = 10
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


def _validate(name, prompt, hour, days, folder, notifier, date, now=None):
    """Checks the settings of a task and returns the fields to store. Raises ValueError with a message for the user."""
    name, prompt = " ".join(str(name or "").split())[:60], str(prompt or "").strip()
    if not name or not prompt:
        raise ValueError(_t("Donne un nom et la demande à traiter."))
    if len(prompt) > 4000:
        raise ValueError(_t("La demande est trop longue (4 000 caractères au plus)."))
    if not RE_HOUR.match(str(hour or "")):
        raise ValueError(_t("L'heure doit être au format HH:MM (par exemple 08:30)."))
    now = now or datetime.now()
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
    notifier = str(notifier or "")
    if notifier:
        from . import notifications

        if notifications.find(notifier) is None:
            raise ValueError(_t("Ce canal de notification n'existe plus."))
    return {
        "nom": name,
        "prompt": prompt,
        "heure": hour,
        "jours": days,
        "date": date,
        "travail": str(folder or "")[:80],
        "notifier": notifier,
    }


def add(nom, prompt, heure, jours, travail="", notifier="", date=""):
    """Creates a task and returns it. Raises ValueError when the list is full or the settings are wrong."""
    fields = _validate(nom, prompt, heure, jours, travail, notifier, date)
    with LOCK:
        tasks = read()
        if len(tasks) >= MAX_TASKS:
            raise ValueError(_t("Déjà {} tâches planifiées : supprime-en une d'abord.").format(MAX_TASKS))
        task = dict(
            fields,
            id=secrets.token_hex(4),
            derniere_notif="",
            actif=True,
            cree=datetime.now().isoformat(timespec="seconds"),
            derniere_exec="",
            derniere_conv="",
            derniere_etat="",
            derniere_erreur="",
            historique=[],
        )
        tasks.append(task)
        _write(tasks)
    return task


def change(ident, nom, prompt, heure, jours, travail="", notifier="", date=""):
    """Changes a task (everything that can be set at creation).

    If the moment changes, the task starts again from now: it does not "catch up" with an hour that has just passed.
    """
    fields = _validate(nom, prompt, heure, jours, travail, notifier, date)
    with LOCK:
        tasks = read()
        for t in tasks:
            if t["id"] == ident:
                moment_changed = (t.get("heure"), t.get("jours"), t.get("date", "")) != (
                    fields["heure"],
                    fields["jours"],
                    fields["date"],
                )
                t.update(fields)
                if moment_changed:
                    t["cree"] = datetime.now().isoformat(timespec="seconds")
                    t["actif"] = True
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


def due(task, now):
    """The date of the last planned run (today at the set hour) if it has passed and is not done yet, else None.

    A task created after that hour of the day waits for the next day. A PC that was off at the set hour catches up at
    start-up, on the same day only.
    """
    if not task.get("actif"):
        return None
    if task.get("date"):
        if now.date().isoformat() != task["date"]:
            return None
    elif now.weekday() not in task.get("jours", []):
        return None
    h, m = (int(x) for x in task["heure"].split(":"))
    planned = now.replace(hour=h, minute=m, second=0, microsecond=0)
    if now < planned:
        return None
    for date in (task.get("cree"), task.get("derniere_exec")):
        if date and datetime.fromisoformat(date) >= planned:
            return None
    return planned


def next_one(task, now):
    """The ISO text of the next planned run, for the display."""
    if not task.get("actif"):
        return ""
    from datetime import timedelta

    h, m = (int(x) for x in task["heure"].split(":"))
    if task.get("date"):
        day = datetime.strptime(task["date"], "%Y-%m-%d").replace(hour=h, minute=m)
        return day.isoformat(timespec="minutes") if day > now or due(task, now) else ""
    for ahead in range(8):
        day = (now + timedelta(days=ahead)).replace(hour=h, minute=m, second=0, microsecond=0)
        if day.weekday() in task["jours"] and (day > now or (ahead == 0 and due(task, now))):
            return day.isoformat(timespec="minutes")
    return ""


def state():
    """The tasks, with their next run and whether they work now, for the page."""
    now = datetime.now()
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


def _record(ident, final_state, start, error=""):
    """Adds this run to the last ten runs of the task (date, result, duration, error)."""
    with LOCK:
        tasks = read()
        for t in tasks:
            if t["id"] == ident:
                entry = {
                    "date": start.isoformat(timespec="seconds"),
                    "etat": final_state,
                    "duree_s": int((datetime.now() - start).total_seconds()),
                    "erreur": str(error)[:300],
                }
                t["historique"] = ([entry, *list(t.get("historique") or [])])[:MAX_HISTORY]
                _write(tasks)
                return


def _failure_startup(task, text):
    """The task could not start (its working folder has gone...). This is written on the task, in the log and in the
    notification, and the task is not retried every 30 seconds.
    """
    start = datetime.now()
    _m.log_event("Tâche planifiée « {} » : impossible de démarrer ({}).".format(task["nom"], text[:200]))
    if _note(
        task["id"],
        derniere_exec=start.isoformat(timespec="seconds"),
        derniere_etat="erreur",
        derniere_erreur=text[:300],
    ):
        _record(task["id"], "erreur", start, text)
        _notify(task, "erreur", "⚠ " + text)


def execute(ident):
    """Runs a task now. Returns the id of ITS conversation (the same at every run).

    Raises ValueError if the machine is already busy or the task already works. A task that cannot start (its working
    folder has gone) writes this on itself and returns ''.
    """
    task = next((t for t in read() if t["id"] == ident), None)
    if task is None:
        raise ValueError(_t("Cette tâche planifiée n'existe plus."))
    with _m.TURNS_LOCK:
        if ident in RUNNING:
            raise ValueError(_t("Cette tâche travaille déjà."))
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
    start = datetime.now()
    _note(
        ident,
        derniere_exec=start.isoformat(timespec="seconds"),
        derniere_conv=conv["id"],
        derniere_etat="en_cours",
        derniere_erreur="",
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
                    "Aucune réponse n'a été écrite : le moteur n'a rien répondu. Vérifie qu'un moteur est démarré (Réglages > Moteur) puis lance la tâche de nouveau."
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
    exists = _note(
        ident,
        derniere_etat=final_state,
        derniere_erreur=error_text[:300],
        **({"actif": False} if task.get("date") and final_state != "arretee" else {}),
    )
    if not exists:
        return conv["id"]  # deleted while it ran: nothing to note, nobody to tell
    _record(ident, final_state, start, error_text)
    if final_state != "arretee":
        _notify(task, final_state, result)
    return conv["id"]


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
    now = now or datetime.now()
    for task in read():
        if due(task, now) and not _m.ACTIVE_TURNS and task["id"] not in RUNNING:
            try:
                execute(task["id"])
            except ValueError:
                return None
            return task["id"]
    return None


def loop():
    """The scheduler's loop: checks for a due task every PERIOD seconds. Runs in a daemon thread."""
    while not LOOP["stop"].is_set():
        try:
            run_first_due()
        except Exception as error:  # noqa: BLE001
            _m.log_event(f"Planification : {error!r}")
        try:
            from . import curator

            curator.daily()  # once a day when the person turned it on (A-3)
        except Exception as error:  # noqa: BLE001
            _m.log_event(f"Curateur : {error!r}")
        LOOP["stop"].wait(PERIOD)


def start():
    """Starts the scheduler. The tasks that were running when Lutin stopped are marked "interrompue" first."""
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
    LOOP["fil"] = threading.Thread(target=loop, daemon=True, name="planification")
    LOOP["fil"].start()


# The state this module keeps, declared for a new context and its conformance test (ADR 0014, stage 3).
_context.register(__name__, RUNNING, TO_REMOVE)
_context.register(__name__, LOOP, initial=True, close=lambda: _context.stopping(LOOP["stop"].set, LOOP["fil"]))
