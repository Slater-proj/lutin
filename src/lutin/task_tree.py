"""The task tree (V2 RUNTIME-007, ADR 0025): one hierarchy of tasks, in the one `tasks` table, that any kind can join.

A node has an id, a title, a goal, acceptance criteria, a parent, dependencies, a budget, attempts, a result and a history.
Its state is one of the shared states of `tasks.STATES` (pending, planning, running, waiting_approval, waiting_dependency,
paused, retrying, completed, failed, blocked, cancelled), and every change goes through the transition table.

The tree holds three kinds of rows, `task` (this module), `goal` (RUNTIME-014, `goals`) and `team` (RUNTIME-016, `team`); a node's parent and dependencies
are ROW ids (`task-1a2b3c4d`, `goal-...`) and may also name a row of another kind: a task can wait for a mission, a
scheduled run or a background job to be completed (`mission-...`). Nothing here runs a node: a runner (a person, a goal,
a mission) takes `runnable()` and moves the state; this module keeps the rules:

- dependency gating: a node whose dependencies are not all completed waits (`waiting_dependency`) and cannot start;
  when they are completed it becomes `pending`; a dependency that failed, was cancelled or has gone blocks it (`blocked`,
  the reason names it). A dependency of the node on one of its ancestors, or a cycle, is refused;
- a parent is completed only when its children are completed or cancelled; cancelling a parent cancels what is left below;
- attempts and budget: `start` counts an attempt and refuses one past the budget (hours, attempts): the task then fails,
  it is never completed by a spent budget; a failed attempt leaves a task `retrying` while attempts remain;
- every change is an event of the task (`task_events`): state, attempt (with the error), budget, edit, recovered;
- restart: the rows are in the table; a task that was running when Lutin stopped is paused, with the reason (`recover`).

The rows exist after the data migration M-3 (the table); before it, every function refuses (`tasks_not_migrated`) and
nothing is written: a person's data is never changed here.
"""

from __future__ import annotations

import secrets
import threading
import time
from datetime import datetime

from . import budgets, secret_detector, tasks, turn_secrets
from .i18n import t as _t

NODE_KINDS = ("task", "goal", "team")
MAX_NODES = 500
MAX_CHILDREN = 50
MAX_DEPTH = 6
MAX_DEPENDS = 20
MAX_TITLE = 120
MAX_GOAL = 4000
MAX_CRITERIA = 2000
MAX_TEXT = 4000
ATTEMPTS_DEFAULT = 3
ATTEMPTS_MAX = 10
HOURS_MAX = 72
FINISHED = frozenset({"completed", "failed", "cancelled"})
# A node below one of these has no runner: the work above it is held back.
HOLDING = frozenset({"paused", "blocked", "failed", "cancelled"})
LOCK = threading.RLock()


class TreeError(ValueError):
    """A refused change. `code` says why: invalid, not_found, conflict, transition_refused, dependency_not_met,
    children_unfinished, tasks_not_migrated."""

    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def _now():
    return datetime.now().isoformat(timespec="seconds")


def available():
    """True when the table exists (migration M-3)."""
    return tasks.available()


def _need_table():
    if not available():
        raise TreeError(
            "tasks_not_migrated",
            _t("L'arbre des tâches attend la mise à jour des données (M-3) : rien n'a été changé."),
        )


def row_id(record):
    return tasks.task_id(record["kind"], record["id"])


# --- Storage: the records of both kinds, in memory for the length of one change
def _load():
    nodes = []
    for kind in NODE_KINDS:
        nodes.extend(
            dict(record, kind=kind)
            for record in tasks.records(kind) or []
            if isinstance(record, dict) and record.get("id")
        )
    return nodes


def _save(nodes):
    for kind in NODE_KINDS:
        tasks.save(kind, [n for n in nodes if n["kind"] == kind])


def read():
    """Every node, oldest first (the order of the table), as stored."""
    _need_table()
    with LOCK:
        return _load()


def _by_id(nodes):
    return {row_id(n): n for n in nodes}


def _node(nodes, ident):
    found = _by_id(nodes).get(str(ident or ""))
    if found is None:
        raise TreeError("not_found", _t("Cette tâche n'existe plus."))
    return found


def find(ident):
    """The node with this row id, or None."""
    return _by_id(read()).get(str(ident or ""))


def children_of(nodes, ident):
    return [n for n in nodes if n.get("parent") == ident]


def _ancestors(nodes, node):
    """The row ids above a node, nearest first (a broken chain stops; a loop is cut)."""
    by_id, out, current = _by_id(nodes), [], node
    while current.get("parent") and current["parent"] in by_id and current["parent"] not in out:
        out.append(current["parent"])
        current = by_id[current["parent"]]
    return out


def _descendants(nodes, ident):
    out, stack = [], [ident]
    while stack:
        for child in children_of(nodes, stack.pop()):
            out.append(row_id(child))
            stack.append(row_id(child))
    return out


# --- Validation
def _text(value, name, limit, required=False):
    if value is None:
        value = ""
    if not isinstance(value, str):
        raise TreeError("invalid", _t("Valeur invalide pour « {} » (attendu : {}).").format(name, _t("un texte")))
    value = value.strip()
    if required and not value:
        raise TreeError("invalid", _t("Donne un titre à la tâche."))
    if len(value) > limit:
        raise TreeError("invalid", _t("« {} » est trop long ({} caractères au plus).").format(name, limit))
    return value


def refuse_secrets(*texts):
    """A task is read by models, kept in the database and carried by the backup: it names a secret, never holds one."""
    secret_detector.refuse(*texts, error=lambda message: TreeError("invalid", message))


def _asked(value, name, limit, required=False):
    """A text someone asks to keep: `_text`, without a secret."""
    value = _text(value, name, limit, required)
    refuse_secrets(value)
    return value


def normalize_budget(budget):
    """The budget of a node: `attempts` (1 to 10, 3 by default) and `hours` (0 = no limit, 72 at most)."""
    budget = {} if budget is None else budget
    if not isinstance(budget, dict) or set(budget) - {"attempts", "hours"}:
        raise TreeError("invalid", _t("Champs acceptés : {}.").format("attempts, hours"))
    out = {"attempts": ATTEMPTS_DEFAULT, "hours": 0}
    for name, low, high in (("attempts", 1, ATTEMPTS_MAX), ("hours", 0, HOURS_MAX)):
        if name in budget:
            value = budget[name]
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not low <= value <= high:
                raise TreeError(
                    "invalid",
                    _t("Valeur invalide pour « {} » (attendu : {}).").format(name, _t("{} à {}").format(low, high)),
                )
            out[name] = value
    return out


def _check_links(nodes, ident, parent, depends):
    """The parent and dependencies of a node (`ident` is None for a new one): they exist, nothing loops, nothing waits
    for what it contains."""
    by_id = _by_id(nodes)
    if parent:
        if parent not in by_id:
            raise TreeError("not_found", _t("La tâche parente n'existe pas : {}.").format(parent))
        if ident and (parent == ident or ident in (*_ancestors(nodes, by_id[parent]), parent)):
            raise TreeError("conflict", _t("Une tâche ne peut pas être sous elle-même."))
        depth = 1 + len(_ancestors(nodes, by_id[parent]))
        if depth >= MAX_DEPTH:
            raise TreeError("invalid", _t("{} niveaux au plus.").format(MAX_DEPTH))
        if len(children_of(nodes, parent)) >= MAX_CHILDREN and not (ident and by_id[ident].get("parent") == parent):
            raise TreeError("invalid", _t("{} sous-tâches au plus par tâche.").format(MAX_CHILDREN))
    if not isinstance(depends, (list, tuple)) or len(depends) > MAX_DEPENDS:
        raise TreeError("invalid", _t("{} dépendances au plus.").format(MAX_DEPENDS))
    seen = []
    foreign = {t["id"] for t in tasks.listing()}
    for dep in depends:
        if not isinstance(dep, str) or not dep.strip():
            raise TreeError(
                "invalid", _t("Valeur invalide pour « {} » (attendu : {}).").format("depends", _t("des identifiants"))
            )
        dep = dep.strip()
        if dep not in by_id and dep not in foreign:
            raise TreeError("not_found", _t("La dépendance n'existe pas : {}.").format(dep))
        if ident and dep == ident:
            raise TreeError("conflict", _t("Une tâche ne peut pas dépendre d'elle-même."))
        if dep not in seen:
            seen.append(dep)
    if ident:
        below = set(_descendants(nodes, ident))
        above = set(_ancestors(nodes, by_id[ident]) if not parent else [parent, *_ancestors(nodes, by_id[parent])])
        if below & set(seen) or above & set(seen):
            raise TreeError("conflict", _t("Une tâche ne peut pas attendre sa parente ni ce qu'elle contient."))
        # a loop through the dependencies of other nodes
        graph = {k: list(n.get("depends") or []) for k, n in by_id.items()}
        graph[ident] = seen
        stack, visited = list(seen), set()
        while stack:
            current = stack.pop()
            if current == ident:
                raise TreeError("conflict", _t("Ces dépendances feraient une boucle."))
            if current not in visited:
                visited.add(current)
                stack.extend(graph.get(current, []))
    elif parent and set(seen) & {parent, *_ancestors(nodes, by_id[parent])}:
        raise TreeError("conflict", _t("Une tâche ne peut pas attendre sa parente ni ce qu'elle contient."))
    return seen


# --- Dependency gating
def _dependency_state(dep, by_id, foreign):
    """`done`, `failed` (cancelled, failed or gone) or `waiting` for one dependency."""
    state = by_id[dep]["state"] if dep in by_id else foreign.get(dep)
    if state is None or state in ("failed", "cancelled"):
        return "failed"
    return "done" if state == "completed" else "waiting"


def unmet(nodes, node, foreign=None):
    """The dependencies of a node that are not completed, as `(row id, how)` with how `waiting` or `failed`."""
    foreign = {t["id"]: t["state"] for t in tasks.listing()} if foreign is None else foreign
    by_id = _by_id(nodes)
    return [
        (dep, how) for dep in node.get("depends") or [] if (how := _dependency_state(dep, by_id, foreign)) != "done"
    ]


def _set(node, state, reason="", **fields):
    node.update(fields, state=state, reason=reason, updated=_now())


def _refresh(nodes):
    """Moves the nodes that wait for dependencies: to `pending` when all are completed, to `waiting_dependency` when one
    is not, to `blocked` when one failed, was cancelled or has gone. A node a goal holds on a timer (`wait_until`) is not
    touched. Repeats until nothing moves (a chain), at most once per node. Returns the number of nodes moved."""
    foreign = {t["id"]: t["state"] for t in tasks.listing() if t["kind"] not in NODE_KINDS}
    moved = 0
    for _ in range(len(nodes) + 1):
        changed = False
        for node in nodes:
            if node["state"] not in ("pending", "waiting_dependency", "blocked") or node.get("wait_until"):
                continue
            if not node.get("depends"):
                continue
            problems = unmet(nodes, node, foreign)
            failed = [dep for dep, how in problems if how == "failed"]
            if node["state"] == "blocked" and not node.get("blocked_by_dependency"):
                continue  # blocked for another reason: it stays so
            if failed:
                if node["state"] != "blocked":
                    _set(
                        node,
                        "blocked",
                        _t("La dépendance {} a échoué, a été annulée ou n'existe plus.").format(failed[0]),
                        blocked_by_dependency=True,
                    )
                    changed = True
            elif problems:
                if node["state"] != "waiting_dependency":
                    _set(
                        node,
                        "waiting_dependency",
                        _t("En attente de : {}.").format(problems[0][0]),
                        blocked_by_dependency=False,
                    )
                    changed = True
            elif node["state"] != "pending":
                _set(node, "pending", "", blocked_by_dependency=False)
                changed = True
            moved += changed
        if not changed:
            break
    return moved


def refresh():
    """`_refresh` on the stored nodes, saved when something moved (a mission that ended can free a task)."""
    _need_table()
    with LOCK:
        nodes = _load()
        moved = _refresh(nodes)
        if moved:
            _save(nodes)
        return moved


# --- Changes
def create(title, goal="", criteria="", parent="", depends=(), budget=None, workspace="", owner="person", extra=None):
    """A new node of kind `task`; returns its record. It is `waiting_dependency` when a dependency is not completed (or
    `blocked` when one already failed), else `pending`. `extra` is for the modules built on the tree (a goal)."""
    _need_table()
    extra = dict(extra or {})
    kind = extra.pop("kind", "task")
    record = {
        "title": _asked(title, "title", MAX_TITLE, required=True),
        "goal": _asked(goal, "goal", MAX_GOAL),
        "criteria": _asked(criteria, "criteria", MAX_CRITERIA) if not extra.get("criteria") else extra.pop("criteria"),
        "budget": normalize_budget(budget),
        "workspace": _text(workspace, "workspace", 300),
        "owner": "agent" if owner == "agent" else "person",
    }
    with LOCK:
        nodes = _load()
        if len(nodes) >= MAX_NODES:
            raise TreeError("invalid", _t("{} tâches au plus : termine ou supprime-en.").format(MAX_NODES))
        links = _check_links(nodes, None, str(parent or "").strip(), depends or ())
        now = _now()
        record.update(
            id=secrets.token_hex(4),
            kind=kind,
            parent=str(parent or "").strip(),
            depends=links,
            state="pending",
            reason="",
            attempts=0,
            result="",
            created=now,
            updated=now,
            **extra,
        )
        nodes.append(record)
        _refresh(nodes)
        _save(nodes)
        return dict(record)


EDITABLE = ("title", "goal", "criteria", "budget", "workspace", "parent", "depends")


def update(ident, **fields):
    """Changes what a person may edit on a node: title, goal, criteria, budget, workspace, parent, depends. The change is
    an `edited` event. Returns the record."""
    _need_table()
    if not fields or set(fields) - set(EDITABLE):
        raise TreeError("invalid", _t("Champs acceptés : {}.").format(", ".join(EDITABLE)))
    with LOCK:
        nodes = _load()
        node = _node(nodes, ident)
        if node["state"] == "cancelled":
            raise TreeError("transition_refused", _t("Une tâche annulée ne se modifie plus."))
        changes = dict(fields)
        for name, limit in (("title", MAX_TITLE), ("goal", MAX_GOAL), ("workspace", 300)):
            if name in changes:
                changes[name] = _asked(changes[name], name, limit, required=name == "title")
        if "criteria" in changes and not isinstance(changes["criteria"], list):
            changes["criteria"] = _asked(changes["criteria"], "criteria", MAX_CRITERIA)
        if "budget" in changes:
            changes["budget"] = normalize_budget(changes["budget"])
        parent = str(changes.get("parent", node.get("parent", "")) or "").strip()
        depends = changes.get("depends", node.get("depends") or [])
        if "parent" in changes or "depends" in changes:
            changes["parent"], changes["depends"] = parent, _check_links(nodes, ident, parent, depends)
        node.update(changes, updated=_now())
        _refresh(nodes)
        _save(nodes)
        tasks.note(node["kind"], node["id"], "edited", {"fields": sorted(changes)})
        return dict(node)


def _gate(nodes, node, state, foreign):
    """The conditions to enter `state`; raises TreeError."""
    by_id = _by_id(nodes)
    if state in ("planning", "running", "retrying") and node.get("depends"):
        problems = unmet(nodes, node, foreign)
        if problems:
            raise TreeError(
                "dependency_not_met", _t("Elle attend encore : {}.").format(", ".join(dep for dep, _ in problems))
            )
    if state in ("planning", "running", "retrying"):
        held = [a for a in _ancestors(nodes, node) if by_id[a]["state"] in HOLDING]
        if held:
            raise TreeError(
                "dependency_not_met",
                _t("La tâche « {} » au-dessus est en pause, bloquée, échouée ou annulée.").format(
                    by_id[held[0]]["title"]
                ),
            )
    if state == "completed":
        open_children = [c for c in children_of(nodes, row_id(node)) if c["state"] not in ("completed", "cancelled")]
        if open_children:
            raise TreeError(
                "children_unfinished",
                _t("Elle ne peut pas être terminée : {} sous-tâche(s) ne le sont pas.").format(len(open_children)),
            )


def transition(ident, state, reason="", result=None, fields=None, counted=True):
    """Moves a node to `state` when the table allows it and the rules hold (dependencies completed to start, children
    completed to complete); cancelling cancels what is left below. `result` is kept when given. `fields` are fields of the
    record written in the same change (a goal keeps its cycles and evidence there). `counted=False` is for a kind that
    counts its own cycles: a move to `running` is then not an attempt. Returns the record."""
    _need_table()
    if state not in tasks.STATES:
        raise TreeError("invalid", _t("État inconnu : « {} » ({}).").format(state, ", ".join(tasks.STATES)))
    if state == "running" and counted:
        return start(ident)  # an attempt: counted, and held to the budget
    with LOCK:
        nodes = _load()
        node = _node(nodes, ident)
        if not tasks.allowed(node["state"], state):
            raise TreeError(
                "transition_refused", _t("Elle ne peut pas passer de « {} » à « {} ».").format(node["state"], state)
            )
        foreign = {t["id"]: t["state"] for t in tasks.listing() if t["kind"] not in NODE_KINDS}
        _gate(nodes, node, state, foreign)
        _set(
            node,
            state,
            _text(turn_secrets.mask(reason), "reason", MAX_TEXT),
            **({} if result is None else {"result": _text(turn_secrets.mask(result), "result", MAX_TEXT)}),
        )
        node.pop("wait_until", None)
        node.update(turn_secrets.mask(fields or {}))
        if state == "cancelled":
            for below in _descendants(nodes, ident):
                child = _by_id(nodes)[below]
                if child["state"] not in FINISHED:
                    _set(child, "cancelled", _t("La tâche au-dessus a été annulée."))
        _refresh(nodes)
        _save(nodes)
        return dict(_node(nodes, ident))


def patch(ident, **fields):
    """Writes fields of the record of a node without changing its state (a goal's evidence, its note): for the modules
    built on the tree, not for the page (`update` checks what a person may edit). Returns the record. What a model wrote
    is masked."""
    _need_table()
    fields = turn_secrets.mask(fields)
    with LOCK:
        nodes = _load()
        node = _node(nodes, ident)
        node.update(fields, updated=_now())
        _save(nodes)
        return dict(node)


def start(ident):
    """Begins an attempt of a pending (or retrying) node: counts it and moves the node to `running`. A budget already
    spent (attempts made, hours since the first start) refuses the attempt: the node fails with the report, it is never
    completed by it. Returns the record; raises TreeError (`dependency_not_met` while it waits)."""
    _need_table()
    with LOCK:
        nodes = _load()
        node = _node(nodes, ident)
        budget = node.get("budget") or {}
        usage = {"attempts": int(node.get("attempts") or 0)}
        if node.get("first_start"):
            usage["hours"] = (time.time() - node["first_start"]) / 3600
        spent = budgets.exceeded("task", usage, {k: budget.get(k, 0) for k in ("attempts", "hours")})
        if spent is not None:
            if node["state"] in ("pending", "retrying", "paused", "waiting_approval"):
                budgets.report(node["kind"], node["id"], spent)
                _set(node, "failed", _t("Budget épuisé : {}.").format(spent.budget.name))
                _save(nodes)
            raise TreeError(
                "transition_refused",
                _t("Le budget est épuisé ({}) : elle n'a pas de nouvelle tentative.").format(spent.budget.name),
            )
        if not tasks.allowed(node["state"], "running"):
            raise TreeError(
                "transition_refused", _t("Elle ne peut pas passer de « {} » à « {} ».").format(node["state"], "running")
            )
        _gate(nodes, node, "running", {t["id"]: t["state"] for t in tasks.listing() if t["kind"] not in NODE_KINDS})
        _set(
            node, "running", "", attempts=usage["attempts"] + 1, first_start=node.get("first_start") or int(time.time())
        )
        _save(nodes)
        tasks.note(
            node["kind"],
            node["id"],
            "attempt",
            {"attempt": node["attempts"], "of": budget.get("attempts", 0), "event": "started"},
        )
        return dict(node)


def complete(ident, result=""):
    return transition(ident, "completed", result=result)


def fail(ident, error=""):
    """An attempt failed: the node is `retrying` while attempts remain in its budget, `failed` after the last. The error is
    kept in the history (`attempt`) and as the reason."""
    _need_table()
    error = _text(error, "error", MAX_TEXT)
    with LOCK:
        nodes = _load()
        node = _node(nodes, ident)
        if node["state"] not in ("running", "planning", "retrying"):
            raise TreeError("transition_refused", _t("Elle ne tourne pas : rien à faire échouer."))
        budget = node.get("budget") or {}
        remaining = int(node.get("attempts") or 0) < int(budget.get("attempts") or 0)
        _set(node, "retrying" if remaining else "failed", error)
        _refresh(nodes)
        _save(nodes)
        tasks.note(
            node["kind"],
            node["id"],
            "attempt",
            {"attempt": node.get("attempts", 0), "of": budget.get("attempts", 0), "event": "failed", "error": error},
        )
        return dict(node)


def pause(ident, reason=""):
    return transition(ident, "paused", reason)


def resume(ident):
    return transition(ident, "pending")


def cancel(ident, reason=""):
    return transition(ident, "cancelled", reason or _t("Annulée."))


def remove(ident):
    """Deletes a node and what is below it (and their history). Refused while another node depends on one of them."""
    _need_table()
    with LOCK:
        nodes = _load()
        _node(nodes, ident)
        gone = {ident, *_descendants(nodes, ident)}
        waiting = [n for n in nodes if row_id(n) not in gone and set(n.get("depends") or []) & gone]
        if waiting:
            raise TreeError(
                "conflict",
                _t("La tâche « {} » attend celle-ci : change ses dépendances d'abord.").format(waiting[0]["title"]),
            )
        _save([n for n in nodes if row_id(n) not in gone])
        return sorted(gone)


# --- Reading
def runnable():
    """The nodes that can start now: pending, dependencies completed, nothing above held. Oldest first."""
    nodes = read()
    foreign = {t["id"]: t["state"] for t in tasks.listing() if t["kind"] not in NODE_KINDS}
    by_id = _by_id(nodes)
    return [
        n
        for n in nodes
        if n["state"] == "pending"
        and not n.get("wait_until")
        and not unmet(nodes, n, foreign)
        and not any(by_id[a]["state"] in HOLDING for a in _ancestors(nodes, n))
    ]


def view(nodes, node):
    """A node as the API shows it: the shared fields, its children, the dependencies it still waits for and the progress
    of its children."""
    own = row_id(node)
    children = children_of(nodes, own)
    foreign = {t["id"]: t["state"] for t in tasks.listing() if t["kind"] not in NODE_KINDS}
    criteria = node.get("criteria") or ""
    return {
        "id": own,
        "kind": node["kind"],
        "title": node.get("title", ""),
        "goal": node.get("goal", ""),
        "criteria": criteria if isinstance(criteria, str) else "\n".join(criteria),
        "parent": node.get("parent", ""),
        "depends": list(node.get("depends") or []),
        "waiting_for": [dep for dep, _ in unmet(nodes, node, foreign)],
        "children": [row_id(c) for c in children],
        "progress": {
            "done": sum(1 for c in children if c["state"] == "completed"),
            "total": sum(1 for c in children if c["state"] != "cancelled"),
        },
        "state": node["state"],
        "reason": node.get("reason", ""),
        "budget": node.get("budget") or {},
        "attempts": int(node.get("attempts") or 0),
        "result": node.get("result", ""),
        "workspace": node.get("workspace", ""),
        "owner": node.get("owner", "person"),
        "created": node.get("created", ""),
        "updated": node.get("updated", ""),
    }


def listing():
    """Every node as `view` shows it."""
    nodes = read()
    return [view(nodes, n) for n in nodes]


def tree(root=None):
    """The nodes nested under their parents (`children` holds the node views), from `root` or from every node without a
    parent."""
    nodes = read()
    by_id = _by_id(nodes)

    def build(node):
        item = view(nodes, node)
        item["children"] = [build(c) for c in children_of(nodes, row_id(node))]
        return item

    if root:
        return [build(_node(nodes, root))]
    return [build(n) for n in nodes if not n.get("parent") or n["parent"] not in by_id]


def history(ident):
    """The events of a node, oldest first."""
    if find(ident) is None:
        raise TreeError("not_found", _t("Cette tâche n'existe plus."))
    return tasks.events(ident)


# --- Restart
def recover(kinds=("task",)):
    """At start-up: a node that was running (nobody can be running it any more) is paused, with the reason, and the event
    `recovered` in its history. Nothing is run again. Returns the number of nodes paused. Before M-3 there is nothing."""
    if not available():
        return 0
    with LOCK:
        nodes = _load()
        # a card of the task board that a worker holds (`claim`) is not paused: its claim runs out when the worker is gone
        # and the board takes it back (`task_board.reclaim_expired`), which counts the attempt and lets it go on
        paused = [
            n for n in nodes if n["kind"] in kinds and n["state"] in ("running", "planning") and not n.get("claim")
        ]
        for node in paused:
            _set(node, "paused", _t("Lutin s'est arrêté pendant qu'elle tournait : reprends-la pour continuer."))
        if paused:
            _save(nodes)
            for node in paused:
                tasks.note(node["kind"], node["id"], "recovered", {"resumed": False})
        return len(paused)
