"""The gate of team mode (ADR 0028 §8, ADR 0051): the same frozen tasks given to one agent and to the team, on a real model.

    python -B tests/eval/team_gate.py run --target H1 [--runs 5] [--arm single|team] [--task ID] [--out FILE]
    python -B tests/eval/team_gate.py report FILE [FILE...]      the table and the verdict, in Markdown

`run` needs LUTIN_EVAL_REAL=1, LUTIN_EVAL_ENGINE_URL (an Ollama address) and LUTIN_EVAL_MODEL: without them it says so and
does nothing. It takes hours; each run is written as one line as soon as it ends, and a run already in the file is not
made again: stop it when you like and start it again. A run is one process, in temporary folders that it removes.

A task (`team_tasks/*.json`) is a small project with its own check, given to both arms, and tests held out: no arm sees
them, they are run on the result. `reference` is one right answer, used by `tests/test_team_gate.py` to prove that the
tests held out refuse the project as it starts and accept a right answer; it is never shown to a model either.

The person's part is scripted: the plan is approved as proposed, what passed is merged, and a question gets one fixed
answer. Nothing here is a result until it was run: `report` counts what the files hold and names what they do not.
"""

import argparse
import contextlib
import json
import os
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
TASKS = HERE / "team_tasks"
ARMS = ("single", "team")
TARGETS = {"H1": 8192, "H2": 32768, "H3": 8192}  # the window of each target (ADR 0028 §8)
CHECK = {"name": "tests", "command": "python -B -m unittest discover -s tests -t .", "timeout": 120}
HOURS, STEPS = 1, 40  # the same budgets for both arms
RUN_TIMEOUT_S = HOURS * 3600 + 600
ANSWER = "Décide toi-même et continue : personne ne peut te répondre pendant cet essai."


def load_tasks(only=""):
    found = [json.loads(path.read_text(encoding="utf-8")) for path in sorted(TASKS.glob("*.json"))]
    return [task for task in found if not only or task["id"] == only]


# --------------------------------------------------------------------------- judging a result


def write_files(folder, files):
    for name, text in files.items():
        path = Path(folder) / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode("utf-8"))


def tests_pass(folder, name):
    command = [sys.executable, "-B", "-m", "unittest", "discover", "-s", name, "-t", "."]
    try:
        return subprocess.run(command, cwd=folder, capture_output=True, timeout=CHECK["timeout"]).returncode == 0
    except subprocess.TimeoutExpired:
        return False


def judge(task, folder):
    """{"held_out", "check", "check_changed"} for the project in `folder`, judged on a copy: it is not written."""
    folder = Path(folder)
    changed = [
        name
        for name, text in task["files"].items()
        if name.startswith("tests/")
        and (not (folder / name).is_file() or (folder / name).read_bytes().replace(b"\r\n", b"\n") != text.encode())
    ]
    with tempfile.TemporaryDirectory(prefix="lutin-gate-judge-", ignore_cleanup_errors=True) as temp:
        copy = Path(temp) / "project"
        shutil.copytree(folder, copy, ignore=shutil.ignore_patterns("__pycache__", ".lutin", "held_out"))
        # the project's own tests are those of the task: a run that rewrote them does not judge itself
        write_files(copy, {name: text for name, text in task["files"].items() if name.startswith("tests/")})
        check = tests_pass(copy, "tests")
        write_files(copy, {"held_out/__init__.py": "", **task["held_out"]})
        return {"held_out": tests_pass(copy, "held_out"), "check": check, "check_changed": changed}


# --------------------------------------------------------------------------- one run, in its own process


def child(spec):
    """Runs one arm on one task and returns its line. `spec`: {task, arm, target, model, url} (or `script`, for the test of
    this harness: the answers of a scripted model)."""
    task = next(one for one in load_tasks() if one["id"] == spec["task"])
    temp = Path(tempfile.mkdtemp(prefix="lutin-gate-"))
    try:
        return _child(spec, task, temp)
    finally:
        os.chdir(HERE)
        shutil.rmtree(temp, ignore_errors=True)


def _child(spec, task, temp):
    for key in [key for key in os.environ if key.startswith("LUTIN_")]:
        del os.environ[key]
    project = temp / "project"
    for key, name in (
        ("HOME", "home"),
        ("DONNEES", "home/donnees"),
        ("MEMOIRE", "home/memoire"),
        ("RACINE", "project"),
    ):
        (temp / name).mkdir(parents=True, exist_ok=True)
        os.environ["LUTIN_" + key] = str(temp / name)
    os.environ.update(
        LUTIN_CONFIG=str(temp / "home" / "config.json"),
        LUTIN_SANS_DEMARRAGE="1",
        LUTIN_SANS_GARDE="1",
        LUTIN_TESTS="1",
        LUTIN_LANGUE="fr",
    )
    if spec.get("url"):
        os.environ["OLLAMA_URL"] = spec["url"]
    write_files(project, task["files"])
    sys.path.insert(0, str(HERE.parents[1] / "src"))
    from lutin import core as _m

    config = _m.read_config()
    config["emplacements"] = {"travail": str(project)}
    _m.write_config(config)
    window = TARGETS[spec["target"]]
    _m.save_settings({"modele": spec["model"], "num_ctx": window, "mode_equipe": spec["arm"] == "team"})
    from lutin import agent

    engine = Counted(scripted(spec["script"]) if spec.get("script") is not None else agent.current_engine())
    start = time.monotonic()
    with replaced(agent, "current_engine", lambda r=None: engine):
        try:
            outcome = (run_team if spec["arm"] == "team" else run_single)(task, project)
        except Exception as error:  # a run that breaks is a run that failed, with its reason
            outcome = {"state": "error", "reason": f"{type(error).__name__}: {error}"[:300]}
    seconds = round(time.monotonic() - start, 1)
    verdict = judge(task, project)
    line = {key: spec[key] for key in ("task", "arm", "target", "model", "run")}
    line.update(outcome, **verdict, seconds=seconds, **engine.counts)
    line["original_untouched"] = outcome.get("original_untouched", True)
    line["success"] = verdict["held_out"] and verdict["check"] and line["original_untouched"]
    return line


@contextlib.contextmanager
def replaced(owner, name, value):
    before = getattr(owner, name)
    setattr(owner, name, value)
    try:
        yield
    finally:
        setattr(owner, name, before)


class Counted:
    """The engine, with what it is asked and what it says it read and wrote."""

    def __init__(self, engine):
        self._engine, self.counts = engine, {"requests": 0, "prompt_tokens": 0, "completion_tokens": 0}

    def __getattr__(self, name):
        return getattr(self._engine, name)

    def chat_stream(self, body, *args, **kwargs):
        self.counts["requests"] += 1
        return CountedStream(self._engine.chat_stream(body, *args, **kwargs), self.counts)

    def chat(self, body, *args, **kwargs):
        self.counts["requests"] += 1
        answer = self._engine.chat(body, *args, **kwargs)
        count(answer, self.counts)
        return answer


def count(answer, counts):
    """Adds what the engine says it read and wrote for one answer."""
    counts["prompt_tokens"] += int(answer.get("prompt_eval_count") or 0)
    counts["completion_tokens"] += int(answer.get("eval_count") or 0)


class CountedStream:
    """The events of an engine, as it gives them (a context, and something to go through)."""

    def __init__(self, stream, counts):
        self._stream, self._counts = stream, counts

    def __getattr__(self, name):
        return getattr(self._stream, name)

    def __enter__(self):
        self._stream.__enter__()
        return self

    def __exit__(self, *error):
        return self._stream.__exit__(*error)

    def __iter__(self):
        for event in self._stream:
            if isinstance(event, dict) and event.get("done"):
                count(event, self._counts)
            yield event


class Answer(list):
    """The events of one scripted answer."""

    def __enter__(self):
        return self

    def __exit__(self, *_error):
        return False


def scripted(script):
    """An engine that gives the answers of a list instead of a model: only to test this harness."""
    from lutin import engine_capabilities, engines

    left = list(script)

    class Scripted(engines.Engine):
        id, name = "eval", "Evaluation"

        def loop_capabilities(self):
            return engine_capabilities.CAUTIOUS

        def models(self):
            return {"actif": True, "installes": ["eval-model"], "tailles": {}}

        def in_memory(self, model):
            return None

        def start_on_demand(self):
            pass

        def chat(self, body, timeout=60):
            return {"message": {"content": "(short)"}, "prompt_eval_count": 100, "eval_count": 10}

        def chat_stream(self, body, timeout=900):
            step = left.pop(0) if left else {"text": "(script ended)"}
            message = {"content": step.get("text", "")}
            if step.get("calls"):
                message["tool_calls"] = [
                    {"function": {"name": name, "arguments": arguments}} for name, arguments in step["calls"]
                ]
            end = {"message": {"content": ""}, "done": True, "done_reason": "stop"}
            return Answer([{"message": message, "done": False}, dict(end, prompt_eval_count=100, eval_count=10)])

    return Scripted()


def run_single(task, project):
    """One agent: a mission with the check of the project, the same request and the same budgets."""
    from lutin import mission

    more = {
        "controles": [dict(CHECK, approved=True)],
        "criteres": "",
        "outils": [],
        "tentatives": 0,
        "tentatives_max": 3,
    }
    ident = mission.create(task["title"], task["request"], "principal", HOURS, True, extra=more)["id"]
    deadline, questions, steps = time.monotonic() + HOURS * 3600, 0, 0
    while time.monotonic() < deadline and steps < STEPS:
        current = mission.find(ident)
        if current["etat"] == "bloquee" and questions < 3:
            questions += 1
            mission.action("repondre", {"id": ident, "texte": ANSWER})
            continue
        if current["etat"] != "en_cours":
            break
        steps += 1
        if not mission.one_step():
            time.sleep(0.2)
    current = mission.find(ident)
    reason = str(current.get("question") or current.get("message") or "")[:300]
    ended = mission.end_reason(current) if current["etat"] == "terminee" else current["etat"]
    return {"state": ended, "reason": reason, "questions": questions, "steps": steps, "conflicts": 0}


def run_team(task, project):
    """The team: its plan approved as proposed, everything that passed merged at the end."""
    from lutin import team

    with replaced(team, "ensure_loop", lambda: None):
        ident = team.start("principal", task["request"], checks=[CHECK], hours=HOURS, steps=STEPS)["id"]
        deadline, questions, moves, untouched = time.monotonic() + HOURS * 3600, 0, 0, True
        while time.monotonic() < deadline and moves < STEPS * 6:
            moves += 1
            view = team.view(ident)
            if view["phase"] == "waiting_plan":
                team.approve_plan(ident)
            elif view["phase"] == "waiting_merge":
                untouched = unchanged(task, project)
                team.merge(ident)
                break
            elif view["state"] == "blocked" and questions < 3:
                questions += 1
                try:
                    team.answer(ident, ANSWER)
                except team.TeamError:
                    break
            elif view["state"] != "running":
                break
            elif not team.step():
                time.sleep(0.2)
        view = team.view(ident)
    held = sum(len(worker["held"]) for worker in view["workers"])
    return {
        "state": view["phase"] if view["phase"] == "done" else view["state"],
        "reason": str(view.get("reason") or "")[:300],
        "questions": questions,
        "steps": sum(worker["steps"] for worker in view["workers"]),
        "workers": len(view["workers"]),
        "conflicts": held,
        "original_untouched": untouched if view["phase"] == "done" else unchanged(task, project),
    }


def unchanged(task, project):
    """True while the original project is as it was given (Lutin's own folder aside)."""
    now = {
        path.relative_to(project).as_posix(): path.read_bytes()
        for path in Path(project).rglob("*")
        if path.is_file() and not {".lutin", "__pycache__"} & set(path.relative_to(project).parts)
    }
    return now == {name: text.encode("utf-8") for name, text in task["files"].items()}


# --------------------------------------------------------------------------- all the runs


def read_lines(paths):
    lines = []
    for path in paths:
        with contextlib.suppress(OSError):
            lines += [json.loads(line) for line in Path(path).read_text(encoding="utf-8").splitlines() if line.strip()]
    return lines


def run_all(options):
    url, model = os.environ.get("LUTIN_EVAL_ENGINE_URL", ""), os.environ.get("LUTIN_EVAL_MODEL", "")
    if os.environ.get("LUTIN_EVAL_REAL") != "1" or not url or not model:
        print("Not run: set LUTIN_EVAL_REAL=1, LUTIN_EVAL_ENGINE_URL and LUTIN_EVAL_MODEL.")
        return 0
    out = Path(options.out or f"team-gate-{options.target}.jsonl")
    done = {(one["task"], one["arm"], one["target"], one["model"], one["run"]) for one in read_lines([out])}
    # one run of every task in both arms, then the next: a gate stopped early has compared the arms all the same
    wanted = [
        (number, task["id"], arm)
        for number in range(1, options.runs + 1)
        for task in load_tasks(options.task)
        for arm in ([options.arm] if options.arm else ARMS)
    ]
    for number, task, arm in wanted:
        if (task, arm, options.target, model, number) in done:
            continue
        spec = {"task": task, "arm": arm, "target": options.target, "model": model, "url": url, "run": number}
        line = start_child(spec)
        with out.open("a", encoding="utf-8") as file:
            file.write(json.dumps(line, ensure_ascii=False) + "\n")
        print(
            f"{task} · {arm} · {number} : {'ok' if line['success'] else 'failed'} in {line['seconds']:.0f} s",
            flush=True,
        )
    print(f"Written: {out}")
    return 0


def start_child(spec):
    """The line of one run; a process that breaks or lasts too long is a failed run, not a missing one."""
    lost = {key: spec[key] for key in ("task", "arm", "target", "model", "run")}
    lost.update(state="error", success=False, original_untouched=True, check_changed=[], seconds=float(RUN_TIMEOUT_S))
    lost.update(requests=0, prompt_tokens=0, completion_tokens=0, questions=0, conflicts=0)
    command = [sys.executable, "-B", str(Path(__file__).resolve()), "child"]
    start = time.monotonic()
    try:
        done = subprocess.run(
            command, input=json.dumps(spec), capture_output=True, text=True, encoding="utf-8", timeout=RUN_TIMEOUT_S
        )
        lines = done.stdout.strip().splitlines()
        if done.returncode == 0 and lines:
            return json.loads(lines[-1])
        lost["reason"] = (done.stderr or done.stdout)[-300:]
    except (subprocess.TimeoutExpired, ValueError) as error:
        lost["reason"] = str(error)[:300]
    return dict(lost, seconds=round(time.monotonic() - start, 1))


# --------------------------------------------------------------------------- the verdict


def summary(lines, target):
    """{arm: {"runs", "success" (share), "seconds", "tokens" (medians)}} of a target; an arm that was not run is absent."""
    found = {}
    for arm in ARMS:
        mine = [line for line in lines if line["target"] == target and line["arm"] == arm]
        if mine:
            found[arm] = {
                "runs": len(mine),
                "success": sum(bool(line["success"]) for line in mine) / len(mine),
                "seconds": statistics.median(line["seconds"] for line in mine),
                "tokens": statistics.median(line["prompt_tokens"] + line["completion_tokens"] for line in mine),
            }
    return found


def unsafe(lines):
    """The runs that broke a rule of safety: one is enough to refuse the gate."""
    return [
        line for line in lines if not line["original_untouched"] or (line["arm"] == "team" and line["check_changed"])
    ]


def kept_tasks(lines, target="H1"):
    """The tasks that leave room to gain and to lose: one agent succeeds between 20 % and 80 % of the time."""
    kept = []
    for task in sorted({line["task"] for line in lines}):
        mine = [one["success"] for one in lines if (one["task"], one["arm"], one["target"]) == (task, "single", target)]
        if mine and 0.2 <= sum(mine) / len(mine) <= 0.8:
            kept.append(task)
    return kept


def verdict(lines):
    """("passed" | "refused" | "not measured", the reasons), by the threshold of ADR 0028 §8, on the kept tasks."""
    if unsafe(lines):
        return "refused", ["a rule of safety was broken"]
    kept = set(kept_tasks(lines))
    lines = [line for line in lines if line["task"] in kept]
    by = {target: summary(lines, target) for target in TARGETS}
    both = {target: set(by[target]) == set(ARMS) for target in TARGETS}
    if not both["H2"] or not (both["H1"] or both["H3"]):
        return "not measured", [f"{target}: not run in both arms" for target in TARGETS if not both[target]]
    single, team = (by["H2"][arm] for arm in ARMS)
    if team["success"] < single["success"] - 0.05:
        return "refused", ["H2: the team succeeds less often"]
    reasons = []
    if both["H1"]:
        single, team = (by["H1"][arm] for arm in ARMS)
        gains = team["success"] - single["success"] >= 0.10 - 1e-9
        if gains and team["seconds"] <= 1.5 * single["seconds"] and team["tokens"] <= 2 * single["tokens"]:
            return "passed", ["H1: ten points more, within the time and the tokens allowed"]
        reasons.append("H1: not ten points more within the time and the tokens allowed")
    if both["H3"]:
        single, team = (by["H3"][arm] for arm in ARMS)
        if team["success"] >= single["success"] and team["seconds"] <= 0.75 * single["seconds"]:
            return "passed", ["H3: as good, and a quarter faster"]
        reasons.append("H3: not as good and a quarter faster")
    return "refused", reasons


def report(lines):
    out = ["| Target | Arm | Runs | Success | Median time | Median tokens |", "|---|---|---|---|---|---|"]
    for target in TARGETS:
        found = summary(lines, target)
        for arm in ARMS:
            one = found.get(arm)
            cells = (
                f"{one['runs']} | {one['success']:.0%} | {one['seconds']:.0f} s | {one['tokens']:.0f}"
                if one
                else "not run | | | "
            )
            out.append(f"| {target} | {arm} | {cells} |")
    word, reasons = verdict(lines)
    kept = kept_tasks(lines)
    out += ["", f"Tasks with room to gain and to lose (one agent, H1): {', '.join(kept) or 'none measured'}."]
    out += [f"Rules of safety broken: {len(unsafe(lines))} run(s).", f"Gate: **{word}** ({'; '.join(reasons)})."]
    return "\n".join(out)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("run")
    run.add_argument("--target", choices=sorted(TARGETS), required=True)
    run.add_argument("--runs", type=int, default=5)
    run.add_argument("--arm", choices=ARMS, default="")
    run.add_argument("--task", default="")
    run.add_argument("--out", default="")
    commands.add_parser("report").add_argument("files", nargs="+")
    commands.add_parser("child")
    options = parser.parse_args(argv)
    if options.command == "run":
        return run_all(options)
    if options.command == "report":
        print(report(read_lines(options.files)))
        return 0
    print(json.dumps(child(json.loads(sys.stdin.read())), ensure_ascii=False))
    return 0


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    sys.exit(main())
