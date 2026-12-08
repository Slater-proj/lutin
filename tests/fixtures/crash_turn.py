"""One turn on a scripted engine, in its own process, for the killed-process tests (V2 F-6, ADR 0027 item 5b).

    python -B tests/fixtures/crash_turn.py <home> <script.json> [<conversation id>]

`home` holds Lutin's folders (data, memory, project); the script is the list of the model's answers, as in the
evaluation tasks (`{"text": ...}`, `{"tool": name, "args": {...}}`). Automatic approvals are on, so a command runs
without a question. The process prints `conversation <id>` as soon as the conversation exists, then `requests <json>`
(what the model received) when the turn ends; the test may kill it in between.
"""

import json
import os
import sys
from pathlib import Path
from unittest import mock

HOME, SCRIPT = Path(sys.argv[1]), json.loads(Path(sys.argv[2]).read_text(encoding="utf-8"))
CONVERSATION = sys.argv[3] if len(sys.argv) > 3 else ""
for key in [k for k in os.environ if k.startswith("LUTIN_")]:
    del os.environ[key]
for key, folder in (
    ("LUTIN_HOME", "home"),
    ("LUTIN_DONNEES", "home/donnees"),
    ("LUTIN_MEMOIRE", "home/memoire"),
    ("LUTIN_RACINE", "project"),
):
    (HOME / folder).mkdir(parents=True, exist_ok=True)
    os.environ[key] = str(HOME / folder)
os.environ.update({"LUTIN_SANS_DEMARRAGE": "1", "LUTIN_SANS_GARDE": "1", "LUTIN_TESTS": "1", "LUTIN_LANGUE": "fr"})
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from lutin import core as _m  # noqa: E402
from lutin import agent, engine_capabilities, engines, turn_runner  # noqa: E402

MODEL = "crash-model"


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
    """The evaluation's scripted engine (tests/eval/run_task.py), without its task runner."""

    id, name = "crash", "Crash test"

    def __init__(self, script):
        self.script, self.bodies = list(script), []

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
        step = self.script.pop(0) if self.script else {"text": "(script ended)"}
        message = {"content": step.get("text", "")}
        if "tool" in step:
            message["tool_calls"] = [{"function": {"name": step["tool"], "arguments": step.get("args", {})}}]
        return Stream(
            [{"message": message, "done": False}, {"message": {"content": ""}, "done": True, "done_reason": "stop"}]
        )


engine = Scripted(SCRIPT)
conv = _m.conv_read(CONVERSATION) if CONVERSATION else _m.conv_new()
print("conversation", conv["id"], flush=True)
settings = dict(_m.settings(), modele=MODEL, auto_commandes=True, auto_ecriture=True)
with mock.patch.object(agent, "current_engine", lambda r=None: engine), turn_runner.reserve(conv) as seat:
    seat.run("continue" if CONVERSATION else "Run the long command.", lambda event: None, settings)
print("requests", json.dumps(engine.bodies, ensure_ascii=False), flush=True)
