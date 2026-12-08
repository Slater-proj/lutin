"""Replay of a stored conversation: what the person saw, turn by turn and step by step (V2 OBS-002, ADR 0027 item 6).

The input is the events of a conversation as the store keeps them (`traces.read`: the envelope fields and a `payload`),
or as a recording keeps them (`tests/eval/recorder.py`: the 1.x event, flat). The output is plain data: the turns, each
with its steps in order, how it ended and, for a failure, its category and what its handling strategy says.

Replay is a *reading*. It runs nothing: no tool, no command, no write, no network call, no model. A tool call whose
result was never recorded is shown as « never completed » and stays that way: it is not run again (ADR 0027 item 5b).
What a step shows is what the trace level kept: at the default level (metadata) only lengths and counts, at the
content level the text, with its secrets already removed when it was stored.
"""

from __future__ import annotations

import dataclasses
from datetime import datetime

from . import failures, stages
from .i18n import t as _t

# The fields of a stored event that are not the event's own fields.
ENVELOPE = frozenset(
    {"id", "type", "seq", "time", "task", "workspace", "correlation", "category", "duration", "level", "stage"}
)
TEXTS = ("texte", "reflexion")  # the types whose consecutive events are one piece of writing
THINKING = ("pensee", "reflexion")


def _event(raw):
    """(type, seq, time, category, duration, level, payload) of a stored or a recorded event."""
    if isinstance(raw.get("payload"), dict):
        payload = raw["payload"]
    else:
        payload = {k: v for k, v in raw.items() if k not in ENVELOPE}
    return {
        "type": str(raw.get("type", "")),
        "stage": raw.get("stage") or stages.of(str(raw.get("type", ""))),
        "seq": raw.get("seq"),
        "time": raw.get("time") or "",
        "category": raw.get("category") or "",
        "level": raw.get("level") or "content",  # a recording holds the whole event
        "payload": payload,
    }


def _chars(value):
    """The length of a text, whether the trace kept the text or only its length."""
    if isinstance(value, str):
        return len(value)
    if isinstance(value, dict) and isinstance(value.get("chars"), int):
        return value["chars"]
    return 0


def seconds_between(start, end):
    """The seconds between two ISO times (None when either does not read)."""
    try:
        return round((datetime.fromisoformat(end) - datetime.fromisoformat(start)).total_seconds(), 3)
    except (TypeError, ValueError):
        return None


def _name(kind):
    """The v1 name of an event type (the one the API and the page use); an unknown type keeps its own."""
    from .api_v1.events import EVENTS

    known = EVENTS.get(kind)
    return known[0] if known else kind


def _summary(kind, data, step):
    """The line a person reads for one step. `kind` is the v1 name."""
    n = step.get("chars", 0)
    if kind == "start":
        return _t("Le tour commence.")
    if kind == "queued":
        return _t("La demande attend son tour.")
    if kind == "context":
        return _t("Contexte préparé pour le modèle « {} ».").format(data.get("modele", ""))
    if kind == "status":
        return _t("État affiché ({} caractères).").format(n)
    if kind == "text":
        return _t("Réponse écrite : {} caractères en {} morceau(x).").format(n, step.get("pieces", 1))
    if kind == "thinking":
        return _t("Réflexion du modèle : {} caractères.").format(n)
    if kind == "tool_call":
        if step.get("completed") is False:
            return _t("Outil « {} » appelé : aucun résultat enregistré, l'appel n'est pas relancé.").format(
                data.get("nom", "")
            )
        return _t("Outil « {} » appelé.").format(data.get("nom", ""))
    if kind == "tool_result":
        return _t("Résultat de l'outil « {} » : {} caractères.").format(data.get("nom", ""), n)
    if kind == "approval_request":
        return _t("Un accord est demandé.")
    if kind in ("auto_approval_suspended", "auto_approval_restored", "approval_unavailable"):
        return _t("Accord automatique : {}.").format(kind.rsplit("_", 1)[-1])
    if kind == "dry_run":
        return _t("Essai à blanc : rien n'est écrit.")
    if kind == "notice":
        return _t("Information affichée ({} caractères).").format(n)
    if kind == "error":
        return _t("Erreur ({}) : {} caractères de message.").format(
            _category_name(step.get("category") or "internal"), n
        )
    if kind == "tokens":
        return _t("Jetons : {} sur {}.").format(data.get("utilise", 0), data.get("total", 0))
    if kind == "speed":
        return _t("Vitesse mesurée.")
    if kind == "provider":
        return _t("Un autre moteur répond : {}.").format(data.get("moteur", ""))
    if kind == "tasks":
        return _t("Liste de tâches mise à jour.")
    if kind == "plan_proposal":
        return _t("Un plan est proposé.")
    if kind == "end":
        return _t("Le tour se termine.")
    return _t("Événement « {} ».").format(kind)


def _step(event):
    kind = _name(event["type"])
    data = event["payload"]
    step = {
        "seq": event["seq"],
        "time": event["time"],
        "kind": kind,
        "stage": event["stage"],
        "category": event["category"],
        "data": data,
    }
    for key in (*TEXTS, "etat", "texte"):
        if key in data:
            step["chars"] = _chars(data[key])
            break
    if event["type"] in THINKING:
        step["kind"] = "thinking"
    return step


def _turn_steps(events):
    """The steps of one turn: consecutive pieces of text are one step; each tool call knows its result."""
    steps, open_calls = [], {}
    for event in events:
        step = _step(event)
        previous = steps[-1] if steps else None
        if previous and step["kind"] in ("text", "thinking") and previous["kind"] == step["kind"]:
            previous["chars"] += step.get("chars", 0)
            previous["pieces"] += 1
            previous["last_seq"] = step["seq"]
            if all(isinstance(p["data"].get("texte"), str) for p in (previous, step)):
                previous["data"] = {"texte": previous["data"]["texte"] + step["data"]["texte"]}
            continue
        if step["kind"] in ("text", "thinking"):
            step["pieces"], step["last_seq"] = 1, step["seq"]
        name = step["data"].get("nom", "")
        if step["kind"] == "tool_call":
            step["completed"] = False
            open_calls.setdefault(name, []).append(step)
        elif step["kind"] == "tool_result" and open_calls.get(name):
            call = open_calls[name].pop(0)
            call["completed"], call["result_seq"] = True, step["seq"]
            call["duration"] = seconds_between(call["time"], step["time"])
        steps.append(step)
    for step in steps:
        step["summary"] = _summary(step["kind"], step["data"], step)
    return steps


def _category_name(category):
    """The kind of an error in words for the page (2.0.0rc1 showed the code « dependency »)."""
    names = {
        failures.TRANSPORT: _t("connexion"),
        failures.PROVIDER: _t("moteur"),
        failures.MODEL: _t("réponse du modèle"),
        failures.TOOL: _t("outil"),
        failures.VALIDATION: _t("demande invalide"),
        failures.PERMISSION: _t("refus"),
        failures.SECURITY: _t("sécurité"),
        failures.TIMEOUT: _t("délai dépassé"),
        failures.CANCEL: _t("arrêt"),
        failures.PERSISTENCE: _t("enregistrement"),
        failures.CONTEXT_OVERFLOW: _t("fenêtre pleine"),
        failures.RATE_LIMIT: _t("moteur occupé"),
        failures.DEPENDENCY: _t("élément manquant"),
        failures.INTERNAL: _t("inattendue"),
    }
    return names.get(category, category)


def _failure(steps):
    """The first failure of a turn: its category, and what its strategy says is done, shown and told."""
    for step in steps:
        if step["kind"] == "error":
            category = step["category"] if step["category"] in failures.CATEGORIES else failures.INTERNAL
            return {"seq": step["seq"], "category": category, **dataclasses.asdict(failures.strategy(category))}
    return None


def _outcome(steps, ended, failure):
    if failure:
        return "failed"
    if any(step["category"] == failures.CANCEL for step in steps):
        return "stopped"
    return "completed" if ended else "unfinished"


def stage_path(steps):
    """The stages a turn went through, in order, a stage repeated in a row once: the shape two turns are compared by."""
    path = []
    for step in steps:
        if step["stage"] and (not path or path[-1] != step["stage"]):
            path.append(step["stage"])
    return path


def compare(turn_a, turn_b):
    """Two turns compared by their stages: `{same, stages_a, stages_b, first_difference}` (the index in the paths where
    they part, None when they are the same; one path that ends where the other goes on parts there too)."""
    a, b = turn_a["stages"], turn_b["stages"]
    first = next((i for i, (x, y) in enumerate(zip(a, b, strict=False)) if x != y), None)
    if first is None and len(a) != len(b):
        first = min(len(a), len(b))
    return {"same": first is None, "stages_a": a, "stages_b": b, "first_difference": first}


def _turn(number, events):
    steps = _turn_steps(events)
    ended = events[-1]["type"] == "fin"
    failure = _failure(steps)
    return {
        "turn": number,
        "first_seq": events[0]["seq"],
        "last_seq": events[-1]["seq"],
        "started": events[0]["time"],
        "ended": events[-1]["time"] if ended else "",
        "duration": seconds_between(events[0]["time"], events[-1]["time"]) if ended else None,
        "outcome": _outcome(steps, ended, failure),
        "failure": failure,
        "stages": stage_path(steps),
        "never_completed": [s["seq"] for s in steps if s["kind"] == "tool_call" and s.get("completed") is False],
        "steps": steps,
    }


def split(events):
    """The events of a conversation cut into turns: a turn ends with `fin`, and a `debut` starts a new one (a turn
    that never ended, because Lutin stopped, is closed there)."""
    turns, current = [], []
    for event in events:
        if current and event["type"] == "debut" and current[-1]["type"] != "fin":
            turns.append(current)
            current = []
        current.append(event)
        if event["type"] == "fin":
            turns.append(current)
            current = []
    if current:
        turns.append(current)
    return turns


def build(raw_events, conversation=""):
    """The replay of a conversation: `{conversation, level, events, turns}`. Nothing is run."""
    events = [_event(raw) for raw in raw_events if isinstance(raw, dict)]
    levels = {event["level"] for event in events}
    return {
        "conversation": conversation,
        "level": next(iter(levels)) if len(levels) == 1 else ("mixed" if levels else ""),
        "events": len(events),
        "turns": [_turn(number, group) for number, group in enumerate(split(events), 1)],
    }


def describe(replay, turn=None):
    """The replay as lines a person reads: one per step, a header per turn. `turn`: one turn only (its number)."""
    lines = []
    for item in replay["turns"]:
        if turn is not None and item["turn"] != turn:
            continue
        lines.append(
            _t("Tour {} : {} ({} événements, de {} à {}).").format(
                item["turn"], item["outcome"], len(item["steps"]), item["first_seq"], item["last_seq"]
            )
        )
        lines.extend("  {:>5}  {}".format(step["seq"], step["summary"]) for step in item["steps"])
        if item["failure"]:
            failure = item["failure"]
            lines.append(
                _t("  Échec « {} » : la personne voit {} ; le modèle voit {}.").format(
                    failure["category"], failure["person"], failure["model"]
                )
            )
    return lines
