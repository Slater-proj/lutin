"""The online providers (ADR 0047), their prices, the month's budget (ADR 0050), and the request a person reads before it
leaves (ADR 0057)."""

from __future__ import annotations

import urllib.error

from .. import engines as _engines
from .. import offline as _offline
from .. import answer_place, gate, online_advice, outbound_preview, workspaces
from ..agent import self_check
from ..core_proxy import lazy_core as _m
from ..i18n import t as _t
from ..llamacpp_engine.common import EngineError
from ..providers import IDS, budget, prices
from .routing import ApiError, CONFIGURATOR, SESSION, route


def _provider(request):
    ident = request.params["id"]
    if ident not in IDS:
        raise ApiError(404, "not_found", _t("Service en ligne inconnu."))
    return _engines.by_id(ident)


def _refused(action, *arguments):
    """Run an action whose ValueError says what is wrong with the request."""
    try:
        return action(*arguments)
    except (ValueError, EngineError) as error:
        raise ApiError(400, "invalid_request", str(error)) from None


def _budget():
    try:
        return budget.state()
    except OSError as error:
        raise ApiError(503, "budget_unreadable", str(error)) from None


def _view(engine):
    state = engine.status()
    return {
        "id": engine.id,
        "name": engine.name,
        "site": engine.site,
        "key_page": engine.key_page,
        "key": bool(state["installe"]),
        "ready": bool(state["actif"]),
        "detail": state["detail"],
        "chosen": engine.chosen(),
        "free_plan": engine.free_plan,
        "free": engine.is_free(),
    }


@route("GET", "/online/providers", SESSION)
def online_providers(request):
    """`{providers, prices_date, budget}`: each online provider with whether it has a key (`key`, never its value), whether
    it answers (`ready`), why not (`detail`) and the models `chosen` for the menus; the day the public list of prices was
    read (`""`: never) and the state of the month's budget."""
    return {
        "providers": [_view(_engines.by_id(ident)) for ident in IDS],
        "prices_date": prices.list_date(),
        "budget": _budget(),
    }


@route("PUT", "/online/providers/{id}/key", CONFIGURATOR)
def set_online_key(request):
    """`{"key": "..."}` keeps the key of a provider, encrypted, once the provider has accepted it. Reads the public list
    of prices too when it is old. 400 `invalid_request` when the key is refused or the provider does not answer: the key
    kept before stays. Answers the provider."""
    engine, key = _provider(request), request.body.get("key")
    if set(request.body) != {"key"} or not isinstance(key, str) or not key.strip() or len(key) > 1000:
        raise ApiError(400, "invalid_request", _t("Champ attendu : key."))
    if not key.strip().isascii() or any(character.isspace() for character in key.strip()):
        raise ApiError(400, "invalid_request", _t("Cette clé contient un espace ou un accent : copie-la à nouveau."))
    before = engine.api_key()
    if prices.is_old():
        try:
            prices.refresh()
        except ValueError:
            pass  # said by `prices_date`; the prices can be read again later
    _refused(engine.set_key, key)
    problem = engine.error()
    if problem:
        _refused(engine.set_key, before)
        raise ApiError(400, "invalid_request", problem)
    return _view(engine)


@route("DELETE", "/online/providers/{id}/key", CONFIGURATOR)
def forget_online_key(request):
    """Forget the key of a provider. Its chosen models stay, for the day a key comes back. Answers the provider."""
    engine = _provider(request)
    _refused(engine.set_key, "")
    return _view(engine)


@route("GET", "/online/providers/{id}/models", SESSION)
def online_models(request):
    """`{models, error}`: every model of the provider that chats, with its `name`, `context` and `output` (tokens, 0: not
    said), `capabilities` (null: not said), `price` in dollars per million tokens (null: unknown) and `chosen`."""
    engine = _provider(request)
    kept = ("id", "name", "context", "output", "capabilities", "price", "chosen")
    return {"models": [{key: entry[key] for key in kept} for entry in engine.catalogue()], "error": engine.error()}


@route("PUT", "/online/providers/{id}/models", CONFIGURATOR)
def choose_online_models(request):
    """`{"chosen": ["model", ...]}`: the models the menus offer (60 at most). Answers the provider."""
    engine = _provider(request)
    if set(request.body) != {"chosen"}:
        raise ApiError(400, "invalid_request", _t("Champ attendu : chosen."))
    _refused(engine.choose, request.body["chosen"])
    return _view(engine)


@route("PUT", "/online/providers/{id}/plan", CONFIGURATOR)
def set_online_plan(request):
    """`{"free": true}`: the key of this provider is on its free plan, which bills nothing (`free_plan` says which providers
    have one). What is sent then costs 0 $, needs no budget and is still counted; the provider keeps its own limits of
    requests. Answers the provider."""
    engine, free = _provider(request), request.body.get("free")
    if set(request.body) != {"free"} or not isinstance(free, bool):
        raise ApiError(400, "invalid_request", _t("Champ attendu : free."))
    if free and not engine.free_plan:
        raise ApiError(400, "invalid_request", _t("{} n'a pas d'offre gratuite.").format(engine.name))
    engine.set_free(free)
    return _view(engine)


@route("PUT", "/online/prices", CONFIGURATOR)
def set_online_price(request):
    """`{"engine", "model", "input", "output"}`: the price of a model, in dollars per million tokens, as its maker
    publishes it; `input` and `output` null go back to the listed one. `engine` is a provider, or `openai` for a server
    reached by its address. Answers `{price}`."""
    body = request.body
    if set(body) != {"engine", "model", "input", "output"} or not isinstance(body["model"], str) or not body["model"]:
        raise ApiError(400, "invalid_request", _t("Champs attendus : engine, model, input, output."))
    if body["engine"] not in (*IDS, _engines.OPENAI):
        raise ApiError(404, "not_found", _t("Service en ligne inconnu."))
    _refused(prices.put, body["engine"], body["model"], body["input"], body["output"])
    return {"price": _engines.by_id(body["engine"]).price(body["model"])}


@route("POST", "/online/prices/refresh", CONFIGURATOR)
def refresh_online_prices(request):
    """Read the public list of prices again (OpenRouter's, which needs no key). Answers `{prices_date}`; 400 when it cannot
    be read."""
    _refused(prices.refresh)
    return {"prices_date": prices.list_date()}


@route("GET", "/online/budget", SESSION)
def online_budget(request):
    """The month's budget in dollars: `budget` (null: none, nothing is sent), `proposed`, `spent` (the requests under way
    counted with the most they can cost), `task_budget` (the most one task may cost, null: no limit), `state` (`missing`, `ok`, `alert` from 80 %, `reached`), what each provider and
    each project cost, and the earlier months."""
    return _budget()


@route("PUT", "/online/budget", CONFIGURATOR)
def set_online_budget(request):
    """`{"month": 10}` and, optionally, `providers` (`{id: amount}`, smaller limits) and `task` (the most one task may
    cost, null: no such limit). `month` null: no budget, nothing is sent online any more. Answers the state of the budget."""
    body = request.body
    if "month" not in body or set(body) - {"month", "providers", "task"}:
        raise ApiError(400, "invalid_request", _t("Champs attendus : month, et providers ou task si besoin."))
    if isinstance(body.get("providers"), dict) and set(body["providers"]) - {*IDS, _engines.OPENAI}:
        raise ApiError(400, "invalid_request", _t("Service en ligne inconnu."))
    _refused(budget.put, body["month"], body.get("providers"), body.get("task", budget.KEEP))
    return _budget()


@route("GET", "/online/place", SESSION)
def online_place(request):
    """Who answers a conversation (`?conversation=id`, or the next one without it): `{mode, first, online, why, everywhere,
    own}`. `mode` is the place that holds for it: its own option `answer_place` (`own` true), else the setting of that name
    (`everywhere`). For a conversation that is not made yet, `?place=` and `?model=` say what was chosen in it. `first` is `here`, `online`, or `nowhere` (`online_only` and no online model can answer);
    `online` the online model one message may be sent to, `{engine, name, model}`, or null; `why` what keeps it from
    answering: `offline`, `no_key`, `no_model`, `budget`, `project` (it keeps everything here), or "". Asks no provider."""
    ident = request.query.get("conversation")
    if ident:
        try:
            project = gate.of_conversation(_m.conv_read(ident), gate.CONVERSATION).project
        except ValueError:
            raise ApiError(404, "not_found", _t("Conversation inconnue.")) from None
        own = _m.options_read(ident)
    else:  # its first message gives it the folder in use
        project = None
        own = {
            "lieu_reponses": request.query.get("place", "") if request.query.get("place") in answer_place.MODES else "",
            "modele_en_ligne": request.query.get("model", "")[:300],
        }
    if not project:
        project = (workspaces.active(_m.read_config()) or {}).get("id") or ""
    return answer_place.of_project(project, own)


def _asked(request):
    """What the advice is about: the arguments of `online_advice.advise`, or None when there is nothing to say (no request,
    the setting off, offline, or an answer that already came from a provider)."""
    try:
        messages = _m.conv_read(request.params["id"]).get("messages") or []
    except ValueError:
        raise ApiError(404, "not_found", _t("Conversation inconnue.")) from None
    start = next((i for i in range(len(messages) - 1, -1, -1) if messages[i].get("role") == "user"), None)
    settings = _m.settings()
    silent = settings["conseil_en_ligne"] == online_advice.OFF or answer_place.keeps_here()
    if start is None or silent or _offline.is_active():
        return None
    answers = [message for message in messages[start + 1 :] if message.get("role") == "assistant"]
    if any(message.get("sent_to") for message in answers):
        return None
    offers = [offer for ident in IDS if _engines.by_id(ident).api_key() for offer in _engines.by_id(ident).offers()]
    asked = messages[start]
    return {
        "request": asked.get("content"),
        "answer": "".join(str(message.get("content") or "") for message in answers),
        "again": request.query.get("again") == "1",
        "images": bool(asked.get("images")),
        "model": settings["modele"],
        "catalogue": _m.MODELS,
        "preset": settings["conseil_en_ligne"],
        "offers": offers,
        "characters": sum(len(str(message.get("content") or "")) for message in messages[: start + 1]),
        "score": lambda kind: online_advice.measured_here(kind, _m.current_engine().id, settings["modele"]),
    }


@route("GET", "/conversations/{id}/online-advice", SESSION)
def conversation_online_advice(request):
    """`{advice, reread}`: the online model Lutin offers to answer the last message again, `{engine, name, model, kind,
    reason, cost}` (`cost` in dollars, about), or null: the answer of this machine is good enough, it already came from a
    provider, there is no online model, or the setting `online_advice` is off. `?again=1`: the person already asked for
    this answer again. `reread` true: nothing is offered, and the model of this machine may be asked to reread its answer
    (`POST`, setting `self_check`). Asks nothing to any model or provider; 404 for an unknown conversation."""
    asked = _asked(request)
    if asked is None:
        return {"advice": None, "reread": False}
    advice = online_advice.advise(**asked)
    may = _m.settings()["relecture_reponse"] and advice is None and bool(asked["answer"].strip()) and asked["offers"]
    return {"advice": advice, "reread": bool(may) and online_advice.worth_rereading(asked["request"], asked["images"])}


@route("POST", "/conversations/{id}/online-advice", SESSION)
def conversation_reread(request):
    """The model of this machine rereads its last answer (a few seconds, setting `self_check`), and an online model is
    offered when it is not sure of it: `{advice, share}`, `share` the part of « yes » to « is it right? », null when it
    said nothing clear. A weak sign, never a proof. Nothing leaves this machine. 409 `turn_running` during an answer."""
    if request.params["id"] in _m.ACTIVE_TURNS:
        raise ApiError(409, "turn_running", _t("Une réponse est en cours dans cette conversation."))
    asked = _asked(request)
    if asked is None or not _m.settings()["relecture_reponse"] or not str(asked["answer"]).strip():
        return {"advice": None, "share": None}
    try:
        share = self_check.share(
            str(asked["request"] or ""), asked["answer"], _m.apply_options(_m.settings(), request.params["id"])
        )
    except (OSError, ValueError, urllib.error.URLError) as failed:
        raise ApiError(503, "engine_unreachable", str(failed)) from None
    doubt = share is not None and share < self_check.SURE
    return {"advice": online_advice.advise(**asked, doubt=True) if doubt else None, "share": share}


def _preview(request):
    entry = outbound_preview.get(request.params["id"])
    if entry is None:
        raise ApiError(404, "not_found", _t("Cette demande n'est plus gardée : renvoie ton message."))
    return entry


@route("GET", "/outbound/previews/{id}", SESSION)
def outbound_request(request):
    """The exact request that did not leave because its project keeps everything here: `service`, `host`, `model`, `text`,
    `bytes`, `masked` (secrets removed), `hidden` (the stand-ins of the personal data), `estimate` (the most it can cost in
    dollars, null: price unknown). Kept an hour, in memory. 404 after that."""
    return _preview(request)


@route("POST", "/outbound/previews/{id}/allow", CONFIGURATOR)
def allow_outbound_request(request):
    """Let the conversation of this request send its next turn, once, within ten minutes; with `{"for": "conversation"}`, all
    its next turns until Lutin stops or the conversation is told to stay here. The project's policy does not change. Answers
    `{conversation}`; the page then sends the message again."""
    _preview(request)
    wanted = request.body.get("for", "once")
    if set(request.body) - {"for"} or wanted not in ("once", "conversation"):
        raise ApiError(400, "invalid_request", _t("Champ attendu : for (once ou conversation)."))
    return {"conversation": outbound_preview.allow(request.params["id"], wanted == "conversation")}
