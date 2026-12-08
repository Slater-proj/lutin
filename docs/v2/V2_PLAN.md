# Lutin V2.0 — objective and plan

> **Study page, written before the build.** Dates and wording are those of the study; what was built, and what was not, is in [PROGRESS.md](PROGRESS.md).

Written on 2026-11-24 from the study of 2026-11-19 (`MASTER_REQUIREMENTS.md`, `CONFLICTS_AND_DECISIONS.md`, `COMPETITIVE_ANALYSIS.md`), the audit of
1.0 (`AUDIT_1_0.md`) and a wider look at similar applications (section 4). It is a **proposal**: nothing here is decided until the maintainer says so,
and the decisions of 2026-11-19 stand unless section 3 gives a new argument. No date is given; phases end on exit criteria.

## 0. Decisions of the maintainer (2026-11-24) — they prevail over the proposals below

| # | Decision | Effect on this plan |
|---|---|---|
| D-1 | **All 134 requirements are in V2.0** (not the ~35 proposed) | Phases 1-8 keep their order as the priority order; the requirements outside the core are scheduled in the phase of their domain. V2.0 ships when all are done; a pre-release on the `next` channel closes each phase so work reaches users without waiting |
| D-2 | Team mode designed in V2, shipped in V2.0 only if measured better than one agent (as proposed) | Phase 7 gate unchanged |
| D-3 | **Keep managing the five engines** (no two tiers) | ADR 0031 withdrawn; phase 5 E-2 becomes one engine contract shared by the five managed engines plus connected OpenAI-compatible servers |
| D-4 | Integrations: MCP servers under a measured trial (revised 2026-11-25) | The six add-ons (X, Courriel, Telegram, ComfyUI, VoiceStudio, ACE-Step) stay in 1.x. For ComfyUI and ACE-Step, the add-on and an MCP server run side by side with the same approvals and the same memory handling; criteria and thresholds are written before the trial; one path is kept at its end date. Telegram, Courriel and X join the trial only once their rules have an MCP form. ADR 0034, phase 5 E-1 |
| D-5 | Projects are the unit of work (as proposed) | ADR 0029, phase 3 P-1 |
| D-6 | « Undo this turn » (as proposed) | ADR 0030, phase 2 L-3 |
| D-7 | Visible plan, approved before long work (as proposed) | ADR 0032, phase 2 L-4 |
| D-8 | Read `AGENTS.md`, then `CLAUDE.md` (as proposed) | ADR 0029 |
| D-9 | `lutin run --json` (as proposed) | Phase 2 L-5 |
| D-10 | One command-safety module (as proposed) | ADR 0033, phase 1 F-4 |
| D-11 | Offloading of large tool results, kept only if measured better (as proposed) | Phase 2 L-6 |
| D-12 | Lutin as an MCP server in V2.x (as proposed) | Unchanged |

Also decided for 1.0 the same day: the commands without approval, disabled tools and command timeout need the configurator right; release.yml
publishes the image after the GitHub Release (checked by the maintainer on a test branch); the remaining 1.0 docs are finished.

## 1. Where V2 starts

- 1.0 is finished on the code side (step 7 closed, 15 defects fixed in the final review, suite green), not yet released (`main` untouched).
- The V2 study gives 134 requirements, 27 conflicts decided, 5 ADR drafts (now numbered 0023 to 0027, since 1.0 took 0020 to 0022).
- The audit gives the structural debts that V2 must pay **before** adding features: four command-safety layers, global mutable state, a
  4,400-line HTTP module, a wide engine surface (`AUDIT_1_0.md` §4).

## 2. The objective

> **Lutin V2 is the local assistant you can leave working for hours on your own files, on an ordinary PC, that you can always undo, and that
> gets better with use only when you say yes.**

Three outcomes, each measurable at the end of V2.0:

| Outcome | Measured by |
|---|---|
| **Long work that holds** — a task survives a restart, a crash, a context cut; nothing runs twice; every file change of a turn can be undone | The evaluation suite (QUALITY-001): long tasks on the fake engine and on one real small model; crash-and-resume tests; an undo test per tool that writes |
| **Your projects, your memory** — a project carries its folder, instructions, documents, memory and model; memory is versioned and inspectable | Memory benchmark (MEMORY-014) on a fixed dataset; every memory change has a version and can be restored |
| **Open, without trusting blindly** — integrations are MCP servers and skills under one approval policy; nothing reaches the runtime | Security suite: every new surface goes through `approval_rules` and the tool table, with bypass tests; strict offline mode tested with the network blocked |

What V2.0 is **not**: a cloud product, a multi-user server, a desktop shell, a platform for plug-ins that change the runtime.

## 3. Taking a step back: keep, cut, rethink

The study kept 134 requirements. For one maintainer, a standard library and one graphics card, that is a gas plant: V2.0 cannot do all of them
well. The proposals below cut the scope to what serves the objective, and question five things 1.0 does, where others do better or where the
cost is out of proportion. Each is a **decision for the maintainer** (D-1 to D-12).

| # | Proposal | Why (new argument) | Effect |
|---|---|---|---|
| **D-1** | **V2.0 = about 35 requirements** (section 6), the rest V2.x | 134 requirements at one maintainer's pace is years; every requirement left half-done costs more than one not started | Kanban, heartbeats, bots, A2A, learning journey, workflow engine, computer use, IDE modules go to V2.x or stay rejected |
| **D-2** | **Team mode: designed in V2, shipped only if measured better** | Already decided for V2 (2026-11-17). New argument: 1.0 runs one turn per graphics card (`CONCURRENT_TURNS`); on one card, several agents run in sequence and each pays the context again. C-10 already says the evaluation suite must show a gain first | ADR 0028 written in phase 7; shipped in V2.0 only if QUALITY-001 shows it beats one agent on the target hardware, else V2.1 |
| **D-3** | **Engines in two tiers**: *managed* (Ollama, llama.cpp: install, start, update, measure) and *connected* (any OpenAI-compatible server: LM Studio, TabbyAPI/ExLlamaV3, vLLM, Jan, a paired machine): address, models, health, nothing installed | About 4,000 lines install and run engines, more than the agent; each installer breaks with upstream releases. Every serious runner now speaks the OpenAI API (ADR 0020 already treats engines the same way) | ExLlamaV3 and LM Studio installers and Colibri leave the core (kept as connected engines or an optional recipe); less code to keep alive |
| **D-4** | **Integrations: MCP servers under a measured trial** (the six add-ons: X, Courriel, Telegram, ComfyUI, VoiceStudio, ACE-Step; the « livres » of the first draft means « livrés », not books) | Each add-on has its own network code and secrets; MCP is now the common way (Goose, Claude, OpenHands, Open WebUI), and public MCP servers already exist for all six. But the add-ons are not alike: ComfyUI frees the graphics memory and stops itself after each image (needed on modest PCs), Telegram, Courriel and X carry their own approval rules, ACE-Step and VoiceStudio are thin clients. An MCP server does none of that by itself | Revised 2026-11-25: the six stay in 1.x. For ComfyUI and ACE-Step, the add-on and an MCP server run side by side, with the same approvals and the same memory handling; criteria and thresholds (success, memory, time, approvals, maintenance, security) are written before the trial; one path is kept at a fixed end date. Telegram, Courriel and X join the trial only when their rules have an MCP form. Secrets stay in one store (C-27). ADR 0034 |
| **D-5** | **Projects become the unit of work**: folder + instructions (`AGENTS.md`) + documents + memory scope + model preset + secrets list + conversations | ChatGPT/Claude Projects, Open WebUI knowledge, AnythingLLM workspaces, Agent Zero projects all converge on it; Lutin already has workspace folders, a Projects screen and memory scopes in the study (MEMORY-004, EXECUTION-003) | One concept instead of four; memory scopes, per-project secrets and presets fall out of it |
| **D-6** | **Undo a turn**: each turn records the files it changes (before/after, in the data folder); one button restores them | Claude Code's rewind, Cline and Cursor checkpoints made this the expected safety net; Lutin already backs a file up before an edit and has a change review | EXECUTION-007 in its cheap form (files a turn touched), before whole-workspace snapshots |
| **D-7** | **A visible plan, approved before long work** (plan mode): the progress sheet becomes a plan the user sees, edits and approves; steps tick as they are done | Claude Code plan mode, Cline Plan/Act, Deep Agents todos; Lutin's progress sheet already holds goal, plan and step (ADR 0019) but the user does not steer it | RUNTIME-006 without a second plan store |
| **D-8** | **Read `AGENTS.md`** (and `CLAUDE.md` when present) as project instructions | A convention shared by Codex, Cursor, Gemini, Claude Code, Goose; Lutin already imports Claude projects | Small; makes Lutin work in repositories prepared for other agents |
| **D-9** | **`lutin run "task" --json`**: one turn or one task without the page, events as NDJSON on stdout, exit code from the result | Claude Code `-p`, Codex `exec`, Goose `run`; the evaluation suite and the scheduler need it anyway; ADR 0015 already gives one entry | API-001 in its simplest form; scripts and CI can use Lutin |
| **D-10** | **One command-safety module**: one tokenizer, one decision (hardline > deny > ask > allow > read-only), used by every path | Three of the audit's security findings live in the gaps between four layers | Removes a class of bug before V2 adds surfaces (MCP, tasks, workers) |
| **D-11** | **Large tool results go to a file the model reads in parts** (share of the window, head and tail preview, honest note) | Deep Agents' mechanism, read in code (`COMPETITIVE_ANALYSIS.md` level 2 §1); Lutin truncates | Measured on small windows before it is kept (ADR 0018) |
| **D-12** | **Lutin as an MCP server** (V2.x, off by default, stdio only): its memory search and documents offered to other local clients | Interop the other way: Claude Desktop, VS Code, Zed can use Lutin's local knowledge without a cloud copy | Only after D-4 and the security suite; never a write tool without the same approvals |

**Kept deferred**, with the reason renewed:
- **OpenAI-compatible endpoint** (C-08): Ollama, LM Studio and llama.cpp already give one for the models; Lutin's value is the agent around them, and
  an agent behind a chat-completions endpoint hides its approvals. D-9 and D-12 give the interop without that cost.
- **Encryption at rest** (C-15), **webhooks** (C-08): unchanged.

**Rejected again** (decided before, no new argument): plug-in hooks and runtime mods, a Tauri or Electron shell, a link graph in memory, the cloud
as the default seat of a multi-agent run, telemetry, the model rating the risk of its own calls, automatic memory merge without review.

## 4. What similar applications do better (beyond the nine)

The study of 2026-11-19 read nine agent projects. Lutin is also judged against the local chat applications people install instead. This table
comes from their public documentation as known on 2026-11-24; **nothing was run or read in code** (level 1 of the study's method).

| Application | What it does better | For Lutin | Decision |
|---|---|---|---|
| Open WebUI | Knowledge collections with hybrid retrieval and **citations** shown under the answer; model presets per use; artifacts | Citations: Lutin's recall already finds passages — show them as sources | V2.x (MEMORY-009 with citations) |
| LM Studio, Jan | Model management that **fits the hardware first** (estimate before download), OpenAI server built in | Lutin already rates fit; the server part is D-3 « connected » | Covered / D-3 |
| AnythingLLM | **Workspaces** that scope documents, memory and agent skills | D-5 | V2.0 |
| ChatGPT / Claude apps | **Projects** with instructions and files; memory the user can see and delete; canvas/artifacts | D-5; memory centre (UI-002); Lutin's diagram frame (ADR 0011) is the start of artifacts | V2.0 (projects, memory centre) |
| Claude Code, Codex CLI, Gemini CLI | **Plan mode**, **rewind**, `AGENTS.md`/`CLAUDE.md`, headless mode, sub-agents with a clean context, hooks | D-6, D-7, D-8, D-9; sub-agents in team mode; hooks stay rejected (C-07) | V2.0 except sub-agents |
| Cline, Cursor | **Checkpoints** per step with a diff; approval per file change | D-6; Lutin already shows a diff before an edit | V2.0 |
| Aider | Repository map for code context; one commit per change | Repository analyser (EXECUTION-008) as a tool; commit per accepted change as an option of a project | V2.x |
| Goose (also in the nine) | Recipes with typed parameters and checks; everything an extension is MCP | D-4; recipes in ADR 0025 (task model) | V2.0 (MCP), V2.x (recipes) |
| Ollama | One-line install, a registry, the de facto local API | Lutin manages it; keep Ollama as the default managed engine | Covered |

Where Lutin is **already ahead** and must stay so: strict offline mode tested with the network blocked; approvals enforced in code, never by a
prompt; a hardline list no rule overrides; works on a 4,096-token window (ADR 0018, 0019); paired machines without a cloud; no runtime dependency.

## 5. Target architecture (summary; `ARCHITECTURE.md` is written in phase 1)

```
            page (Svelte)    lutin run / chat    scheduler    paired machine    MCP clients (V2.x)
                   \               |                 |               |               /
                    +------------- run_turn / run_task (ADR 0015, one entry) --------+
                                   |
        +-------------+------------+-------------+--------------+---------------+
        | task model  | event log  | context     | command      | tool table    |
        | (ADR 0025)  | seq+since  | compiler    | safety, one  | (ADR 0010)    |
        |             | (ADR 0027) | (ADR 0013,  | decision     |  + MCP tools  |
        |             |            |  0018/0019) | (ADR 0033)   |  (D-4)        |
        +-------------+------------+-------------+--------------+---------------+
                                   |
            SQLite store (ADR 0017): conversations, events, tasks, memory versions (ADR 0023), proposals (ADR 0024), checkpoints (ADR 0030)
                                   |
            engines: managed (Ollama, llama.cpp) | connected (any OpenAI-compatible server, paired machines)  (ADR 0031)
```

One application context (ADR 0014) replaces module globals, so tests run in one process and sessions can run side by side.

## 6. Phases

Each phase ends on its exit criteria, with the full suite green and the documents updated. Every new feature arrives **off by default**, with its
own switch and its way back (MIGRATION-004). Requirement IDs refer to `MASTER_REQUIREMENTS.md`; models to `MODEL_AND_BUDGET.md`.

### Phase 0 — Release 1.0, then open V2 (maintainer)

- Finish the 1.0 docs (FEATURES, menus), the screen trials, the merge to `main`, the release. Create the `v2` branch **from the 1.0 tag**.
- Move `docs-v2/` to `docs/v2/`, put ADRs 0023-0034 in `docs/adr/` as « Proposed ».
- Exit: 1.0 released and validated; V2 branch exists; documents committed.

### Phase 1 — Foundations (nothing visible, everything depends on it)

| ID | Work | Req. | ADR | Model |
|---|---|---|---|---|
| F-1 | Deterministic evaluation suite: long tasks on the fake engine, an opt-in run on one real small model | QUALITY-001 | — | Opus 5.5 design, Sonnet 5.5 build |
| F-2 | Turn recorder and replayer that fails when the prompt drifts | QUALITY-002 | — | Sonnet 5.5 |
| F-3 | One application context: module globals out, tests in one process (suite from 15 min toward 3) | RUNTIME-002 | 0014 | Opus 5.5 |
| F-4 | One command-safety module (tokenizer + decision), every path through it, bypass tests | SECURITY-001, -003 | 0033 | Opus 5.5, Fable 5.2 review |
| F-5 | Split `api_v1.py` by domain; node and relay protocol in its own module with its own rights table | API-004 | — | Sonnet 5.5 |
| F-6 | Events with a sequence and « since », persisted; interrupted calls get an « interrupted » result, never a re-run | RUNTIME-005, -009, API-002 | 0027 | Opus 5.5 |

Exit: suite green in one process; evaluation suite gives a baseline on 1.0 behaviour; every command path goes through one decision; a client
that reconnects receives what it missed.

### Phase 2 — Long work that holds

| ID | Work | Req. | ADR | Model |
|---|---|---|---|---|
| L-1 | One task model; missions, scheduled tasks, background jobs migrate into it (backup first, both read for one release) | RUNTIME-007, MIGRATION-001..003 | 0025 | Opus 5.5, Fable 5.2 review of the migration |
| L-2 | Recovery after a crash: tasks resume from their last safe step; budgets in one place | RUNTIME-009, -010 | 0025, 0027 | Opus 5.5 |
| L-3 | Undo a turn: files a turn changed restored in one action | EXECUTION-007 (part) | 0030 | Sonnet 5.5 |
| L-4 | Visible plan, approved before long work, ticked as it goes | RUNTIME-006 | 0032 | Sonnet 5.5 |
| L-5 | `lutin run --json` | API-001 | — | Sonnet 5.5 |
| L-6 | Large tool results offloaded and read in parts, kept only if measured better | MEMORY-010 | 0018 (amend) | Sonnet 5.5 |
| L-7 | No-progress guard: repeated calls, errors, searches → warn, then stop | RUNTIME-008 | — | Sonnet 5.5 |

Exit: a long task survives a killed process and resumes without repeating an action; every write tool has an undo test; evaluation suite not
worse than the phase 1 baseline.

### Phase 3 — Projects and memory

| ID | Work | Req. | ADR | Model |
|---|---|---|---|---|
| P-1 | Project = folder, `AGENTS.md`, documents, memory scope, model preset, secret ids, conversations | MEMORY-004, EXECUTION-003 | 0029 | Opus 5.5 design, Sonnet 5.5 build |
| P-2 | Durable memory in SQLite with a version per change, restore, Markdown export | MEMORY-002, -003, -018 | 0023 | Opus 5.5 |
| P-3 | Memory centre in the interface: browse, provenance, versions, restore, delete | UI-002 | 0023 | Sonnet 5.5 |
| P-4 | Small always-in-context core plus an index per scope | MEMORY-012 | 0023 | Sonnet 5.5 |
| P-5 | Memory benchmark on a fixed dataset | MEMORY-014 | — | Sonnet 5.5 |

Exit: memory benchmark baseline recorded; every memory change has a version; a project exported and imported again is identical.

### Phase 4 — Learning under control

| ID | Work | Req. | ADR | Model |
|---|---|---|---|---|
| A-1 | Proposals: propose → validate → undo, for facts, preferences, lessons, skills | LEARNING-001, MEMORY-007 | 0024 | Opus 5.5 |
| A-2 | Skills versioned, the gate placed where skill files are written (generic tools included) | LEARNING-002, -006 | 0024 | Opus 5.5, Fable 5.2 security review |
| A-3 | Curator as archive proposals (unused N days; pinned, locked, scheduled skipped) | LEARNING-007 | 0024 | Sonnet 5.5 |
| A-4 | Skills and learning centre | UI-003 | 0024 | Sonnet 5.5 |

Exit: nothing reaches memory or skills without a validation (or a category the user set to automatic, listed and undoable); bypass tests through
the generic file tools fail.

### Phase 5 — Open ecosystem

| ID | Work | Req. | ADR | Model |
|---|---|---|---|---|
| E-1 | Add-ons become optional local MCP servers (one at a time, the old add-on removed when its server passes the same tests) | LEARNING-012, SECURITY-006 | 0034 | Sonnet 5.5 |
| E-2 | One engine contract for the five managed engines and for connected OpenAI-compatible servers (D-3: every installer stays) | PROVIDER-001 | 0020 | Opus 5.5 |
| E-3 | Recipes: saved task templates in JSON with typed parameters and checks through the approval rules | LEARNING-011 | 0025 | Sonnet 5.5 |
| E-4 | Invisible-character check on skills, recipes, MCP results | SECURITY-009 | — | Haiku 5.5 |

Exit: the runtime holds no integration code; each MCP server has an approval test and a strict-offline test.

### Phase 6 — Execution isolation

| ID | Work | Req. | ADR | Model |
|---|---|---|---|---|
| X-1 | Ephemeral workspaces (copy, or git worktree), destroyed at the end, never touching the original | EXECUTION-006 | 0026 | Opus 5.5 |
| X-2 | Docker workspace, optional and detected, same policy inside | EXECUTION-004 | 0026 | Sonnet 5.5 (tests on the Linux CI only) |
| X-3 | Followed jobs for long commands (start, status, logs, cancel) | RUNTIME-013, EXECUTION-005 | 0026 | Sonnet 5.5 |

Exit: a task marked « extended rights » never writes the original folder; Docker tests pass on the CI runner and are reported as such.

### Phase 7 — Team mode (gated by D-2)

- ADR 0028: planner never edits, workers in ephemeral workspaces on paired machines or in sequence, judge by the project's own checks, budgets in
  hours, steps and machines, local by default (C-09, C-10, C-27, RUNTIME-015, -016, -018).
- Gate: the evaluation suite shows it beats one agent on the target hardware. Otherwise it waits for V2.1.
- Model: Fable 5.2 for the ADR (concurrency, failure modes), Opus 5.5 to build.

### Phase 8 — Industrialisation and release

- Benchmarks comparable between versions (QUALITY-006 nightly), compatibility matrix executed / simulated / not available (MIGRATION-005),
  packaging, documentation, pre-releases on the `next` channel, then 2.0.
- Model: Sonnet 5.5; Haiku 5.5 for the docs sync; one Fable 5.2 review of the final diff of the release (security, migration).

## 7. What V2.0 contains

**Decided (D-1): all 134 requirements.** The proposal below is kept as the order of priority: the core listed here comes first, inside phases 1 to 5.

Proposed core: phases 1 to 5, plus phase 6 if its exit criteria are met in time, plus phase 7 only through its gate. That is about 35 requirements: QUALITY-001,
-002; RUNTIME-002, -005..-010; SECURITY-001, -003, -006, -009; API-001, -002, -004; MEMORY-002..-004, -007, -010, -012, -014, -018; LEARNING-001,
-002, -006, -007, -011, -012; EXECUTION-003, -007 (part); PROVIDER-001; MIGRATION-001..-004; UI-002, -003.

## 8. ADRs

| ADR | Title | State |
|---|---|---|
| 0023 | Durable memory in the SQLite store, a version for every change | Draft (decided 2026-11-19) |
| 0024 | Learning through proposals the user validates | Draft (decided) |
| 0025 | One task model | Draft (decided) |
| 0026 | Workspaces: local, ephemeral, Docker optional | Draft (decided) |
| 0027 | Events and traces in one local format | Draft (decided) |
| 0028 | Team mode on paired machines | To write in phase 7 |
| 0029 | Projects are the unit of work | **New proposal** (D-5, D-8) |
| 0030 | A turn can be undone | **New proposal** (D-6) |
| 0031 | Engines in two tiers: managed and connected | **Withdrawn** (D-3: the five engines stay managed) |
| 0032 | A visible plan, approved before long work | **New proposal** (D-7) |
| 0033 | One command-safety decision for every path | **New proposal** (D-10, audit) |
| 0034 | Integrations are MCP servers, outside the runtime | **New proposal** (D-4) |

Numbers are provisional: renumber after the last real ADR when V2 starts.

## 9. Asked of the maintainer

1. Accept or change D-1 to D-12 (especially D-2 team mode gated, D-3 engines in two tiers, D-4 add-ons to MCP).
2. Accept the V2.0 content of section 7.
3. Accept ADRs 0029 to 0034 as drafts.
4. The model policy of `MODEL_AND_BUDGET.md`.
