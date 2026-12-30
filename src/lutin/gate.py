"""The outbound gate (ADR 0048): the only caller of an engine's `chat`, `chat_stream` and `embeddings`.

Every request to a model goes through here, whatever asked for it: a turn, a summary, a background job, a measure, a
paired machine that borrows this one. The gate says where the engine is (`locality`), and:

- an engine on this machine is called as it is: nothing is checked, copied or written, so it costs nothing;
- elsewhere, the request leaves. In order: the strict offline mode, the choice « only this machine »
  (`answer_place`, for the Internet), then what the project lets leave (`outbound_policy`), or `Refused`; what looks like a secret is masked; the send is written in the log
  (`outbound_log`) before the first byte leaves; `on_send` tells the caller, who stamps the answer; the end is written;
- on the Internet, three more things: the personal data is replaced by stand-ins and put back in the answer
  (`privacy_filter`, unless the project says otherwise); the model must have a price; and the most the request can cost
  must fit in the month's budget (`providers.budget`), which counts what it really cost when it ends. The last two are
  for an engine that may bill (`engines.Engine.bills`), not for a program of the person's on a machine of theirs.

A conversation refused by its project's policy keeps the exact request in memory (`outbound_preview`): the person reads
what would leave and what it would cost, then allows it once, for the project, or not at all.

A paired machine counts as this one (the person paired it), so no project has to allow it and its request keeps its
secrets, which its tools may need; the send is written in the log all the same. The routing to a paired machine
(`machines.routing`) is not an engine: it chooses between the machine and the engine here, and comes back to the gate
for each (`paired`, `chat`), so that « the machine is off, the engine here answers » cannot send a text somewhere else
than allowed.

The caller names the project the text comes from. `None` means that it cannot say, and then nothing leaves.
`tests/test_gate_call_sites.py` reads the source: an engine called from anywhere else, or a new place that opens a
connection, fails it.
"""

from __future__ import annotations

import time
import urllib.error
from contextvars import ContextVar
from dataclasses import dataclass, field
from functools import lru_cache

from . import (
    answer_place,
    engines,
    locality,
    offline,
    outbound_log,
    outbound_policy,
    outbound_preview,
    privacy_filter,
    secret_detector,
)
from .i18n import t as _t
from .providers import budget, prices

# What a request is for, as written in the log. The small tasks use the names of `auxiliary_models`.
CONVERSATION, BACKGROUND, BATCH = "conversation", "background", "batch"
COMMIT_MESSAGE, TONE, ADDON = "commit_message", "tone", "addon"
CHECK, MEASURE, MEANING = "check", "measure", "meaning"
PAIRED_REQUEST, API_REQUEST = "paired_request", "api_request"

# The rule that refused.
OFFLINE, LOCAL_ONLY, POLICY, LOG, PRICE, BUDGET = "offline", "local_only", "policy", "log", "price", "budget"
RECORDING = "recording"  # the voice of a person: no choice lets it leave
CHARACTERS_PER_TOKEN = 3  # on the low side, so that an estimate is rather too high
PICTURE_TOKENS = 1_600
LONGEST_ANSWER = 16_000  # tokens, for an engine on the Internet that is not one of `providers`


class Refused(offline.OfflineError):
    """The gate did not let a request leave. `rule` says which rule, `place` and `host` where it was going, `project` what
    the person can change, `preview` the id of the request kept for them to read (`outbound_preview`), or ''."""

    preview = ""

    def __init__(self, message, rule, place, host, project):
        super().__init__(message)
        self.rule, self.place, self.host, self.project = rule, place, host, project


@dataclass(frozen=True)
class Origin:
    """Who asks: the project the text comes from (`None`: unknown, nothing leaves), the conversation, what for, and what to
    call when the request leaves the machine. `once`: the person has just read this request and lets it go this time."""

    project: str | None
    purpose: str
    conversation: str = ""
    on_send: object = None
    once: bool = False


# The origin of the request being routed: read by `machines.routing`, in the thread of the call.
_ROUTED: ContextVar[Origin | None] = ContextVar("lutin_gate_origin", default=None)


def of_settings(settings, purpose):
    """The origin of a request made with the settings of a conversation or a project (`_project`, which
    `storage.apply_options` and `projects.apply_preset` write). Settings that name no project cannot say: nothing leaves."""
    return Origin(settings.get("_project"), purpose, str(settings.get("_conversation") or ""))


def of_conversation(conv, purpose, on_send=None, once=False):
    """The origin of a request about a conversation: its project is the work folder it keeps, even one taken out of the
    list since (it then lets nothing leave)."""
    folder = conv.get("travail")
    return Origin(folder if isinstance(folder, str) else "", purpose, str(conv.get("id") or ""), on_send, once)


def of_folder(path, purpose):
    """The origin of a request about files: the project whose folder holds them, or unknown."""
    from . import workspaces
    from .core_proxy import lazy_core as _m

    return Origin(workspaces.holding(_m.read_config(), path), purpose)


# Lutin's own words, or a request that belongs to no project.
MEASURING = Origin(outbound_policy.NO_PROJECT, MEASURE)
CHECKING = Origin(outbound_policy.NO_PROJECT, CHECK)
LENDING = Origin(outbound_policy.NO_PROJECT, PAIRED_REQUEST)
SERVING = Origin(outbound_policy.NO_PROJECT, API_REQUEST)
FOR_ADDON = Origin(outbound_policy.NO_PROJECT, ADDON)
JUDGING_TONE = Origin(outbound_policy.NO_PROJECT, TONE)


# --------------------------------------------------------------------------- where, and may it


def address_of(engine):
    """The address an engine is reached at; '' when it declares none (it then runs in this process)."""
    if getattr(type(engine), "routes", False) is True:
        return address_of(engine.local)
    address = getattr(engine, "destination", None) or getattr(engine, "address", None)
    return str(address() or "") if callable(address) else ""


def _strict():
    return offline.is_active() or bool(engines.CONTEXT["hors_ligne"]())


def place_of(engine, strict=None):
    """Where the engine is (`locality.PLACES`). For a routing, where the engine here is: the paired machine is as near."""
    address = address_of(engine)
    return offline.place_of(address, _strict() if strict is None else strict) if address else locality.THIS_MACHINE


@lru_cache(maxsize=16)
def _seen(address, strict, _minute):
    return offline.place_of(address, strict)


def place_shown(engine):
    """`place_of` for a page that asks again every few seconds: a name is looked up once a minute at most. What leaves is
    always decided by `place_of`."""
    address = address_of(engine)
    return _seen(address, _strict(), int(time.monotonic() // 60)) if address else locality.THIS_MACHINE


def refusal(place, address, project, name=""):
    """The `Refused` a request would meet, or None when it may leave."""
    host = locality.host_of(address)
    where = _t("sur Internet") if place == locality.INTERNET else _t("sur une autre machine du réseau local")
    label = f"{name} ({host})" if name else host
    if place == locality.THIS_MACHINE:
        return None
    if _strict():
        # The mode promises that nothing reaches the Internet, whatever a project allows. On the local network, only the
        # addresses the person set as services of Lutin.
        beyond = offline.place_of(address, True) if place == locality.PAIRED_MACHINE else place
        if beyond == locality.INTERNET or (place == locality.LOCAL_NETWORK and host not in offline.allowed_hosts()):
            text = _t("mode hors ligne : {} est {}, rien ne lui est envoyé.").format(
                label, _t("sur Internet") if beyond == locality.INTERNET else where
            )
            return Refused(text, OFFLINE, beyond, host, project)
    if place == locality.INTERNET and answer_place.keeps_here():
        text = _t(
            "{} est sur Internet, et tu as choisi « seulement cette machine » : rien ne lui est envoyé. À changer dans Modèles › En ligne."
        )
        return Refused(text.format(label), LOCAL_ONLY, place, host, project)
    if outbound_policy.allows(project, place):
        return None
    if project is None:
        text = _t("{} est {} : Lutin ne sait pas de quel projet vient ce texte, il reste sur cette machine.")
    elif project == outbound_policy.NO_PROJECT:
        text = _t(
            "{} est {}, et ce qui n'appartient à aucun projet reste sur cette machine. Pour l'autoriser : Journal › Autorisations."
        )
    else:
        text = _t(
            "{} est {}, et ce projet garde tout sur cette machine. Pour l'autoriser : Projets › un projet › Permissions › Ce qui peut sortir de cette machine."
        )
    return Refused(text.format(label, where), POLICY, place, host, project)


def refused(engine, project):
    """The `Refused` this engine would meet for this project, or None: to leave a candidate aside before calling it."""
    return refusal(place_of(engine), address_of(engine), project, getattr(engine, "name", "") or "")


def _no_recording(body, place, address, project):
    """Raise `Refused` when a request that is about to leave carries a recording (`lutin.speech`)."""
    if any(isinstance(m, dict) and m.get("audio") for m in body.get("messages") or ()):
        raise _recording_refused(place, address, project)


def _recording_refused(place, address, project):
    host = locality.host_of(address)
    text = _t("Un enregistrement de voix ne quitte jamais cette machine : rien n'est envoyé à {}.")
    return Refused(text.format(host), RECORDING, place, host, project)


# --------------------------------------------------------------------------- what leaves


def _masked(value, counter):
    """`value` with what looks like a secret masked in every text but the pictures."""
    if isinstance(value, str):
        found = secret_detector.find(value)
        if not found:
            return value
        counter[0] += len(found)
        return secret_detector.redact(value)
    if isinstance(value, dict):
        return {key: inner if key == "images" else _masked(inner, counter) for key, inner in value.items()}
    return [_masked(item, counter) for item in value] if isinstance(value, list) else value


def without_secrets(body):
    """(the request with its secrets masked, how many were). The model's name and the options are left alone."""
    counter = [0]
    clean = {key: inner if key in ("model", "options") else _masked(inner, counter) for key, inner in body.items()}
    return clean, counter[0]


@dataclass
class _Ready:
    """A request ready to leave. `body` is what the engine gets, `wire` what it will send, `names` the stand-ins to put
    back (None: none was used), `estimate` the most it can cost and `price` how it is counted (None: it costs nothing).
    `stored`: what the service may put in its cache of the tokens it reads."""

    body: dict
    wire: dict
    masked: int = 0
    hidden: list = field(default_factory=list)
    names: object = None
    price: dict | None = None
    read: int = 0
    stored: int = 0
    estimate: float = 0.0


def _size(value):
    """(characters, pictures) of a request."""
    if isinstance(value, dict):
        if value.get("type") in ("image", "image_url"):
            return 0, 1
        pictures = value.get("images") if isinstance(value.get("images"), list) else []
        parts = [_size(inner) for key, inner in value.items() if key != "images" or not pictures]
        return sum(part[0] for part in parts), len(pictures) + sum(part[1] for part in parts)
    if isinstance(value, list):
        parts = [_size(item) for item in value]
        return sum(part[0] for part in parts), sum(part[1] for part in parts)
    return len(value) if isinstance(value, str) else 4, 0


def _written(event):
    """The characters an answer, or a piece of it, holds."""
    message = event.get("message") if isinstance(event.get("message"), dict) else {}
    return _size({key: inner for key, inner in message.items() if key != "role"})[0]


def _ready(engine, origin, place, method, body):
    """What would leave: secrets masked, personal data replaced, cost estimated."""
    clean, masked = without_secrets(body)
    ready = _Ready(clean, clean, masked)
    if place == locality.INTERNET:
        if outbound_policy.get(origin.project)["hide_personal"]:
            names, found = privacy_filter.table(origin.conversation), set()
            texts = {key: inner for key, inner in clean.items() if key not in ("model", "options")}
            clean = {**clean, **names.hide(texts, found)}
            ready.names, ready.hidden = (names if found else None), sorted(found)
        written = 0
        if method != "embeddings":
            longest = getattr(engine, "longest_answer", None)
            options = clean.get("options") or {}
            written = longest(clean) if callable(longest) else int(options.get("num_predict") or 0)
            if written <= 0:  # without a limit of its own, the answer gets the one the budget counts with
                written = LONGEST_ANSWER
                clean = dict(clean, options=dict(options, num_predict=written))
        characters, pictures = _size({key: inner for key, inner in clean.items() if key != "options"})
        ready.read = characters // CHARACTERS_PER_TOKEN + pictures * PICTURE_TOKENS
        ready.price = _price(engine, str(body.get("model") or ""))
        if ready.price:
            ready.stored = ready.read if getattr(engine, "writes_cache", False) is True else 0
            ready.estimate = prices.cost(ready.price, ready.read, written, stored=ready.stored)
        ready.body = clean
    wire = getattr(engine, "wire", None)
    ready.wire = wire(method, ready.body) if callable(wire) else ready.body
    return ready


def _bills(engine):
    return getattr(engine, "bills", False) is True


def _price(engine, model):
    price = getattr(engine, "price", None) if _bills(engine) else None
    found = price(model) if callable(price) else None
    return found if isinstance(found, dict) else None


def _affordable(engine, ready, place, origin, model):
    """Raise `Refused` when a request to the Internet has no price, or does not fit in the budget."""
    host, name = locality.host_of(address_of(engine)), getattr(engine, "name", "") or ""
    if ready.price is None:
        text = _t(
            "Le prix de « {} » chez {} n'est pas connu : rien n'est envoyé. Indique-le dans Modèles › En ligne, ou choisis un autre modèle."
        )
        raise Refused(text.format(model, name or host), PRICE, place, host, origin.project)
    try:
        budget.check(engine.id, ready.estimate, origin.conversation)
    except (budget.Exceeded, OSError) as error:
        raise Refused(str(error), BUDGET, place, host, origin.project) from None


class _Send:
    """One request that leaves: its lines in the log, and what it costs."""

    def __init__(self, origin, place, address, name, model, ready, provider=""):
        self.start = time.monotonic()
        self.ended = False
        self.ready, self.project, self.received = ready, origin.project, 0
        self.provider = provider if ready.price else ""
        host = locality.host_of(address)
        fields = {
            "project": origin.project or "",
            "conversation": origin.conversation,
            "purpose": origin.purpose,
            "service": name,
            "model": str(model or ""),
            "place": place,
            "host": host,
            "consent": "paired" if place == locality.PAIRED_MACHINE else "once" if origin.once else "project",
            "masked": ready.masked,
            **({"hidden": len(ready.hidden)} if ready.hidden else {}),
        }
        try:
            self.id = outbound_log.begin(fields, ready.wire)
            if self.provider:
                budget.reserve(self.id, self.provider, ready.estimate, origin.conversation)
        except budget.Exceeded as error:  # another request took what was left since the check
            outbound_log.end(self.id, outbound_log.FAILED, 0)
            raise Refused(str(error), BUDGET, place, host, origin.project) from None
        except OSError as error:
            raise Refused(
                _t("Le journal des envois ne peut pas être écrit ({}) : rien n'est envoyé.").format(error),
                LOG,
                place,
                host,
                origin.project,
            ) from error
        if origin.on_send is not None:
            origin.on_send({"id": self.id, "place": place, "service": name, "model": fields["model"], "host": host})

    def end(self, status, event=None, answered=True):
        """Write how it ended, once. `answered` False: the service took nothing in, so it cost nothing."""
        if self.ended:
            return
        self.ended = True
        event = event if isinstance(event, dict) else {}
        read, written = (_number(event.get(key)) for key in ("prompt_eval_count", "eval_count"))
        cost = None
        if self.provider:
            cached, stored = (_number(event.get(key)) for key in ("prompt_cached_count", "prompt_cache_write_count"))
            if answered and not read and not written:  # the service did not say: counted from what went and came
                read, written = self.ready.read, self.received // CHARACTERS_PER_TOKEN
                stored = self.ready.stored
            cost = prices.cost(self.ready.price, read, written, cached, stored)
            try:
                budget.settle(self.id, self.provider, self.project, cost, read, written)
            except OSError:
                pass  # the reservation stays: the month counts the estimate
        outbound_log.end(self.id, status, time.monotonic() - self.start, read, written, cost)


def _number(value):
    return int(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else 0


class _LoggedStream:
    """The stream of an engine elsewhere: the same events, and the end of the send in the log."""

    def __init__(self, stream, send):
        self.stream, self.send = stream, send
        self.restorer = privacy_filter.Restorer(send.ready.names) if send.ready.names else None

    @property
    def reponse(self):
        """The connection, which `engines.InterruptibleStream` cuts on Stop."""
        return getattr(self.stream, "reponse", None)

    def __enter__(self):
        self.stream.__enter__()
        return self

    def __exit__(self, *failure):
        try:
            return self.stream.__exit__(*failure)
        finally:
            self.send.end(outbound_log.FAILED if failure and failure[0] else outbound_log.STOPPED)

    def __iter__(self):
        try:
            for event in self.stream:
                if isinstance(event, dict):
                    self.send.received += _written(event)
                    if event.get("cut"):  # by the network or by Stop, which closes the connection
                        self.send.end(outbound_log.STOPPED, event)
                    elif event.get("error"):
                        self.send.end(outbound_log.FAILED, event)
                    elif event.get("done"):
                        self.send.end(outbound_log.DONE, event)
                    if self.restorer:
                        if event.get("done") or event.get("error") or (event.get("message") or {}).get("tool_calls"):
                            rest = self.restorer.rest()
                            if rest:
                                yield rest
                        event = self.restorer.event(event)
                        if event is None:
                            continue
                yield event
        except (OSError, ValueError):
            self.send.end(outbound_log.FAILED)
            raise


def _leaves(engine, origin, method, body):
    """(the place of an engine that is elsewhere, the request ready to leave), or (None, None) when it is here. Raises
    `Refused`."""
    place = place_of(engine)
    if place == locality.THIS_MACHINE:
        return None, None
    _no_recording(body, place, address_of(engine), origin.project)
    model = str(body.get("model") or "")
    no = refused(engine, origin.project)
    if place == locality.INTERNET and answer_place.conversation_keeps_here(origin.conversation):
        text = _t(
            "Cette conversation reste sur cette machine : rien n'est envoyé à {}. À changer sous le champ du message."
        )
        host = locality.host_of(address_of(engine))
        no = Refused(text.format(getattr(engine, "name", "") or host), LOCAL_ONLY, place, host, origin.project)
    asks = no is not None and no.rule == POLICY and place == locality.INTERNET and origin.project is not None
    if no is not None and not (asks and origin.once):
        if asks and origin.purpose == CONVERSATION and method == "chat_stream":
            ready = _ready(engine, origin, place, method, body)
            no.preview = outbound_preview.keep(
                conversation=origin.conversation,
                service=getattr(engine, "name", "") or "",
                host=no.host,
                model=model,
                wire=ready.wire,
                masked=ready.masked,
                hidden=ready.hidden,
                estimate=ready.estimate if ready.price else None,
            )
        raise no
    ready = _ready(engine, origin, place, method, body)
    if place == locality.INTERNET and _bills(engine):
        _affordable(engine, ready, place, origin, model)
    return place, ready


def _open(engine, origin, place, ready, model):
    """The send opened in the log and in the budget."""
    name = getattr(engine, "name", "") or getattr(engine, "id", "") or ""
    return _Send(origin, place, address_of(engine), name, model, ready, str(getattr(engine, "id", "") or ""))


def _nothing_taken(error):
    """Did the service refuse the request before doing anything? Then it bills nothing."""
    return isinstance(error, urllib.error.URLError) and not isinstance(getattr(error, "reason", None), TimeoutError)


def _through(engine, origin, method, body, timeout):
    """Hand a request to a routing, which comes back to the gate with the same origin."""
    token = _ROUTED.set(origin)
    try:
        return getattr(engine, method)(body, timeout)
    finally:
        _ROUTED.reset(token)


# --------------------------------------------------------------------------- the calls


def chat(engine, body, timeout, origin):
    """A whole answer of this engine (`engines.Engine.chat`), if the request may go there."""
    if getattr(type(engine), "routes", False) is True:
        return _through(engine, origin, "chat", body, timeout)
    place, ready = _leaves(engine, origin, "chat", body)
    if place is None:
        return engine.chat(body, timeout)
    send = _open(engine, origin, place, ready, body.get("model"))
    try:
        reply = engine.chat(ready.body, timeout)
    except BaseException as error:
        send.end(outbound_log.FAILED, answered=not _nothing_taken(error))
        raise
    send.received = _written(reply)
    send.end(outbound_log.DONE, reply)
    return dict(reply, message=ready.names.restore(reply.get("message"))) if ready.names else reply


def chat_stream(engine, body, timeout, origin):
    """The events of a streamed answer of this engine (`engines.Engine.chat_stream`), if the request may go there."""
    if getattr(type(engine), "routes", False) is True:
        return _through(engine, origin, "chat_stream", body, timeout)
    place, ready = _leaves(engine, origin, "chat_stream", body)
    if place is None:
        return engine.chat_stream(body, timeout)
    send = _open(engine, origin, place, ready, body.get("model"))
    try:
        return _LoggedStream(engine.chat_stream(ready.body, timeout), send)
    except BaseException as error:
        send.end(outbound_log.FAILED, answered=not _nothing_taken(error))
        raise


def embeddings(engine, model, texts, timeout, origin):
    """The vectors of these texts (`engines.Engine.embeddings`), if they may go there. Always the engine here or the one
    of the settings: a paired machine lends its models to talk, not to search."""
    if getattr(type(engine), "routes", False) is True:
        engine = engine.local
    place, ready = _leaves(engine, origin, "embeddings", {"model": model, "input": list(texts)})
    if place is None:
        return engine.embeddings(model, texts, timeout)
    send = _open(engine, origin, place, ready, model)
    try:
        found = engine.embeddings(model, ready.body["input"], timeout)
    except BaseException as error:
        send.end(outbound_log.FAILED, answered=not _nothing_taken(error))
        raise
    send.end(outbound_log.DONE)
    return found


def transcribe(engine, data, kind, model, context, timeout):
    """The words said in a recording (`engines.Engine.transcribe`), on this machine only: no project can let a voice leave,
    so there is no origin to give and nothing to write in the log."""
    if getattr(type(engine), "routes", False) is True:
        engine = engine.local
    place = place_of(engine)
    if place != locality.THIS_MACHINE:
        raise _recording_refused(place, address_of(engine), None)
    return engine.transcribe(data, kind, model, context, timeout)


def paired(machine, body, call):
    """Send a request to a paired machine: `call()` opens it. Returns (the response, the send to end)."""
    origin = _ROUTED.get() or Origin(None, CONVERSATION)
    name, address = str(machine.get("nom") or "?"), machine.get("adresse", "")
    no = refusal(locality.PAIRED_MACHINE, address, origin.project, name)
    if no is not None:
        raise no
    _no_recording(body, locality.PAIRED_MACHINE, address, origin.project)
    send = _Send(origin, locality.PAIRED_MACHINE, address, name, body.get("model"), _Ready(body, body))
    try:
        return call(), send
    except BaseException:
        send.end(outbound_log.FAILED)
        raise


def routed_origin():
    """The origin of the request being routed, for the engine here that answers in the machine's place."""
    return _ROUTED.get() or Origin(None, CONVERSATION)


def logged(stream, send):
    """A stream whose end is written in the log."""
    return _LoggedStream(stream, send)
