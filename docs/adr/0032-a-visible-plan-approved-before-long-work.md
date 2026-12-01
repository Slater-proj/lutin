# ADR 0032 — A visible plan, approved before long work

Status: **proposed**, decided by the maintainer on 2026-11-24 (V2 plan, D-7, 2026-11-24).

## Context

The progress sheet of 1.0 (ADR 0019) keeps a long conversation's goal, plan, current step and what is done, merged by code. It serves the model; the
person does not see or steer it. Claude Code's plan mode, Cline's Plan/Act and Deep Agents' todos let the person read and correct the plan before
the agent spends an hour on the wrong one. RUNTIME-006 asks for structured, persistent plans checked step by step, without a second plan store.

## Decision

1. The progress sheet **is** the plan: goal, constraints, steps with a state (to do, doing, done, dropped), success criteria. No second store.
2. A **plan step** comes before long work (a mission, a task, or a turn the person starts in « plan first » mode): the model may read but not
   write or run commands; it proposes the plan; the person approves, edits or refuses it.
3. The plan is shown beside the conversation; steps tick as they are done; a change of plan by the model is shown as a change, not silently.
4. Small talk and short turns keep today's behaviour: no plan step unless asked.

## Consequences

- Fewer long runs on a wrong reading of the request, measured by the evaluation suite (QUALITY-001).
- The read-only plan step reuses the read-only rules of scheduled runs (C-11).

## Way back

The plan step is an option; off, the sheet works as in 1.0.

## Alternatives

- A separate todo tool (Deep Agents): a second structure beside the sheet, which ADR 0019 merged on purpose.
