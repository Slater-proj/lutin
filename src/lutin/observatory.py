"""The observatory: what Lutin and its models did, kept to understand and debug.

Each model turn (which model, on which machine, how many tokens, at what speed), each tool call (which one, how long,
succeeded or not), and each retry or model change is noted in `observatoire.jsonl`. Never the text of the messages nor the
tool arguments: only names, durations and counters. The file keeps 2000 events at most; the Health page shows a summary per
model and the latest events. Writing to the observatory never raises: it must not slow anything down or break anything.
"""

import json
import threading
import time

from . import secret_detector, storage

MAX_EVENTS = 2000
# The event types; `record` ignores any other.
TYPES = ("tour", "outil", "relance", "routage", "erreur")
LOCK = threading.Lock()


def _path():
    """The events file, in the data folder."""
    # Late import: `core` imports the agent modules, which import this one, so at the top this would be a cycle.
    from . import core as _m

    return _m.DATA / "observatoire.jsonl"


def record(kind, conversation="", **fields):
    """Adds one event of type `kind` (one of `TYPES`, otherwise nothing is recorded).

    `fields`: plain values only (short text, number, boolean). Text is cut to 160 characters.
    """
    if kind not in TYPES:
        return
    try:
        clean = {}
        for key, value in fields.items():
            if isinstance(value, bool) or value is None or isinstance(value, (int, float)):
                clean[key] = value
            else:
                # SECURITY-008: an error message can quote a key; redacted before the cut, so no half key is left
                clean[key] = secret_detector.redact(str(value))[:160]
        line = json.dumps(
            dict(clean, quand=time.strftime("%Y-%m-%d %H:%M:%S"), type=kind, conv=str(conversation)[:16]),
            ensure_ascii=False,
        )
        with LOCK:
            path = _path()
            path.parent.mkdir(parents=True, exist_ok=True)
            with open(path, "a", encoding="utf-8") as f:
                f.write(line + "\n")
            # Trim from time to time, without rereading the file for each event.
            if path.stat().st_size > MAX_EVENTS * 400:
                lines = path.read_text(encoding="utf-8", errors="replace").splitlines()[-MAX_EVENTS:]
                storage.write_atomic(path, "\n".join(lines) + "\n")
    except (OSError, ValueError, TypeError):
        # Recording is best effort, by design (see the module docstring).
        pass


def read(n=400):
    """The last events, most recent first. Unreadable lines are skipped."""
    try:
        lines = _path().read_text(encoding="utf-8", errors="replace").splitlines()[-max(1, min(int(n), MAX_EVENTS)) :]
    except OSError:
        return []
    out = []
    for line in reversed(lines):
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if isinstance(event, dict) and event.get("type") in TYPES:
            out.append(event)
    return out


def summary(events=None):
    """Summarises the events (by default the latest ones, see `read`).

    Per model: number of turns, average writing speed (weighted by tokens), and tokens written. Overall: the tools (calls,
    failures, average duration) and the retries. Returns
    {modeles: [{modele, machine, tours, jetons, tok_s}], outils: [{outil, appels, echecs, duree_ms}],
    relances: {motif: count}, routages: count}; these keys are the HTTP contract, so they stay in French.
    """
    events = read() if events is None else events
    models, tools, retries, routings = {}, {}, {}, 0
    for event in events:
        if event["type"] == "tour":
            key = (str(event.get("modele", "?")), str(event.get("machine", "")))
            model = models.setdefault(
                key, {"modele": key[0], "machine": key[1], "tours": 0, "jetons": 0, "_secondes": 0.0}
            )
            model["tours"] += 1
            tokens, speed = int(event.get("jetons") or 0), float(event.get("tok_s") or 0)
            model["jetons"] += tokens
            if speed > 0 and tokens > 0:
                model["_secondes"] += tokens / speed
        elif event["type"] == "outil":
            name = str(event.get("outil", "?"))
            tool = tools.setdefault(name, {"outil": name, "appels": 0, "echecs": 0, "_ms": 0})
            tool["appels"] += 1
            tool["echecs"] += 0 if event.get("ok", True) else 1
            tool["_ms"] += int(event.get("duree_ms") or 0)
        elif event["type"] == "relance":
            reason = str(event.get("motif", "?"))
            retries[reason] = retries.get(reason, 0) + 1
        elif event["type"] == "routage":
            routings += 1
    out_models = []
    for model in models.values():
        seconds = model.pop("_secondes")
        model["tok_s"] = round(model["jetons"] / seconds, 1) if seconds > 0 else None
        out_models.append(model)
    out_tools = []
    for tool in tools.values():
        ms = tool.pop("_ms")
        tool["duree_ms"] = round(ms / tool["appels"]) if tool["appels"] else 0
        out_tools.append(tool)
    return {
        "modeles": sorted(out_models, key=lambda model: -model["tours"]),
        "outils": sorted(out_tools, key=lambda tool: -tool["appels"]),
        "relances": retries,
        "routages": routings,
    }


def clear():
    """Deletes the events file. A missing or locked file is not an error."""
    try:
        _path().unlink(missing_ok=True)
    except OSError:
        pass
