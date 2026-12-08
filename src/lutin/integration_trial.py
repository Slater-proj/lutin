"""The integration trial (ADR 0034, V2 E-1): ComfyUI and ACE-Step each run on one of two paths, chosen per add-on.

The `addon` path is the add-on's own HTTP code; the `mcp` path is a local MCP server of `mcp_servers/`, started here
with `python -I` on first use and closed when idle, like a connector (it goes through the same `mcp.Connection`, so the
same start rule of ADR 0033 and the same minimal environment). Lutin keeps on both paths what is a rule: the checks of
the model's arguments, the approval, the lifecycle of ComfyUI, the place of the result. The server only talks to the
service. Each generation, on either path, is one line of `integration_trial.jsonl` in the data folder: the criteria and
thresholds of the trial are in ADR 0034 « Trial plan », and `summary` gives what they are read from.
"""

import json
import sys
import threading
import time
from pathlib import Path

from . import addons, loaded_resources, mcp
from .core_proxy import lazy_core as _m  # core imports this module back: see core_proxy
from .i18n import t as _t

SERVERS = {"acestep": "acestep.py", "comfyui": "comfyui.py"}
PATHS = ("addon", "mcp")
SETTING = "chemin"
RECORDS = "integration_trial.jsonl"
MAX_RECORDS = 5000  # the oldest lines go past this: the trial has a fixed end date (ADR 0034)
_WRITE = threading.Lock()


def chosen_path(service):
    """`addon` or `mcp`, from the add-on's setting; `addon` when unset or unknown."""
    value = str(addons.settings(service).get(SETTING) or "addon").strip().lower()
    return value if value in PATHS else "addon"


def command(service):
    """The argument list that starts the service's server: this Python, isolated (`-I`), on the server's file."""
    return [sys.executable, "-I", str(Path(__file__).with_name("mcp_servers") / SERVERS[service])]


def _key(service):
    return "trial:" + service  # a connector identifier never holds « : » (mcp.identifier)


def _connection(service, env):
    """The open session with the service's server, started when needed or when its settings changed."""
    key = _key(service)
    with mcp.LOCK:
        c = mcp.CONNECTIONS.get(key)
        if c is not None and c.vivante() and c.serveur.get("env") == env:
            return c
        if c is not None:
            mcp.close(key)
        c = mcp.Connection(key, {"nom": service, "commande": command(service), "env": dict(env)})
        try:
            c.ouvrir()
        except Exception:
            c.fermer()
            raise
        mcp.CONNECTIONS[key] = c
        mcp._watch()
        return c


def close(service=None):
    """Stop one server, or both."""
    for name in [service] if service else list(SERVERS):
        mcp.close(_key(name))


def call(service, tool, args, env, timeout, stop=None):
    """Call `tool` of the service's server: `(ok, text, data, peak_bytes)`. A tool that fails gives ok False and its
    `structuredContent` ({code, args} for Lutin's servers), so that the add-on says it in its own words. A server that
    does not start or does not answer is a ToolError; a stop of the turn is TurnStopped."""
    try:
        connection = _connection(service, env)
        result = connection.requete("tools/call", {"name": tool, "arguments": args}, timeout, stop)
    except mcp.McpError as error:
        raise _m.ToolError(_t("Serveur MCP de {} : {}").format(service, error)) from error
    peak = loaded_resources.memory_process(connection.proc.pid, peak=True) if connection.proc else None
    data = result.get("structuredContent")
    return not result.get("isError"), mcp.text_of_result(result), data if isinstance(data, dict) else {}, peak


# --------------------------------------------------------------------------- records
def records_path():
    return _m.DATA / RECORDS


def record(service, path, ok, seconds, error="", peak_bytes=None):
    """One generation, on either path. Never raises: a full disk does not fail the generation."""
    line = {
        "at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "service": service,
        "path": path,
        "ok": bool(ok),
        "seconds": round(float(seconds), 2),
        "approvals": 1,  # the tools ask exactly once before the path runs (tests/test_integration_trial.py)
    }
    if error:
        line["error"] = str(error)[:300]
    if peak_bytes:
        line["peak_bytes"] = int(peak_bytes)
    try:
        target = records_path()
        target.parent.mkdir(parents=True, exist_ok=True)
        with _WRITE:
            lines = target.read_bytes().splitlines() if target.exists() else []
            lines = [*lines[-(MAX_RECORDS - 1) :], json.dumps(line, ensure_ascii=False).encode("utf-8")]
            target.write_bytes(b"\n".join(lines) + b"\n")
    except OSError as failure:
        _m.log_event(f"Integration trial: record not written ({failure!r}).")


def records():
    """Every line recorded, oldest first; a damaged line is skipped."""
    try:
        raw = records_path().read_bytes().splitlines()
    except OSError:
        return []
    out = []
    for line in raw:
        try:
            item = json.loads(line)
        except ValueError:
            continue
        if isinstance(item, dict):
            out.append(item)
    return out


def _median(values):
    values = sorted(values)
    if not values:
        return None
    middle = len(values) // 2
    return values[middle] if len(values) % 2 else round((values[middle - 1] + values[middle]) / 2, 2)


def summary():
    """Per service and path: count, share completed, median seconds and peak memory, as the thresholds read them."""
    out = {}
    for item in records():
        key = (str(item.get("service")), str(item.get("path")))
        out.setdefault(key, []).append(item)
    return [
        {
            "service": service,
            "path": path,
            "count": len(items),
            "completed": sum(1 for i in items if i.get("ok")),
            "median_seconds": _median([float(i.get("seconds") or 0) for i in items if i.get("ok")]),
            "peak_bytes": max((int(i.get("peak_bytes") or 0) for i in items), default=0) or None,
        }
        for (service, path), items in sorted(out.items())
    ]
