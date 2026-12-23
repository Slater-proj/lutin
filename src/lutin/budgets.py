"""Budgets in one place (V2 L-2, ADR 0025 point 6, RUNTIME-010): what a task may spend, and what happens when it is spent.

Each budget is declared once here, in `BUDGETS`: its name, the kind of task it bounds, and its effect when reached:
- `stop`: the task ends with a report of what was done, and says why (a mission: `end_reason` `budget`, shared state `failed`,
  never `completed`: ADR 0028, G-5);
- `pause`: the task waits for the person (errors in a row: the machine, the model or the folder has a problem);
- `block`: the task asks the person a question (it no longer moves forward);
- `fail`: the task ends failed (a node of the task tree): a spent budget never ends a task as done.
In every case new work stops, the state is kept, and the task's history gets a `budget` event with what was used, the
limit and the effect (`report`). The decision of whether a budget is spent is `exceeded`, here; the limits are given by
the module that owns the task (the mission's hours are set by the person, the other limits are the module's constants),
and the module applies the effect with its own words for the person.

Not counted as a task budget, on purpose: money (the month's
limit of the online providers is `providers/budget.py`, checked by the gate), tokens, CPU and memory (watched before each
request by `check_before_request`, which makes a task wait instead of failing).
"""

from __future__ import annotations

from dataclasses import dataclass

from . import tasks


@dataclass(frozen=True)
class Budget:
    name: str
    kind: str  # the task kind it bounds
    effect: str  # stop, pause or block


# The order is the order of the checks: the first spent budget wins.
BUDGETS = (
    Budget("hours", "mission", "stop"),
    Budget("turns", "mission", "stop"),
    Budget("errors", "mission", "pause"),
    Budget("idle_turns", "mission", "block"),
    Budget("errors", "job", "pause"),
    # a node of the task tree (RUNTIME-007): a spent budget fails it, it never completes it
    Budget("attempts", "task", "fail"),
    Budget("hours", "task", "fail"),
    # a goal (RUNTIME-014): a spent budget blocks it and asks the person, it never completes it
    Budget("hours", "goal", "block"),
    Budget("cycles", "goal", "block"),
    Budget("errors", "goal", "pause"),
    # a team run (RUNTIME-016, ADR 0028): a spent budget blocks it and asks the person, it never completes it. `machines` is
    # checked when the plan is approved (paired machines used at once); hours and steps before every step.
    Budget("hours", "team", "block"),
    Budget("steps", "team", "block"),
    Budget("machines", "team", "block"),
)


@dataclass(frozen=True)
class Spent:
    budget: Budget
    used: float
    limit: float

    def detail(self) -> dict:
        return {"budget": self.budget.name, "used": self.used, "limit": self.limit, "effect": self.budget.effect}


def exceeded(kind: str, usage: dict, limits: dict) -> Spent | None:
    """The first budget of `kind`, in the order of `BUDGETS`, whose usage reaches its limit; None when none does. Only
    the budgets present in both `usage` and `limits` are checked (a mission checks its hours and turns before a turn,
    its errors and idle turns after). A limit of 0 means no limit."""
    for budget in BUDGETS:
        if budget.kind != kind or budget.name not in usage or not limits.get(budget.name):
            continue
        if usage[budget.name] >= limits[budget.name]:
            return Spent(budget, usage[budget.name], limits[budget.name])
    return None


def report(kind: str, ref: str, spent: Spent) -> None:
    """The `budget` event of the task (after M-3; nothing before)."""
    tasks.note(kind, ref, "budget", spent.detail())
