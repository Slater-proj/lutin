"""The first launch in one button: the engine, the model that suits this machine and the settings, one after the other.

The person sees the whole list with its sizes, says yes once, and the work goes on in Lutin, not in the page: a closed tab
stops nothing. What is already there is not done again, so a retry, or a new start of Lutin in the middle, only does what
is left (Ollama and llama.cpp both go on with a download that was cut). What to propose is decided by the route
(`api_v1.first_run`); this module only does it.
"""

import threading
import time

from . import app_context as _context
from . import engines
from .core_proxy import lazy_core as _m  # core imports this module back: see core_proxy
from .i18n import t as _t

PATIENCE = 120  # seconds an engine that was just started has to answer
PAUSE = 0.4
LETTING_GO = 15  # seconds a task has to end once it was asked to

_LOCK = threading.Lock()
STATE = {"state": "idle", "steps": [], "router": False}  # idle, running, done, failed or stopped
RUN = {}  # the thread and what stops it


class Failed(Exception):  # noqa: N818 — said to the person as it is, on the step it stopped
    pass


class _Stopped(Exception):  # noqa: N818 — asked by the person
    pass


def view():
    """What the page shows: `state`, `router`, and `steps` in order (`engine`, `fast`, `model`, `settings`)."""
    with _LOCK:
        return {**STATE, "steps": [dict(step) for step in STATE["steps"]]}


def running():
    return STATE["state"] == "running"


def launch(engine, models, *, window, router=False):
    """Prepares `engine`, then downloads `models` (`[(step, model, its name in plain words)]`, the last one is the model in use) in the background.
    ValueError when a preparation already runs."""
    steps = [("engine", engine.name), *((step, said) for step, _, said in models), ("settings", "")]
    stop = threading.Event()
    with _LOCK:
        if STATE["state"] == "running":
            raise ValueError(_t("La préparation est déjà en cours."))
        STATE.update(
            state="running",
            router=bool(router),
            steps=[
                {"id": step, "name": name, "state": "waiting", "text": "", "done": 0, "total": 0}
                for step, name in steps
            ],
        )
        thread = threading.Thread(
            target=_work, args=(engine, list(models), window, bool(router), stop), daemon=True, name="prepare"
        )
        RUN.update(stop=stop, thread=thread, engine=engine.id, download="")
    thread.start()


def stop():
    """Stops after what is being done lets go; what was downloaded is kept. True when something was running."""
    with _LOCK:
        if STATE["state"] != "running":
            return False
        RUN["stop"].set()
        engine, download = RUN["engine"], RUN["download"]
    engines.cancel_task(engine)
    if download and (_m.PULLS.get(download) or {}).get("statut") == "en cours":
        _m.stop_or_forget_download(download)
    return True


def _note(step, **what):
    with _LOCK:
        for one in STATE["steps"]:
            if one["id"] == step:
                one.update(what)


def _work(engine, models, window, router, stop):
    step = "engine"
    try:
        _note(step, state="running")
        _engine(engine, stop)
        _note(step, state="done", text="", done=0, total=0)
        for step, name, _ in models:  # noqa: B007 — the step that fails is named after the loop too
            _note(step, state="running")
            if step == "model":
                _m.save_settings({"modele": name, "num_ctx": window, "fenetre_auto": True})
            _model(step, name, stop)
            _note(step, state="done", text="")
        step = "settings"
        _note(step, state="running")
        _m.save_settings({"modele": models[-1][1], "num_ctx": window, "fenetre_auto": True, "routage": router})
        _note(step, state="done")
        end = "done"
    except _Stopped:
        _note(step, state="waiting", text="")
        end = "stopped"
    except Exception as error:  # noqa: BLE001 — said on its step, never lost in a thread
        # Asked to stop, an engine or a download ends with an error of its own: it is the answer to the person, not a failure.
        end = "stopped" if stop.is_set() else "failed"
        _note(step, state="waiting" if stop.is_set() else "failed", text="" if stop.is_set() else str(error)[:300])
    with _LOCK:
        STATE["state"] = end
        RUN.clear()


def _wait(stop):
    if stop.wait(PAUSE):
        raise _Stopped


def _engine(engine, stop):
    """Installed when it is missing, started when it is stopped, and answering at the end."""
    for name in ("installer", "demarrer"):
        state = engine.status()
        if state["actif"]:
            return
        if name == "installer" and state["installe"]:
            continue
        possible = engine.actions().get(name) or {}
        if not possible.get("possible"):
            if name == "demarrer":
                break  # an engine that starts by itself after its installation: waited for below
            raise Failed(possible.get("raison") or _t("Lutin ne peut pas installer ce moteur ici."))
        engines.launch_task(engine, name)
        asked = time.monotonic()
        while True:
            task = engines.task(engine.id)
            _note("engine", text=task.get("texte", ""), done=task.get("fait", 0), total=task.get("total", 0))
            if task.get("statut") != "en cours":
                break
            if not stop.is_set():
                stop.wait(PAUSE)
                asked = time.monotonic()
            elif time.monotonic() - asked > LETTING_GO:
                break
            else:
                time.sleep(PAUSE)  # the task was asked to stop: a new preparation cannot start before it let go
        if stop.is_set():
            raise _Stopped
        if task.get("statut") != "termine":
            raise Failed(task.get("erreur") or _t("Le moteur n'a pas pu être préparé."))
    _note("engine", text=_t("le moteur démarre"), done=0, total=0)
    limit = time.monotonic() + PATIENCE
    while not engine.status()["actif"]:
        if time.monotonic() > limit:
            raise Failed(_t("Le moteur est installé, mais il ne répond pas encore. Réessaie dans un instant."))
        _wait(stop)


def _model(step, name, stop):
    if name in _m.engine_state()["installes"]:
        return
    with _LOCK:
        if stop.is_set():
            raise _Stopped
        RUN["download"] = name
    _m.install_model(name)
    if stop.is_set() and (_m.PULLS.get(name) or {}).get("statut") == "en cours":
        _m.stop_or_forget_download(name)  # asked while the download was being started: `stop` saw none
    while True:
        pull = dict(_m.PULLS.get(name) or {"statut": "arrete"})
        _note(step, text=pull.get("texte", ""), done=pull.get("fait", 0), total=pull.get("total", 0))
        if pull["statut"] != "en cours":
            break
        _wait(stop)
    if pull["statut"] == "arrete":
        raise _Stopped
    if pull["statut"] != "termine":
        raise Failed(pull.get("texte") or _t("Le téléchargement a échoué."))


def _close():
    with _LOCK:
        thread = RUN.get("thread")
        if thread:
            RUN["stop"].set()
    return [thread] if thread else []


def _reset():
    with _LOCK:
        STATE.clear()
        STATE.update(state="idle", steps=[], router=False)
        RUN.clear()


_context.register(__name__, STATE, RUN, reset=_reset, close=_close)
