# Lutin V2 — architecture

> **Study page, written before the build.** Dates and wording are those of the study; what was built, and what was not, is in [PROGRESS.md](PROGRESS.md).

V2 study 7, first draft, written on 2026-12-01 on `lutin/v2.0` (base `21858d5`, release 1.2.0). It replaces the summary of `V2_PLAN.md` §5,
whose diagram still showed engines in two tiers (ADR 0031, withdrawn). It is a proposal for the validation point: nothing here is built.

Facts about 1.x below come from the code at `21858d5` (file and name given); the rest is design.

## 1. Invariants

These hold for every phase; a change that breaks one needs a new ADR first.

1. **One entry runs work** (ADR 0015): `run_turn` today, `run_task` added next to it. The page, the command line, the scheduler, missions,
   add-ons, MCP clients and paired machines call it; none runs the model loop on its own.
2. **One decision for commands** (ADR 0009, ADR 0033) and **one tool table** (ADR 0010). No path starts a process or calls a tool around them.
3. **One store** (ADR 0017): conversations, events, tasks, memory, proposals, projects and checkpoints live in the same SQLite database, on a
   local disk. Settings stay in JSON.
4. **One event format** (ADR 0027) for the stream, the action log, the observatory and traces.
5. **One memory engine** (ADR 0023): a single module writes durable memory.
6. **One engine registry** (ADR 0020): the five managed engines and the connected OpenAI-compatible servers share one contract (D-3).
7. **Standard library only** at run time: `http.server`, NDJSON, `sqlite3`, dataclasses. The interface is Svelte, prebuilt (ADR 0002).
8. **Off by default**: each V2 feature has its own switch; with every switch off, V2 behaves like 1.x.
9. **Protections in code**, never in an instruction to the model. Instructions from a project (`AGENTS.md`) are data, never rules (ADR 0029).
10. **Strict offline mode** stays real: every new network path checks it and has a test with the network blocked.

## 2. Where 1.x stands

| Area | 1.x at `21858d5` | Consequence for V2 |
|---|---|---|
| Process state | Module globals in `core`, read through `core_proxy` as `_m.X`: `ACTIVE_TURNS`, `TURNS_LOCK`, `TURNS_ROOT`, `CONCURRENT_TURNS = 2`, `ROOT`. `app_context` (ADR 0014) holds part of it (stage 1) | Sessions cannot be isolated, and tests run one process per file (about 15 minutes) |
| Work folder | One `ROOT` for the whole process; `workspace_manager.activate_work` makes a turn in another folder wait (`WORKSPACE_CONFLICT`) | Two projects cannot work at the same time: projects (ADR 0029) and team mode need the root per turn |
| Turns | `turn_runner`: one turn per conversation, a second one is refused (`TURN_RUNNING`), at most `CONCURRENT_TURNS` at once | RUNTIME-002 needs a queue per conversation |
| Store | `store`, schema version 1: `conversations`, `messages`, `options`, `migrations`, `search` (FTS5); WAL journal; connections opened with `check_same_thread=False` | Next tables are added by versioned migrations; 1.x opens a database with a higher `user_version` without complaint (see the migration document) |
| Tasks | Three JSON files: `missions.json` (`mission`), `planifie.json` (`scheduled_tasks`), `travaux.json` (`background_jobs`) | ADR 0025 merges them into one table |
| Memory | `MEMOIRE.md` and `CONTEXTE.md` in the memory folder, a notes section bounded to 40 lines (`storage`); the `memoriser` tool writes a note without asking | ADR 0023 moves notes into the store, ADR 0024 puts every write behind a validation |
| Long conversations | Progress sheet per conversation in `donnees/suivis/<id>.md` (`progress_sheet`, ADR 0019) | It becomes the visible plan (ADR 0032) |
| Events | NDJSON stream per request, not persisted (`api_v1/events`); `observatory` and `action_log` keep their own JSONL files | ADR 0027 gives one envelope with a sequence, kept in the store |
| Commands | Four layers decide: `approval_rules`, `safe_commands`, `tool_table`, `tools/commands`. Three security findings of the 1.0 audit lived between them | ADR 0033: one module |
| Child processes | Commands and MCP servers inherit Lutin's whole environment (`tools/commands`, `mcp`) | SECURITY-006 and SECURITY-011 need a minimal environment |

## 3. Target components

```
   page (Svelte)   lutin chat / lutin run --json   scheduler   paired machine   MCP clients (V2.x)
         \                    |                         |              |               /
          +---------- C1 entry: run_turn / run_task (ADR 0015) ------------------------+
                                     |
                      C2 seats and per-conversation queues
                                     |
     +-----------+-----------+---------------+-------------+-------------+-------------+
     | C5 tasks  | C4 events | C8 context    | C6 command  | C7 tools    | C12 work-   |
     | ADR 0025  | ADR 0027  | compiler and  | safety      | table and   | spaces and  |
     |           |           | plan (0013,   | ADR 0033    | approvals   | checkpoints |
     |           |           | 0019, 0032)   |             | ADR 0010    | 0026, 0030  |
     +-----------+-----------+---------------+-------------+-------------+-------------+
          C9 memory engine (ADR 0023)  ·  C10 learning gate (ADR 0024)  ·  C11 projects (ADR 0029)
                                     |
          store (ADR 0017): conversations, events, tasks, memory and its versions, proposals, projects, checkpoints
                                     |
          C13 engines: five managed + connected OpenAI-compatible servers (ADR 0020, D-3)
          C14 integrations: MCP servers under trial (ADR 0034) · C16 paired machines (team mode, ADR 0028)

   C3 application context (ADR 0014) under everything · C17 evaluation suite and turn replay (tests, not shipped)
```

| # | Component | Responsibility | Built from | ADR | Phase |
|---|---|---|---|---|---|
| C1 | Entry | Takes a seat, runs a turn or a task step, frees the seat | `turn_runner` | 0015 | 1, 2 |
| C2 | Seats and queues | One mutation at a time per conversation, in order; at most N turns per machine | `turn_runner`, `core` | 0015 | 1 |
| C3 | Application context | The state of a running Lutin, passed instead of read from module globals; the work folder **per turn** | `app_context`, `core` | 0014 | 1 |
| C4 | Event log | Envelope, `seq` per conversation, `since`, retention, interrupted calls, trace levels | `api_v1/events`, `observatory`, `action_log` | 0027 | 1 |
| C5 | Task model | `tasks` and `task_events`, states, transitions, budgets, kinds | `mission`, `scheduled_tasks`, `background_jobs` | 0025 | 2 |
| C6 | Command safety | One tokenizer, `decide(command, context)`; every process start goes through it | `approval_rules`, `safe_commands`, `tools/commands` | 0033 | 1 |
| C7 | Tool table and approvals | What each tool does, typed action and observation, approvals once / this chat / always | `tool_table`, `tools`, `tool_settings` | 0010 | 1, 2 |
| C8 | Context compiler and plan | Stable prefix and changing tail, identified context, progress sheet as approved plan | `prompt_layout`, `progress_sheet`, `recall` | 0013, 0019, 0032 | 2 |
| C9 | Memory engine | `memories`, `memory_versions`, one writer, FTS5 index, export | `storage` (notes), `recall` | 0023 | 3 |
| C10 | Learning gate | Proposals, validation, undo, skill versions | `storage` (skills), `third_party_skills` | 0024 | 4 |
| C11 | Projects | Folder, `AGENTS.md`, memory scope, preset, secret ids, conversations | `workspaces`, `workspace_manager`, `claude_project` | 0029 | 3 |
| C12 | Workspaces and checkpoints | Undo a turn; ephemeral copies or worktrees; Docker optional | `change_review`, `workspace_manager` | 0026, 0030 | 2, 6 |
| C13 | Engines | One engine contract shared by the managed and connected engines | `engines`, `llamacpp_engine/`, `openai_engine`, ... | 0020 | 5 |
| C14 | Integrations | MCP servers with approvals per tool and a minimal environment; add-ons during the trial | `mcp`, `addons*` | 0034 | 5 |
| C15 | Front doors | `/api/v1`, the page, `lutin run --json` | `server/`, `api_v1/`, `cli/`, `web_app` | 0002 | all |
| C16 | Paired machines | Team mode, remote workspaces through a paired machine | `machines/` | 0028 (to write) | 7 |
| C17 | Evaluation and replay | Long tasks on the fake engine, recorded turns replayed | `tests/fixtures/fake_llama_server.py` | — | 1 |

## 4. Dependencies (build order)

| Component | Needs first | Why |
|---|---|---|
| C17 evaluation | — | Every V2 feature is kept only when the suite is not worse (QUALITY-001) |
| C3 context | — | C2 and C11 need the work folder per turn |
| C6 command safety | C17 | The table of commands is its test |
| C4 events | C3 | Events carry the conversation, the task and the workspace |
| C2 queues | C3 | A queue per conversation needs state that is not global |
| C5 tasks | C2, C4, C6 | Task steps take seats, write events, run checks through C6 |
| C12 checkpoints | C4 | A checkpoint is tied to a turn's events |
| C8 plan | C5 | A plan step comes before long work |
| C9 memory | C4 | Each write emits an event; the store migration of phase 3 |
| C11 projects | C3, C9 | A project owns a memory scope and a folder per turn |
| C10 learning | C9 | Proposals apply through the memory engine |
| C14 integrations | C6, C7 | Server start commands go through C6; tools through C7 |
| C13 engines | — | Independent; phase 5 for its place in the order of value |
| C16 team mode | C5, C11, C12, C17 | Workers are tasks in ephemeral workspaces; the gate is the evaluation suite |

## 5. Who writes what

| Data | Only writer | Where |
|---|---|---|
| Conversations and messages | `store` (through `storage.conv_ecrire` today) | `lutin.db` |
| Events | C4 | `lutin.db`, bounded per conversation |
| Tasks and their history | C5 transitions | `lutin.db` |
| Durable memory and its versions | C9 | `lutin.db`; Markdown only as an export |
| Proposals | C10 | `lutin.db` |
| Skills | C10 (the gate sits where skill files are written, ADR 0024 §9) | skills folder, versions in `lutin.db` |
| Checkpoints | C12 | data folder, next to the conversation, never in the user's folder |
| Approval rules, allowlist | configurator right only | settings JSON |
| Settings | `config` | JSON, as in 1.x |

A static test lists the writers of each table and fails when a new module writes one (ADR 0023 §2 gives the pattern).

## 6. Concurrency

- **Seats.** `CONCURRENT_TURNS` stays the limit per machine (one graphics card): a task step takes a seat like a turn.
- **Per conversation.** One mutation at a time, in arrival order; the queue is bounded and a refused message gets a coded answer. Reading a
  conversation never waits.
- **Work folder per turn.** C3 passes the root to the turn instead of switching `core.ROOT`; tools resolve paths against the turn's root
  (`tools/paths.safe_path` today reads `_m.ROOT`). This removes `WORKSPACE_CONFLICT` and is the prerequisite of projects and team mode.
- **SQLite.** WAL is already on. Writes stay short transactions; a long task writes its events step by step, never in one transaction.
- **Abandoned turns.** 1.x already marks the thread of a turn abandoned after « Stop » so that it never writes again (`core.TURN_LOCAL.stop`);
  V2 keeps the rule and adds the « interrupted » result for a call that had started (ADR 0027 §5b).

## 7. Risk register

| # | Risk | Likelihood | Impact | Mitigation | Phase |
|---|---|---|---|---|---|
| R-1 | A migration damages or loses user data | Low | Very high | Backup first, additive tables, old files kept untouched for one release, test on copies of real-shaped data, Fable 5.2 review of the final diff | 2, 3 |
| R-2 | Removing module globals breaks behaviour that tests do not cover | Medium | High | Stage by stage (ADR 0014), full suite at each stage, recorder (C17) catches prompt drift | 1 |
| R-3 | The command-safety rewrite opens a bypass | Medium | Very high | Table of commands in both shells with bypass attempts, a call-site test, Fable 5.2 review | 1 |
| R-4 | Scope: 134 requirements for one maintainer | High | High | Phase order is the priority order; a pre-release on the `next` channel closes each phase; a phase can stop at its exit | all |
| R-5 | Small local models do worse with the new features (plan step, proposals) | Medium | Medium | Evaluation baseline on 1.x first; a feature is kept only when the suite is not worse; off by default | 1 to 4 |
| R-6 | Events and checkpoints make the database grow | Medium | Medium | Bounds per conversation, size budget, retention settings, `VACUUM` after a real delete | 1, 2 |
| R-7 | MCP servers run third-party code from package registries | Medium | High | Off by default, tools allowed one by one, minimal environment, start command through C6, refused offline | 5 |
| R-8 | Windows-only and Linux-only behaviour (cmd tokenizing, junctions, Docker) not run on the other side | High | Medium | Tests marked by platform; Docker only on the Linux CI and reported as such | 1, 6 |
| R-9 | Going back to 1.x after a migration hides migrated work | Medium | Medium | 1.x tolerates the newer schema; the JSON task files stay readable for one release (see the migration document) | 2 |
| R-10 | Secrets reach traces, memory or proposals | Low | High | One shared detector at write time; traces at « metadata » by default | 1, 3, 4 |
| R-11 | A project's `AGENTS.md` tries to change the rules (prompt injection) | Medium | High | Read as data in the stable prefix; it cannot grant a tool, a right or an approval; injection tests | 3 |
| R-12 | Team mode costs more than it gains on one graphics card | High | Medium | Gate D-2: shipped only if the evaluation suite shows a gain; otherwise V2.1 | 7 |

## 8. Open questions for the validation point

1. The work folder per turn (C3) is a larger change than the plan's F-3 says: it touches every tool that reads `_m.ROOT`. Proposed: make it the
   first item of phase 1 after the evaluation suite.
2. Checkpoints (ADR 0030) and the 1.x file backups of `change_review` overlap: proposed that checkpoints replace those backups, with a
   migration of nothing (old backups are left where they are, untouched). Settled by L-3 (2026-12-04) the other way round: the 1.x file
   backups are the checkpoints, extended to the last N turns; no table.
3. Events in the store: one table for every conversation, or one per kind of source (turns, tasks, machines)? Proposed: one table, with
   `conversation` nullable for task and machine events.
