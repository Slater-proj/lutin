"""Where answers come from: this machine, an online model, or one first and the other when it cannot (ADR 0049).

The person chooses once, for every conversation (setting `answer_place`), may choose otherwise for one conversation
(its options `answer_place` and `online_model`), and for one message:

- `local_only`: nothing goes to the Internet. The gate refuses it whatever a project allows (`gate.refusal`), so this holds
  for the background tasks, the agents and the programs of an agent too, not only for the page;
- `prefer_local` (the default): the model of this machine answers, an online one may be offered under its answer;
- `prefer_online`: an online model answers; where it cannot (offline, no key, budget spent, a project that keeps
  everything here), the model of this machine does, and the page says why;
- `online_only`: an online model answers, or nothing does. No model is loaded on this machine for a conversation.

« Only this machine » chosen for everything is a promise: no conversation goes around it. A conversation may make that
promise for itself, and the gate keeps it too (`conversation_keeps_here`).

None of them opens a project, raises a budget or skips the card: the gate still decides for every request. This module
only says which model a conversation starts with; it asks no model and no provider.
"""

from __future__ import annotations

from . import offline, online_advice, outbound_policy, providers
from .core_proxy import lazy_core as _m

LOCAL_ONLY, PREFER_LOCAL, PREFER_ONLINE, ONLINE_ONLY = "local_only", "prefer_local", "prefer_online", "online_only"
MODES = (LOCAL_ONLY, PREFER_LOCAL, PREFER_ONLINE, ONLINE_ONLY)
HERE, ONLINE, NOWHERE = "here", "online", "nowhere"
# Why no online model answers, in the order they are looked at.
OFFLINE, NO_KEY, NO_MODEL, BUDGET, PROJECT = "offline", "no_key", "no_model", "budget", "project"


def mode(settings=None):
    """The place the person chose; a value written by hand that means nothing is the default."""
    chosen = (settings if settings is not None else _m.settings()).get("lieu_reponses")
    return chosen if chosen in MODES else PREFER_LOCAL


def keeps_here():
    """Did the person say that nothing goes to the Internet?"""
    return mode() == LOCAL_ONLY


def with_own(settings, own):
    """`settings` with what the options `own` of a conversation say of this. Never less strict than « only this machine »."""
    settings = dict(settings)
    if mode(settings) != LOCAL_ONLY:
        settings.update({key: own[key] for key in ("lieu_reponses", "modele_en_ligne") if own.get(key)})
    return settings


def conversation_keeps_here(conversation):
    """Did the person say that this conversation stays on this machine?"""
    return bool(conversation) and _m.options_read(conversation).get("lieu_reponses") == LOCAL_ONLY


def decide(chosen, offers, wanted, *, offline_now, has_key, budget_state, project_open, picked_here=False):
    """`{mode, first, online, why}`: `first` says who answers (`here`, `online`, or `nowhere` when only an online model may
    and there is none), `online` the online model `{engine, name, model}` a message may be sent to (null: none), `why` what
    keeps it from answering ("" when nothing does). `picked_here`: the person picked the online model in this conversation;
    a closed project or a spent budget is then asked about on the card, not decided for them. A pure function."""
    offers = list(offers)
    if chosen == LOCAL_ONLY:
        return {"mode": chosen, "first": HERE, "online": None, "why": ""}
    why = OFFLINE if offline_now else NO_KEY if not has_key else NO_MODEL if not offers else ""
    online = None
    if not why:
        named = next((offer for offer in offers if f"{offer['engine']}|{offer['model']}" == wanted), None)
        picked = named or online_advice.pick(offers, online_advice.BALANCED) or offers[0]
        online = {key: picked[key] for key in ("engine", "name", "model")}
        spent = budget_state in (providers.budget.MISSING, providers.budget.REACHED) and not providers.prices.is_free(
            picked.get("price")
        )
        why = BUDGET if spent else "" if project_open else PROJECT
    if chosen == PREFER_LOCAL:
        first = HERE
    elif chosen == PREFER_ONLINE:
        first = ONLINE if not why or (picked_here and online) else HERE
    else:  # the card says what a closed project or a spent budget asks of the person: the request is not answered here
        first = ONLINE if online else NOWHERE
    return {"mode": chosen, "first": first, "online": online, "why": why}


def of_project(project, own=None):
    """`decide`, for what is known now of this project (`outbound_policy.NO_PROJECT` for none). `own`: what a conversation
    says of it, under the names of its options. Adds `everywhere`, the choice made for every conversation, and `own`: does
    this one say otherwise?"""
    from . import engines

    general = _m.settings()
    settings = with_own(general, own or {})
    ready = [engine for engine in map(engines.by_id, providers.IDS) if engine.api_key()]
    found = decide(
        mode(settings),
        [offer for engine in ready for offer in engine.offers()],
        str(settings.get("modele_en_ligne") or ""),
        offline_now=offline.is_active(),
        has_key=bool(ready),
        budget_state=providers.budget.state()["state"],
        project_open=outbound_policy.get(project)["internet"],
        picked_here=bool((own or {}).get("modele_en_ligne")),
    )
    own_place = (own or {}).get("lieu_reponses") in MODES and mode(general) != LOCAL_ONLY
    return {**found, "everywhere": mode(general), "own": own_place}
