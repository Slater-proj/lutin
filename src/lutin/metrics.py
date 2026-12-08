"""Local metrics, computed from the stored events and traces (V2 OBS-003, ADR 0027).

Nothing is collected for this and nothing leaves the machine: the numbers are read off the events the store already
keeps (`traces`), through the same turns and steps as the replay (`replay`). Counts and durations per turn, per tool, per
model, per engine and per failure category, and the tokens where an engine measured them.

What the events cannot say is left out rather than guessed: a duration needs the times of both ends (an event without a
time gives none), a token count needs the engine's own figures (`jetons`, `vitesse`: Ollama gives them; an engine that
does not leaves the count empty), the engine of a turn is known only when the events name it (`provider` events of the
fallback chain; every other turn is under `default`, the person's usual engine). Cost, RAM, CPU, GPU, workers and
workspace times are not events yet, so they are not here.
"""

from __future__ import annotations

from . import replay, stages
from .i18n import t as _t

DEFAULT_ENGINE = "default"


def stats(values):
    """`{count, total, mean, max}` of a list of seconds (count 0 and no mean when nothing was measured)."""
    values = [v for v in values if isinstance(v, (int, float)) and not isinstance(v, bool)]
    if not values:
        return {"count": 0, "total": 0.0, "mean": None, "max": None}
    total = round(sum(values), 3)
    return {"count": len(values), "total": total, "mean": round(total / len(values), 3), "max": round(max(values), 3)}


def _number(value):
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def _by_conversation(events):
    groups = {}
    for event in events:
        groups.setdefault(str(event.get("conversation", "")), []).append(event)
    return groups


class _Tally:
    def __init__(self):
        self.turns, self.outcomes, self.turn_seconds = 0, {}, []
        self.tools, self.models, self.engines, self.failures = {}, {}, {}, {}
        self.generated, self.peak, self.calls, self.call_seconds = 0, 0, 0, []
        self.stages = dict.fromkeys(stages.STAGES, 0)

    def tool(self, name):
        return self.tools.setdefault(
            name, {"calls": 0, "completed": 0, "never_completed": 0, "failed": 0, "seconds": []}
        )

    def model(self, name):
        return self.models.setdefault(name, {"turns": 0, "model_calls": 0, "generated_tokens": 0, "seconds": []})

    def engine(self, name):
        return self.engines.setdefault(name, {"turns": 0, "failed_turns": 0, "answers_after_fallback": 0})

    def failure(self, category):
        return self.failures.setdefault(category, {"count": 0, "by_event": {}})

    def add_turn(self, turn):
        self.turns += 1
        self.outcomes[turn["outcome"]] = self.outcomes.get(turn["outcome"], 0) + 1
        self.turn_seconds.append(turn["duration"])
        model, engine = "", DEFAULT_ENGINE
        measured, speeds = 0, []
        for step in turn["steps"]:
            data, kind = step["data"], step["kind"]
            if step["stage"] in self.stages:
                self.stages[step["stage"]] += step.get("pieces", 1)  # a joined text step is several events
            if kind == "context" and isinstance(data.get("modele"), str):
                model = data["modele"]
            elif kind == "provider" and isinstance(data.get("moteur"), str):
                engine = data["moteur"]
                self.engine(engine)["answers_after_fallback"] += 1
            elif kind == "tool_call":
                entry = self.tool(str(data.get("nom", "")))
                entry["calls"] += 1
                entry["completed" if step.get("completed") else "never_completed"] += 1
                entry["seconds"].append(step.get("duration"))
            elif kind == "tool_result" and step["category"]:
                self.tool(str(data.get("nom", "")))["failed"] += 1
            elif kind == "tokens":
                measured += 1
                self.peak = max(self.peak, _number(data.get("utilise")) or 0)
            elif kind == "speed":
                speeds.append(data)
            if step["category"]:
                entry = self.failure(step["category"])
                entry["count"] += 1
                entry["by_event"][step["kind"]] = entry["by_event"].get(step["kind"], 0) + 1
        self.calls += measured
        entry = self.model(model)
        entry["turns"] += 1
        entry["model_calls"] += measured
        for speed in speeds:
            generated = int(_number(speed.get("jetons")) or 0)
            entry["generated_tokens"] += generated
            self.generated += generated
            entry["seconds"].append(_number(speed.get("total")))
            self.call_seconds.append(_number(speed.get("total")))
        engine_entry = self.engine(engine)
        engine_entry["turns"] += 1
        engine_entry["failed_turns"] += turn["outcome"] == "failed"

    def result(self, events, conversations):
        def with_stats(entry):
            return {**{k: v for k, v in entry.items() if k != "seconds"}, "seconds": stats(entry["seconds"])}

        return {
            "events": events,
            "conversations": conversations,
            "turns": {"count": self.turns, "by_outcome": self.outcomes, "seconds": stats(self.turn_seconds)},
            "tools": {name: with_stats(entry) for name, entry in sorted(self.tools.items())},
            "models": {name or "unknown": with_stats(entry) for name, entry in sorted(self.models.items())},
            "engines": dict(sorted(self.engines.items())),
            "failures": dict(sorted(self.failures.items())),
            "stages": self.stages,
            "tokens": {"generated": self.generated, "context_peak": self.peak, "model_calls": self.calls},
            "model_seconds": stats(self.call_seconds),
        }


def compute(raw_events, since=""):
    """The metrics of a list of stored events (of one conversation or of several: each event then has its
    `conversation`). `since`: an ISO date or time; only the turns that started at or after it are counted."""
    raw_events = [e for e in raw_events if isinstance(e, dict)]
    tally = _Tally()
    groups = _by_conversation(raw_events)
    for conversation, events in groups.items():
        for turn in replay.build(events, conversation)["turns"]:
            if not since or (turn["started"] and turn["started"] >= since):
                tally.add_turn(turn)
    return tally.result(len(raw_events), len(groups))


def describe(metrics):
    """The metrics as lines a person reads."""
    turns = metrics["turns"]
    lines = [
        _t("{} événement(s), {} conversation(s), {} tour(s) : {}.").format(
            metrics["events"],
            metrics["conversations"],
            turns["count"],
            ", ".join(f"{n} {name}" for name, n in sorted(turns["by_outcome"].items())) or "-",
        )
    ]
    seconds = turns["seconds"]
    if seconds["count"]:
        lines.append(_t("Durée d'un tour : moyenne {} s, maximum {} s.").format(seconds["mean"], seconds["max"]))
    lines.extend(
        _t("Outil {} : {} appel(s), {} sans résultat, {} en échec, durée moyenne {} s.").format(
            name, tool["calls"], tool["never_completed"], tool["failed"], tool["seconds"]["mean"]
        )
        for name, tool in metrics["tools"].items()
    )
    lines.extend(
        _t("Modèle {} : {} tour(s), {} appel(s) mesuré(s), {} jetons écrits.").format(
            name, model["turns"], model["model_calls"], model["generated_tokens"]
        )
        for name, model in metrics["models"].items()
    )
    lines.extend(
        _t("Moteur {} : {} tour(s), {} en échec, {} réponse(s) après repli.").format(
            name, engine["turns"], engine["failed_turns"], engine["answers_after_fallback"]
        )
        for name, engine in metrics["engines"].items()
    )
    lines.extend(
        _t("Échecs « {} » : {}.").format(category, entry["count"]) for category, entry in metrics["failures"].items()
    )
    return lines
