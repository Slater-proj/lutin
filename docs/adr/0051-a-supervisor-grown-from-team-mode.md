# ADR 0051: a supervisor of agents grown from team mode

Status: **proposed** (3.0, phase 0, 2026-12-19). Nothing is built. Settles nothing until the maintainer accepts it.
Builds on ADR 0028 (team mode), which stays proposed and experimental.

## Context

D-9: the 3.0 supervisor **is** 2.2's team mode extended (profiles, bounded sub-agents, cloud, supervision screen); it
leaves experimental status when its measure passes on a small local model or an allowed cloud model; an outside
framework (LangGraph, CrewAI) only on proof, and then as an optional module.

The audit (`docs/v3/AUDIT_V2.md` §E6) found team mode shipped behind the switch `team_mode`, with a read-only planner,
workers as missions in ephemeral workspaces, the project's checks as the judge, and the merge left to the person
(`tests/test_team.py`). But: its measurement gate (ADR 0028 §8) has **no harness**; workers run one after the other
(`_work_phase` advances `running[0]`); there are no agent profiles, no per-worker pause, no tokens or cost in the view;
and the work loop is duplicated across four planners, three judges, six retry counters and eight background threads.

## Decision

- **The gate first**: before any extension, the harness of ADR 0028 §8 is built (frozen task set, one agent against the
  team, runs recorded), so every later step is measured against it.
- **Agent profiles**: a profile has a name, instructions, a preferred provider and model (resolved by the router within
  the project's policy), a tool set taken from the tool table (never all the person's rights; never more than the
  project grants), a memory scope (`agent` scope of the memory store, already there), token and money budgets (ADR 0050),
  time and step limits, and success criteria expressed as checks. Built-in profiles cover the mission's list (general,
  research, code, debugging, documentation, data analysis, reviewer, project lead); the person can add their own.
- **Bounded delegation**: a worker may ask for sub-agents through the supervisor only, depth at most 2, at most 4
  children per worker, both settings with hard maxima; messages between agents are structured (task, inputs, expected
  output, budget).
- **Parallel workers** when their write sets do not overlap (ADR 0028's rule), bounded by `CONCURRENT_TURNS`, the
  machine's memory and the budgets; a worker on a paired machine counts against that machine.
- **Supervision**: list, status, progress, time, model, tokens, cost, tools used, files changed, logs per worker; pause,
  resume, cancel and validate per worker; the dependency graph; resume after restart (missions and the task tree already
  persist).
- **One scheduler**: the eight loops become clients of one scheduler of the task tree, one retry policy and one judge
  interface (checks first; a model judge only with evidence, as `goals.py` does). Merged one loop at a time, each with
  the tests of the loop it absorbs.
- **What does not change**: the planner never edits; workers never merge into the original; the person merges.

## Consequences

- The supervisor leaves "experimental" only when its gate passes on a small local model, or it ships "cloud only" and
  the screen says so (phase 2 exit).
- External coding agents (D-5) are profiles of kind "external program" whose worker runs their official CLI in an
  ephemeral copy (`docs/v3/ARCHITECTURE_V3.md` §5).

## Alternatives rejected

- **LangGraph or CrewAI in the core**: a runtime dependency (D-2), and the persistence, isolation and merge rules of
  Lutin would have to be rebuilt around them.
- **A new supervisor beside team mode**: a fifth planner and a fourth judge.

## Way back

The switch `team_mode` stays; off, no supervisor route answers, as in 2.2. Profiles and new tables are additive (M-8).
