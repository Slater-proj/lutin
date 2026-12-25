"""Team mode (V2 RUNTIME-016 and RUNTIME-018, ADR 0028): a planner that never edits, workers that each work in their own
ephemeral workspace, the project's own checks as the judge, and a merge that only the person makes.

A team run is a node of the task tree (kind `team`, so it has children, dependency gating and a history: RUNTIME-007); its
workers are nodes of kind `task` below it, and each worker runs as a mission (`equipe` field) in an ephemeral workspace
opened from the integration workspace `I`. What the run holds (the approved plan and its hash, the workspaces, each worker,
the merge log, the check results, the budget used, the phase) is in the team's record: every change goes through
`task_tree` and is an event of the task.

    planning -> waiting_plan -> working -> judging -> waiting_merge -> merging -> done

- The planner is one read-only turn: only the tools that read are offered, a call to another is refused at the call, and
  its answer is a JSON plan that this module validates (`normalise_plan`); an invalid answer gets one retry, then a plan of
  one worker (the task as written). The plan is shown to the person, who approves it (its exact text and hash are kept),
  edits it or refuses it. Approving it is the only way to start workers.
- A worker cannot delegate, plan, merge, approve or write memory: its tools are those that read, write files (confined to its
  workspace), run commands (decided by `command_safety` against the ORIGINAL's rules), and end or block its mission.
  Commands nobody approved are refused and the worker waits (L-8). A paired machine that stops answering is never replaced
  by this machine (`MachineLost`, G-4).
- A worker is done only when its mission ended `done` (its assigned checks passed in its workspace: `mission._verify`) and its
  diff is not empty. Its files are merged into `I` in plan order, under the merge lock, except the ones held for the person:
  outside its write set, protected (rules, instructions, skills, check files), or in conflict. After each merge the judge
  runs every check in `I`; a failing check blocks the team and names the worker. A model never decides a check.
- The original is written once, by the person, from the result card (`merge`): the merge is `ephemeral.merge`, which takes a
  snapshot of what it overwrites. Nothing else in this module writes the original.
- One agent works at a time by default. With more (`agents`), those whose dependencies are done work together, as many as
  the machine really holds beside the model that is loaded (`team_room`); the ends, the merges and the checks stay one
  after the other, on the thread of the team. An agent may itself hand parts of its work to helpers, within the limits of
  the run (`team_helpers`).
- The person may pause an agent or the whole team, and may ask to read the work of each agent before it joins the result
  (`review`).
- Budgets (hours, steps, machines) are checked before every step. A spent budget blocks the team and asks the person: it is
  never `completed`.

The switch is the `team_mode` setting (stored `mode_equipe`), off by default: off, no route answers and the loop does not
run a team. Before the data migration M-3 nothing is written (`tasks_not_migrated`).
"""

from __future__ import annotations

import functools
import hashlib
import json
import re
import threading
import time
from pathlib import Path, PurePosixPath

from . import app_context as _context
from . import (
    agent_profiles,
    budgets,
    ephemeral,
    external_agents,
    mission,
    recipes,
    scheduler,
    task_tree,
    tasks,
    team_room,
    tool_table,
    turn_runner,
)
from .core_proxy import lazy_core as _m  # core imports this module back: see core_proxy
from .i18n import t as _t

MAX_WORKERS = 4
MAX_ATTEMPTS = 2  # per worker
QUIET_S = 25  # how long a run that is thrown away waits for its agents to end
MAX_REPLANS = 2
MAX_BRIEF = 4000
MAX_COMMANDS = 10
MAX_CHECKS = 10
MAX_PATHS = 50
HOURS_DEFAULT = 4
HOURS_MAX = mission.DURATION_MAX_H
STEPS_DEFAULT = 300
STEPS_MAX = 5000
PERIOD = 2
PHASES = ("planning", "waiting_plan", "working", "judging", "waiting_merge", "merging", "done")
# Never merged into `I` by a worker without the person: the rules, the instructions and the skills of the project.
PROTECTED = (".lutin", ".claude", "AGENTS.md", "CLAUDE.md", ".git")
# What a worker (or the planner) may be offered: the tools that only read here (no network), and what its role needs.
_READ = frozenset(n for n, t in tool_table.TABLE.items() if t.effect == tool_table.READ and not t.network)
PLANNER_TOOLS = _READ | {"taches"}
WORKER_TOOLS = (
    _READ
    | frozenset(tool_table.names(tool_table.FILES))
    | frozenset(tool_table.names(tool_table.COMMAND))
    | frozenset(tool_table.names(tool_table.CONTROL))
    | {"suivi", "taches"}
) - {"confier"}  # offered only when the run allows helpers (`_tools`)
_OF_GROUP = {"files": tool_table.names(tool_table.FILES), "commands": tool_table.names(tool_table.COMMAND)}
LOCK = threading.RLock()
# `turns`: {mission: the turn it takes on a thread of its own} when several agents work together; `held`: the engine holds
# more than one conversation for the team.
ALIVE = {"fil": None, "stop": threading.Event(), "turns": {}, "held": False, "planners": {}}


class TeamError(ValueError):
    """A refusal said to the person (translated); `code` is for programs (an API error code)."""

    def __init__(self, code, message, detail=None):
        super().__init__(message)
        self.code, self.detail = code, detail


def enabled():
    return bool(_m.settings().get("mode_equipe"))


def _need_enabled():
    if not enabled():
        raise TeamError("team_mode_off", _t("Le mode équipe est désactivé (Réglages)."))


# --- The plan
def _safe_path(value, what):
    """A relative path of the project, written with `/`: no `..`, no drive, no absolute path. Returns it normalised."""
    raw = str(value or "").replace("\\", "/").strip()
    text = raw.strip("/")
    path = PurePosixPath(text)
    if (
        not text
        or raw.startswith("/")
        or path.is_absolute()
        or ".." in path.parts
        or re.match(r"^[A-Za-z]:", text)
        or len(text) > 300
    ):
        raise ValueError(
            _t("« {} » : un chemin relatif au projet est attendu, sans « .. » (reçu : {}).").format(what, text[:80])
        )
    return path.as_posix()


def _paths(value, what, errors):
    if value is None:
        return []
    if not isinstance(value, list) or len(value) > MAX_PATHS:
        errors.append(_t("« {} » est une liste de {} chemins au plus.").format(what, MAX_PATHS))
        return []
    out = []
    for item in value:
        try:
            out.append(_safe_path(item, what))
        except ValueError as error:
            errors.append(str(error))
    return out


def _names(value, what, errors):
    """A list of texts of the plan (names of agents or of checks, commands); anything else is a problem to correct."""
    if value and not isinstance(value, list):
        errors.append(_t("« {} » est une liste de textes.").format(what))
        return []
    return [item for item in value or [] if isinstance(item, str)]


def overlap(a, b):
    """True when two relative paths are the same or one holds the other (`.` is the whole project)."""
    return "." in (a, b) or a == b or a.startswith(b + "/") or b.startswith(a + "/")


def _closure(workers):
    """{id: the ids it waits for, directly or not}; raises ValueError on a cycle."""
    deps = {w["id"]: set(w["depends_on"]) for w in workers}
    out = {}

    def walk(ident, path):
        if ident in path:
            raise ValueError(_t("Les dépendances des agents font une boucle."))
        if ident not in out:
            found = set()
            for other in deps[ident]:
                found |= {other} | walk(other, path | {ident})
            out[ident] = found
        return out[ident]

    for ident in deps:
        walk(ident, frozenset())
    return out


def normalise_plan(data, minimum=MAX_WORKERS // 2):
    """The plan as data: {goal, workers, checks, commands, check_files}, or TeamError `invalid_plan` with every problem.

    Unknown fields are dropped, and so is anything that looks like an approval (`approved`, `approve`...): only the person
    approves. A check or a command that is always refused refuses the plan. Two workers that may run together must have
    disjoint write sets; overlapping ones are allowed along a chain of `depends_on`. `minimum` is the least number of workers
    (2 for a planner's answer; 1 once the person edited the plan or for the one-worker fallback)."""
    errors = []
    if not isinstance(data, dict):
        raise TeamError(
            "invalid_plan", _t("Le plan doit être un objet JSON."), [_t("Le plan doit être un objet JSON.")]
        )
    goal = " ".join(str(data.get("goal") or "").split())[:2000]
    if not goal:
        errors.append(_t("Le plan n'a pas de but (« goal »)."))
    raw = data.get("workers")
    if not isinstance(raw, list) or not minimum <= len(raw) <= MAX_WORKERS:
        errors.append(_t("« workers » est une liste de {} à {} agents.").format(minimum, MAX_WORKERS))
        raw = []
    workers, seen = [], set()
    for item in raw:
        if not isinstance(item, dict):
            errors.append(_t("Un agent est un objet."))
            continue
        ident = re.sub(r"[^a-z0-9_-]", "", str(item.get("id") or "").lower())[:20]
        brief = str(item.get("brief") or "").strip()
        if not ident or ident in seen:
            errors.append(_t("Chaque agent a un « id » court et unique (lettres, chiffres, - et _)."))
            continue
        seen.add(ident)
        if not brief or len(brief) > MAX_BRIEF:
            errors.append(
                _t("L'agent « {} » : sa consigne (« brief ») fait 1 à {} caractères.").format(ident, MAX_BRIEF)
            )
        profile = str(item.get("profile") or "").strip().lower()
        workers.append(
            {
                "id": ident,
                "profile": profile if agent_profiles.known(profile) else agent_profiles.DEFAULT,
                "title": " ".join(str(item.get("title") or ident).split())[:80],
                "brief": brief[:MAX_BRIEF],
                "write_set": _paths(item.get("write_set"), "write_set", errors),
                "read_first": _paths(item.get("read_first"), "read_first", errors),
                "depends_on": _names(item.get("depends_on"), "depends_on", errors),
                "checks": _names(item.get("checks"), "checks", errors),
            }
        )
        if not agent_profiles.writes(agent_profiles.get(workers[-1]["profile"])):
            workers[-1]["write_set"] = []  # it reads and reports: nothing it changes is kept
        elif not workers[-1]["write_set"]:
            errors.append(_t("L'agent « {} » n'a pas de « write_set » (les chemins qu'il peut changer).").format(ident))
    checks, names = [], set()
    raw_checks = data.get("checks")
    for item in raw_checks if isinstance(raw_checks, list) else []:
        try:
            checks.append(recipes._check(item, names))
            names.add(checks[-1]["name"])
        except recipes.RecipeError as error:
            errors.append(str(error))
    if not checks:
        errors.append(_t("Le plan n'a aucun contrôle : sans contrôle, le juge ne peut pas décider (« checks »)."))
    if len(checks) > MAX_CHECKS:
        errors.append(_t("{} contrôles au plus.").format(MAX_CHECKS))
    commands = [c.strip() for c in _names(data.get("commands"), "commands", errors) if c.strip()]
    if len(commands) > MAX_COMMANDS:
        errors.append(_t("{} commandes au plus.").format(MAX_COMMANDS))
    ids = {w["id"] for w in workers}
    for w in workers:
        unknown = (set(w["depends_on"]) - ids) | (set(w["checks"]) - names)
        if unknown:
            errors.append(_t("L'agent « {} » cite des noms inconnus : {}.").format(w["id"], ", ".join(sorted(unknown))))
        if w["id"] in w["depends_on"]:
            errors.append(_t("L'agent « {} » dépend de lui-même.").format(w["id"]))
    if not errors:
        try:
            closure = _closure(workers)
        except ValueError as error:
            errors.append(str(error))
        else:
            for i, a in enumerate(workers):
                for b in workers[i + 1 :]:
                    chained = b["id"] in closure[a["id"]] or a["id"] in closure[b["id"]]
                    clash = [(x, y) for x in a["write_set"] for y in b["write_set"] if overlap(x, y)]
                    if clash and not chained:
                        errors.append(
                            _t(
                                "Les agents « {} » et « {} » peuvent tourner ensemble mais écrivent au même endroit ({})."
                            ).format(a["id"], b["id"], clash[0][0])
                        )
    check_files = _paths(data.get("check_files"), "check_files", errors)
    if errors:
        raise TeamError("invalid_plan", _t("Le plan n'est pas valide : {}").format(" ".join(errors[:6])), errors)
    return {
        "goal": goal,
        "workers": workers,
        "checks": checks,
        "commands": commands[:MAX_COMMANDS],
        "check_files": check_files,
    }


def plan_text(plan):
    """The exact text of a plan, the one that is hashed: stable keys and order."""
    return json.dumps(plan, ensure_ascii=False, sort_keys=True, indent=1)


def plan_hash(plan):
    return hashlib.sha256(plan_text(plan).encode("utf-8")).hexdigest()


def judge_plan(plan, root):
    """What `command_safety` says of every check and command of the plan, for the plan card: [{kind, name, command,
    verdict, reason}] with verdict `run`, `approve` (the plan's approval covers it) or `refused` (a refusal refuses the plan)."""
    cards = []
    for kind, items in (("check", plan["checks"]), ("command", [{"name": "", "command": c} for c in plan["commands"]])):
        for item in items:
            verdict, reason = recipes.status(item["command"], root)
            cards.append(
                {"kind": kind, "name": item["name"], "command": item["command"], "verdict": verdict, "reason": reason}
            )
    return cards


def fallback_plan(goal, checks, project_root):
    """The task as written, for one worker, when the planner could not give a valid plan (visibly one agent)."""
    return {
        "goal": goal,
        "workers": [
            {
                "id": "w1",
                "profile": agent_profiles.DEFAULT,
                "title": _t("Tout le travail"),
                "brief": goal[:MAX_BRIEF],
                "write_set": ["."],
                "read_first": [],
                "depends_on": [],
                "checks": [c["name"] for c in checks],
            }
        ],
        "checks": checks,
        "commands": [],
        "check_files": [],
    }


# --- The run
# What the run holds of an agent before it starts.
BLANK = {
    "node": "",
    "mission": "",
    "workspace": "",
    "machine": "",
    "steps": 0,
    "held": [],
    "merged": [],
    "hint": "",
    "error": "",
    "model": "",
    "report": "",
}
FINISHED = ("completed", "failed", "cancelled")


def _serialised(function):
    """A decision of the person (API thread) runs under the team lock, and reads the record again under it: the loop
    thread and another request never change it between the read and the write."""

    @functools.wraps(function)
    def run(*args, **kwargs):
        with LOCK:
            result = function(*args, **kwargs)
        scheduler.wake("team")
        return result

    return run


def _teams():
    return [n for n in task_tree.read() if n["kind"] == "team"]


def _find(ident):
    node = task_tree.find(str(ident or ""))
    if node is None or node["kind"] != "team":
        raise TeamError("not_found", _t("Cette équipe n'existe pas."))
    return node


def _row(node):
    return task_tree.row_id(node)


def _note(node, kind, **detail):
    tasks.note("team", node["id"], kind, detail)


def _patch(node, **fields):
    with LOCK:
        return task_tree.patch(_row(node), **fields)


def _state(node, state, reason=""):
    """Moves the team's node to `state` (not an attempt), or only writes the reason when it is there already."""
    row = _row(node)
    if task_tree.find(row)["state"] == state:
        moved = task_tree.patch(row, reason=reason)
    else:
        moved = task_tree.transition(row, state, reason, counted=False)
    if state == "running":
        _agents_go_on(_find(row))
    return moved


def _agents_go_on(node):
    """A restart pauses the node of every agent at work, and none can run while the team above waits: they go on with it.
    The loop then reads their missions, whatever those became (at work, ended, waiting for the person)."""
    workers = node.get("workers") or {}
    for wid in sorted(workers, key=lambda w: bool(team_helpers.parent_of(node, w))):  # an agent before its helpers
        info = workers[wid]
        row = task_tree.find(info["node"]) if info.get("node") else None
        if row and row["state"] == "paused" and info.get("mission") and mission.find(info["mission"]) is not None:
            try:
                task_tree.transition(info["node"], "running", counted=False)
            except task_tree.TreeError as error:
                _m.log_event(f"Équipe : l'agent {wid} ne reprend pas ({error}).")


def _limits(hours, steps, machines, agents=None, helpers=None):
    def number(value, name, low, high, default):
        try:
            value = int(value)
        except (TypeError, ValueError):
            return default
        if not low <= value <= high:
            raise TeamError(
                "invalid_request", _t("« {} » : une valeur de {} à {} est attendue.").format(name, low, high)
            )
        return value

    return {
        "hours": number(hours, "hours", 1, HOURS_MAX, HOURS_DEFAULT),
        "steps": number(steps, "steps", 1, STEPS_MAX, STEPS_DEFAULT),
        "machines": number(machines, "machines", 0, 8, 0),
        "agents": number(agents, "agents", 1, team_room.MOST, 1),
        "helpers": number(helpers, "helpers", 0, MAX_WORKERS, 0),
    }


def _checks(items):
    names, out = set(), []
    for item in items or []:
        try:
            out.append(recipes._check(item, names))
        except recipes.RecipeError as error:
            raise TeamError("invalid_plan", str(error), [str(error)]) from None
        names.add(out[-1]["name"])
    return out


@scheduler.wakes("team")
def start(
    project,
    goal,
    *,
    checks=None,
    plan=None,
    hours=None,
    steps=None,
    machines=None,
    agents=None,
    helpers=None,
    review=False,
):
    """Begins a team run in the registered project `project`; returns its view. Without `plan` the planner proposes one
    (the team loop does it). With one (a person, a harness) it is validated and waits for approval. One team at a time."""
    _need_enabled()
    if not task_tree.available():
        raise TeamError("tasks_not_migrated", _t("Les tâches ne sont pas encore migrées : rien n'est écrit."))
    from . import workspaces

    entry = workspaces.by_id(_m.read_config(), str(project or ""))
    if entry is None:
        raise TeamError("unknown_project", _t("Choisis un de tes dossiers de travail."))
    goal = " ".join(str(goal or "").split())
    if not goal or len(goal) > 4000:
        raise TeamError("invalid_request", _t("Décris le travail à faire (4 000 caractères au plus)."))
    limits = _limits(hours, steps, machines, agents, helpers)
    checks = _checks(checks)
    proposed = None
    if plan is not None:
        plan = dict(plan) if isinstance(plan, dict) else plan
        if isinstance(plan, dict) and not plan.get("checks"):
            plan["checks"] = checks
        proposed = normalise_plan(plan, minimum=1)
    with LOCK:  # the check and the creation are one step: two requests at once never make two teams
        if any(n["state"] not in FINISHED for n in _teams()):
            raise TeamError("team_running", _t("Une équipe travaille déjà : arrête-la ou attends sa fin."))
        node = task_tree.create(
            goal[:80],
            goal=goal,
            workspace=entry["id"],
            extra={
                "kind": "team",
                "phase": "planning",
                "project": entry["id"],
                "original": entry["chemin"],
                "limits": limits,
                "review": bool(review),
                "usage": {"steps": 0, "started": 0},
                "checks": checks,
                "replans": 0,
                "workers": {},
                "merge_log": [],
                "notices": [],
            },
        )
        _state(node, "running")
        _note(node, "started", project=entry["id"], limits=limits)
        if proposed is not None:
            _propose(node, proposed)
    ensure_loop()
    return view(_row(node))


def _propose(node, plan):
    cards = judge_plan(plan, node["original"])
    _patch(
        node,
        plan_proposed=plan,
        plan_card=cards,
        phase="waiting_plan",
        question=_t("Lis le plan, puis approuve-le, modifie-le ou refuse-le."),
    )
    _state(node, "waiting_approval", _t("Le plan attend ton approbation."))
    _note(node, "plan_proposed", hash=plan_hash(plan), workers=[w["id"] for w in plan["workers"]])


@scheduler.wakes("team")
def approve_plan(ident, edits=None):
    """The person approves the plan, as proposed or as edited (`edits`: a plan). Stores its exact text and hash, opens the
    integration workspace and creates the worker nodes. A check or command the rules refuse refuses the plan."""
    _need_enabled()
    node = _find(ident)
    if node.get("phase") != "waiting_plan":
        raise TeamError("wrong_phase", _t("Le plan n'attend pas d'approbation."))
    if view(_row(node)).get("state") in FINISHED:
        # refused or stopped: nothing is opened for it (a workspace and workers would be left behind)
        raise TeamError("wrong_phase", _t("Ce travail d'équipe est terminé : son plan ne s'approuve plus."))
    plan = normalise_plan(edits if edits is not None else node["plan_proposed"], minimum=1)
    refused = [c for c in judge_plan(plan, node["original"]) if c["verdict"] == recipes.REFUSED]
    if refused:
        raise TeamError(
            "plan_refused",
            _t("Le plan est refusé par les règles : « {} » ({}).").format(refused[0]["command"], refused[0]["reason"]),
            refused,
        )
    plan["checks"] = [dict(c, approved=True) for c in plan["checks"]]  # approving the plan approves these exact texts
    try:
        integration = ephemeral.open_workspace(node["original"], "team " + node["id"])
    except ephemeral.EphemeralError as error:
        raise TeamError("not_possible", str(error)) from None
    workers, rows = {}, {}
    for worker in _order(plan["workers"]):
        record = task_tree.create(
            worker["title"],
            goal=worker["brief"],
            parent=_row(node),
            depends=[rows[d] for d in worker["depends_on"]],
            budget={"attempts": MAX_ATTEMPTS},
            workspace=worker["id"],
            owner="agent",
            extra={"worker": worker["id"]},
        )
        rows[worker["id"]] = _row(record)
        workers[worker["id"]] = dict(BLANK, node=rows[worker["id"]])
    _patch(
        node,
        plan=plan,
        plan_hash=plan_hash(plan),
        plan_text=plan_text(plan),
        integration=integration["id"],
        workers=workers,
        helpers=[],
        phase="working",
        question="",
        usage={"steps": node["usage"]["steps"], "started": time.time()},
    )
    _state(node, "running")
    _note(node, "plan_approved", hash=plan_hash(plan), integration=integration["id"])
    ensure_loop()
    return view(_row(node))


def _order(workers):
    """Plan order, then dependencies first (a stable topological order)."""
    done, out = set(), []
    remaining = list(workers)
    while remaining:
        ready = next(w for w in remaining if set(w["depends_on"]) <= done)
        remaining.remove(ready)
        done.add(ready["id"])
        out.append(ready)
    return out


def refuse_plan(ident):
    """The person refuses the plan: the run is cancelled, nothing was opened."""
    _need_enabled()
    node = _find(ident)
    if node.get("phase") != "waiting_plan":
        raise TeamError("wrong_phase", _t("Le plan n'attend pas d'approbation."))
    task_tree.cancel(_row(node), _t("Plan refusé."))  # refused twice: the second is refused here, before any note
    _note(node, "plan_refused")
    return view(_row(node))


# --- The planner
PLANNER_PROMPT = (
    "# ÉQUIPE : PLAN\n"
    "Tu es le planificateur d'une équipe d'agents. Tu ne modifies rien : tu lis le projet (outils de lecture) puis tu réponds "
    "par UN objet JSON, sans texte autour, de cette forme : "
    '{{"goal": "...", "workers": [{{"id": "a", "profile": "general", "title": "...", "brief": "...", "write_set": ["chemin/ou/dossier"], '
    '"read_first": ["chemin"], "depends_on": [], "checks": ["nom"]}}], '
    '"checks": [{{"name": "tests", "command": "...", "timeout": 600}}], "commands": [], "check_files": []}}. '
    "Entre 2 et 4 agents. Deux agents qui peuvent tourner en même temps n'écrivent jamais au même endroit (sinon l'un attend "
    "l'autre avec depends_on). Chaque agent a une consigne complète et autonome. Les contrôles sont les commandes du projet "
    "qui disent si c'est réussi (par exemple ses tests). « profile » dit le métier de l'agent : {profiles}.\n\n"
    "# TRAVAIL\n{goal}\n{given}{errors}"
)


def _prompt(node, errors):
    given = ""
    if node.get("checks"):
        given = (
            "\n# CONTRÔLES DONNÉS (à reprendre dans « checks »)\n"
            + json.dumps(node["checks"], ensure_ascii=False)
            + "\n"
        )
    shown = ""
    if errors:
        shown = (
            "\n# TA RÉPONSE PRÉCÉDENTE N'ÉTAIT PAS VALIDE\n"
            + "\n".join("- " + e for e in errors[:6])
            + "\nCorrige-la.\n"
        )
    # an agent that may cost money or send the project out is the choice of the person, never of a model
    ours = [profile for profile in agent_profiles.listing() if not profile["program"]]
    profiles = ", ".join(f"{profile['id']} ({profile['name']})" for profile in ours)
    return PLANNER_PROMPT.format(goal=node["goal"], given=given, errors=shown, profiles=profiles)


def _disabled(allowed):
    return sorted(t["function"]["name"] for t in _m.TOOLS if t["function"]["name"] not in allowed)


def _planner_turn(node, prompt):
    """One read-only turn in the project: the tools that read, nothing else (a call to another is refused at the call)."""
    conv = _m.conv_new()
    conv["titre"] = "👥 " + node["title"]
    seat = turn_runner.reserve(conv, work=node["project"], wait_s=120, poll_s=0.5, give_up=ALIVE["stop"])
    ALIVE["planners"][node["id"]] = seat.stop
    try:
        if _find(_row(node))["state"] in FINISHED:  # stopped while it waited for its seat
            return ""
        settings = dict(
            _m.settings(),
            mode="technique",
            memoire_longue="fichier",
            web=False,
            _sans_mcp=True,
            _equipe=True,
            machine="",
            outils_desactives=_disabled(PLANNER_TOOLS),
        )
        seat.run(prompt, lambda event: None, settings, identity="team", read_only=True)
    finally:
        ALIVE["planners"].pop(node["id"], None)
        seat.release()
    messages = _m.conv_read(conv["id"])["messages"]
    return next((x.get("content") or "" for x in reversed(messages) if x.get("role") == "assistant"), "")


def ask_planner(node, prompt):
    """The planner's text for `prompt`. A function of its own so that a test can answer in its place."""
    return _planner_turn(node, prompt)


def _json_from(text):
    text = str(text or "")
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        raise TeamError("invalid_plan", _t("La réponse ne contient pas de plan JSON."), [_t("Pas d'objet JSON.")])
    try:
        return json.loads(text[start : end + 1])
    except ValueError as error:
        raise TeamError("invalid_plan", _t("Le JSON du plan est mal formé."), [str(error)]) from None


def _plan_phase(node):
    errors = []
    for attempt in range(2):
        text = ask_planner(node, _prompt(node, errors))
        if _find(_row(node))["state"] in FINISHED:  # the person stopped the team meanwhile
            return
        try:
            data = _json_from(text)
            if isinstance(data, dict) and not data.get("checks") and node.get("checks"):
                data["checks"] = node["checks"]
            plan = normalise_plan(data)
            for worker in plan["workers"]:
                worker["profile"] = agent_profiles.of_a_model(worker["profile"])
            break
        except TeamError as error:
            errors = list(error.detail or [str(error)])
            _note(node, "plan_invalid", attempt=attempt + 1, errors=errors[:6])
    else:
        if not node.get("checks"):
            _state(
                node,
                "blocked",
                _t("Pas de contrôle : sans contrôle, le juge ne peut pas décider. Lance plutôt une mission."),
            )
            _note(node, "no_check")
            return
        plan = fallback_plan(node["goal"], node["checks"], node["original"])
        _note(node, "plan_fallback", reason="two invalid answers")
    with LOCK:  # a Stop comes before the proposal or after it, never in the middle
        node = _find(_row(node))
        if node["state"] not in FINISHED:
            _propose(node, plan)


def machine_lost_hook(mission_id):
    """What the engine calls when a paired machine stopped answering for a worker (G-4): the team gets an event and a notice,
    the call fails, nothing else answers in its place."""

    def lost(machine, model, reason):
        for node in _teams():
            if any(w.get("mission") == mission_id for w in (node.get("workers") or {}).values()):
                text = _t(
                    "La machine « {} » ne répond plus ({}) : le modèle « {} » n'est pas repris par cette machine."
                ).format(machine, reason, model)
                _note(node, "machine_lost", machine=machine, model=model, reason=reason)
                kept = [one for one in node.get("notices") or [] if one != text]  # two agents may lose the same machine
                _patch(node, notices=[*kept, text][-10:])
                _m.log_event("Équipe : " + text)

    return lost


# --- The workers
def _in_scope(path, write_set):
    return any(w == "." or path == w or path.startswith(w + "/") for w in write_set)


def _normal(path):
    """A path as compared for protection: `/` only, no `./`, no trailing `/`, case folded, and no trailing dots or
    spaces in a part (Windows ignores them: `AGENTS.md.` is `AGENTS.md`)."""
    parts = [part.rstrip(". ") or part for part in str(path).replace("\\", "/").split("/") if part not in ("", ".")]
    return "/".join(parts).casefold()


def _tokens(command):
    """The paths a check command may name: each word, the right side of `--option=value`, the file of a `file::test`
    node id, quotes and `./` removed. A word that is not a path (`-q`, `.`) gives nothing a rule is built on."""
    out = []
    for word in str(command).split():
        word = word.strip("\"'")
        if word.startswith("-") and "=" in word:
            word = word.split("=", 1)[1].strip("\"'")
        word = _normal(word.split("::", 1)[0])
        if word and not word.startswith("-") and word != ".":
            out.append(word)
    return out


def is_protected(path, plan):
    """A path no worker changes without the person: the project's rules, instructions and skills (at any level, in any
    case), and what the checks run or read (the files and folders they name, and the scripts they start): a worker could
    otherwise make a check pass by changing it."""
    normal = _normal(path)
    protected = {name.casefold() for name in PROTECTED}
    if any(part in protected for part in normal.split("/")):
        return True
    named = [_normal(f) for f in plan.get("check_files", [])]
    for command in plan["checks"]:
        named += _tokens(command["command"])
    return any(normal == name or normal.startswith(name + "/") for name in named if name)


def _spent(node):
    usage = node.get("usage") or {}
    hours = (time.time() - usage["started"]) / 3600 if usage.get("started") else 0
    return budgets.exceeded("team", {"hours": hours, "steps": usage.get("steps", 0)}, node.get("limits") or {})


def _stop_workers(node, reason="stopped", only=None):
    """Stops the agents at work (`only`: these ones)."""
    for wid, worker in (node.get("workers") or {}).items():
        if only is not None and wid not in only:
            continue
        m = mission.find(worker["mission"]) if worker.get("mission") else None
        if m is None or m["etat"] == "terminee":
            continue
        event = mission.ALIVE["arrets"].get(m["id"])
        if event is not None:
            event.set()
        mission.modify(m["id"], etat="terminee", end_reason=reason, fin=int(time.time()), verifier=False)
        try:
            from . import followed_jobs

            if m.get("conv"):
                for job in followed_jobs.listing(m["conv"]):
                    followed_jobs.cancel(job["id"], m["conv"])  # only its own tree; a finished job is left as it is
        except Exception as error:  # noqa: BLE001 - a job that cannot be stopped must not keep the team from stopping
            _m.log_event(f"Équipe : tâche suivie non arrêtée ({error!r}).")


def _block_on_budget(node, spent):
    budgets.report("team", node["id"], spent)
    _stop_workers(node, "budget")
    _state(
        node,
        "blocked",
        _t(
            "Budget épuisé : {} ({} sur {}). Rien n'est fusionné ; relève le budget, relis ce qui est prêt ou jette."
        ).format(spent.budget.name, round(spent.used, 2), spent.limit),
    )


def _spec(node, wid):
    """What the plan asks of an agent, or what another agent asked of its helper."""
    return next(w for w in [*node["plan"]["workers"], *(node.get("helpers") or [])] if w["id"] == wid)


def _profile(node, wid):
    return agent_profiles.get(_spec(node, wid).get("profile"))


def _outside(node, wid):
    """Does this agent work with a program that asks a model online? It then needs no room on this machine."""
    profile = _profile(node, wid)
    return bool(profile["program"] and external_agents.provider_of(profile["program"], profile["model"]))


def _model_of(node, wid):
    """The model of an agent: the one its profile wants when this machine has it and can run it, else the team's."""
    usual, wanted = str(_m.settings().get("modele") or ""), _profile(node, wid)["model"]
    if _outside(node, wid):
        return wanted
    if not wanted or wanted == usual:
        return usual
    installed = _m.engine_state().get("installes") or []
    return wanted if wanted in installed and team_room.fits_here(wanted) else usual


def _place(node, wid, taken=()):
    """The paired machine for the worker, if the run was given any (`machines` budget): an operational one that holds the
    model in use and where no other agent of the team works (`taken`); else none (this machine)."""
    wanted = int((node.get("limits") or {}).get("machines") or 0)
    if wanted <= 0:
        return ""
    from . import machines

    model = str(_m.settings().get("modele") or "")
    usable = [e["id"] for e in machines.remote_models() if e.get("etat") == "operationnel" and model in e["modeles"]]
    usable = [machine for machine in usable[:wanted] if machine not in taken]
    index = list(node["workers"]).index(wid)
    return usable[index % len(usable)] if usable else ""


def _brief(node, wid):
    plan, worker, profile = node["plan"], _spec(node, wid), _profile(node, wid)
    earlier = sorted({p for w in node["workers"].values() for p in w.get("merged", [])})
    lines = [
        _t("Tu es l'agent « {} » d'une équipe. But de l'équipe : {}").format(worker["id"], plan["goal"]),
        "",
        _t("TON RÔLE ({}) : {}").format(profile["name"], profile["instructions"]),
        _t("TA PART : {}").format(worker["brief"]),
        _t("Tu peux changer seulement : {}.").format(", ".join(worker["write_set"]))
        if worker["write_set"]
        else _t("Tu ne changes aucun fichier : ton bilan est ton résultat, il doit se suffire à lui-même."),
    ]
    if profile["criteria"]:
        lines.append(_t("Ton travail est bon quand : {}").format(" ".join(profile["criteria"].split("\n"))))
    if worker["read_first"]:
        lines.append(_t("Lis d'abord : {}.").format(", ".join(worker["read_first"])))
    names = [c["name"] for c in _assigned(node, wid)]
    if names:
        lines.append(_t("Contrôles que ton travail doit passer : {}.").format(", ".join(names)))
    if earlier:
        lines.append(_t("Déjà fait par les agents précédents (fichiers) : {}.").format(", ".join(earlier[:40])))
    for other in worker["depends_on"]:
        report = (node["workers"].get(other) or {}).get("report")
        if report:
            lines.append(_t("Bilan de l'agent « {} » : {}").format(other, report[:2000]))
    info = node["workers"][wid]
    if info.get("error") or info.get("hint"):
        lines.append(_t("Ta tentative précédente a échoué : {} {}").format(info.get("error", ""), info.get("hint", "")))
    if profile["program"]:
        lines.append(
            _t("Travaille seulement dans ce dossier, qui est une copie du projet, sans rien valider dans git.")
        )
    elif team_helpers.allowed(node, wid):
        lines.append(
            _t(
                "Si ta part se découpe en morceaux indépendants, tu peux en confier {} au plus à d'autres agents (outil confier), sinon fais-la toi-même."
            ).format(node["limits"]["helpers"])
        )
    else:
        lines.append(_t("Tu ne peux ni déléguer ni demander d'autres agents."))
    return "\n".join(lines)


def _assigned(node, wid):
    """The checks an agent must pass: those the plan gives it, all of them when it gives none. An agent that only reports
    answers for no check it was not given: what fails there is the work of the others."""
    checks, own = node["plan"]["checks"], _spec(node, wid)["checks"]
    if not own and (team_helpers.parent_of(node, wid) or not agent_profiles.writes(_profile(node, wid))):
        return []
    return [c for c in checks if not own or c["name"] in own]


def _tools(node, wid):
    """The tools of an agent: those of a worker, less the groups its profile does not have."""
    without = [_OF_GROUP[group] for group in _OF_GROUP if group not in _profile(node, wid)["tools"]]
    offered = WORKER_TOOLS.difference(*without) if without else set(WORKER_TOOLS)
    return offered | {"confier"} if team_helpers.allowed(node, wid) else offered


def _program(profile, worker):
    """What the mission of an agent keeps when a program of another maker does its work (`external_agents.turn`)."""
    if not profile["program"]:
        return {}
    program = {"id": profile["program"], "model": profile["model"], "budget": profile["budget"]}
    return {"programme": program, "fichiers": [*worker["write_set"], *worker["read_first"]]}


def _launch(node, wid, machine=None):
    """Opens the worker's workspace from the integration workspace (a helper's, from the one of the agent it helps) and
    starts its mission, on `machine` ("" for this one; None: chosen here)."""
    info = node["workers"][wid]
    if info.get("workspace"):  # a second attempt starts from the current state of `I`, not from the failed one
        try:
            ephemeral.destroy(info["workspace"])
        except ephemeral.EphemeralError:
            pass
    parent = team_helpers.parent_of(node, wid)
    source = ephemeral.read(node["workers"][parent]["workspace"] if parent else node["integration"])
    try:
        workspace = ephemeral.open_workspace(source["work"], f"team {node['id']} {wid}")
    except ephemeral.EphemeralError as error:
        _state(node, "blocked", str(error))
        return False
    worker, assigned, profile = _spec(node, wid), _assigned(node, wid), _profile(node, wid)
    model = _model_of(node, wid)
    used = (time.time() - node["usage"]["started"]) / 3600
    hours = max(1, int(node["limits"]["hours"] - used + 0.999))
    if profile["program"]:
        machine = ""  # it runs here, whoever answers it
    machine = _place(node, wid) if machine is None else machine
    brief = _brief(node, wid)
    extra = {
        "equipe": node["id"],
        "espace": workspace["id"],
        "machine": machine,
        "dossier": workspace["work"],
        "controles": [dict(c, approved=True) for c in assigned],
        "criteres": "\n".join(worker["checks"]),
        "outils": sorted(_tools(node, wid)),
        "agent": wid,
        "modele": "" if machine else model,
        "tours_max": profile["steps"],
        "tentatives": 0,
        "tentatives_max": MAX_ATTEMPTS,
        "parent": _row(node),
        **_program(profile, worker),
    }
    try:
        task_tree.start(info["node"])  # first: a node that cannot start leaves no mission running
        created = mission.create(worker["title"], brief, node["project"], hours, True, extra=extra)
    except Exception:  # the team was stopped while the project was being copied: nobody else knows of that copy
        _forget_workspace(workspace["id"], wid)
        raise
    try:
        _worker(
            node,
            wid,
            mission=created["id"],
            workspace=workspace["id"],
            machine=machine,
            model=model,
            pending_merge=None,
            paused=False,
            accepted=False,
            to_review=None,
        )
    except BaseException:
        mission.modify(created["id"], etat="terminee", end_reason="stopped", fin=int(time.time()), verifier=False)
        raise
    _note(node, "worker_started", worker=wid, mission=created["id"], workspace=workspace["id"], machine=machine)
    wished = profile["model"]
    if wished and not machine and model != wished and not profile["program"]:
        _notice(
            node,
            _t(
                "L'agent « {} » travaille avec « {} » : « {} » n'est pas installé ou ne tient pas sur cette machine."
            ).format(worker["title"], model, wished),
        )
    return True


def _worker(node, wid, **fields):
    """Changes what the run holds of one agent, on what is written now (another agent may have moved meanwhile)."""
    with LOCK:
        fresh = _find(_row(node))
        return _patch(fresh, workers=dict(fresh["workers"], **{wid: dict(fresh["workers"][wid], **fields)}))


def _notice(node, text):
    with LOCK:
        fresh = _find(_row(node))
        if text not in (fresh.get("notices") or []):
            _patch(fresh, notices=[*(fresh.get("notices") or []), text][-10:])


def _worker_failed(node, wid, error):
    info = node["workers"][wid]
    row = task_tree.fail(info["node"], error)
    _worker(node, wid, error=error[:500], mission="", pending_merge=None, to_review=None)
    _note(node, "worker_failed", worker=wid, error=error[:500], will_retry=row["state"] == "retrying")
    if row["state"] != "retrying" and not team_helpers.parent_of(
        node, wid
    ):  # an agent hears itself that its helper failed
        _state(
            node,
            "blocked",
            _t("L'agent « {} » a échoué après {} essais : {} Réessaie avec une piste, retire-le ou jette.").format(
                wid, MAX_ATTEMPTS, error[:300]
            ),
        )


def _results(checks, root):
    results = recipes.run_checks(checks, root, ALIVE["stop"])
    return [{k: r[k] for k in ("name", "ok", "exit", "seconds", "reason", "tail")} for r in results]


def _judge_in_integration(node, who):
    """Every check of the plan in `I`. Returns True when they pass; otherwise blocks the team and names `who`."""
    integration = ephemeral.read(node["integration"])
    results = _results(node["plan"]["checks"], integration["work"])
    failed = next((r for r in results if not r["ok"]), None)
    _patch(node, check_results=results)
    _note(
        node,
        "check",
        worker=who,
        passed=failed is None,
        checks=[{k: r[k] for k in ("name", "ok", "reason")} for r in results],
    )
    if failed is None:
        return True
    _state(
        node,
        "blocked",
        _t(
            "Le contrôle « {} » échoue après la fusion de l'agent « {} » ({}). Rien n'est accepté. Fin de sa sortie :\n{}"
        ).format(failed["name"], who, recipes.how(failed), failed["tail"][-800:]),
    )
    return False


def _worker_done(node, wid, m):
    info, plan = node["workers"][wid], node["plan"]
    reason = mission.end_reason(m)
    if reason != "done":
        _worker_failed(node, wid, _t("sa mission s'est terminée ainsi : {}.").format(reason))
        return
    report = str(m.get("bilan") or "")[:4000]
    if not agent_profiles.writes(_profile(node, wid)):
        if not report.strip():
            _worker_failed(node, wid, _t("il n'a rendu aucun bilan."))
            return
        _worker(node, wid, report=report, error="", to_review=None)
        task_tree.complete(info["node"], _t("Bilan rendu."))
        _note(node, "worker_reported", worker=wid)
        _forget_workspace(info["workspace"], wid)
        return
    changes = ephemeral.diff(info["workspace"])
    touched = changes["added"] + changes["changed"] + changes["deleted"]
    worker = _spec(node, wid)
    before = info.get("pending_merge") or {"allowed": [], "held": {}}  # a merge a restart cut short (ADR 0028)
    if not touched and not before["allowed"]:
        _worker_failed(node, wid, _t("il n'a changé aucun fichier."))
        return
    held = {p: "protected" if is_protected(p, plan) else "out_of_scope" for p in touched}
    held = {p: why for p, why in held.items() if why == "protected" or not _in_scope(p, worker["write_set"])}
    held = dict(before["held"], **held)
    allowed = sorted({p for p in touched if p not in held} | set(before["allowed"]))
    if node.get("review") and not info.get("accepted") and not team_helpers.parent_of(node, wid):
        _worker(node, wid, report=report, to_review={"files": allowed, "held": sorted(held)})
        _note(node, "worker_to_review", worker=wid, files=len(allowed))
        return
    # written before the merge: after a restart the files already merged no longer show as changes of the workspace
    _worker(node, wid, pending_merge={"allowed": allowed, "held": held}, report=report, to_review=None)
    with LOCK:
        merged = ephemeral.merge(info["workspace"], allowed)
    done_before = [p for p in merged["refused"] if p in before["allowed"]]
    merged = dict(
        merged,
        applied=sorted(set(merged["applied"]) | set(done_before)),
        refused=[p for p in merged["refused"] if p not in done_before],
    )
    conflicts = merged["conflicts"]
    if conflicts and task_tree.find(info["node"])["attempts"] < MAX_ATTEMPTS:
        _worker_failed(
            node, wid, _t("conflit avec ce qu'un agent précédent a fusionné : {}.").format(", ".join(conflicts[:5]))
        )
        return
    held.update(dict.fromkeys(conflicts, "conflict"))
    log = {"worker": wid, "applied": merged["applied"], "held": held, "refused": merged["refused"]}
    fresh = _worker(node, wid, merged=merged["applied"], held=sorted(held), held_why=held, error="")
    _patch(fresh, merge_log=[*fresh["merge_log"], log])
    _note(node, "worker_merged", worker=wid, applied=len(merged["applied"]), held=len(held))
    # what a helper did is in the copy of the agent it helps, which answers for it: the checks run on that agent's work
    if not team_helpers.parent_of(node, wid) and not _judge_in_integration(_find(_row(node)), wid):
        return
    task_tree.complete(info["node"], _t("{} fichier(s) fusionné(s).").format(len(merged["applied"])))
    _worker(node, wid, pending_merge=None)  # done: what a restart would need to finish the merge is no longer needed
    if not held:
        _forget_workspace(info["workspace"], wid)


def _forget_workspace(workspace, wid):
    try:
        ephemeral.destroy(workspace)
    except ephemeral.EphemeralError as error:
        _m.log_event(f"Équipe : espace de {wid} non retiré ({error}).")


class _Turn:
    """One step of an agent on a thread of its own, when several agents work together."""

    def __init__(self, m):
        self.moved, self.error = None, None
        self.thread = threading.Thread(target=self._run, args=(m,), daemon=True, name="team-agent")
        self.thread.start()

    def _run(self, m):
        try:
            self.moved = mission.advance(m)
        except Exception as error:  # noqa: BLE001 - the loop reads it and blocks the team with its reason
            self.moved, self.error = False, error
        scheduler.wake("team")  # its place is free: the loop reads the result without waiting for its next look


def _counted(node, wid):
    """One step more for the run and for the agent."""
    with LOCK:
        fresh = _find(_row(node))
        _patch(fresh, usage=dict(fresh["usage"], steps=fresh["usage"]["steps"] + 1))
        _worker(fresh, wid, steps=fresh["workers"][wid]["steps"] + 1)


def _together(node):
    return max(1, int((node.get("limits") or {}).get("agents") or 1))


def _work_phase(node):
    """One step of the work: what ended is finished first (one agent at a time), then the agents at work move, then
    another one starts if there is room for it."""
    nodes = {w: task_tree.find(i["node"]) for w, i in node["workers"].items()}
    working, waiting, moving, held = [], [], False, []
    for wid in (w for w, n in nodes.items() if n["state"] == "running"):
        info = node["workers"][wid]
        turn = ALIVE["turns"].get(info["mission"])
        if turn is not None:
            if turn.thread.is_alive():
                moving = True
                working.append((wid, None))
                continue
            del ALIVE["turns"][info["mission"]]
            if turn.error is not None:
                raise turn.error  # as when one agent works alone: `step` blocks the team and says why
            if turn.moved is True:
                _counted(node, wid)
                node = _find(_row(node))
                info = node["workers"][wid]
        m = mission.find(info["mission"])
        if m is None:
            _worker_failed(node, wid, _t("sa mission n'existe plus."))
            return True
        if m["etat"] == "terminee":
            if info.get("to_review") and not info.get("accepted"):
                waiting.append(wid)
                continue
            _worker_done(node, wid, m)
            return True
        if m.get("confie") and m["etat"] == "pause":
            if team_helpers.follow(node, wid, m, nodes):
                return True
            continue  # it waits for its helpers and uses nothing meanwhile
        if m["etat"] == "pause" and info.get("paused"):
            held.append(wid)
            continue
        if m["etat"] in ("bloquee", "pause"):
            _state(
                node,
                "blocked",
                m.get("question") or m.get("message") or _t("L'agent « {} » attend ta réponse.").format(wid),
            )
            return False
        working.append((wid, m))
    ended = {n["state"] for w, n in nodes.items() if not team_helpers.parent_of(node, w)}
    if "completed" in ended and ended <= {"completed", "cancelled"}:  # one the person removed is not waited for
        _patch(node, phase="judging")
        return True
    spent = _spent(node)
    if spent is not None:
        _block_on_budget(node, spent)
        return True
    if len(working) < _together(node) and _start_one(node, nodes, [wid for wid, _ in working]):
        return True
    if not working:
        return _nobody_works(node, waiting, held)
    if _together(node) == 1 and not moving:
        wid, m = working[0]
        moved = mission.advance(m)
        if moved is True:
            _counted(node, wid)
        return moved is not False
    started = False
    for wid, m in working[: _together(node)]:
        if m is not None:
            ALIVE["turns"][node["workers"][wid]["mission"]] = _Turn(m)
            started = True
    if started:
        ALIVE["stop"].wait(0.05)  # a turn that cannot start says so at once: the loop then waits its usual time
    return started and any(turn.thread.is_alive() or turn.moved for turn in ALIVE["turns"].values())


def _start_one(node, nodes, working):
    """Starts one more agent if one is ready and there is room for it; True when it did (or blocked the team trying)."""
    free = {task_tree.row_id(n) for n in task_tree.runnable()}
    ready = [w for w in node["workers"] if task_tree.row_id(nodes[w]) in free or nodes[w]["state"] == "retrying"]
    ready = [w for w in ready if team_helpers.can_start(node, w)]
    if not ready:
        return False
    outside = next((w for w in ready if _outside(node, w)), None)
    if working and outside:
        return _launch(node, outside, "") is not None
    working = [w for w in working if not _outside(node, w)]
    if not working:
        _hold(node)
        last = str(_m.settings().get("modele") or "")
        return _launch(node, team_room.pick(ready, [], lambda w: _model_of(node, w), last)) is not None
    machines = [node["workers"][w]["machine"] for w in working]
    machine = _place(node, ready[0], [name for name in machines if name])
    if machine:
        return _launch(node, ready[0], machine) is not None
    here = [w for w, name in zip(working, machines, strict=True) if not name]
    if here:
        room = team_room.room(_together(node), node["workers"][here[0]].get("model") or "")
        busy = "" if len(here) < room["agents"] else room["text"]
        busy = busy or team_room.busy()
        if busy:
            _wait_for_room(node, busy)
            return False
    wid = team_room.pick(ready, here, lambda w: node["workers"][w].get("model") if w in here else _model_of(node, w))
    if wid is None:
        _wait_for_room(
            node, _t("L'agent suivant veut un autre modèle : il attend, deux modèles ne sont jamais chargés ensemble.")
        )
        return False
    return _launch(node, wid, "") is not None


def _wait_for_room(node, text):
    """Says once why the agents that could start wait; not a problem, so not a notice."""
    if node.get("waiting_for_room") != text:
        _patch(node, waiting_for_room=text)


def _hold(node):
    """The engine is told how many conversations it will hold, before the first of them loads the model."""
    hold = getattr(_m.current_engine(_m.settings()), "hold", None)
    agents = team_room.room(_together(node))["agents"] if _together(node) > 1 else 1
    _patch(node, waiting_for_room="")
    # the seats of the page and of the missions stay theirs
    turn_runner.EXTRA["team"] = min(_together(node), agents + int(node["limits"].get("machines") or 0)) - 1
    if hold is not None and (agents > 1 or ALIVE["held"]):
        hold(agents)
        ALIVE["held"] = agents > 1


def _let_go():
    """No team works any more: the engine and the seats are as before it."""
    turn_runner.EXTRA["team"] = 0
    if ALIVE["held"]:
        ALIVE["held"] = False
        hold = getattr(_m.current_engine(_m.settings()), "hold", None)
        if hold is not None:
            hold(1)


def _nobody_works(node, waiting, held):
    """No agent works and none can start: the team waits for the person, or says that it is stuck."""
    if waiting:
        names = ", ".join(_spec(node, w)["title"] for w in waiting)
        _state(node, "waiting_approval", _t("À relire avant de continuer : {}.").format(names))
    elif held:
        names = ", ".join(_spec(node, w)["title"] for w in held)
        _state(node, "paused", _t("En pause : {}.").format(names))
    else:
        _state(node, "blocked", _t("Aucun agent ne peut avancer : relis l'état de chacun."))
    return True


def _judge_phase(node):
    if not _judge_in_integration(node, "-"):
        return True
    fresh = _find(_row(node))
    integration = ephemeral.read(fresh["integration"])
    changes = ephemeral.diff(fresh["integration"])
    held = {w: i["held_why"] for w, i in fresh["workers"].items() if i.get("held")}
    _patch(
        fresh,
        phase="waiting_merge",
        result={"diff": changes, "held": held, "integration": integration["work"]},
        question=_t(
            "Relis le résultat, puis fusionne-le dans ton projet, en entier ou fichier par fichier, ou jette-le."
        ),
    )
    _state(fresh, "waiting_approval", _t("Le résultat attend ta fusion."))
    _note(fresh, "judged", files=len(changes["added"] + changes["changed"] + changes["deleted"]))
    return True


def _step_one(node):
    phase = node.get("phase")
    if phase == "planning":
        _plan_phase(node)
        return True
    if phase == "working":
        return _work_phase(node)
    if phase == "judging":
        return _judge_phase(node)
    return False


def step():
    """Moves a running team forward by one step. Returns True if something happened."""
    if not any(n.get("phase") == "working" and n["state"] not in FINISHED for n in _teams()):
        _let_go()
    if not enabled():
        return False
    for node in _teams():
        if node["state"] != "running":
            continue
        try:
            if _step_one(node):
                return True
        except Exception as error:  # noqa: BLE001 - a failure blocks the team with its reason, the loop goes on
            _m.log_event(f"Équipe {node['id']} : {error!r}")
            try:
                _state(_find(_row(node)), "blocked", _t("Erreur : {}").format(str(error)[:300]))
            except (TeamError, task_tree.TreeError):
                pass
            return True
    return False


# --- The person's decisions
def _workspaces(node):
    ids = [i["workspace"] for i in (node.get("workers") or {}).values() if i.get("workspace")]
    return ids + ([node["integration"]] if node.get("integration") else [])


@_serialised
def stop(ident):
    """Stop: every worker is stopped, its followed jobs cancelled, nothing is merged; the workspaces stay until `discard`."""
    node = _find(ident)
    if node["state"] in FINISHED:
        raise TeamError("wrong_phase", _t("Cette équipe a fini."))
    planner = ALIVE["planners"].get(node["id"])
    if planner is not None:
        planner.set()
    _stop_workers(node, "stopped")
    task_tree.cancel(_row(node), _t("Arrêtée par toi."))
    _note(node, "stopped")
    return view(_row(node))


def _until_quiet(node):
    """Waits for the turns that were told to stop: a program still at work writes in the copy that is about to go. Without
    the lock of the team, which a turn may need to end."""
    asked = {i["mission"] for i in (node.get("workers") or {}).values() if i.get("mission")}
    end = time.monotonic() + QUIET_S
    while asked & set(mission.ALIVE["arrets"]) and time.monotonic() < end:
        time.sleep(0.05)


def discard(ident):
    """Throws the run away: stops it if needed and removes its workspaces. The original was never written."""
    node = _find(ident)
    if node["state"] not in FINISHED:
        stop(ident)
    _until_quiet(node)
    return _throw_away(ident)


@_serialised
def _throw_away(ident):
    node = _find(ident)
    for workspace in _workspaces(node):
        try:
            ephemeral.destroy(workspace)
        except ephemeral.EphemeralError:
            pass
    _note(node, "discarded")
    return view(_row(node))


def _waiting_missions(node):
    """The missions of the workers that wait for the person's reply: not the one that waits for its helpers, nor the one
    the person paused."""
    found = [(mission.find(i["mission"]), i) for i in node["workers"].values() if i.get("mission")]
    return [
        m
        for m, info in found
        if m is not None
        and (m["etat"] == "bloquee" or (m["etat"] == "pause" and not m.get("confie") and not info.get("paused")))
    ]


def _asks(node):
    """A worker asks the person a question (its text is the run's reason). A run blocked by its budget, a failed worker
    or a failed check asks none: the page then offers no answer box."""
    return node.get("state") == "blocked" and bool(_waiting_missions(node))


@_serialised
def answer(ident, text):
    """The answer to the question of a blocked worker: the mission goes on and the team runs again."""
    node = _find(ident)
    text = " ".join(str(text or "").split())[:2000]
    if node["state"] != "blocked" or not text:
        raise TeamError("wrong_phase", _t("Aucune question n'attend de réponse."))
    for m in _waiting_missions(node):
        mission.action("repondre", {"id": m["id"], "texte": text})
    _state(node, "running")
    return view(_row(node))


@_serialised
def retry(ident, worker, hint=""):
    """A worker that failed gets new attempts, with the person's hint in its brief."""
    node = _find(ident)
    info = (node.get("workers") or {}).get(str(worker))
    if info is None:
        raise TeamError("not_found", _t("Cet agent n'existe pas."))
    row = task_tree.find(info["node"])
    if row["state"] == "running" and info.get("to_review"):
        row = task_tree.fail(info["node"], _t("Travail renvoyé par toi."))  # read by the person, and sent back
    task_tree.update(info["node"], budget={"attempts": int(row.get("attempts") or 0) + MAX_ATTEMPTS})
    if row["state"] != "retrying":
        task_tree.transition(info["node"], "pending")
    hint = " ".join(str(hint or "").split())[:500]
    # a check that failed at the final judgement is a failure of the parts together: the team goes back to work, and
    # the worker the person named does its part again (its workspace opens on what the integration workspace holds)
    again = {"phase": "working"} if node.get("phase") == "judging" else {}
    _worker(node, str(worker), hint=hint, mission="", pending_merge=None, to_review=None, paused=False)
    if again:
        _patch(node, **again)
    _state(_find(_row(node)), "running")
    _note(node, "worker_retry", worker=str(worker))
    return view(_row(node))


@_serialised
def drop(ident, worker):
    """The person removes a worker: it stops with its helpers, its node is cancelled, what waits for it is blocked. The team
    goes on without it, unless another agent asks something."""
    node = _find(ident)
    info = (node.get("workers") or {}).get(str(worker))
    if info is None:
        raise TeamError("not_found", _t("Cet agent n'existe pas."))
    gone = {str(worker)}
    while more := {h["id"] for h in node.get("helpers") or [] if h["helps"] in gone} - gone:
        gone |= more
    _stop_workers(node, "dropped", gone)
    task_tree.cancel(info["node"], _t("Retiré par toi."))
    _note(node, "worker_dropped", worker=str(worker))
    fresh = _find(_row(node))
    if fresh["state"] == "blocked" and fresh.get("phase") == "working" and enabled() and not _asks(fresh):
        _state(fresh, "running")
    return view(_row(node))


@_serialised
def accept(ident, worker):
    """The person read the work of an agent: it joins the result."""
    node = _find(ident)
    info = (node.get("workers") or {}).get(str(worker))
    if info is None:
        raise TeamError("not_found", _t("Cet agent n'existe pas."))
    if not info.get("to_review") or node["state"] in FINISHED:
        raise TeamError("wrong_phase", _t("Le travail de cet agent n'attend pas ta relecture."))
    _worker(node, str(worker), accepted=True)
    _note(node, "worker_accepted", worker=str(worker))
    if node["state"] == "waiting_approval":
        _state(_find(_row(node)), "running")
    return view(_row(node))


def _pause_mission(node, wid, on):
    """Pauses the mission of an agent, or lets it go on; True when something changed."""
    m = mission.find(node["workers"][wid].get("mission") or "")
    if m is None or m.get("confie"):
        return False  # it waits for its helpers: they are the ones to pause
    if on and m["etat"] == "en_cours":
        mission.action("pause", {"id": m["id"]})
    elif not on and m["etat"] == "pause" and node["workers"][wid].get("paused"):
        mission.action("reprendre", {"id": m["id"]})
    else:
        return False
    _worker(node, wid, paused=on)
    return True


@_serialised
def pause(ident, worker=None):
    """Pauses one agent (the others go on) or, without `worker`, the whole team. The answer being written stops, nothing is
    lost: the agent goes on from there."""
    node = _find(ident)
    if node.get("phase") != "working" or node["state"] in FINISHED:
        raise TeamError("wrong_phase", _t("Il n'y a rien à mettre en pause."))
    if worker is not None:
        if str(worker) not in node["workers"]:
            raise TeamError("not_found", _t("Cet agent n'existe pas."))
        if not _pause_mission(node, str(worker), True):
            raise TeamError("wrong_phase", _t("Cet agent ne travaille pas."))
        _note(node, "worker_paused", worker=str(worker))
        return view(_row(node))
    if node["state"] == "paused" and node.get("on_hold"):
        raise TeamError("wrong_phase", _t("Il n'y a rien à mettre en pause."))
    _patch(node, on_hold=[wid for wid in node["workers"] if _pause_mission(node, wid, True)] or ["-"])
    _state(_find(_row(node)), "paused", _t("En pause : tu l'as demandé."))
    _note(node, "paused")
    return view(_row(node))


@_serialised
def resume(ident, worker=None):
    """One agent, or the whole team, goes on from where it was paused."""
    _need_enabled()
    node = _find(ident)
    if worker is not None:
        if str(worker) not in (node.get("workers") or {}):
            raise TeamError("not_found", _t("Cet agent n'existe pas."))
        if not _pause_mission(node, str(worker), False):
            raise TeamError("wrong_phase", _t("Cet agent n'est pas en pause."))
        _note(node, "worker_resumed", worker=str(worker))
    else:
        if node["state"] != "paused":
            raise TeamError("wrong_phase", _t("Cette équipe n'est pas en pause."))
        # an agent the person had paused on its own stays so, unless nothing else would move
        asked = [wid for wid in node.get("on_hold") or [] if wid in node["workers"]] or list(node["workers"])
        for wid in asked:
            _pause_mission(node, wid, False)
        _note(node, "resumed")
    if node["state"] == "paused" and (worker is None or not node.get("on_hold")):
        _patch(node, on_hold=None)
        _state(_find(_row(node)), "running")
    ensure_loop()
    return view(_row(node))


@_serialised
def set_limits(ident, hours=None, steps=None, agents=None, helpers=None):
    """Raise (or lower) the budget of a run, then it goes on."""
    node = _find(ident)
    limits = dict(node["limits"])
    asked = {"hours": hours, "steps": steps, "agents": agents, "helpers": helpers}
    asked = {name: value if value is not None else limits.get(name) for name, value in asked.items()}
    limits.update(_limits(asked["hours"], asked["steps"], limits["machines"], asked["agents"], asked["helpers"]))
    _patch(node, limits=limits)
    _note(node, "limits_changed", limits=limits)
    if node["state"] == "blocked" and node.get("phase") == "working":
        _state(_find(_row(node)), "running")
    return view(_row(node))


@_serialised
def merge(ident, files=None, worker=None):
    """The person merges the result into the original, all or chosen files (`files`), or, with `worker`, the files a worker's
    workspace held back into the integration workspace. Only here is the original written (`ephemeral.merge` takes the
    lock, snapshots what it overwrites and can be run again after a crash)."""
    _need_enabled()
    node = _find(ident)
    if node.get("phase") not in ("waiting_merge", "merging"):
        raise TeamError("wrong_phase", _t("Le résultat n'est pas prêt à être fusionné."))
    if worker is not None:
        info = (node.get("workers") or {}).get(str(worker))
        if info is None or not info.get("workspace"):
            raise TeamError("not_found", _t("Cet agent n'a pas d'espace."))
        try:
            return {"merged": ephemeral.merge(info["workspace"], files), "view": _refresh_result(node)}
        except ephemeral.EphemeralError as error:
            raise TeamError(getattr(error, "code", "refused"), str(error)) from None
    original = Path(node["original"]).resolve()
    if any(Path(r).resolve() == original for r in _m.TURNS_ROOT.values()):
        raise TeamError("busy", _t("Une conversation travaille dans ce dossier : attends la fin de sa réponse."))
    _patch(node, phase="merging")
    try:
        report = ephemeral.merge(node["integration"], files)
    except ephemeral.EphemeralError as error:
        _patch(node, phase="waiting_merge")
        raise TeamError(getattr(error, "code", "refused"), str(error)) from None
    remaining = ephemeral.diff(node["integration"])
    left = remaining["added"] + remaining["changed"] + remaining["deleted"]
    _note(node, "merged", applied=len(report["applied"]), conflicts=report["conflicts"], left=len(left))
    # what reached the project: throwing the rest away afterwards does not undo it, and the page says so
    _patch(node, project_merged=int(node.get("project_merged") or 0) + len(report["applied"]))
    if not left:
        _finish(_find(_row(node)))
    else:
        _patch(node, phase="waiting_merge")
        _refresh_result(_find(_row(node)))
    return {"merged": report, "view": view(_row(node))}


def _refresh_result(node):
    changes = ephemeral.diff(node["integration"])
    _patch(node, result=dict(node.get("result") or {}, diff=changes))
    return view(_row(node))


def _finish(node):
    """The result is in the original: the integration workspace and the workers' go, except a worker's that still holds files
    the person has not taken (they stay, listed with the other workspaces, until the person discards them)."""
    kept = {i["workspace"] for i in (node.get("workers") or {}).values() if i.get("held") and i.get("workspace")}
    for workspace in _workspaces(node):
        if workspace in kept:
            continue
        try:
            ephemeral.destroy(workspace)
        except ephemeral.EphemeralError as error:
            _m.log_event(f"Équipe : espace non retiré ({error}).")
    _patch(node, phase="done", question="")
    task_tree.complete(_row(node), _t("Fusionnée dans le projet."))
    _note(node, "completed")


# --- What the person sees
def view(ident):
    node = _find(ident)
    usage = node.get("usage") or {}
    plan = node.get("plan") or node.get("plan_proposed") or {}
    workers = []
    for worker in [*(plan.get("workers") or []), *(node.get("helpers") or [])]:
        info = (node.get("workers") or {}).get(worker["id"], {})
        row = task_tree.find(info["node"]) if info.get("node") else None
        m = mission.find(info["mission"]) if info.get("mission") else None
        workers.append(
            {
                "id": worker["id"],
                "title": worker["title"],
                "brief": worker["brief"],
                "write_set": worker["write_set"],
                "depends_on": worker["depends_on"],
                "state": row["state"] if row else "pending",
                "attempts": int(row.get("attempts") or 0) if row else 0,
                "mission": info.get("mission", ""),
                "workspace": info.get("workspace", ""),
                "machine": info.get("machine", ""),
                "steps": info.get("steps", 0),
                "merged": info.get("merged", []),
                "held": info.get("held_why", {}),
                "error": info.get("error", ""),
                "profile": agent_profiles.get(worker.get("profile"))["id"],
                "profile_name": agent_profiles.get(worker.get("profile"))["name"],
                "model": info.get("model", ""),
                "program": agent_profiles.get(worker.get("profile"))["program"],
                "spent": float(m.get("depense") or 0) if m else 0,
                "helps": worker.get("helps", ""),
                "paused": bool(info.get("paused")),
                "waits_for_helpers": bool(m and m.get("confie")),
                "to_review": info.get("to_review") if not info.get("accepted") else None,
                "report": info.get("report", ""),
                "doing": m.get("message", "") if m else "",
                "log": list(m.get("journal") or []) if m else [],
                "conversation": m.get("conv", "") if m else "",
                **mission.figures(m),
            }
        )
    return {
        "id": _row(node),
        "title": node["title"],
        "goal": node["goal"],
        "state": node["state"],
        "reason": node.get("reason", ""),
        "phase": node.get("phase", ""),
        "question": node.get("question", ""),
        # a worker waits for the person's reply (the question is the reason): the page offers the answer box
        "asks": _asks(node),
        # something of the result already reached the project (a partial or interrupted merge, or all of it)
        "project_changed": bool(node.get("project_merged") or node.get("merge_interrupted"))
        or node.get("phase") == "done",
        "project": node.get("project", ""),
        "limits": node.get("limits", {}),
        "usage": {
            "steps": usage.get("steps", 0),
            "hours": round((time.time() - usage["started"]) / 3600, 3) if usage.get("started") else 0,
        },
        "plan": plan,
        "plan_hash": node.get("plan_hash", ""),
        "plan_card": node.get("plan_card", []),
        "workers": workers,
        "merge_log": node.get("merge_log", []),
        "checks": node.get("check_results", []),
        "result": node.get("result"),
        "notices": node.get("notices", []),
        "integration": node.get("integration", ""),
        "review": bool(node.get("review")),
        "on_hold": bool(node.get("on_hold")),
        "waiting_for_room": node.get("waiting_for_room", "") if node.get("phase") == "working" else "",
    }


def listing():
    return [view(_row(n)) for n in _teams()]


# --- The loop and the restart
def recover():
    """At start-up (after the missions and the task tree recovered): a worker whose node was paused by the restart goes on
    when its mission can (no call without a result); a merge into the original that was cut short is offered again, never
    finished alone. A team the switch was off for is paused with the reason."""
    if not task_tree.available():
        return 0
    n = 0
    for node in _teams():
        if node["state"] in FINISHED:
            continue
        try:
            n += _recover_one(node)
        except Exception as error:  # noqa: BLE001 - one damaged run never keeps Lutin from starting
            _m.log_event(f"Équipe {node['id']} : reprise impossible ({error!r}).")
    return n


def _recover_one(node):
    if node.get("phase") == "merging":
        # part of the result may be in the project already: the page no longer says it is untouched
        _patch(
            node,
            phase="waiting_merge",
            merge_interrupted=True,
            question=_t("La fusion a été interrompue : finis-la ou jette."),
        )
        _note(node, "recovered", merge_interrupted=True)
        return 1
    if node.get("on_hold"):
        return 0  # the person paused it: it goes on when the person says so
    if node["state"] in ("paused", "running") and node.get("phase") in ("planning", "working", "judging"):
        _state(node, "running")  # its agents with it; one that waits for the person keeps waiting
    _note(node, "recovered", resumed=True)
    return 1


def switch_changed(on):
    """The person turned the switch on or off while Lutin runs. Off: a running team is paused with the reason (its loop
    does nothing while the switch is off, so it must not look as if it worked); the workers' workspaces stay. On: the
    teams the switch had paused go on, as after a restart (`recover`), and the loop starts."""
    if on:
        recover()
        ensure_loop()
        return
    with LOCK:
        for node in _teams():
            if node["state"] == "running":
                _state(node, "paused", _t("Le mode équipe a été désactivé (Réglages) : l'équipe est en pause."))
                _note(node, "switched_off")


def ensure_loop():
    """Starts the team loop unless it runs. The loop does nothing while the switch is off or no team runs."""
    if ALIVE["fil"] and ALIVE["fil"].is_alive():
        return
    ALIVE["stop"].clear()
    ALIVE["fil"] = scheduler.join(
        "team",
        lambda: step(),
        PERIOD,
        ALIVE["stop"],
        lambda error: _m.log_event(f"Équipe : {error!r}"),
    )


def start_loop():
    """At start-up: recover, then run the loop when the switch is on."""
    if enabled():
        recover()
        ensure_loop()


def stop_loop():
    ALIVE["stop"].set()


from . import team_helpers  # noqa: E402  (it reads this module: imported once its names exist)

_context.register(__name__, ALIVE, initial=True, close=lambda: _context.stopping(stop_loop, ALIVE["fil"]))
