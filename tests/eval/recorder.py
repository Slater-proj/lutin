"""Record a turn of an evaluation task and compare it with a later run (QUALITY-002, docs/v2/IMPLEMENTATION_PLAN.md F-2).

A recording is what Lutin sent and did around the scripted model during one task: every request body sent to the engine,
the events the page would have received, the approval cards and the conversation as saved. It lives in
`tests/eval/recordings/<task>.json`, written on purpose only (`python -B tests/eval/runner.py --record`), and
`tests/test_eval_suite.py` replays each task and fails on the first difference.

The point is the prompt (ADR 0013): a change of the system message or of the tools offered moves the prefix the engine
keeps, so every request of every conversation is read again. `compare` names such a change a prefix drift, apart from a
change later in the request.

What varies from one run to the next is replaced before anything is stored or compared: the task's temporary folder
(`<TEMP>`, with `/` in the path that follows it, so a recording made on Windows matches Linux), today's date (`<DATE>`),
a date and time (`<TIME>`), the conversation id (`<CONV>`, and its last six characters in the conversation folder name) and every other `id` or `tour` field
(`<ID>`). The tool list is stored once per distinct list, under a short digest, to keep recordings small.
"""

import datetime
import hashlib
import json
import re
from pathlib import Path

RECORDINGS = Path(__file__).resolve().parent / "recordings"
FORMAT = 1
SNIPPET = 70
ACTION_ID = re.compile(r"a-[0-9a-f]{12}")
TIMESTAMP = re.compile(r"\d{4}-\d\d-\d\d[T ]\d\d:\d\d(:\d\d(\.\d+)?)?(Z|[+-]\d\d:?\d\d)?")


class Normaliser:
    def __init__(self, temp, conv_id, today=None):
        temp = Path(temp)
        forms = {str(temp), temp.as_posix()}
        try:
            resolved = temp.resolve()  # macOS: /var/... is /private/var/...
            forms |= {str(resolved), resolved.as_posix()}
        except OSError:
            pass
        self.temps = sorted(forms, key=len, reverse=True)
        self.conv_id = conv_id or ""
        self.today = (today or datetime.date.today()).isoformat()

    def text(self, s):
        for form in self.temps:
            s = s.replace(form, "<TEMP>")
        s = re.sub(r"<TEMP>[^\s\"'`)\]>,;]*", lambda m: m.group(0).replace("\\", "/"), s)
        if self.conv_id:
            s = s.replace(self.conv_id, "<CONV>")
            if len(self.conv_id) > 6:
                s = s.replace(self.conv_id[-6:], "<CONV>")
        s = TIMESTAMP.sub("<TIME>", s)
        return s.replace(self.today, "<DATE>")

    def value(self, v, key=None):
        if isinstance(v, dict):
            return {k: self.value(x, k) for k, x in v.items()}
        if isinstance(v, list):
            return [self.value(x) for x in v]
        if isinstance(v, str):
            v = self.text(v)
            if key in ("action", "repeat_of") and ACTION_ID.fullmatch(v):
                return "<ACTION>"  # an action id (EXECUTION-002) is new at each run: only its presence is recorded
            return "<ID>" if key in ("id", "tour") and v not in ("<CONV>",) else v
        return v


def digest(tools):
    return hashlib.sha256(json.dumps(tools, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()[:12]


def record(outcome, temp, conv_id, task_id):
    """The recording of one run: `outcome` is what run_task.run returns."""
    norm = Normaliser(temp, conv_id)
    tools, requests = {}, []
    for body in outcome["bodies"]:
        body = norm.value(body)
        listed = body.pop("tools", None)
        if listed is not None:
            key = digest(listed)
            tools[key] = listed
            body["tools"] = key
        requests.append(body)
    return {
        "format": FORMAT,
        "task": task_id,
        "requests": requests,
        "tools": tools,
        "approvals": norm.value(outcome["asked"]),
        "events": norm.value(outcome["events"]),
        "saved": norm.value(outcome["messages"]),
    }


def path_for(task_id):
    return RECORDINGS / f"{task_id}.json"


def save(rec):
    RECORDINGS.mkdir(exist_ok=True)
    path_for(rec["task"]).write_text(
        json.dumps(rec, ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf-8", newline="\n"
    )


def load(task_id):
    path = path_for(task_id)
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def _show(v):
    s = v if isinstance(v, str) else json.dumps(v, ensure_ascii=False, sort_keys=True)
    return s if len(s) <= SNIPPET else s[:SNIPPET] + "…"


def first_difference(a, b, where=""):
    """(path, recorded, now) of the first place two JSON values differ, or None."""
    if type(a) is not type(b):
        return where or "(root)", _show(a), _show(b)
    if isinstance(a, dict):
        for k in sorted(set(a) | set(b)):
            if k not in a or k not in b:
                return f"{where}.{k}", _show(a.get(k, "(absent)")), _show(b.get(k, "(absent)"))
            found = first_difference(a[k], b[k], f"{where}.{k}")
            if found:
                return found
        return None
    if isinstance(a, list):
        for i, (x, y) in enumerate(zip(a, b, strict=False)):
            found = first_difference(x, y, f"{where}[{i}]")
            if found:
                return found
        if len(a) != len(b):
            return f"{where} length", str(len(a)), str(len(b))
        return None
    if isinstance(a, str) and a != b:
        i = next((n for n, (x, y) in enumerate(zip(a, b, strict=False)) if x != y), min(len(a), len(b)))
        start = max(0, i - 20)
        return f"{where} at character {i}", _show(a[start:]), _show(b[start:])
    return None if a == b else (where or "(root)", _show(a), _show(b))


def _system(body):
    msgs = body.get("messages") or []
    return msgs[0].get("content", "") if msgs and msgs[0].get("role") == "system" else None


def _tool_change(old, new):
    old = {t.get("function", {}).get("name"): t for t in old or []}
    new = {t.get("function", {}).get("name"): t for t in new or []}
    added, removed = sorted(set(new) - set(old)), sorted(set(old) - set(new))
    changed = sorted(n for n in set(old) & set(new) if old[n] != new[n])
    parts = [f"{label} {', '.join(names)}" for label, names in (("added", added), ("removed", removed)) if names]
    for name in changed[:3]:
        where, was, now = first_difference(old[name], new[name])
        parts.append(f"changed {name} ({where}: recorded «{was}», now «{now}»)")
    if not parts:
        parts.append("same tools, another order")
    return "; ".join(parts)


def compare(recorded, current):
    """Every difference between a recording and a run, the prefix drifts first in each request; [] when they match."""
    if recorded.get("format") != current.get("format"):
        return [f"recording format {recorded.get('format')}, run format {current.get('format')}: record again"]
    out = []
    old_reqs, new_reqs = recorded["requests"], current["requests"]
    if len(old_reqs) != len(new_reqs):
        out.append(f"requests sent: recorded {len(old_reqs)}, now {len(new_reqs)}")
    for n, (old, new) in enumerate(zip(old_reqs, new_reqs, strict=False), 1):
        if _system(old) != _system(new):
            where, was, now = first_difference(_system(old), _system(new)) or ("", "", "")
            out.append(f"request {n}: PREFIX drift, system message{where}: recorded «{was}», now «{now}»")
        if old.get("tools") != new.get("tools"):
            change = _tool_change(recorded["tools"].get(old.get("tools")), current["tools"].get(new.get("tools")))
            out.append(f"request {n}: PREFIX drift, tools offered: {change}")
        rest_old = dict(old, messages=(old.get("messages") or [])[1:], tools=None)
        rest_new = dict(new, messages=(new.get("messages") or [])[1:], tools=None)
        found = first_difference(rest_old, rest_new)
        if found:
            where, was, now = found
            where = re.sub(r"^\.messages\[(\d+)\]", lambda m: f".messages[{int(m.group(1)) + 1}]", where)
            out.append(f"request {n}: tail differs at {where}: recorded «{was}», now «{now}»")
    for part in ("approvals", "events", "saved"):
        found = first_difference(recorded.get(part), current.get(part))
        if found:
            where, was, now = found
            out.append(f"{part} differ at {where or '(all)'}: recorded «{was}», now «{now}»")
    return out
