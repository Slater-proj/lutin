# Lutin V2 — implementation plan

> **Study page, written before the build.** Dates and wording are those of the study; what was built, and what was not, is in [PROGRESS.md](PROGRESS.md).

V2 study 9, first draft, written on 2026-12-01 on `lutin/v2.0` (base `21858d5`). It turns `V2_PLAN.md` §6 into tasks, corrected by the
code check of 2026-12-01 (`BASELINE_AND_FEATURE_MAPPING.md`, `MASTER_REQUIREMENTS.md`). No date is given: a phase ends on its exit
criteria (`TEST_AND_SECURITY_PLAN.md` §3), not on a calendar. **Validated by the maintainer on 2026-12-01** (step 8), with its corrections and the order of phase 1.

Levels (`MODEL_AND_BUDGET.md`): N0 scripts, N1 Haiku 5.5, N2 Sonnet 5.5, N3 Opus 5.5, N3+ Fable 5.2 (final-diff reviews only).
Risk: L low, M medium, H high (the register is `ARCHITECTURE.md` §7).

## 0. Corrections to `V2_PLAN.md` §6 from the code

| Plan item | What the code shows at `21858d5` | Change |
|---|---|---|
| F-5 « split `api_v1.py`; node protocol in its own module with its own rights table » | `api_v1/` is already a package of 20 files; `machines/node.py` has its own `RIGHTS` | Done in 1.x; dropped from phase 1 |
| F-3 « one application context » | `app_context` is at stage 1; the work folder is one `ROOT` for the process and a turn in another folder waits (`WORKSPACE_CONFLICT`) | Split: F-3a work folder per turn, F-3b the other globals |
| — | Children inherit Lutin's whole environment (SECURITY-006, -011) | New F-7, with command safety |
| — | Secrets detector needed by traces (phase 1), memory (3) and proposals (4) | New F-8, in phase 1 |
| — | One turn per conversation is refused, not queued (RUNTIME-002) | New F-9 |
| — | An autonomous mission meets « ask » with nobody present (SECURITY-014); no read-only remote mode (SECURITY-017) | New L-8 and L-9 |
| Diagram « engines in two tiers » | ADR 0031 withdrawn (D-3) | `ARCHITECTURE.md` replaces the diagram |

## 1. Phase 1 — Foundations

Exit: suite green; evaluation baseline on 1.x behaviour; every process start goes through one decision; a reconnecting client gets what it
missed; an interrupted call is never re-run. Release: `2.0.0a1` on the `next` channel.

| ID | Work | Req. | ADR | Depends | Risk | Tests first | Acceptance | Level, effort |
|---|---|---|---|---|---|---|---|---|
| F-1 | Evaluation suite: scripted long tasks on the fake engine (plan, tools, approvals, stop, crash), a score per task; opt-in run on one real small model | QUALITY-001 | — | — | M | The suite runs on 1.x code and records a baseline | Baseline file committed; rerun gives the same score | N3 design, N2 build; high |
| F-2 | Turn recorder and replayer: a recorded turn is replayed on the fake engine and fails when the prompt sent drifts | QUALITY-002 | 0013 | F-1 | L | A recorded turn with a changed prefix fails | 10 recorded turns from the evaluation tasks replay | N2; medium |
| F-3a | Work folder per turn: the turn carries its root, tools resolve against it, `WORKSPACE_CONFLICT` disappears | RUNTIME-002, EXECUTION-003 | 0014 | F-1 | H | Two conversations in two folders run at once and each tool sees its own root | Full suite and evaluation not worse; `safe_path` tests per root | N3; high |
| F-3b | Other module globals into the application context, stage by stage; suite toward one process | RUNTIME-002 | 0014 | F-3a | H | Each stage keeps the suite green | Suite time measured before and after | N3 design, N2 stages; high |
| F-4 | One command-safety module: tokenizer (cmd, POSIX) and `decide`; every process start goes through it; allowlist with the configurator right | SECURITY-001, -003 | 0033 | F-1 | H | Table of commands with the 1.0 audit findings and bypass attempts in both shells; call-site test | Every call site listed and covered; N3+ review of the final diff | N3; high; N3+ review |
| F-7 | Minimal environment for children: commands, MCP servers, checks | SECURITY-006, -011 | 0033 | F-4 | M | A child lists its environment: no `LUTIN_*`, no token, only given secrets | Same behaviour for allowed programs (git, python, node) | N2; medium |
| F-8 | Shared secrets detector | SECURITY-008, -010 | 0023, 0027 | — | M | Known shapes (keys, tokens, PEM, connection strings) found; ordinary text not | Used by traces in F-6 | N2; medium |
| F-6 | Events: envelope, `seq` per conversation, `since`, stored and bounded, interrupted calls get a synthetic result, trace levels | RUNTIME-005, -009, -011, API-002, OBS-001..-003 | 0027 | F-3a, F-8 | H | Contract test per event type; reconnect with `since`; killed process mid-call | Stream unchanged for a client that ignores `seq`; migration M-2 forward and back | N3; high |
| F-9 | Queue per conversation: one mutation at a time, in order, bounded | RUNTIME-002 | 0015 | F-3a | M | Two sends on one conversation are serialised; two conversations do not interfere | The page shows « queued » instead of a refusal | N2; medium |

## 2. Phase 2 — Long work that holds

Exit: a long task survives a killed process and resumes without repeating an action; every write tool has an undo test; M-3 forward and
back; evaluation not worse than phase 1. Release: `2.0.0a2`.

| ID | Work | Req. | ADR | Depends | Risk | Tests first | Acceptance | Level, effort |
|---|---|---|---|---|---|---|---|---|
| L-1 | One task model; missions, scheduled tasks and jobs migrate (M-3, backup, dual write for one release) | RUNTIME-007, MIGRATION-001..-003 | 0025 | F-6, F-9, F-4 | H | Migration on fixtures built by the 1.x code; 1.x reads the migrated data | Screens unchanged for the person; N3+ review of the migration diff | N3; high; N3+ review |
| L-2 | Recovery after a crash from the last safe step; budgets in one place | RUNTIME-009, -010 | 0025, 0027 | L-1 | H | Killed process at each step kind | Never repeats a non-idempotent action; asks when the outside state cannot be checked | N3; high |
| L-3 | Undo a turn: checkpoints of files a turn changed, restore in one action | EXECUTION-007 (part), SECURITY-004 | 0030 | F-6 | M | Every write tool has an undo test; a file changed since is left alone | Size budget and retention settings | N2; medium |
| L-4 | Visible plan approved before long work, ticked as it goes | RUNTIME-006 | 0032 | L-1 | M | Plan step can read, not write; approval, edit, refusal | Evaluation not worse on small models; off for short turns | N2; medium |
| L-5 | `lutin run "task" --json` | API-001 | 0015 | F-6 | L | NDJSON on stdout, exit code from the result; « ask » refused without a rule | Usable by the evaluation suite | N2; low |
| L-6 | Large tool results offloaded and read in parts; kept only if measured better | MEMORY-010 | 0018 (amend) | F-1 | M | Measure on small windows | Kept or dropped by the measure, with the numbers | N2; medium |
| L-7 | No-progress guard: repeated calls, errors, searches → warn, then stop | RUNTIME-008 | — | F-6 | L | Scripted loops on the fake engine | Extends `loop_detection` | N2; low |
| L-8 | Unattended « ask » ends with an explicit result instead of waiting | SECURITY-014 | 0025 | L-1 | M | An autonomous mission meets a hardline command | Task goes to `blocked` with the reason; notification sent | N2; low |
| L-9 | Read-only mode for a remote client | SECURITY-017 | — | — | M | A read-only device cannot send, approve or configure | The access page sets the mode per device | N2; medium |

## 3. Phase 3 — Projects and memory

Exit: every memory change has a version; a project exported and imported back is identical; memory benchmark baseline. Release: `2.0.0a3`.

| ID | Work | Req. | ADR | Depends | Risk | Tests first | Acceptance | Level, effort |
|---|---|---|---|---|---|---|---|---|
| P-1 | Projects: folder, `AGENTS.md` then `CLAUDE.md`, documents, memory scope, preset, secret ids, conversations (M-4) | MEMORY-004, EXECUTION-003 | 0029 | F-3a, P-2 | H | Work folders become projects; injection tests on `AGENTS.md` | « No project » still works | N3 design, N2 build; high |
| P-2 | Durable memory in the store, a version per change, restore, Markdown export (`MEMOIRE.md` kept as an export) | MEMORY-002, -003, -018, -007 | 0023 | F-6, F-8 | H | Static test: one writer; migration of notes; secrets refused | 1.x reads current notes after M-4 | N3; high |
| P-3 | Memory centre: browse, provenance, versions, restore, delete | UI-002 | 0023 | P-2 | M | Interface tests (Vitest, browser) | Delete for real says it cannot be undone | N2; medium |
| P-4 | Small always-in-context core plus an index per scope | MEMORY-012 | 0023 | P-2 | M | Size bounds per window | Evaluation not worse | N2; medium |
| P-5 | Memory benchmark on a fixed dataset | MEMORY-014 | — | P-2 | L | — | Baseline recorded | N2; low |
| P-6 | Context identifier per compiled request | MEMORY-011 | 0013 | F-6 | L | A memory change during a turn does not alter it | The identifier is in the turn's events | N2; low |
| P-7 | Vectors in the store: one index across conversations and projects, fused with the word search; `donnees/embeddings/*.json` imported (M-4) (`TECH_WATCH.md`) | MEMORY-012 | 0023 | P-2 | M | Same recall results as the JSON files on the fixtures | Time measured at 50 000 passages, written in PROGRESS | N2; medium |
| P-8 | Optional reranker served by llama-server (`--reranking`) before passages enter the window (`TECH_WATCH.md`) | MEMORY-012 | 0013 | P-5, P-7 | L | Fake reranker endpoint; absent reranker changes nothing | Kept only if the memory benchmark improves, with the numbers | N2; low |

From `TECH_WATCH.md` (2026-12-04): P-2 draws facts after a turn as add / update / delete / nothing (Mem0's method), keeps a fact's
validity as « from … until … » (Graphiti's idea) and its links in `entities` / `relations` tables; P-5 measures context precision,
context recall and faithfulness on fixed fixtures (RAGAS's metrics, no model judge in CI).

## 4. Phases 4 to 8 (tasks as in `V2_PLAN.md` §6)

| Phase | Tasks | Release | Notes |
|---|---|---|---|
| 4 — Learning under control | A-1 proposals, A-2 versioned skills with the gate where files are written (N3+ review), A-3 curator, A-4 learning centre; M-6 (M-5 went to P-7's vectors) | `2.0.0a4` | Bypass through the `ecrire` tool must fail |
| 5 — Open ecosystem | E-1 MCP trial for ComfyUI and ACE-Step (ADR 0034), E-2 one engine contract (D-3), E-3 recipes, E-4 invisible characters, E-5 llama.cpp: draft model, MoE offload, slot save and restore, quantisation advice (each kept when measured), E-6 code map: references ranked, Tree-sitter optional with the expressions as fallback (`TECH_WATCH.md`) | `2.0.0a5` | Add-ons are removed only after their server passes the trial |
| 6 — Execution isolation | X-1 ephemeral workspaces, X-2 Docker optional (Linux CI only), X-3 followed jobs | `2.0.0b1` | |
| 7 — Team mode | ADR 0028 (N3+ for the ADR), then build | in 2.0 only through the gate | Gate D-2 |
| 8 — Industrialisation | Nightly benchmarks, compatibility matrix, packaging, docs, `2.0.0rc1`, then 2.0 | `2.0.0` | One N3+ review of the release diff |

## 5. The other requirements (D-1: all 134 in V2.0)

The rows above carry the core (about 45 requirements with the corrections). The rest join the phase of their domain, and get a task ID when
that phase starts, so that no task is invented before its dependencies exist:

| Domain | Phase |
|---|---|
| RUNTIME | 1, 2 |
| SECURITY | with the surface they protect (1 to 6) |
| MEMORY | 3 |
| LEARNING | 4, 5 (recipes) |
| EXECUTION | 2 (undo), 6 |
| PROVIDER | 5 |
| OBS | 1 (events), 8 (reports) |
| API | 1, 2 |
| MIGRATION | 2, 3, 8 (matrix) |
| QUALITY | 1, 8 |
| UI | with the centre of each phase (2 to 5) |

## 6. The first task, ready to start after validation

**F-1, evaluation suite.** Shape validated on 2026-12-01. First increment built the same day: 11 tasks, see `EVAL_BASELINE.md` (the
suite lives in `tests/eval/` and `tests/test_eval_suite.py`; `tests/test_evaluation.py` was already the ADR 0018 evaluation). Planned shape:
- `tests/eval/` holds tasks as JSON (goal, scripted engine answers, expected tool calls, expected final state of a temporary folder) and a
  runner that starts Lutin on the fake engine with a fresh `LUTIN_HOME`.
- First ten tasks, taken from what 1.x already does: read and summarise a file; edit with approval; refuse a hardline command; stop
  mid-turn; resume a mission after a killed process; a long conversation that keeps its progress sheet; a scheduled run that stays
  read-only; a web search in strict offline mode (must refuse); an MCP tool not yet allowed (must not be offered); a command with a
  timeout.
- Output: a score per task and a JSON report; `docs/v2/EVAL_BASELINE.md` records the 1.x baseline with its commit.
- No real model in the default run; `LUTIN_EVAL_REAL=1` runs the same tasks on one small local model, reported apart.
