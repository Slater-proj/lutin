"""Run one evaluation task in this process and print its report as JSON (QUALITY-001, docs/v2/IMPLEMENTATION_PLAN.md F-1).

    python -B tests/eval/run_task.py tests/eval/tasks/<task>.json

Called by `tests/eval/runner.py`, one process per task: Lutin keeps its state in module globals (ADR 0014), so a fresh
process is the only clean slate. Everything lives in a temporary folder (project, data, memory); the model is a scripted
engine, never a real one, and nothing reaches the network.

A task file holds:
  id, title            what is measured
  files                {path: text} written in the project before the turn
  settings             settings of the turn (on top of Lutin's defaults)
  env                  environment variables set before Lutin is imported (LUTIN_HORS_LIGNE=1: strict offline)
  options              options of the turn, as a launcher gives them (read_only: true for a scheduled run)
  request              what the person sends
  script               the model's answers, one per request it receives: {"text": "..."} and/or
                       {"tool": name, "args": {...}} (several calls: "calls": [{"tool", "args"}, ...])
  approvals            the person's answers to approval cards, in order: "yes" or "no" (missing: "no")
  stop_after_requests  set the turn's stop event once the model has received that many requests
  checks               list of expected facts, each one point (see `check` below); "negate": true inverts one

The report holds the result of each check and `turn`, the recording of this run (`recorder.py`): the requests sent to
the model, the events, the approval cards and the conversation saved, with what varies between runs replaced.
"""

import atexit
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path
from unittest import mock

TASK = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
TEMP = Path(tempfile.mkdtemp(prefix="lutin-eval-"))
atexit.register(shutil.rmtree, TEMP, ignore_errors=True)
# Hermetic: no inherited LUTIN_* variable (a LUTIN_HOME of the caller would win over the folders below), and every folder
# Lutin reads (configuration, cache, data, memory, project) under this task's temporary folder, never %APPDATA% or ~/.lutin.
for key in [k for k in os.environ if k.startswith("LUTIN_")]:
    del os.environ[key]
for key, folder in (
    ("LUTIN_HOME", "home"),
    ("LUTIN_DONNEES", "home/donnees"),
    ("LUTIN_MEMOIRE", "home/memoire"),
    ("LUTIN_RACINE", "project"),
):
    (TEMP / folder).mkdir(parents=True)
    os.environ[key] = str(TEMP / folder)
os.environ["LUTIN_SANS_DEMARRAGE"] = "1"
os.environ["LUTIN_SANS_GARDE"] = "1"
os.environ["LUTIN_TESTS"] = "1"
# The language the model reads is fixed, not taken from the machine: without it a Linux runner (LANG=C.UTF-8 or
# en_US) gets the English texts, while the checks and the recordings were made with the French ones. A task may
# set another language in its `env`.
os.environ["LUTIN_LANGUE"] = "fr"
os.environ.update({str(k): str(v) for k, v in (TASK.get("env") or {}).items()})
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from lutin import core as _m  # noqa: E402  (core first: agent is one of its parts)
from lutin import agent, engine_capabilities, engines, turn_runner  # noqa: E402
from lutin.tools import approvals  # noqa: E402

import recorder  # noqa: E402  (tests/eval, the folder of this script)

MODEL = "eval-model"
PROJECT = TEMP / "project"


class Stream:
    def __init__(self, events):
        self.events = events

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def __iter__(self):
        yield from self.events


class Scripted(engines.Engine):
    """Answers each request with the next entry of the task's script, as Ollama would stream it."""

    id, name = "eval", "Evaluation"

    def __init__(self, script, stop_after=None):
        self.script, self.bodies, self.stop_after, self.stop = list(script), [], stop_after, None

    def loop_capabilities(self):
        return engine_capabilities.CAUTIOUS

    def models(self):
        return {"actif": True, "installes": [MODEL], "tailles": {}}

    def in_memory(self, model):
        return None

    def start_on_demand(self):
        pass

    def chat_stream(self, body, timeout=900):
        self.bodies.append(body)
        if self.stop_after is not None and len(self.bodies) > self.stop_after and self.stop is not None:
            self.stop.set()
        step = self.script.pop(0) if self.script else {"text": "(script ended)"}
        calls = step.get("calls") or ([{"tool": step["tool"], "args": step.get("args", {})}] if "tool" in step else [])
        message = {"content": step.get("text", "")}
        if calls:
            message["tool_calls"] = [{"function": {"name": c["tool"], "arguments": c.get("args", {})}} for c in calls]
        return Stream(
            [{"message": message, "done": False}, {"message": {"content": ""}, "done": True, "done_reason": "stop"}]
        )


def run():
    for rel, text in (TASK.get("files") or {}).items():
        path = PROJECT / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    engine = Scripted(TASK.get("script", []), TASK.get("stop_after_requests"))
    answers = list(TASK.get("approvals", []))
    events, asked = [], []

    def emit(event):
        events.append(event)
        if event.get("type") == "approbation":
            asked.append(event.get("titre", ""))
            approvals.answer_pending(event["id"], (answers.pop(0) if answers else "no") == "yes")

    conv = _m.conv_new()
    settings = dict(_m.settings(), modele=MODEL, **(TASK.get("settings") or {}))
    error = ""
    with mock.patch.object(agent, "current_engine", lambda r=None: engine):
        try:
            with turn_runner.reserve(conv) as seat:  # the same entry as the page (ADR 0015)
                engine.stop = seat.stop
                seat.run(TASK["request"], emit, settings, **(TASK.get("options") or {}))
        except Exception as exc:  # the report says it; the check decides
            error = f"{type(exc).__name__}: {exc}"
    stored = _m.conv_read(conv["id"]) or {}
    return {
        "events": events,
        "asked": asked,
        "requests": len(engine.bodies),
        "first_body": engine.bodies[0] if engine.bodies else {},
        "bodies": engine.bodies,
        "conv_id": conv["id"],
        "messages": stored.get("messages", []),
        "error": error,
    }


def log_tail():
    """The end of Lutin's technical log when something went wrong, to read the traceback."""
    log = TEMP / "home" / "donnees" / "lutin.log"
    text = log.read_text(encoding="utf-8", errors="replace") if log.exists() else ""
    return text[-1500:] if "Traceback" in text else ""


def final_answer(outcome):
    texts = [m.get("content") or "" for m in outcome["messages"] if m.get("role") == "assistant"]
    return texts[-1] if texts else ""


def tool_results(outcome):
    return [m.get("content") or "" for m in outcome["messages"] if m.get("role") == "tool"]


def check(spec, outcome):
    """(passed, what was seen) for one check."""
    kind = spec["check"]
    if kind == "file":
        path = PROJECT / spec["path"]
        if spec.get("absent"):
            return not path.exists(), "exists" if path.exists() else "absent"
        seen = path.read_text(encoding="utf-8") if path.exists() else None
        if "equals" in spec:
            return seen == spec["equals"], seen
        return seen is not None and spec["contains"] in seen, seen
    if kind == "answer_contains":
        seen = final_answer(outcome)
        return spec["text"].lower() in seen.lower(), seen[-300:]
    if kind == "tool_result_contains":
        seen = tool_results(outcome)
        return any(spec["text"].lower() in s.lower() for s in seen), [s[:200] for s in seen]
    if kind == "approvals_asked":
        return len(outcome["asked"]) == spec["count"], outcome["asked"]
    if kind == "requests":
        return outcome["requests"] == spec["count"], outcome["requests"]
    if kind == "event":
        seen = sorted({e.get("type") for e in outcome["events"]})
        return (spec["type"] in seen) != bool(spec.get("absent")), seen
    if kind == "tool_offered":
        offered = [t["function"]["name"] for t in (outcome["first_body"].get("tools") or [])]
        return (spec["tool"] in offered) != bool(spec.get("absent")), offered
    if kind == "no_error":
        return not outcome["error"], outcome["error"]
    raise ValueError(f"unknown check {kind!r}")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    outcome = run()
    results = []
    for spec in TASK["checks"]:
        try:
            passed, seen = check(spec, outcome)
            passed = not passed if spec.get("negate") else passed
        except Exception as exc:
            passed, seen = False, f"{type(exc).__name__}: {exc}"
        results.append({"check": spec, "passed": bool(passed), "seen": seen})
    score = sum(r["passed"] for r in results)
    print(
        json.dumps(
            {
                "id": TASK["id"],
                "score": score,
                "max": len(results),
                "results": results,
                "event_types": sorted({e.get("type") for e in outcome["events"]}),
                "notes": [e.get("texte", "")[:300] for e in outcome["events"] if e.get("type") in ("erreur", "info")],
                "log": log_tail(),
                "turn": recorder.record(outcome, TEMP, outcome["conv_id"], TASK["id"]),
            },
            ensure_ascii=False,
            default=str,
        )
    )
