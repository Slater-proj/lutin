# ADR 0051: a supervisor of agents grown from team mode

Status: **accepted** on 2026-12-24 (proposed 2026-12-19). Built the same day. Not measured:
team mode stays off by default and experimental, and its page says that nothing proves yet that a team does better.
Builds on ADR 0028 (team mode).

What the maintainer settled when accepting it: one agent at a time by default, up to 4 on request; the eight loops are merged
after the supervisor, one at a time, and the merge stops at the first that causes a problem; and the memory of the machine is
managed closely, because the chosen model often fills almost all of it ("Room on the machine" below).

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
- **Room on the machine** (`team_room.py`). The number asked for is a maximum; what runs is what the machine holds:
  - one model for the whole team, loaded once. One more agent costs one more conversation, not one more model;
  - the placement planner (ADR 0056) is asked again with that many conversations. An agent is added only when the length
    of the conversations stays the same, no layer of the model leaves the card, no expert goes to the disk, and the
    predicted speed of one agent stays at 80 % or more;
  - two different models are never loaded together. An agent whose profile wants another model waits, and the agents that
    share the loaded model go first; a model that does not fit is replaced by the team's, and the page says so;
  - llama.cpp is started with as many places over one shared reserve, and only restarted to hold more, never to hold fewer.
    Ollama keeps one conversation at a time unless its server is set otherwise (`OLLAMA_NUM_PARALLEL`), and the page says it;
  - before each start, the memory really free is read again. Short of it, the next agent waits and the page says why;
  - an agent that waits for its helpers holds no place.
- **What does not change**: the planner never edits; workers never merge into the original; the person merges.

## What was built, and where it differs

- Limits: at most 4 agents at once, 4 helpers per agent, depth 2, 12 agents in a run. Helpers are 0 by default.
- A profile has no money budget and no provider of its own: a team works with the local model, or with paired machines. The
  rules of ADR 0057 for online models are not connected to it.
- The person may ask to read the work of each agent before it joins the result (`review`); it is not the default.
- The person edits the plan before approving it, pauses one agent or all, and sees for each its time, tokens, context,
  actions and last steps.
- **The scheduler** (`scheduler.py`): missions, goals, the team, scheduled tasks, heartbeats, documents in the background and
  the project maps are its clients. One clock, one retry policy for a step that fails (twice the wait each time, five
  minutes at most), one step of a client at a time, and no client waits for another. What a person starts begins at once
  instead of at the next look, up to 5 seconds later before. The followed jobs had no loop: each has a thread for its program.
  Each client keeps its own rules for what it does next, its own attempts and its own judge: the three judges answer
  different questions, and one interface over them would have changed no behaviour.
- When one agent asks a question, no new step starts until it is answered; the turns already running end.

## Consequences

- The supervisor leaves "experimental" only when its gate passes on a small local model, or it ships "cloud only" and
  the screen says so (phase 2 exit).
- External coding agents (D-5) are profiles of kind "external program" whose worker runs their official CLI in an
  ephemeral copy (`docs/v3/ARCHITECTURE_V3.md` §5). Built on 2026-12-24 (`external_agents.py`): only the person gives one
  to an agent, never the planner nor an agent that asks for a helper.

## Alternatives rejected

- **LangGraph or CrewAI in the core**: a runtime dependency (D-2), and the persistence, isolation and merge rules of
  Lutin would have to be rebuilt around them.
- **A new supervisor beside team mode**: a fifth planner and a fourth judge.

## Way back

The switch `team_mode` stays; off, no supervisor route answers, as in 2.2. Profiles and new tables are additive (M-8).
