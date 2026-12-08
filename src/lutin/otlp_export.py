"""An optional export of the traces in the OTLP/HTTP JSON format (V2 OBS-006, ADR 0027 item 7).

Off by default. Nothing is ever sent unless the person turned it on, typed an address, and Lutin is not in strict offline
mode. The rules, all checked by `check` before any connection:

- `otlp_export` (setting `export_otlp`) is on, and an address is given (`otlp_endpoint`, setting `otlp_adresse`);
- strict offline mode refuses the export, whatever the address (the net of `offline` would refuse a public one anyway);
- the address is this machine (`localhost`, `127.0.0.0/8`, `::1`) unless the person also allowed a remote one
  (`otlp_allow_remote`, setting `otlp_distant`); a name counts as this machine only when every address it resolves to is;
- an address is `http://` or `https://` with a host, no user name and no password in it;
- the text of the messages is never exported unless `otlp_content` (setting `otlp_contenu`) is on, and then only what the
  trace level kept (`traces`: at the metadata level there is no text to export, only lengths).

What is sent is spans built from the stored events, the same turns and steps as the replay: a span per turn, a span per
run of one stage (`stages`) and a span per tool call, with ids, times, outcome, the failure category, counts, stage and tool
names. The trace id of a turn is made from its conversation and its first sequence number, so sending a turn twice sends
the same ids. Redirections are not followed (a collector cannot send the export elsewhere) and no proxy is used. No header
is added: an address that asks for a key is not supported. A failure to send never reaches a turn: it is reported.

`turn_ended` sends the turn that just ended, in a thread of its own, when the export is on; `export` sends on request.
"""

from __future__ import annotations

import hashlib
import ipaddress
import json
import socket
import threading
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime

from . import __version__, app_context as _context, offline, replay, traces
from .i18n import t as _t

PATH = "/v1/traces"
TIMEOUT_S = 5
# Spans per request, and the largest text kept in an attribute.
BATCH = 400
TEXT_MAX = 2000
SCOPE = "lutin.traces"
# Span kind INTERNAL and status codes of the OTLP protocol.
KIND_INTERNAL = 1
STATUS_OK, STATUS_ERROR = 1, 2

_STATE = {"sending": False}
_LOCK = threading.Lock()


class Refused(Exception):
    """The export is not allowed now. `code`: `off`, `offline`, `bad_endpoint` or `remote_not_allowed`."""

    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def _settings(settings):
    if settings is None:
        from . import core as _m

        settings = _m.settings()
    return settings


def _loopback(host):
    """True when `host` is this machine: a loopback address, or `localhost`, or a name whose every address is."""
    host = str(host or "").strip("[]").lower()
    if not host:
        return False
    try:
        return ipaddress.ip_address(host.split("%")[0]).is_loopback
    except ValueError:
        pass
    if host == "localhost":
        return True
    try:
        found = {info[4][0] for info in socket.getaddrinfo(host, None)}
    except OSError:
        return False
    return bool(found) and all(ipaddress.ip_address(address.split("%")[0]).is_loopback for address in found)


def check(settings=None):
    """The address traces would go to, or `Refused`: see the rules in the module's docstring."""
    settings = _settings(settings)
    if not settings.get("export_otlp"):
        raise Refused("off", _t("L'export OTLP est désactivé."))
    if offline.is_active():
        raise Refused("offline", _t("Mode hors ligne strict : l'export OTLP est refusé."))
    endpoint = str(settings.get("otlp_adresse") or "").strip()
    parts = urllib.parse.urlsplit(endpoint)
    try:
        host = parts.hostname
    except ValueError:
        host = None
    if parts.scheme not in ("http", "https") or not host or parts.username or parts.password:
        raise Refused(
            "bad_endpoint", _t("L'adresse de l'export OTLP doit être http(s)://hôte[:port], sans identifiants.")
        )
    if not settings.get("otlp_distant") and not _loopback(host):
        raise Refused(
            "remote_not_allowed",
            _t("L'adresse de l'export OTLP n'est pas cette machine : autorise explicitement une adresse distante."),
        )
    return endpoint.rstrip("/") + PATH


# ------------------------------------------------------------------------------------------------------------ the spans
def _nanos(stamp):
    try:
        moment = datetime.fromisoformat(stamp)  # whole seconds and microseconds apart: a float loses the last digits
        return str(int(moment.replace(microsecond=0).timestamp()) * 1_000_000_000 + moment.microsecond * 1000)
    except (TypeError, ValueError):
        return ""


def _id(*parts, size):
    return hashlib.sha256(":".join(str(p) for p in parts).encode("utf-8")).hexdigest()[:size]


def _attribute(key, value):
    if isinstance(value, bool):
        return {"key": key, "value": {"boolValue": value}}
    if isinstance(value, int):
        return {"key": key, "value": {"intValue": str(value)}}
    if isinstance(value, float):
        return {"key": key, "value": {"doubleValue": value}}
    return {"key": key, "value": {"stringValue": str(value)}}


def _span(trace, name, start, end, attributes, parent="", error=False, key=""):
    start = start or end or "0"
    span = {
        "traceId": trace,
        "spanId": _id(trace, name, key or start, size=16),
        "name": name,
        "kind": KIND_INTERNAL,
        "startTimeUnixNano": start,
        "endTimeUnixNano": end or start,
        "attributes": [_attribute(k, v) for k, v in attributes.items() if v not in (None, "")],
        "status": {"code": STATUS_ERROR if error else STATUS_OK},
    }
    if parent:
        span["parentSpanId"] = parent
    return span


def _text(value):
    return value[:TEXT_MAX] if isinstance(value, str) else None


def turn_spans(conversation, turn, content=False):
    """The spans of one replayed turn (`replay.build(...)["turns"][i]`): the turn, a run of each stage, each tool call.
    `content`: add the text the trace kept (a string only; lengths and counts are not text)."""
    trace = _id(conversation, turn["first_seq"], size=32)
    start, end = _nanos(turn["started"]), _nanos(turn["ended"]) or _nanos(turn["steps"][-1]["time"])
    failed = turn["outcome"] == "failed"
    root = _span(
        trace,
        "lutin.turn",
        start,
        end,
        {
            "lutin.conversation": conversation,
            "lutin.turn": turn["turn"],
            "lutin.outcome": turn["outcome"],
            "lutin.failure.category": (turn["failure"] or {}).get("category", ""),
            "lutin.events": turn["last_seq"] - turn["first_seq"] + 1,
            "lutin.stages": ",".join(turn["stages"]),
        },
        error=failed,
        key=turn["first_seq"],
    )
    spans, runs = [root], []
    for step in turn["steps"]:
        if not step["stage"]:
            continue
        if runs and runs[-1]["stage"] == step["stage"]:
            runs[-1]["steps"].append(step)
        else:
            runs.append({"stage": step["stage"], "steps": [step]})
    for index, run in enumerate(runs):
        first = run["steps"][0]
        following = runs[index + 1]["steps"][0]["time"] if index + 1 < len(runs) else turn["ended"] or first["time"]
        attributes = {
            "lutin.stage": run["stage"],
            "lutin.events": sum(s.get("pieces", 1) for s in run["steps"]),
            "lutin.failure.category": next((s["category"] for s in run["steps"] if s["category"]), ""),
        }
        if content and run["stage"] == "model":
            attributes["lutin.text"] = _text(
                "".join(
                    s["data"].get("texte", "")
                    for s in run["steps"]
                    if s["kind"] == "text" and isinstance(s["data"].get("texte"), str)
                )
            )
        spans.append(
            _span(
                trace,
                "lutin.stage." + run["stage"],
                _nanos(first["time"]),
                _nanos(following),
                attributes,
                parent=root["spanId"],
                error=bool(attributes["lutin.failure.category"]) and run["stage"] == "failure",
                key=first["seq"],
            )
        )
    for step in turn["steps"]:
        if step["kind"] != "tool_call":
            continue
        result = next((s for s in turn["steps"] if s["seq"] == step.get("result_seq")), None)
        name = str(step["data"].get("nom", ""))
        attributes = {
            "lutin.tool.name": name,
            "lutin.tool.completed": bool(step.get("completed")),
            "lutin.failure.category": (result or {}).get("category", ""),
        }
        if content:
            arguments = step["data"].get("args")
            # only the values the trace kept as text or numbers: a length or a count it left in their place is not content
            kept = (
                {k: v for k, v in arguments.items() if isinstance(v, (str, int, float, bool))}
                if isinstance(arguments, dict)
                else {}
            )
            attributes["lutin.tool.arguments"] = _text(json.dumps(kept, ensure_ascii=False)) if kept else ""
            attributes["lutin.tool.result"] = _text((result or {"data": {}})["data"].get("texte"))
        spans.append(
            _span(
                trace,
                "lutin.tool." + name,
                _nanos(step["time"]),
                _nanos(result["time"]) if result else "",
                attributes,
                parent=root["spanId"],
                error=bool(attributes["lutin.failure.category"]) or not step.get("completed"),
                key=step["seq"],
            )
        )
    return spans


def payload(spans):
    """The body of one request: the OTLP/HTTP JSON form of a list of spans."""
    return {
        "resourceSpans": [
            {
                "resource": {
                    "attributes": [_attribute("service.name", "lutin"), _attribute("service.version", __version__)]
                },
                "scopeSpans": [{"scope": {"name": SCOPE, "version": "1"}, "spans": spans}],
            }
        ]
    }


# ------------------------------------------------------------------------------------------------------------ sending
class _NoRedirection(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def _post(url, body):
    """One request; the answer's status. No redirection, no proxy, no header but the content type."""
    opener = urllib.request.build_opener(_NoRedirection(), urllib.request.ProxyHandler({}))
    request = urllib.request.Request(
        url, data=json.dumps(body).encode("utf-8"), headers={"Content-Type": "application/json"}, method="POST"
    )
    try:
        with opener.open(request, timeout=TIMEOUT_S) as response:
            response.read(1024)
            return response.status
    except urllib.error.HTTPError as error:
        error.close()
        raise


def export(conversation, turn=None, settings=None, events=None):
    """Send the turns of a conversation (or one, by its number) to the configured collector: `{spans, requests, turns}`.
    Raises `Refused` before any connection when the export is not allowed; `OSError` when the collector cannot be reached
    or answers an error (`urllib.error.URLError` is one)."""
    settings = _settings(settings)
    url = check(settings)
    built = replay.build(traces.read(conversation) if events is None else events, conversation)
    chosen = [t for t in built["turns"] if turn is None or t["turn"] == turn]
    content = bool(settings.get("otlp_contenu"))
    spans = [span for t in chosen for span in turn_spans(conversation, t, content)]
    requests = 0
    for start in range(0, len(spans), BATCH):
        status = _post(url, payload(spans[start : start + BATCH]))
        if not 200 <= status < 300:
            raise OSError(f"HTTP {status}")
        requests += 1
    return {"spans": len(spans), "requests": requests, "turns": len(chosen)}


def _send_last_turn(conversation, settings):
    try:
        events = traces.read(conversation)
        turns = replay.build(events, conversation)["turns"]
        if turns:
            export(conversation, turns[-1]["turn"], settings, events)
    except (Refused, OSError, ValueError) as error:
        _log(error)
    finally:
        with _LOCK:
            _STATE["sending"] = False


def turn_ended(conversation, settings=None):
    """A turn of `conversation` ended and its events are stored: when the export is on and allowed, send that turn in a
    thread of its own (one at a time: a collector that is slow does not pile threads up). Never raises, never waits."""
    try:
        settings = _settings(settings)
        if not settings.get("export_otlp"):
            return False
        check(settings)
        with _LOCK:
            if _STATE["sending"]:
                return False
            _STATE["sending"] = True
        threading.Thread(target=_send_last_turn, args=(conversation, settings), daemon=True, name="otlp-export").start()
        return True
    except Refused as refused:
        _log(refused)
    except Exception as error:  # noqa: BLE001 - an export never stops a turn
        _log(error)
    return False


def _log(error):
    try:
        from . import core as _m

        _m.log_event(f"Export OTLP non envoyé : {error!r}")
    except Exception:  # noqa: BLE001
        pass


# The state this module keeps, declared for a new context and its conformance test (ADR 0014, stage 3).
_context.register(__name__, _STATE, initial=True)
