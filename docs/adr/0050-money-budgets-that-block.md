# ADR 0050: money budgets that block

Status: **built** on 2026-12-23 (roadmap D.6), on the maintainer's decision D-15 and the update of 2026-12-22. What was built, and how it differs, is at
the end.

## Context

D-15: no cloud call until a day **and** a month budget are set; a budget reached stops and asks the person, never a
silent overrun; an alert at 80 %; limits also per agent and per provider.

2.2's `budgets.py` is one authority for **task** budgets (hours, turns, errors, attempts, steps, machines) with effects
stop, pause, block or fail; its docstring says money and tokens are not counted on purpose. `openai_engine.counts()`
already reads the usage tokens a server reports; `metrics.py` counts tokens per model but no cost
(`docs/v3/AUDIT_V2.md` §E4, §E16).

## Decision

- **Money becomes a kind of budget in `budgets.py`**, with the same effects vocabulary, scopes `global`, `provider`,
  `project` and `agent`, and periods `day` and `month` (local time of the machine).
- **Checked by the gate before every cloud call** (ADR 0048): the call's cost is estimated from the price table (ADR
  0047) and the request's tokens, with the maximum output; if any applicable budget would be exceeded, the call does not
  happen and the person is asked (raise the budget, use a local model, stop). A running mission or supervisor is
  **paused**, never failed, by a budget.
- **Recorded after the call** in `provider_usage` (M-8): tokens and cost, estimated, then corrected by the usage the
  provider reports.
- **No budget, no cloud**: a cloud provider is unusable until both a day and a month budget exist; the screen that adds a
  key asks for them.
- **Alert at 80 %** of each budget: a notice in the interface and an event; the outbound notifications of scheduled tasks
  may carry it if the person chose so.
- **Local calls cost nothing** in money; their tokens are still counted for the dashboard.

## Consequences

- The estimate errs on the high side (maximum output), so a call near the limit is refused rather than overrunning.
- A streaming answer that goes over its estimate is not cut: the overrun is recorded and the next call is refused; the
  person sees why.
- The dashboard (phase 1) and the supervision view (phase 2) read `provider_usage`.

## Alternatives rejected

- **Alerts only**: D-15 chose blocking budgets.
- **Counting at the provider's billing page**: not available for every provider and not in time to stop a loop.

## Way back

Money budgets are new rows of an existing authority; removing them removes cloud calls too (no budget, no cloud), which
is the safe side.

## Update of 2026-12-22

The maintainer chose (2026-12-22) **no send without a budget**: the first cloud key asks for a **monthly** budget
(10 € proposed), with an alert at 80 % and a stop at 100 %; a day budget and per-task limits are optional. This
replaces "both a day and a month budget" above.

## What was built (2026-12-23, roadmap D.6)

- `providers/budget.py`: one limit for the calendar month and, if wanted, a lower one per provider. **In US dollars** (10 $
  proposed): every provider gives its prices in dollars, and a rate of exchange would be one more number that goes stale.
- **Two JSON files** (`online_budget.json`, `online_spending.json`) instead of the tables of M-8: a few numbers per month
  need no migration.
- The estimate is **written before the send** and replaced by the real cost at the end. A crash leaves the estimate counted.
  Spending that cannot be read or written stops the sends.
- Not built: limits per project and per day. The cost of each project is shown.

## Per-task limit (2026-12-24, roadmap D.6)

- One optional limit for **a task**: what a conversation spends from one message of the person to the next. The turns a
  mission or a goal starts by itself belong to the same task, so a loop that runs unattended stops; a new message starts
  the count again. The month's count never starts again.
- Checked where the month is, before the send, with what is under way in that conversation counted at its estimate.
- What belongs to no conversation (measures, vectors) has the month's limit only.
- The counts of the last 200 tasks are kept, in the same file.
