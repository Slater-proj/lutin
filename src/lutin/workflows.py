"""Workflows as dependencies of the task tree (V2 RUNTIME-019, ADR 0025): no engine of its own.

A workflow is a root node and its steps, written in the task tree (RUNTIME-007) with the dependencies the tree already
gates; this module only turns a short description into those nodes and applies the two things dependencies cannot say:

- a condition (`when`): a step that runs only if the result of an earlier step says so. When its dependencies are done and
  the condition is false, the step is skipped: it is completed with the result `skipped`, so what waits for it goes on;
- a checkpoint: a step nobody works on, that waits for the person. It enters `waiting_approval` once its dependencies are
  done; the person approves it (what waits for it goes on) or refuses it (what waits for it is blocked).

The rest is the tree's: a step waits for the steps it names (`after`), starts when they are completed, is blocked when one
failed, and the root is completed when every step is. A description is:

    {"title": "...", "mode": "sequential" | "parallel",
     "steps": [{"id", "title", "goal"?, "after"?: [ids], "when"?: {"step", "contains"? | "equals"?},
                "checkpoint"?: true, "fan_out"?: {"items": [text, ...]}, "budget"?}]}

`sequential` makes every step wait for the one before it (as well as for its `after`); `parallel` makes them independent
but for their `after`. A `fan_out` step becomes one copy per item (`{item}` in its goal is replaced), all after the step's
own `after`, and the step itself is the join that waits for every copy: later steps name it to fan in.

`advance()` applies conditions and checkpoints and completes the roots that are done; the task board calls it whenever a
worker asks for a card or a result is taken, so no loop of its own is needed.
"""

from __future__ import annotations

import re

from . import task_tree, tasks
from .i18n import t as _t

MAX_STEPS = 40
MAX_ITEMS = 20
MODES = ("sequential", "parallel")
STEP_ID = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}$")
STEP_FIELDS = {"id", "title", "goal", "after", "when", "checkpoint", "fan_out", "budget"}
WHEN_FIELDS = ("contains", "equals")
SKIPPED = "skipped"


class WorkflowError(ValueError):
    """A refusal said to the person (translated); `code` is for programs."""

    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def _refuse(message, code="invalid_workflow"):
    raise WorkflowError(code, message)


def _text(value, name, limit):
    if not isinstance(value, str) or len(value) > limit:
        _refuse(_t("« {} » est un texte de {} caractères au plus.").format(name, limit))
    return value.strip()


def _valid_when(when, seen):
    """A condition: the step it reads (written before) and exactly one of `contains` or `equals`, a text."""
    return (
        isinstance(when, dict)
        and when.get("step") in seen
        and len(set(when) - {"step"}) == 1
        and set(when) <= {"step", *WHEN_FIELDS}
        and isinstance(next(v for k, v in when.items() if k != "step"), str)
    )


def validate(spec):
    """The description as it will be built, or WorkflowError. Nothing is written."""
    if not isinstance(spec, dict) or set(spec) - {"title", "goal", "mode", "steps"}:
        _refuse(_t("Champs acceptés : {}.").format("title, goal, mode, steps"))
    mode = spec.get("mode", "sequential")
    if mode not in MODES:
        _refuse(_t("« mode » est « sequential » ou « parallel »."))
    steps = spec.get("steps")
    if not isinstance(steps, list) or not 1 <= len(steps) <= MAX_STEPS:
        _refuse(_t("Un workflow a de 1 à {} étapes.").format(MAX_STEPS))
    seen, clean = {}, []
    for step in steps:
        if not isinstance(step, dict) or set(step) - STEP_FIELDS:
            _refuse(_t("Champs acceptés d'une étape : {}.").format(", ".join(sorted(STEP_FIELDS))))
        ident = step.get("id")
        if not isinstance(ident, str) or not STEP_ID.match(ident) or ident in seen:
            _refuse(_t("Chaque étape a un identifiant unique (lettres minuscules, chiffres, - et _)."))
        after = step.get("after", [])
        if not isinstance(after, list) or any(a not in seen for a in after):
            _refuse(_t("L'étape « {} » n'attend que des étapes écrites avant elle.").format(ident))
        when = step.get("when")
        if when is not None and not _valid_when(when, seen):
            _refuse(
                _t("La condition de « {} » nomme une étape écrite avant elle et « contains » ou « equals ».").format(
                    ident
                )
            )
        fan = step.get("fan_out")
        if fan is not None and (
            not isinstance(fan, dict)
            or set(fan) != {"items"}
            or not isinstance(fan["items"], list)
            or not 1 <= len(fan["items"]) <= MAX_ITEMS
            or not all(isinstance(i, str) and i.strip() for i in fan["items"])
        ):
            _refuse(_t("« fan_out » est {} éléments de texte au plus, au moins un.").format(MAX_ITEMS))
        if step.get("checkpoint") and (fan or when):
            _refuse(_t("Un point de contrôle n'a ni condition ni éparpillement."))
        seen[ident] = True
        clean.append(
            {
                "id": ident,
                "title": _text(step.get("title", ""), "title", task_tree.MAX_TITLE) or ident,
                "goal": _text(step.get("goal", ""), "goal", task_tree.MAX_GOAL),
                "after": list(dict.fromkeys(after)),
                "when": dict(when) if when else None,
                "checkpoint": bool(step.get("checkpoint")),
                "items": [i.strip() for i in fan["items"]] if fan else None,
                "budget": step.get("budget"),
            }
        )
    title = _text(spec.get("title", ""), "title", task_tree.MAX_TITLE)
    if not title:
        _refuse(_t("Donne un titre au workflow."))
    return {
        "title": title,
        "goal": _text(spec.get("goal", ""), "goal", task_tree.MAX_GOAL),
        "mode": mode,
        "steps": clean,
    }


def create(spec):
    """Writes the workflow into the task tree and returns its view. All of it or none: a refused node removes what was
    written."""
    plan = validate(spec)
    made = []
    try:
        with task_tree.LOCK:
            root = task_tree.create(plan["title"], goal=plan["goal"], extra={"workflow_root": True})
            made.append(task_tree.row_id(root))
            row, previous = {}, []
            for step in plan["steps"]:
                after = [row[a] for a in step["after"]]
                if step["when"] and row[step["when"]["step"]] not in after:
                    after.append(row[step["when"]["step"]])
                if plan["mode"] == "sequential":
                    after += [p for p in previous if p not in after]
                tag = {"workflow": made[0], "step": step["id"]}
                if step["items"]:
                    copies = []
                    for number, item in enumerate(step["items"], 1):
                        node = task_tree.create(
                            "%s [%d]" % (step["title"], number),
                            goal=step["goal"].replace("{item}", item),
                            parent=made[0],
                            depends=after,
                            budget=step["budget"],
                            extra=dict(tag, copy=number, item=item),
                        )
                        made.append(task_tree.row_id(node))
                        copies.append(made[-1])
                    after = copies  # the step itself is the join
                node = task_tree.create(
                    step["title"] + (_t(" (regroupement)") if step["items"] else ""),
                    goal=step["goal"]
                    if not step["items"]
                    else _t("Regroupe les résultats de « {} ».").format(step["title"]),
                    parent=made[0],
                    depends=after,
                    budget=step["budget"],
                    extra=dict(tag, checkpoint=step["checkpoint"], when=step["when"], join=bool(step["items"])),
                )
                made.append(task_tree.row_id(node))
                row[step["id"]] = made[-1]
                previous = [made[-1]]
    except task_tree.TreeError:
        if made:
            task_tree.remove(made[0])  # the root takes what is below it
        raise
    advance()
    return view(made[0])


def _children(root):
    return [n for n in task_tree.read() if n.get("parent") == root]


def _result_of(nodes, ident):
    node = next((n for n in nodes if task_tree.row_id(n) == ident), None)
    return (node or {}).get("result", "")


def _holds(when, step_rows, nodes):
    result = _result_of(nodes, step_rows[when["step"]])
    if "equals" in when:
        return result.strip() == when["equals"].strip()
    return when["contains"] in result


def advance():
    """Applies conditions and checkpoints and completes the roots that are done. Returns what moved, as
    `[(row id, "skipped" | "checkpoint" | "completed")]`. Safe to call at any time."""
    moved = []
    with task_tree.LOCK:
        for _ in range(MAX_STEPS * 2):  # a skip frees what waits for it, which may skip in turn
            changed = False
            nodes = task_tree.read()
            foreign = {t["id"]: t["state"] for t in tasks.listing() if t["kind"] not in task_tree.NODE_KINDS}
            for node in nodes:
                if not node.get("workflow") or node["state"] != "pending" or task_tree.unmet(nodes, node, foreign):
                    continue
                row = task_tree.row_id(node)
                if node.get("when"):
                    step_rows = {
                        n["step"]: task_tree.row_id(n)
                        for n in nodes
                        if n.get("workflow") == node["workflow"] and "step" in n
                    }
                    if not _holds(node["when"], step_rows, nodes):
                        task_tree.patch(row, skipped=True)
                        task_tree.complete(row, SKIPPED)
                        moved.append((row, SKIPPED))
                        changed = True
                        continue
                if node.get("checkpoint"):
                    task_tree.transition(row, "running", counted=False)
                    task_tree.transition(
                        row, "waiting_approval", _t("Le point de contrôle attend ton accord."), counted=False
                    )
                    moved.append((row, "checkpoint"))
                    changed = True
            for root in [n for n in nodes if n.get("workflow_root") and n["state"] == "pending"]:
                steps = [c for c in nodes if c.get("parent") == task_tree.row_id(root)]
                if steps and all(c["state"] == "completed" for c in steps):
                    task_tree.complete(task_tree.row_id(root), _t("Toutes les étapes sont terminées."))
                    moved.append((task_tree.row_id(root), "completed"))
                    changed = True
            if not changed:
                break
    return moved


def _checkpoint(ident, root=None):
    node = task_tree.find(ident)
    if node is None or not node.get("checkpoint") or (root and node.get("workflow") != root):
        raise WorkflowError("not_found", _t("Ce point de contrôle n'existe pas."))
    if node["state"] != "waiting_approval":
        raise WorkflowError("not_ready", _t("Ce point de contrôle n'attend pas ton accord."))
    return node


def approve(ident, root=None):
    """The person passes a checkpoint (of the workflow `root`, when given): what waits for it goes on."""
    _checkpoint(ident, root)
    task_tree.complete(ident, _t("Accordé."))
    advance()
    return view(task_tree.find(ident)["workflow"])


def refuse(ident, reason="", root=None):
    """The person refuses a checkpoint: it is cancelled, and what waits for it is blocked (the tree says why)."""
    _checkpoint(ident, root)
    task_tree.cancel(ident, str(reason or _t("Refusé au point de contrôle."))[:500])
    return view(task_tree.find(ident)["workflow"])


def view(root):
    """A workflow as the person reads it: its state and its steps (state, what it waits for, skipped, checkpoint)."""
    nodes = task_tree.read()
    node = next((n for n in nodes if task_tree.row_id(n) == root and n.get("workflow_root")), None)
    if node is None:
        raise WorkflowError("not_found", _t("Ce workflow n'existe plus."))
    foreign = {t["id"]: t["state"] for t in tasks.listing() if t["kind"] not in task_tree.NODE_KINDS}
    steps = [
        {
            "id": task_tree.row_id(n),
            "step": n.get("step", ""),
            "title": n.get("title", ""),
            "state": n["state"],
            "reason": n.get("reason", ""),
            "after": list(n.get("depends") or []),
            "waiting_for": [dep for dep, _ in task_tree.unmet(nodes, n, foreign)],
            "checkpoint": bool(n.get("checkpoint")),
            "skipped": bool(n.get("skipped")),
            "copy": n.get("copy", 0),
            "when": n.get("when"),
            "result": n.get("result", ""),
        }
        for n in nodes
        if n.get("parent") == root
    ]
    states = {s["state"] for s in steps}
    if node["state"] == "completed":
        overall = "completed"
    elif any(s["checkpoint"] and s["state"] == "waiting_approval" for s in steps):
        overall = "waiting_checkpoint"
    elif states & {"failed", "cancelled", "blocked"}:
        overall = "blocked"
    elif states & {"running", "retrying"}:
        overall = "running"
    else:
        overall = "pending"
    return {
        "id": root,
        "title": node.get("title", ""),
        "goal": node.get("goal", ""),
        "state": overall,
        "progress": {
            "done": sum(1 for s in steps if s["state"] == "completed"),
            "skipped": sum(1 for s in steps if s["skipped"]),
            "total": len(steps),
        },
        "steps": steps,
    }


def listing():
    return [view(task_tree.row_id(n)) for n in task_tree.read() if n.get("workflow_root")]
