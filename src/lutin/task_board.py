"""The durable task board (V2 RUNTIME-020, ADR 0025 and ADR 0028): a kanban view of the task tree, with claims.

The board is not a second store: its cards are the nodes of kind `task` of the task tree (RUNTIME-007), so dependencies,
budgets, attempts, parents and the history are the tree's. What the board adds:

- columns, derived from a node's state: `triage` (not accepted yet), `ready`, `running`, `blocked`, `review`, `completed`,
  `failed` (a cancelled node leaves the board);
- claims, for a worker that takes a card: a token and an expiry kept in the node's record, so that they survive a restart. A
  card has one live claim at most (taking it is atomic, under the tree's lock), a worker keeps its claim alive with a
  heartbeat, and a claim that expired (the worker crashed or stopped) is taken back: the card counts a failed attempt and goes
  on (`retrying`) or fails with its budget. The old token is then worthless: its heartbeat, result or failure is refused, so a
  card is never worked on twice at once or finished by a worker that lost it;
- an independent review: a worker's result moves the card to `review`, and only someone other than the worker can approve it
  (completed) or send it back (ready again, with the reason).

Time is given by the caller (`now`, seconds), so that tests need no clock.
"""

from __future__ import annotations

import secrets
import time

from . import task_tree, tasks, workflows
from .i18n import t as _t

CLAIM_TTL_S = 300
COLUMNS = ("triage", "ready", "running", "blocked", "review", "completed", "failed")


class BoardError(ValueError):
    """A refusal said to the person (translated); `code` is for programs."""

    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def _now(now):
    return time.time() if now is None else now


def _team_owned(nodes, node):
    """A node a team of workers owns (its worker nodes, and anything below a team): the team runs them in its own
    workspaces and merges nothing but by the person (ADR 0028), so an outside worker never takes, submits or reviews one."""
    by_id = {task_tree.row_id(n): n for n in nodes}
    seen = set()
    while node is not None and id(node) not in seen:
        if node["kind"] == "team" or node.get("worker"):
            return True
        seen.add(id(node))
        node = by_id.get(node.get("parent"))
    return False


def _cards():
    """The cards: the tasks of the tree, but not the root of a workflow (it only holds its steps), nor what a team of
    workers owns."""
    nodes = task_tree.read()
    return [n for n in nodes if n["kind"] == "task" and not n.get("workflow_root") and not _team_owned(nodes, n)]


def _find(ident):
    """The card with this row id, or None (a node a team owns is not a card)."""
    nodes = task_tree.read()
    node = next((n for n in nodes if task_tree.row_id(n) == str(ident or "")), None)
    return node if node is not None and node["kind"] == "task" and not _team_owned(nodes, node) else None


def column(node, now=None):
    """The column of a node of the tree, or None when it is off the board (cancelled)."""
    state = node["state"]
    if state == "cancelled":
        return None
    if state == "completed":
        return "completed"
    if state == "failed":
        return "failed"
    if state == "waiting_approval":
        return "review"
    if state in ("running", "planning"):
        return "running"
    if state in ("blocked", "paused", "waiting_dependency"):
        return "blocked"
    if node.get("triage"):
        return "triage"
    return "ready"  # pending, or retrying: waiting for another attempt


def _card(nodes, node, now):
    shown = task_tree.view(nodes, node)
    claim = node.get("claim") or {}
    shown.update(
        column=column(node, now),
        triage=bool(node.get("triage")),
        claim={"owner": claim["owner"], "expires": claim["expires"], "expired": claim["expires"] <= now}
        if claim
        else None,
        submitted_by=node.get("submitted_by", ""),
    )
    return shown


def shown(ident, now=None):
    """One card as the board shows it (never with its claim token)."""
    nodes = _cards()
    node = next((n for n in nodes if task_tree.row_id(n) == ident), None)
    if node is None:
        raise BoardError("not_found", _t("Cette carte n'existe plus."))
    return _card(nodes, node, _now(now))


def columns(now=None):
    """The board: {column: [cards]} (each card is a node as `task_tree.view` shows it, with its claim and column)."""
    now = _now(now)
    nodes = _cards()
    board = {name: [] for name in COLUMNS}
    for node in nodes:
        where = column(node, now)
        if where is not None:
            board[where].append(_card(nodes, node, now))
    return board


def add(title, goal="", parent="", depends=(), budget=None, owner="person", triage=None):
    """A card. One an agent adds starts in `triage` (nobody works on it until the person accepts it); one the person adds
    is ready, unless `triage` says otherwise."""
    owner = "agent" if owner == "agent" else "person"
    triage = owner == "agent" if triage is None else bool(triage)
    node = task_tree.create(
        title, goal=goal, parent=parent, depends=depends, budget=budget, owner=owner, extra={"triage": triage}
    )
    return shown(task_tree.row_id(node))


def accept(ident):
    """The person accepts a card out of triage: it becomes ready (or waits for its dependencies)."""
    node = _find(ident)
    if node is None:
        raise BoardError("not_found", _t("Cette carte n'existe plus."))
    if not node.get("triage"):
        raise BoardError("not_ready", _t("Cette carte n'est pas en tri."))
    task_tree.patch(ident, triage=False)
    return shown(ident)


def reclaim_expired(now=None):
    """Takes back the cards whose claim expired: the worker is gone. Each counts a failed attempt (`retrying` while the budget
    allows another, else `failed`) and its history says so. Returns the ids of the cards taken back."""
    now = _now(now)
    taken = []
    with task_tree.LOCK:
        for node in _cards():
            claim = node.get("claim")
            if node["state"] != "running" or not claim or claim["expires"] > now:
                continue
            ident = task_tree.row_id(node)
            task_tree.patch(ident, claim=None)
            task_tree.fail(
                ident,
                _t("Le travailleur « {} » n'a plus donné de nouvelles : sa prise a expiré.").format(claim["owner"]),
            )
            tasks.note("task", node["id"], "claim_reclaimed", {"owner": claim["owner"], "expired_at": claim["expires"]})
            taken.append(ident)
    return taken


def claim(owner, ident=None, ttl=CLAIM_TTL_S, now=None):
    """Takes a ready card (the one asked for, else the first ready one) for `owner`: {id, token, expires}. Atomic: of
    several workers asking for the same card, one gets it and the others are refused (`claimed`). Expired claims are taken
    back first. A card past its budget fails instead (the tree refuses the attempt)."""
    now = _now(now)
    owner = " ".join(str(owner or "").split())[:60]
    if not owner:
        raise BoardError("invalid_request", _t("Un travailleur a un nom."))
    with task_tree.LOCK:
        reclaim_expired(now)
        workflows.advance()  # a condition may skip a step, a checkpoint may stop one: before a worker looks
        nodes = _cards()
        free = {task_tree.row_id(n) for n in task_tree.runnable()}
        ready = [n for n in nodes if not n.get("triage") and (task_tree.row_id(n) in free or n["state"] == "retrying")]
        if ident is not None:
            chosen = next((n for n in nodes if task_tree.row_id(n) == ident), None)
            if chosen is None:
                raise BoardError("not_found", _t("Cette carte n'existe plus."))
            if chosen["state"] == "running" and chosen.get("claim"):
                raise BoardError(
                    "claimed", _t("Cette carte est déjà prise par « {} ».").format(chosen["claim"]["owner"])
                )
            if chosen not in ready:
                raise BoardError("not_ready", _t("Cette carte n'est pas prête."))
            candidates = [chosen]
        else:
            candidates = ready
        for chosen in candidates:
            row = task_tree.row_id(chosen)
            try:
                task_tree.start(row)
            except task_tree.TreeError as error:  # waits for something, or its budget is spent: it fails, try the next
                if ident is not None:
                    raise BoardError("not_ready", str(error)) from None
                continue
            token = secrets.token_hex(8)
            task_tree.patch(
                row, claim={"owner": owner, "token": token, "expires": now + ttl, "since": now}, triage=False
            )
            tasks.note("task", chosen["id"], "claimed", {"owner": owner, "expires": now + ttl})
            return {"id": row, "token": token, "expires": now + ttl, "owner": owner}
        return None


def _held(ident, token, now):
    """The node whose live claim carries `token`, or BoardError `lost_claim` (expired, taken back, or never theirs)."""
    node = _find(ident)
    claim = (node or {}).get("claim")
    if node is None or node["state"] != "running" or not claim or claim["token"] != token or claim["expires"] <= now:
        raise BoardError("lost_claim", _t("Cette prise n'est plus à toi : la carte a été reprise."))
    return node


def heartbeat(ident, token, ttl=CLAIM_TTL_S, now=None):
    """The worker is alive: the claim runs for `ttl` more seconds. Returns the new expiry; refused once it was lost."""
    now = _now(now)
    with task_tree.LOCK:
        node = _held(ident, token, now)
        task_tree.patch(ident, claim=dict(node["claim"], expires=now + ttl, beat=now))
        return now + ttl


def submit(ident, token, result="", review=True, now=None):
    """The worker finished: the card goes to `review` (or is completed when `review` is False). Refused for a lost claim."""
    now = _now(now)
    with task_tree.LOCK:
        node = _held(ident, token, now)
        task_tree.patch(ident, claim=None, submitted_by=node["claim"]["owner"], result=str(result)[:4000])
        if review:
            task_tree.transition(ident, "waiting_approval", _t("Le résultat attend une relecture."), counted=False)
        else:
            task_tree.complete(ident, str(result)[:4000])
            workflows.advance()
        return shown(ident, now)


def fail(ident, token, error="", now=None):
    """The worker failed this attempt: `retrying` while the budget allows another, else `failed`."""
    now = _now(now)
    with task_tree.LOCK:
        _held(ident, token, now)
        task_tree.patch(ident, claim=None)
        task_tree.fail(ident, error)
        return shown(ident, now)


def review(ident, reviewer, approve, note=""):
    """An independent review of a card in `review`: `reviewer` must not be the worker who submitted it. Approved, the card is
    completed; sent back, it is ready again with the reason (a worker takes it for another attempt)."""
    reviewer = " ".join(str(reviewer or "").split())[:60]
    with task_tree.LOCK:
        node = _find(ident)
        if node is None:
            raise BoardError("not_found", _t("Cette carte n'existe plus."))
        if node["state"] != "waiting_approval" or node.get("checkpoint"):  # a checkpoint is the person's (workflows)
            raise BoardError("not_ready", _t("Cette carte n'attend pas de relecture."))
        if not reviewer or reviewer == node.get("submitted_by"):
            raise BoardError(
                "not_independent", _t("La relecture ne peut pas être faite par celui qui a fait le travail.")
            )
        tasks.note(
            "task", node["id"], "review", {"reviewer": reviewer, "approved": bool(approve), "note": str(note)[:500]}
        )
        if approve:
            task_tree.complete(ident, node.get("result", ""))
            workflows.advance()
        else:
            task_tree.transition(ident, "pending", str(note)[:500] or _t("Renvoyée par la relecture."))
        return shown(ident)
