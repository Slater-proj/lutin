# ADR 0032 — A visible plan, approved before long work

Status: **accepted**, decided by the maintainer on 2026-11-24 (V2 plan, D-7, 2026-11-24); built by V2 task L-4 (2026-12-04).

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

## Implementation (V2 L-4, 2026-12-04)

- `plan_step.py`. The option is `plan_first` (setting `plan_dabord`, off by default; each conversation can change it).
- The plan step keeps the same tools (the start of the request stays identical, ADR 0013): a tool that is neither a read nor the task
  list is refused at the call, with the reason, so the model learns it plans. A directive added to the request says the same.
- The proposal is the task list the model wrote during the step (`taches`), else the numbered or bulleted lines of its answer (at most
  12). It waits in the conversation (`plan_propose`); the stream carries `plan_proposal {steps}`.
- `GET /conversations/{id}/plan` gives `{proposal, approved}`; `POST` takes `{"decision": "approve", "steps"?}` or `{"decision":
  "refuse"}`. Approved, the steps (edited or not) become the task list and the « Plan » of the progress sheet: one home for the plan, as
  decided. The next turn carries them out with a directive that lists them, without a new plan step.
- A change of the approved plan by the model through `taches` is said in the stream (« Lutin changed the plan: added …, dropped … »).
- The page: a plan card above the changes card (approve and start, edit one step per line, refuse); approving sends the next message,
  so the work starts at once. A « Plan first » box in the options of the conversation.
- Missions are not given a plan step yet: they run unattended, and an approval that nobody gives is task L-8's subject (an unattended
  « ask » ends with an explicit result). The mission's own progress sheet keeps its plan as in 1.0.

## Alternatives

- A separate todo tool (Deep Agents): a second structure beside the sheet, which ADR 0019 merged on purpose.
