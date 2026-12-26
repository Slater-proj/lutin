"""How many agents of a team work at the same time on this machine, and with which model (3.0 F.1, ADR 0051).

The rules, in the order they are asked:

- the weights of a model are in the memory once: agents that work together share the model that is loaded. An agent more
  costs one conversation more, never one model more. Two different models are never loaded for one team: the agents that
  want another model work after the others (`pick`);
- an agent more is accepted only when it takes nothing from the first one: the conversation keeps its length, no layer
  leaves the card, no expert goes to the SSD, and the speed that is predicted stays above `KEPT_SPEED` of the one of an
  agent alone. A model that already fills the card therefore gives one agent at a time, one after the other;
- the engine must really answer several conversations at once. Ollama does it only when its server was started for that
  (`OLLAMA_NUM_PARALLEL`); otherwise two agents would take turns and have their whole conversation read again each time;
- just before an agent starts beside others, the memory that is free at that moment is looked at again (`busy`, against the
  same limit as every request): what the person opened since then counts.

A server or a paired machine that is not this one uses its own memory: nothing is counted for it here.
"""

import os

from . import engine_capabilities, engines, fit_assistant, health, locality, placement_texts
from .core_proxy import lazy_core as _m  # core imports this module back: see core_proxy
from .i18n import t as _t

MOST = 4  # agents at the same time, whatever the machine
KEPT_SPEED = 0.8  # of the speed of an agent alone, as predicted
SHORTEST = 8192  # no conversation shorter than this is suggested to make room for another agent
# A model that is on the card still takes this much of the memory for its own needs: it is not a part of it.
IN_PASSING = 2 << 30
PARTS = ("dense", "conversation", "experts", "vision", "overhead", "lazy")


def _taken(plan):
    return {where: sum(plan[where].get(part, 0) for part in PARTS) for where in ("vram", "ram")}


def _room_of(plan):
    """The bytes a model may take in the memories it uses here: the card, the memory of the machine, or both."""
    taken, used = _taken(plan), 0
    for where, least in (("vram", 0), ("ram", IN_PASSING if taken["vram"] else 0)):
        if taken[where] > least:
            used += max(0, plan[where]["total"] - plan[where]["reserve"])
    return used


def _as_good(plan, alone):
    """True when `plan`, for several conversations, takes nothing from the one of an agent alone."""
    if any(note["blocks"] for note in plan["notes"]) or plan["speed"] is None or alone["speed"] is None:
        return False
    if plan["context"] < alone["context"] or plan["layers_on_card"] < alone["layers_on_card"] - 0.001:
        return False
    if plan["disk"]["experts"] > alone["disk"]["experts"] or plan["disk"]["experts"]:
        return False  # what is read from the SSD is read for each agent
    slow, fast = plan["speed"]
    slow_alone, fast_alone = alone["speed"]
    return (slow * fast) ** 0.5 >= KEPT_SPEED * (slow_alone * fast_alone) ** 0.5


def _held(engine, model, context, wanted):
    """(how many conversations of `context` fit, the bytes one more takes, the plan of one alone); (1, 0, None) when the
    machine or the model is not known."""
    alone = fit_assistant.plan_of_installed(engine, model, context)
    if alone is None:
        return 1, 0, None
    count, one_more = 1, 0
    for number in range(2, wanted + 1):
        plan = fit_assistant.plan_of_installed(engine, model, context, number)
        if plan is not None and number == 2:
            one_more = max(0, sum(_taken(plan).values()) - sum(_taken(alone).values()))
        if plan is None or not _as_good(plan, alone):
            break
        count = number
    return count, one_more, alone


def _served(engine):
    """How many conversations the server of this engine answers at once, None when it is only a matter of memory."""
    if engine.id == engines.OLLAMA:
        try:
            return max(1, int(os.environ.get("OLLAMA_NUM_PARALLEL") or 1))
        except ValueError:
            return 1
    if engine.id == engines.LLAMACPP:
        return 1 if engine.router_active() else None
    return None if engine_capabilities.of(engine).slots == engine_capabilities.YES else 1


def _elsewhere(engine):
    try:
        return not locality.is_this_machine(engine.address())
    except Exception:  # noqa: BLE001 — an engine without an address runs here
        return False


def room(wanted, model="", context=0):
    """{"agents", "wanted", "why", "text", "model", "context", "one_more", "alone", "holds", "shorter"} for a team that asks for
    `wanted` agents at once with this model (the one in use by default).

    `why`: "asked" (as many as asked), "elsewhere" (the engine is not on this machine), "engine" (its server answers one
    conversation at a time), "memory" (one more would slow the others down), "unknown" (the machine or the model cannot be
    read: one agent). `one_more`: the bytes an agent more takes. `alone`: the bytes of the model with one agent, `holds`:
    those of the memories it is in, less what is kept for the rest of the PC.
    `shorter`: {"context", "agents"} when shorter conversations would let more agents in."""
    settings = _m.settings()
    model = model or str(settings.get("modele") or "")
    context = int(context or settings.get("num_ctx") or 0) or SHORTEST
    wanted = max(1, min(MOST, int(wanted or 1)))
    engine = _m.current_engine(settings)
    answer = {
        "agents": wanted,
        "wanted": wanted,
        "why": "asked",
        "model": model,
        "context": context,
        "one_more": 0,
        "alone": None,
        "holds": 0,
        "shorter": None,
    }
    if _elsewhere(engine):
        return _told(dict(answer, why="elsewhere"))
    held, one_more, alone = _held(engine, model, context, max(2, wanted))
    if alone is not None:
        answer.update(one_more=one_more, alone=_taken(alone), holds=_room_of(alone))
    if wanted == 1:
        return _told(answer)
    served = _served(engine)
    if served is not None and served < wanted and served <= held:
        return _told(dict(answer, agents=served, why="engine"))
    if alone is None:
        return _told(dict(answer, agents=1, why="unknown"))
    if held >= wanted:
        return _told(answer)
    shorter = context // 2
    while shorter >= SHORTEST:
        more = _held(engine, model, shorter, wanted)[0]
        if more > held:
            answer["shorter"] = {"context": shorter, "agents": more}
            break
        shorter //= 2
    return _told(dict(answer, agents=held, why="memory"))


def _told(answer):
    """The answer with its sentence for the person."""
    size = placement_texts.size(answer["one_more"], exact=True)
    agents, wanted = answer["agents"], answer["wanted"]
    if answer["why"] == "elsewhere":
        text = _t("Le moteur est sur une autre machine : sa mémoire n'est pas comptée ici.")
    elif answer["why"] == "engine":
        text = _t(
            "{} à la fois sur {} agents demandés : le serveur du moteur ne répond pas à plus de conversations en même temps. Avec Ollama, c'est le réglage OLLAMA_NUM_PARALLEL de son serveur."
        ).format(agents, wanted)
    elif answer["why"] == "unknown":
        text = _t("Un agent à la fois : la place que prend ce modèle sur cette machine n'est pas encore connue.")
    elif answer["why"] == "memory":
        text = _t(
            "{} à la fois sur {} agents demandés : le modèle est chargé une seule fois, mais chaque agent de plus demande {} Go pour sa conversation et ralentirait les autres. Les suivants attendent leur tour."
        ).format(agents, wanted, size)
        if answer["shorter"]:
            text += " " + _t("Avec des conversations de {} jetons, {} agents tiendraient ensemble.").format(
                answer["shorter"]["context"], answer["shorter"]["agents"]
            )
    elif wanted == 1:
        text = _t("Un agent à la fois : l'équipe n'a besoin de rien de plus que ton modèle seul.")
    else:
        text = _t("{} agents à la fois : le modèle est chargé une seule fois, {} Go de plus par agent.").format(
            agents, size
        )
    return dict(answer, text=text)


def busy():
    """Why no agent may start beside another one right now, "" when nothing stands in the way."""
    settings = _m.settings()
    if not _m.RESOURCE_GUARD or not settings.get("garde_ressources"):
        return ""
    memory = health.system_memory()
    if memory and memory["libre"] < settings["seuil_ram_go"] * health.GB:
        return _t("Il ne reste que {} Go de mémoire libre : l'agent suivant attend.").format(
            placement_texts.size(memory["libre"], exact=True)
        )
    return ""


def fits_here(model):
    """False when this machine cannot run `model` at all (blocked by the planner); True when it can or when nobody knows."""
    settings = _m.settings()
    engine = _m.current_engine(settings)
    if _elsewhere(engine):
        return True
    plan = fit_assistant.plan_of_installed(engine, model, int(settings.get("num_ctx") or SHORTEST))
    return plan is None or not any(note["blocks"] for note in plan["notes"])


def pick(ready, running, model_of, last=""):
    """The next agent to start among `ready` (in the order of the plan), or None when none may start now.

    `running`: the agents at work on this machine. Beside them, only an agent of the same model; alone, first the one whose
    model is `last` loaded, so that a model is not loaded twice for nothing."""
    if running:
        model = model_of(running[0])
        return next((ident for ident in ready if model_of(ident) == model), None)
    return next((ident for ident in ready if last and model_of(ident) == last), ready[0] if ready else None)
