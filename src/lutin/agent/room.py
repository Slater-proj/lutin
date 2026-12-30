"""The longer window of a conversation where something is made.

A program, the thoughts before it, its files read again and its repairs do not fit in the usual window. A model gets a longer
one when the person left the window to Lutin, and when it keeps its place and its speed (`fit_assistant.roomier_window`).

From then on every request to that model asks for the same window, the title of a conversation included: with two windows for
one model, Ollama would load it again each time. The window belongs to that model: another one that takes its place in the turn
starts from the setting again, and a model that ran out of memory loses it."""

from .. import agent  # names that tests replace on lutin.agent are read through it at call time
from .. import app_context as _context
from .. import creation_brief, fit_assistant
from ..core_proxy import lazy_core as _m  # core imports this module back: see core_proxy

GIVEN = {}  # (engine, model) -> its longer window
WORK_TOOLS = {"ecrire", "modifier", "modifier_plusieurs", "executer"}


def _works(conv):
    """True for a conversation where something is made or changed: asked for, or already going on."""
    return any(
        creation_brief.kind(m.get("content"))
        if m.get("role") == "user"
        else any((call.get("function") or {}).get("name") in WORK_TOOLS for call in m.get("tool_calls") or ())
        for m in conv.get("messages") or ()
    )


def _key(r):
    return str(r.get("moteur") or ""), str(r.get("modele") or "")


def _left_to_lutin(r):
    asked = int(r.get("_num_ctx_asked") or r.get("num_ctx") or 0)
    return asked == _m.DEFAULT_SETTINGS["num_ctx"] and not r.get("machine") and not r.get("_mission")


def wanted(r, asked):
    """The window to ask for with these settings: `asked`, or the longer one this model was given."""
    given = GIVEN.get(_key(r), 0)
    return given if given > asked and _left_to_lutin(r) else asked


def give(conv, r):
    """Look whether this conversation deserves a longer window; True when the model has just been given one."""
    if not r.get("num_ctx") or not _left_to_lutin(r) or _key(r) in GIVEN or not _works(conv):
        return False
    asked = _m.DEFAULT_SETTINGS["num_ctx"]
    try:
        window = fit_assistant.roomier_window(agent.current_engine(r), r["modele"], asked)
    except Exception as error:  # noqa: BLE001  (an estimate must never prevent answering)
        _m.log_event(f"Fenêtre de travail : {error!r}")
        return False
    if window <= asked:
        return False
    GIVEN[_key(r)] = window
    return True


def forget(r):
    """This model ran out of memory: it starts from the setting again, until Lutin is started again."""
    GIVEN[_key(r)] = 0


_context.register(__name__, GIVEN)
