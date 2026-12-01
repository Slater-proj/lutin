# Lutin V2 — conflicts and decisions

The places where the six source documents ask for something that the decisions of Lutin forbid or constrain. Each entry gives a proposed decision,
which the maintainer validates. A decision that commits the future becomes an ADR, numbered from **0023** (1.0 has 0001 to 0022; checked when V2 started on 2026-12-01; 0028 is kept for team mode).
These ADRs are in `docs/adr/` with the status « Proposed » until the maintainer accepts them one by one.

Draft of 2026-11-19, `modernization` at `3a0e6b9`. Requirement IDs refer to `MASTER_REQUIREMENTS.md`, and source codes (S1 to S6, M) are defined there.

**Status.** The maintainer decided on 2026-11-19 and accepted every proposed decision as written:

| Conflicts | Decision taken | ADR to write |
|---|---|---|
| C-01 | Option A: SQLite (FTS5) is the source of truth, with versioned rows; a Markdown export; Git only optional, outside Lutin. The maintainer chose it after comparing it with Markdown + Git and with both kept in sync | 0023 |
| C-02 | Learning through proposals that the user validates (propose → validate → undo); « automatic » only for a category the user switches on, visible and undoable; off by default | 0024 |
| C-12 | One task model; missions, scheduled tasks and background jobs migrate into it, and their screens stay | 0025 |
| C-04 | Local workspaces, then ephemeral ones (copy or git worktree); Docker optional; the policy applies everywhere | 0026 |
| C-03, C-05 | Standard library only: `/api/v1` and NDJSON with a sequence number and « since »; local traces in our own format, off and redacted by default; OTLP export optional and forbidden in strict mode | 0027 |
| C-07, C-11, C-13, C-14, C-21, C-22, C-23, C-25 | Confirmed as already decided or as facts of the repository | none |
| C-08, C-15 | Studied after the V2 core; the webhook trigger of the scheduler stays in PLAN step 6.4, behind a token | later |
| C-06, C-09, C-10, C-16 to C-20, C-24, C-26, C-27 | Proposed decisions of the table below, not contested | with 0024, 0025 or 0028 where noted |

The ADRs 0023 to 0028 are still to be written, as drafts, until 1.0 is released.

## Summary

| # | Conflict | Proposed decision | ADR |
|---|---|---|---|
| C-01 | MemFS and Git-backed memory as storage (S4, S6) against no hard dependency on Git, and SQLite already chosen (ADR 0017) | SQLite (FTS5) is the source of truth, with versioned rows; a readable Markdown export; Git only as an optional export and sync | 0023 (draft) |
| C-02 | Automatic reflection, dreaming, self-improving skills, curator archiving, « auto » memory writes (S2, S3, S4, S6) against « no automatic reflection that writes memory » (ATOMIC_AGENT.md) | One propose → validate → undo cycle for memory, skills and curation; nothing written silently; « auto » only per category, by the user's choice, visible and undoable | 0024 (draft) |
| C-03 | FastAPI, Pydantic, WebSocket, OpenAPI generator, a separate agent server (S5) against no runtime dependency (ADR 0005) | `http.server`, the NDJSON stream with sequence numbers and a « since » query, standard-library dataclasses, contract tests | none (ADR 0005 applies) |
| C-04 | Docker as the default sandbox for extended rights (S6 §9D, S5) against Docker never assumed present | Local workspaces by default; ephemeral copies and git worktrees next; Docker optional, the policy applies inside it too | 0026 (draft) |
| C-05 | OpenTelemetry, plaintext append-only traces with prompts (S2, S6) against no telemetry and no plaintext traces by default | Our own local format, off by default, redacted; prompts stored only when asked; an OTLP export optional, off, forbidden in strict mode | 0027 (draft) |
| C-06 | Playwright as the browser (S2, S5) | No driven browser as a dependency; reuse `page_preview`, `web` and CDP | none |
| C-07 | Mods that change the runtime, plugin hooks, pluggable middleware, plugin memory and context providers (S3, S6) | Rejected (ATOMIC_AGENT.md); extensions add tools through the tool table; middleware means fixed stages of the runtime | none (already decided) |
| C-08 | Webhooks and an OpenAI-compatible endpoint (S2, S5) | Webhook only as a scheduler trigger behind a token, after an attack-surface study; OpenAI-compatible endpoint deferred, then off by default and under the same rights | later ADR if retained |
| C-09 | A2A, remote workspaces, remote hosts (S5, S6) against no new protocol exposed to the Internet | Only machines already paired (`machines.py`, ADR 0016) | 0028 (with team mode) |
| C-10 | Fusion with a cloud orchestrator or cloud workers, hybrid orchestration (S2, S6) against « cloud as the default seat of a multi-agent run » (rejected) | Team mode local by default on paired machines; any cloud seat opt-in, shown, forbidden in strict mode; **V2, decided by the maintainer on 2026-11-17** | 0028 (draft) |
| C-11 | Cron jobs in « automatic » mode with their own rights (S3 §13.3) against read-only scheduled tasks | Scheduled runs stay read-only; a job that must write is a mission started by a person, or waits for an approval | none (ATOMIC_AGENT.md §7) |
| C-12 | Missions, goals, kanban cards, workflows, recipes, scheduled jobs, heartbeats: up to seven task systems (S2, S3, S6) against « one task engine » | One task model (states, dependencies, budgets, attempts, history); goals, cards, recipes and scheduled runs are kinds or views of it | 0025 (draft) |
| C-13 | A desktop client, IDE integrations (S2, S5, S6) against « no Tauri or Electron shell » | The web page plus the tray; integrations as optional modules, later | none |
| C-14 | Learning Journey with a knowledge graph (S3 §8) against « votes and link graph » not retained (ATOMIC_AGENT.md §2) | The timeline comes from the version history of memory (MEMORY-003); the graph is deferred until the links are real and measured | none |
| C-15 | Encryption at rest (S4 §16.5) against a standard library that has no cipher | Study only: use the operating system's protection (DPAPI on Windows, file rights on Linux) for secrets; no home-made cipher | later |
| C-16 | A test tree in sub-folders (S2, S4) against the flat layout and `tests/lancer_tests.py` | Keep the layout; tag tests by area in a table | none |
| C-17 | Coverage targets of 85 to 90 % (S2 §13.3) against « no percentage as a goal » (M §10) | Measure coverage once the tool is accepted; no target | none |
| C-18 | Scoring the nine projects on 16 axes, and running the same tasks in every project (S6 §5, §25) against « a score without a measure is an opinion » and « never run external code » (M §5) | No scores; documented against verified-in-code; published figures quoted with their limits | none |
| C-19 | A Claude Code configuration with nine skills, seven sub-agents and hooks (S1 §3) against « no gas plant » (M §3) | Nothing created before a repeated, measured need | none |
| C-20 | Per-task token and cost tables before the work (S1 §7) against « measure first » (M §7) | One model level per task type, measured on the first phase, then refined | none |
| C-21 | New ADRs « from 0011 » (M §1) against the repository, which goes to 0022 at 1.0 | Numbering from 0023 (renumbered 2026-11-24)  | none (fact) |
| C-22 | « Team mode needs the maintainer's decision » (M §1.10) against PLAN step 6, where the maintainer already decided on 2026-11-17 that it is V2 | Recorded as decided: V2; its design still needs an ADR (0028) | none (fact) |
| C-23 | « Start coding right after the audit » (S2 to S6) against study only until 1.0 (M §0, ADR 0003) | Study only; code starts on a V2 branch from the released 1.0, after the maintainer validates the plan | none |
| C-24 | Recipes in versioned YAML (S6 §8C) against the standard library, which has no YAML parser | Recipes are saved task templates in JSON | with 0025 |
| C-25 | « Keep the existing interface » (S2 §2, S6 §3) | The existing interface is the Svelte interface under `/app/` (ADR 0002), not the old page | none (fact) |
| C-26 | Automatic approval for « trusted » skills (S3 §18.4) against the approval rules | A skill never changes approvals; trust only shortens the install review; a locked skill is read-only | with 0024 |
| C-27 | Specialist bots with separate credentials (S3 §9.2) against one user and one secret store | One secret store; each agent has a list of the secret ids it may use; no copy of a secret | with 0028 |

---

## C-01 — Where durable memory lives

**Asked.** S4 builds the whole memory engine on MemFS: Markdown files with YAML front matter, one Git repository per agent or scope, automatic
commits, branches, worktrees for concurrent writers, optional remote sync. S6 §11D asks for a « Git representation » of memory.

**Constraints.**
- Git is not always installed, and Lutin has no runtime dependency (ADR 0005).
- ADR 0017 already put conversations in SQLite with FTS5 and a versioned migration.
- The standard library has no YAML parser.
- SQLite must stay on a local disk.
- Git history keeps deleted secrets (S4 §16.2 says so itself).

**Analysis.** The value of MemFS lies in what it gives:
- inspectable memory;
- a history with diffs and restore;
- a reason and an author for each change;
- concurrent writers that never overwrite each other;
- portability.

SQLite gives all of this without Git:
- a `memory_versions` table (who, source, reason, diff of the text, time) gives the history and the restore;
- transactions and per-agent draft rows give the concurrency;
- a Markdown export gives the inspection and the portability.

Git worktrees for memory would add a second persistence beside ADR 0017, and an extra program to install. Removing a secret from SQLite is
`DELETE` + `VACUUM`. Removing it from Git means rewriting the history.

**Proposed decision (ADR 0023, draft).**
1. Durable memory lives in the SQLite store of ADR 0017, in new tables that the next schema migration adds.
2. Every change is a version row: author (user, model, which agent), source (conversation, mission, import), reason, before and after.
3. The memory centre shows the history and restores any version (MEMORY-003).
4. A Markdown export (one file per scope, a front matter in a simple key/value form) is readable and can be committed to Git by the user. Importing it back is a separate, validated step.
5. Concurrent writers write drafts. Drafts are merged by code in a transaction, and a contradiction is raised, never merged silently (MEMORY-017).

Way back: the tables are new and nothing in 1.0 depends on them. Dropping them returns to 1.0 behaviour, and the migration's backup restores 1.0 data.

## C-02 — Learning without writing behind the user's back

**Asked.** Reflection after missions (S2 §6.4), a learning loop that records lessons and procedures (S3 §4), skills created and improved by the agent
(S3 §5.4-5.5), a curator that archives (S3 §6), dreaming (S4 §11, S6 §11C), and automatic memory writes for low-risk categories (S3 §7.7).

**Constraints.** ATOMIC_AGENT.md §2 did not retain automatic reflection that writes memory by itself, with its reason: a small local model writes wrong
memories, and a wrong memory is read as truth for months. M §1 allows these features **as proposals**.

**Analysis.** The sources themselves ask for validation in many places:
- S3 §4.4: never turn a hypothesis into a certainty;
- S3 §5.4 step 12: submit for validation;
- S4 §11.4: a second agent's review is not the user's approval;
- S6 §11C: important changes inspectable and undoable.

The conflict is about the default, not about the feature.

**Proposed decision (ADR 0024, draft).**
1. One cycle for every learned thing (fact, preference, lesson, procedure, skill, skill version, curator action, memory reorganisation):
   *proposed* → *validated* or *refused* → *undone* if needed. Proposals are stored with their source and evidence.
2. Nothing reaches memory or the skills catalogue without a validation, with one exception: a category the user has switched to « automatic ». Each
   automatic write is still visible, listed and undoable. Secrets and sensitive information are never in an automatic category.
3. Reflection and the curator are background jobs that only produce proposals. They are bounded (LEARNING-016), off by default, and work locally or not at all in strict mode.
4. A second-model review may filter proposals before the user sees them. It never validates.
5. A locked skill is read-only for the model and the curator. A skill never changes approvals (C-26).

Way back: proposals are rows. Disabling the features leaves the validated items in place; undo restores the earlier version.

## C-03 — A contract without libraries

**Asked.** S5 asks for FastAPI, Pydantic models, WebSocket streaming, an OpenAPI document and a separate agent server.

**Constraint.** ADR 0005: the standard library only at run time (`http.server`, NDJSON).

**Proposed decision.**
- `/api/v1` and the NDJSON stream stay.
- Each event gets a monotonically increasing sequence number per conversation, and the stream accepts « since N », so that a client recovers what it missed (API-002).
- Types are standard-library dataclasses. Contracts are checked by contract tests against the real server (PLAN step 2), and an API document is written by hand from the route table.
- There is no second server: the runtime of ADR 0015 is the agent server.

No new ADR: this applies ADR 0005. The sequence and « since » design goes into ADR 0027.

## C-04 — Isolation of execution

**Asked.** Docker workspaces with full hardening (S5 §14). Agent Zero, through S6 §9D, says « by default, Docker for tasks that need extended rights ».

**Constraints.** Docker is never assumed present; this machine has neither Docker nor WSL; Docker does not make a command safe.

**Proposed decision (ADR 0026, draft).**
1. Workspace kinds: local (today), ephemeral (a copy, or a git worktree when the folder is a repository, destroyed at the end and never touching the original), Docker (optional, detected), remote (paired machines only, C-09).
2. The approval rules, the hardline list and the network guard apply in every kind; a container never relaxes them.
3. A task that needs extended rights runs in an ephemeral workspace by default, with Docker when it is available and the user chose it.
4. Docker tests run only on a Linux CI runner that has Docker, and are reported as such (MIGRATION-005).

## C-05 — Traces

**Asked.** Append-only traces of everything, prompts included (S2 §9.1); OpenTelemetry spans (S6 §13C).

**Constraints.** No telemetry; traces in plaintext by default were not retained (ATOMIC_AGENT.md §2, §10); strict offline mode.

**Proposed decision (ADR 0027, draft).**
- One local event and trace format, extending the observatory: ids, correlation, sequence (C-03), category, duration, status.
- Metadata on by default (no content). Prompts and tool results are stored only when the user turns tracing on, are redacted of secrets, and are kept next to the conversation they belong to, with a retention limit.
- An OTLP export is optional, off by default and refused in strict mode.

## C-06 to C-27

These need no long analysis: the table above gives the decision.

Four of them apply an earlier decision:
- C-07: plugin hooks and runtime mods were already rejected in ATOMIC_AGENT.md §6;
- C-11: scheduled runs stay read-only (ATOMIC_AGENT.md §7);
- C-13: desktop shells were already rejected (ATOMIC_AGENT.md §10);
- C-14: the link graph was already rejected (ATOMIC_AGENT.md §2).

Four are facts of the repository:
- C-21: ADR numbering;
- C-22: team mode already decided for V2;
- C-23: study only until 1.0;
- C-25: the existing interface is the Svelte one.

Three wait for the ADR they belong to:
- C-24 and C-26 with ADRs 0024 and 0025;
- C-27 with ADR 0028.

## C-12 — One task model (ADR 0025, draft)

**Asked.** A task tree (S2 §5.2), persistent goals (S3 §11, S6 §14A), a kanban with claims (S3 §14), workflows (S6 §13A), recipes (S6 §8C),
cron jobs (S3 §13), heartbeats (S3 §12), a mission centre (S6 §18). Lutin 1.0 already has missions, scheduled tasks and background jobs, each with its own storage.

**Constraint.** M §6: one runtime, one persistence. S3 §12 itself asks not to confuse heartbeat, cron, goal and mission, so they keep their own **behaviour**.

**Proposed decision.**
1. One table of tasks in the SQLite store: id, kind, parent, dependencies, criteria, budget, attempts, state (the states of RUNTIME-007), history, owner, workspace.
2. The kinds are mission, goal, scheduled run, card, background job, and later heartbeat. A recipe is a saved template that creates a task.
3. The existing missions, scheduled tasks and background jobs migrate into it with the next schema migration (MIGRATION-001). Their screens stay and read the new table.
4. Workflows are dependencies between tasks. There is no second engine.

Way back: the migration keeps the old files in its backup; one release may read both.

## C-10 and C-09 — Team mode on paired machines (ADR 0028, draft, written when the design starts)

**Already decided** by the maintainer on 2026-11-17: team mode is V2. **To design:**
- roles (planner, workers, judge), with the rules of ATOMIC_AGENT.md §8: the planner never edits, workers cannot delegate nor write memory;
- workers as tasks of kind mission (C-12), on paired machines or in sequence on one;
- isolation by ephemeral workspace (C-04);
- acceptance by the project's own checks, then a review turn (RUNTIME-015);
- budgets in hours, steps and machines;
- local by default, any cloud seat opt-in and shown, none in strict mode;
- secrets: one store, a per-agent list of allowed ids (C-27).

**Prerequisite:** the evaluation suite (QUALITY-001) shows that it beats a single agent on the target hardware; on one graphics card it may not.

## What the maintainer was asked

Answered on 2026-11-19 (see the status table at the top):

1. The proposed decisions C-01 to C-05 and C-12: all validated as proposed.
2. The « already decided » entries and the « facts »: confirmed.
3. The deferred items C-08 and C-15: studied after the V2 core.
