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
  command_timeout_s    the longest time a command may run, set by hand after the settings are read (the setting itself
                       cannot go under 10 s, too slow to run at every commit)
  mcp_demo             {allow: [tool names], read_only: bool}: the demonstration MCP server (`lutin.mcp_demo`) is added as
                       a connector, with only these tools allowed
  mission              {name, brief, turns_before_restart, max_steps_after}: not one turn but a mission (`request` is not
                       used): it runs `turns_before_restart` turns, Lutin is "restarted" (the in-memory state is dropped,
                       `mission.recover()` runs as at start) and the mission goes on until it stops
  checks               list of expected facts, each one point (see `check` below); "negate": true inverts one
  real                 true: the task makes sense with a real model too (its request is a plain ask, its checks do not
                       read the script); `runner.py --real` runs these on the engine of LUTIN_EVAL_ENGINE_URL, without
                       the script, and leaves out the checks that count the requests or read the tools offered

The report holds the result of each check and `turn`, the recording of this run (`recorder.py`): the requests sent to
the model, the events, the approval cards and the conversation saved, with what varies between runs replaced.
"""

import atexit
import contextlib
import json
import time
import os
import shutil
import sys
import tempfile
from pathlib import Path
from unittest import mock

TASK = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
# The opt-in run on a real engine (`runner.py --real`, docs/v2/EVAL_BASELINE.md): asked for twice, by the flag and by the
# variable, and read before the wipe below. The suite never sets the flag, so no inherited variable can reach an engine.
REAL = sys.argv[2:3] == ["--real"] and os.environ.get("LUTIN_EVAL_REAL") == "1"
REAL_URL, REAL_MODEL = os.environ.get("LUTIN_EVAL_ENGINE_URL", ""), os.environ.get("LUTIN_EVAL_MODEL", "")
if REAL and not (TASK.get("real") and REAL_URL and REAL_MODEL):
    sys.exit("a real-model run needs a task marked `real`, LUTIN_EVAL_ENGINE_URL and LUTIN_EVAL_MODEL")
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
if TASK.get("mission"):
    os.environ["LUTIN_CONFIG"] = str(
        TEMP / "home" / "config.json"
    )  # a mission needs a work folder in the configuration
os.environ["LUTIN_SANS_DEMARRAGE"] = "1"
os.environ["LUTIN_SANS_GARDE"] = "1"
os.environ["LUTIN_TESTS"] = "1"
# The language the model reads is fixed, not taken from the machine: without it a Linux runner (LANG=C.UTF-8 or
# en_US) gets the English texts, while the checks and the recordings were made with the French ones. A task may
# set another language in its `env`.
os.environ["LUTIN_LANGUE"] = "fr"
os.environ.update({str(k): str(v) for k, v in (TASK.get("env") or {}).items()})
if REAL:
    os.environ["OLLAMA_URL"] = REAL_URL  # the engine of this run: nothing else is read
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from lutin import core as _m  # noqa: E402  (core first: agent is one of its parts)
from lutin import agent, engine_capabilities, engines, mcp, mission, tasks, turn_runner  # noqa: E402
from lutin.tools import approvals  # noqa: E402

import recorder  # noqa: E402  (tests/eval, the folder of this script)

MODEL = "eval-model"
SCRIPTED_ONLY = ("requests", "tool_offered")  # what a real model does differently from the script, on purpose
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


def prepare():
    """The project's files and, when the task asks, the connector."""
    for rel, text in (TASK.get("files") or {}).items():
        path = PROJECT / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    if TASK.get("mcp_demo"):
        add_demo_connector(TASK["mcp_demo"])


def add_demo_connector(spec):
    """The demonstration MCP server as a connector with only the tools of `allow` allowed (the others stay known but are
    never offered)."""
    src = str(Path(__file__).resolve().parents[2] / "src")
    ident = mcp.add("Demonstration", [sys.executable, "-m", "lutin.mcp_demo"], env={"PYTHONPATH": src})
    mcp.refresh(ident)
    mcp.set_value(ident, lecture_seule=bool(spec.get("read_only", True)))
    for name in spec.get("allow", []):
        mcp.set_value(ident, outil=name, autorise=True)


def run():
    prepare()
    engine = Scripted(TASK.get("script", []), TASK.get("stop_after_requests"))
    answers = list(TASK.get("approvals", []))
    events, asked = [], []

    def emit(event):
        events.append(event)
        if event.get("type") == "approbation":
            asked.append(event.get("titre", ""))
            approvals.answer_pending(event["id"], (answers.pop(0) if answers else "no") == "yes")

    conv = _m.conv_new()
    settings = dict(_m.settings(), modele=REAL_MODEL if REAL else MODEL, **(TASK.get("settings") or {}))
    if TASK.get("command_timeout_s"):
        _m.COMMAND_TIMEOUT_S = TASK["command_timeout_s"]  # after the settings are read: `tool_settings.apply` keeps it
    error = ""
    try:
        with contextlib.nullcontext() if REAL else mock.patch.object(agent, "current_engine", lambda r=None: engine):
            if TASK.get("mission"):
                return run_mission(engine, emit, events, asked)
            try:
                with turn_runner.reserve(conv) as seat:  # the same entry as the page (ADR 0015)
                    engine.stop = seat.stop
                    seat.run(TASK["request"], emit, settings, **(TASK.get("options") or {}))
            except Exception as exc:  # the report says it; the check decides
                error = f"{type(exc).__name__}: {exc}"
    finally:
        mcp.close()
    stored = _m.conv_read(conv["id"]) or {}
    return outcome_of(engine, events, asked, conv["id"], stored, error)


def outcome_of(engine, events, asked, conv_id, stored, error, **more):
    return {
        "events": events,
        "asked": asked,
        "requests": len(engine.bodies),
        "first_body": engine.bodies[0] if engine.bodies else {},
        "bodies": engine.bodies,
        "conv_id": conv_id,
        "messages": stored.get("messages", []),
        "error": error,
        **more,
    }


class Tee:
    """The event function of a mission turn, with a copy of every event kept for the report."""

    def __init__(self, inner, events):
        self.inner, self.events = inner, events

    def __call__(self, event):
        self.events.append(event)
        return self.inner(event)

    def __getattr__(self, name):
        return getattr(self.inner, name)


def rebuild_plan(seconds=30):
    """A restart of Lutin as the project map sees it: the map in memory is lost and built again, and the run waits for it.

    The map is built by a background thread that a turn starts. Whether it has walked the folder before or after the
    first turn wrote its file depends on the thread scheduling of the machine and of the Python version, and so does
    the system message of the next turn (a map with the file, or none): a recording made on one machine then drifted on
    another. Here the map is settled the way the server start settles it (`serving` forces a build)."""
    state = _m.PLAN.state()
    deadline = time.time() + seconds
    while state["en_cours"] and time.time() < deadline:  # the build the first turn started
        time.sleep(0.01)
    state.update(sections={}, date=0.0, valide=False)
    _m.refresh_plan(force=True)
    while not (state["valide"] and not state["en_cours"]) and time.time() < deadline:
        time.sleep(0.01)
    if not state["valide"]:
        raise RuntimeError("the project map was not rebuilt")


def run_mission(engine, emit, events, asked):
    """A mission over several turns with a restart of Lutin in the middle (V2 L-2, RUNTIME-009).

    What a restart loses is dropped (the stop events of the running turns, the seats); what it finds is what the files
    hold; `mission.recover()` runs as it does when the mission thread starts."""
    spec = TASK["mission"]
    cfg = _m.read_config()
    cfg["emplacements"] = {"travail": str(PROJECT)}
    _m.write_config(cfg)
    real_follow = mission.follow_turn
    error, report = "", {}
    ident = mission.create(spec["name"], spec["brief"], "principal", 8, True)["id"]
    try:
        with mock.patch.object(mission, "follow_turn", lambda i: Tee(real_follow(i), events)):
            for _ in range(spec.get("turns_before_restart", 1)):
                mission.one_step()
            before = mission.find(ident)
            mission.ALIVE["arrets"].clear()  # the process is gone: only the files remain
            _m.ACTIVE_TURNS.clear()
            _m.TURNS_ROOT.clear()
            rebuild_plan()  # the project map is memory too: the server start builds it again
            mission.recover()
            for _ in range(spec.get("max_steps_after", 6)):
                if mission.find(ident)["etat"] != "en_cours":
                    break
                mission.one_step()
            after = mission.find(ident)
            history = tasks.events(tasks.task_id("mission", ident))
            report = {
                "state_before": before["etat"],
                "turns_before": before["tours"],
                "conv_before": before["conv"],
                "state": after["etat"],
                "turns": after["tours"],
                "conv": after["conv"],
                "report": after.get("bilan", ""),
                "recovered": [e["detail"] for e in history if e["type"] == "recovered"],
            }
    except Exception as exc:  # the report says it; the check decides
        error = f"{type(exc).__name__}: {exc}"
    conv_id = (mission.find(ident) or {}).get("conv", "")
    stored = _m.conv_read(conv_id) if conv_id else {}
    return outcome_of(engine, events, asked, conv_id, stored or {}, error, mission=report)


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
    if kind == "tool_calls":
        names = [
            (c.get("function") or {}).get("name")
            for m in outcome["messages"]
            if m.get("role") == "assistant"
            for c in (m.get("tool_calls") or [])
        ]
        return names.count(spec["name"]) == spec["count"], names
    if kind == "request_contains":
        texts = [
            str(m.get("content") or "") + str(m.get("tool_calls") or "")
            for m in outcome["bodies"][spec["request"] - 1]["messages"]
        ]
        return any(spec["text"] in t for t in texts), [t[:80] for t in texts]
    if kind == "mission_field":
        seen = outcome["mission"].get(spec["field"])
        return seen == spec["equals"], seen
    if kind == "mission_resumed":
        seen = outcome["mission"]
        again = bool(seen["conv_before"]) and seen["conv"] == seen["conv_before"]
        return again and seen["recovered"] == [{"resumed": True}], seen
    raise ValueError(f"unknown check {kind!r}")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    outcome = run()
    results = []
    for spec in TASK["checks"]:
        if REAL and spec["check"] in SCRIPTED_ONLY:
            continue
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
