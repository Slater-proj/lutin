"""The outbound gate (ADR 0048): the only caller of an engine's `chat`, `chat_stream` and `embeddings`.

Every request to a model goes through here, whatever asked for it: a turn, a summary, a background job, a measure, a
paired machine that borrows this one. The gate says where the engine is (`locality`), and:

- an engine on this machine is called as it is: nothing is checked, copied or written, so it costs nothing;
- elsewhere, the request leaves. In order: the strict offline mode, then what the project lets leave
  (`outbound_policy`), or `Refused`; what looks like a secret is masked; the send is written in the log
  (`outbound_log`) before the first byte leaves; `on_send` tells the caller, who stamps the answer; the end is written.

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
from contextvars import ContextVar
from dataclasses import dataclass
from functools import lru_cache

from . import engines, locality, offline, outbound_log, outbound_policy, secret_detector
from .i18n import t as _t

# What a request is for, as written in the log. The small tasks use the names of `auxiliary_models`.
CONVERSATION, BACKGROUND, BATCH = "conversation", "background", "batch"
COMMIT_MESSAGE, TONE, ADDON = "commit_message", "tone", "addon"
CHECK, MEASURE, MEANING = "check", "measure", "meaning"
PAIRED_REQUEST, API_REQUEST = "paired_request", "api_request"

OFFLINE, POLICY, LOG = "offline", "policy", "log"  # the rule that refused


class Refused(offline.OfflineError):
    """The gate did not let a request leave. `rule` says which rule, `place` and `host` where it was going, `project` what
    the person can change."""

    def __init__(self, message, rule, place, host, project):
        super().__init__(message)
        self.rule, self.place, self.host, self.project = rule, place, host, project


@dataclass(frozen=True)
class Origin:
    """Who asks: the project the text comes from (`None`: unknown, nothing leaves), the conversation, what for, and what to
    call when the request leaves the machine."""

    project: str | None
    purpose: str
    conversation: str = ""
    on_send: object = None


# The origin of the request being routed: read by `machines.routing`, in the thread of the call.
_ROUTED: ContextVar[Origin | None] = ContextVar("lutin_gate_origin", default=None)


def of_settings(settings, purpose):
    """The origin of a request made with the settings of a conversation or a project (`_project`, which
    `storage.apply_options` and `projects.apply_preset` write). Settings that name no project cannot say: nothing leaves."""
    return Origin(settings.get("_project"), purpose, str(settings.get("_conversation") or ""))


def of_conversation(conv, purpose, on_send=None):
    """The origin of a request about a conversation: its project is the work folder it keeps, even one taken out of the
    list since (it then lets nothing leave)."""
    folder = conv.get("travail")
    return Origin(folder if isinstance(folder, str) else "", purpose, str(conv.get("id") or ""), on_send)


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
            "{} est {}, et ce projet garde tout sur cette machine. Pour l'autoriser : Projets › Permissions › Ce qui peut sortir."
        )
    return Refused(text.format(label, where), POLICY, place, host, project)


def refused(engine, project):
    """The `Refused` this engine would meet for this project, or None: to leave a candidate aside before calling it."""
    return refusal(place_of(engine), address_of(engine), project, getattr(engine, "name", "") or "")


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


class _Send:
    """One request that leaves: its lines in the log."""

    def __init__(self, origin, place, address, name, model, wire, masked):
        self.start = time.monotonic()
        self.ended = False
        host = locality.host_of(address)
        fields = {
            "project": origin.project or "",
            "conversation": origin.conversation,
            "purpose": origin.purpose,
            "service": name,
            "model": str(model or ""),
            "place": place,
            "host": host,
            "consent": "paired" if place == locality.PAIRED_MACHINE else "project",
            "masked": masked,
        }
        try:
            self.id = outbound_log.begin(fields, wire)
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

    def end(self, status, event=None):
        """Write how it ended, once."""
        if self.ended:
            return
        self.ended = True
        event = event if isinstance(event, dict) else {}
        read, written = (_number(event.get(key)) for key in ("prompt_eval_count", "eval_count"))
        outbound_log.end(self.id, status, time.monotonic() - self.start, read, written)


def _number(value):
    return int(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else 0


class _LoggedStream:
    """The stream of an engine elsewhere: the same events, and the end of the send in the log."""

    def __init__(self, stream, send):
        self.stream, self.send = stream, send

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
                    if event.get("error"):
                        self.send.end(outbound_log.FAILED)
                    elif event.get("done"):
                        self.send.end(outbound_log.DONE, event)
                yield event
        except (OSError, ValueError):
            self.send.end(outbound_log.FAILED)
            raise


def _leaves(engine, origin):
    """The place of an engine that is elsewhere, or None when it is here. Raises `Refused`."""
    place = place_of(engine)
    if place == locality.THIS_MACHINE:
        return None
    no = refused(engine, origin.project)
    if no is not None:
        raise no
    return place


def _wire(engine, method, body):
    """The JSON body the engine will send, when it can say; else the request in Lutin's own format."""
    wire = getattr(engine, "wire", None)
    return wire(method, body) if callable(wire) else body


def _open(engine, origin, place, method, body):
    """(the request without its secrets, the send opened in the log)."""
    clean, masked = without_secrets(body)
    name = getattr(engine, "name", "") or getattr(engine, "id", "") or ""
    wire = _wire(engine, method, clean)
    return clean, _Send(origin, place, address_of(engine), name, body.get("model"), wire, masked)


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
    place = _leaves(engine, origin)
    if place is None:
        return engine.chat(body, timeout)
    body, send = _open(engine, origin, place, "chat", body)
    try:
        reply = engine.chat(body, timeout)
    except BaseException:
        send.end(outbound_log.FAILED)
        raise
    send.end(outbound_log.DONE, reply)
    return reply


def chat_stream(engine, body, timeout, origin):
    """The events of a streamed answer of this engine (`engines.Engine.chat_stream`), if the request may go there."""
    if getattr(type(engine), "routes", False) is True:
        return _through(engine, origin, "chat_stream", body, timeout)
    place = _leaves(engine, origin)
    if place is None:
        return engine.chat_stream(body, timeout)
    body, send = _open(engine, origin, place, "chat_stream", body)
    try:
        return _LoggedStream(engine.chat_stream(body, timeout), send)
    except BaseException:
        send.end(outbound_log.FAILED)
        raise


def embeddings(engine, model, texts, timeout, origin):
    """The vectors of these texts (`engines.Engine.embeddings`), if they may go there. Always the engine here or the one
    of the settings: a paired machine lends its models to talk, not to search."""
    if getattr(type(engine), "routes", False) is True:
        engine = engine.local
    place = _leaves(engine, origin)
    if place is None:
        return engine.embeddings(model, texts, timeout)
    body, send = _open(engine, origin, place, "embeddings", {"model": model, "input": list(texts)})
    try:
        found = engine.embeddings(model, body["input"], timeout)
    except BaseException:
        send.end(outbound_log.FAILED)
        raise
    send.end(outbound_log.DONE)
    return found


def paired(machine, body, call):
    """Send a request to a paired machine: `call()` opens it. Returns (the response, the send to end)."""
    origin = _ROUTED.get() or Origin(None, CONVERSATION)
    name, address = str(machine.get("nom") or "?"), machine.get("adresse", "")
    no = refusal(locality.PAIRED_MACHINE, address, origin.project, name)
    if no is not None:
        raise no
    send = _Send(origin, locality.PAIRED_MACHINE, address, name, body.get("model"), body, 0)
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
