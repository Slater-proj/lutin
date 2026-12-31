"""What happened on this machine, in lanes (3.0 C.5): the answers, the missions of the agents, the scheduled tasks, the actions that changed
something, and what left the machine.

Nothing is stored for it. Each lane is read from the record that already exists: the figures of the answers (`observatory`), the missions, the
history of the scheduled tasks, the log of actions and the outbound log. So it holds no text of a message, and it forgets when they do.
What follows closely in one conversation is one block: an answer that called its model six times is one answer.
"""

from __future__ import annotations

import time
from datetime import datetime

from . import observatory
from .core_proxy import lazy_core as _m  # core imports this module back: see core_proxy

LANES = ("answers", "agents", "automations", "changes", "outside")
MAX_HOURS = 24 * 7
MAX_BLOCKS = 300  # per lane, the latest ones
GAP = 90  # seconds between two events of one block, at least
GRAIN = 0.004  # and this share of the time shown: over a week, half an hour is a moment
MAX_TARGETS = 8  # files and commands named in a block
ANSWERS_READ = observatory.MAX_EVENTS
ACTIONS_READ = 2000
SENDS_READ = 1000
AT_WORK = 15 * 60  # a send without an end is under way for that long, then it was cut (Lutin was stopped)
STATES = {"ok": "done", "partiel": "done", "erreur": "failed", "arretee": "stopped", "interrompue": "stopped"}


def when(value) -> float:
    """The seconds of a date as the records write it (local or with its zone), or 0."""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    try:
        return datetime.fromisoformat(str(value)).timestamp()
    except (ValueError, OSError, OverflowError):
        return 0.0


def _blocks(events: list[dict], key, gap: float) -> list[dict]:
    """The events (`start`, `end`, ...) put together by `key` when they follow one another closely, oldest first; each block keeps its events."""
    blocks, last = [], {}
    for event in sorted(events, key=lambda one: one["start"]):
        block = last.get(key(event))
        if block is not None and event["start"] - block["end"] <= gap:
            block["end"] = max(block["end"], event["end"])
            block["events"].append(event)
        else:
            block = {"start": event["start"], "end": event["end"], "events": [event]}
            blocks.append(block)
            last[key(event)] = block
    return blocks


def _begins(moments: list[float], most: int, since: float) -> float | None:
    """Since when a record of `most` lines at most knows what happened, or None when it covers all the time asked for."""
    first = min((moment for moment in moments if moment), default=0.0)
    return first if len(moments) >= most and first > since else None


def _answers(since: float, gap: float) -> tuple[list[dict], float | None]:
    events, read = [], observatory.read(ANSWERS_READ)
    for event in read:
        end = when(event.get("quand"))
        if event["type"] != "tour" or end < since:
            continue
        events.append({"start": end - float(event.get("duree_s") or 0), "end": end, **event})
    found = [
        {
            "start": block["start"],
            "end": block["end"],
            "state": "done",
            "conversation": block["events"][0].get("conv", ""),
            "model": str(block["events"][-1].get("modele") or ""),
            "tokens": sum(int(e.get("jetons") or 0) for e in block["events"]),
            "count": len(block["events"]),
        }
        for block in _blocks(events, lambda event: event.get("conv", ""), gap)
    ]
    return found, _begins([when(event.get("quand")) for event in read], ANSWERS_READ, since)


def _mission_state(mission, entry: dict) -> str:
    if entry.get("etat") == "terminee":
        return {"budget": "failed", "error": "failed", "stopped": "stopped"}.get(mission.end_reason(entry), "done")
    return "running" if entry.get("etat") == "en_cours" else "waiting"


def _agents(since: float, now: float) -> list[dict]:
    from . import mission

    found = []
    for entry in mission.read():
        start, end = when(entry.get("debut")), when(entry.get("fin")) or now
        if start and end >= since:
            found.append(
                {
                    "start": start,
                    "end": end,
                    "state": _mission_state(mission, entry),
                    "title": str(entry.get("nom") or ""),
                    "conversation": str(entry.get("conv") or ""),
                    "count": int(entry.get("tours") or 0),
                }
            )
    return found


def _automations(since: float, now: float) -> list[dict]:
    from . import scheduled_tasks

    found = []
    for task in scheduled_tasks.read():
        for run in task.get("historique") or []:
            start = when(run.get("date"))
            end = start + float(run.get("duree_s") or 0)
            if start and end >= since:
                state = STATES.get(run.get("etat"), "failed" if run.get("erreur") else "done")
                found.append({"start": start, "end": end, "state": state, "title": str(task.get("nom") or "")})
    return found


def _changes(since: float, gap: float) -> tuple[list[dict], float | None]:
    events, read = [], [entry for entry in _m.read_log(ACTIONS_READ) if isinstance(entry, dict)]
    for entry in read:
        at = when(entry.get("ts"))
        if at >= since and at:
            events.append({"start": at, "end": at, **entry})
    found = []
    for block in _blocks(events, lambda event: event.get("conversation", ""), gap):
        targets = list(dict.fromkeys(str(e.get("cible") or e.get("outil") or "") for e in block["events"]))
        failed = sum(1 for e in block["events"] if str(e.get("issue") or "").startswith("erreur"))
        refused = sum(1 for e in block["events"] if e.get("issue") == "refusé")
        found.append(
            {
                "start": block["start"],
                "end": block["end"],
                "state": "failed" if failed else "stopped" if refused == len(block["events"]) else "done",
                "conversation": str(block["events"][0].get("conversation") or ""),
                "count": len(block["events"]),
                "targets": targets[:MAX_TARGETS],
                "more_targets": max(0, len(targets) - MAX_TARGETS),
            }
        )
    return found, _begins([when(entry.get("ts")) for entry in read], ACTIONS_READ, since)


def _send_state(outbound_log, entry: dict, now: float) -> str:
    status = entry.get("status")
    if status == outbound_log.UNFINISHED:
        return "running" if now - entry["start"] < AT_WORK else "stopped"
    return {outbound_log.FAILED: "failed", outbound_log.STOPPED: "stopped"}.get(status, "done")


def _outside(since: float, now: float, gap: float) -> tuple[list[dict], float | None]:
    from . import outbound_log

    events, read = [], outbound_log.entries(SENDS_READ)
    for entry in read:
        start = when(entry.get("at"))
        if start >= since and start:
            events.append({"start": start, "end": start + float(entry.get("seconds") or 0), **entry})
    found = []
    for block in _blocks(
        events, lambda event: (event.get("service") or event.get("host"), event.get("conversation")), gap
    ):
        first, last = block["events"][0], block["events"][-1]
        costs = [float(e["cost"]) for e in block["events"] if isinstance(e.get("cost"), (int, float))]
        found.append(
            {
                "start": block["start"],
                "end": block["end"],
                "state": _send_state(outbound_log, last, now),
                "title": str(first.get("service") or first.get("host") or ""),
                "conversation": str(first.get("conversation") or ""),
                "place": str(first.get("place") or ""),
                "count": len(block["events"]),
                "send": str(last.get("id") or ""),
                **({"cost": round(sum(costs), 6)} if costs else {}),
            }
        )
    return found, _begins([when(entry.get("at")) for entry in read], SENDS_READ, since)


def _titles(idents: set) -> dict:
    from . import store

    names = {}
    for ident in idents - {""}:
        found = store.summary(ident)
        if found is not None:
            names[ident] = str(found.get("titre") or "")
    return names


def read(hours: float, now: float | None = None) -> dict:
    """The last `hours`: `{from, to, lanes: [{id, blocks, more, begins}]}`, the blocks oldest first, their times in seconds. `begins` is null, or since
    when the record of the lane knows what happened, when it was cut short of the time asked for."""
    now = time.time() if now is None else now
    since = now - hours * 3600
    gap = max(GAP, hours * 3600 * GRAIN)
    answers, answers_begin = _answers(since, gap)
    changes, changes_begin = _changes(since, gap)
    outside, outside_begin = _outside(since, now, gap)
    begins = {"answers": answers_begin, "changes": changes_begin, "outside": outside_begin}
    lanes = {
        "answers": answers,
        "agents": _agents(since, now),
        "automations": _automations(since, now),
        "changes": changes,
        "outside": outside,
    }
    kept = {name: sorted(blocks, key=lambda b: b["start"])[-MAX_BLOCKS:] for name, blocks in lanes.items()}
    names = _titles({b.get("conversation", "") for blocks in kept.values() for b in blocks})
    for blocks in kept.values():
        for block in blocks:
            ident = block.get("conversation", "")
            # a conversation deleted since: what it did stays said, without a link that leads nowhere
            block["conversation"] = ident if ident in names else ""
            block.setdefault("title", names.get(ident, ""))
    return {
        "from": since,
        "to": now,
        "lanes": [
            {"id": name, "blocks": kept[name], "more": len(lanes[name]) - len(kept[name]), "begins": begins.get(name)}
            for name in LANES
        ],
    }
