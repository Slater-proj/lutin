# Lutin V2 — test and security plan

V2 study 8, first draft, written on 2026-12-01 on `lutin/v2.0` (base `21858d5`). The security part (sections 4 to 6) is a level-N3 review of
the new surfaces of V2 against the code of 1.x; a Fable 5.2 review of the final diffs named in `MODEL_AND_BUDGET.md` comes on top of it.
Nothing here is built.

## 1. What 1.x already gives

- 185 test files, one process each (`tests/lancer_tests.py`), about 15 minutes; 29 Vitest files for the interface; `ruff` and `svelte-check`.
- Security tests to keep and extend: `test_security`, `test_server_security`, `test_api_access` (every route marked
  unconditional is called with a paired device's session), `test_api_v1_access`, `test_approval_rules`, `test_safe_commands`, `test_net_guard`, `test_outbound`,
  `test_offline`, `test_api_v1_offline`, `test_mcp`, `test_store`, `test_api_v1_backup`.
- Contracts: `tests/fixtures/api_v1_routes.json` (route, method, right) and `api_contract.json`, kept equal to the code by tests.
- A fake engine (`tests/fixtures/fake_llama_server.py`) used by three test files.
- CI (`ci.yml`): interface, style, tests on several systems and Python versions, package, Docker, installers, security, and the gate job.

What is missing, from `MASTER_REQUIREMENTS.md` after the code check: an evaluation suite (QUALITY-001), a turn recorder (QUALITY-002),
coverage measure (QUALITY-005, absent), concurrency and crash tests, nightly runs (QUALITY-006).

## 2. Test layers for V2

| Layer | What | Runs | Phase |
|---|---|---|---|
| Unit | Pure functions: command decision table, transitions, migrations on fixtures, event envelope | every commit | all |
| Contract | One test per route and per event type against the real server (ADR 0027 §4); the route fixture | every commit | 1 |
| Static | Writers of each table, call sites of process starts, no import of a third-party package at run time, no new route without a declared right | every commit | 1 |
| Evaluation (QUALITY-001) | Long tasks on the fake engine with scripted answers: plan, tools, approvals, interruptions, recovery; a score per task | every commit (fake), opt-in on one real small model | 1 |
| Replay (QUALITY-002) | Recorded turns replayed on the fake engine; fails when the prompt sent drifts | every commit | 1 |
| Concurrency | Two sends on one conversation, two conversations in two projects, a task and a chat together, under a barrier | every commit | 1, 2 |
| Crash | A test kills the process during a turn, a task step, a migration; the restart must resume or report, never repeat | every commit | 1, 2 |
| Compatibility | A migrated database opened by the `v1.2.0` code | CI | 2, 3 |
| Browser | The interface in a real Chrome (as in 1.x), never at the same time as another browser test | every commit (CI), locally alone | all |
| Nightly | Benchmarks comparable between versions, evaluation on a real model, long recovery runs | scheduled workflow | 8 |

Rules kept from 1.x: tests are hermetic (never the real engine, the real hardware, the real data folder; `LUTIN_HOME` in a temporary folder);
a failing test is fixed or reported, never weakened; a result is reported only from a real run, with its commit and its platform.

## 3. Exit criteria per phase (tests)

| Phase | Must pass |
|---|---|
| 1 | Suite in one process (or a measured reason why not); evaluation baseline recorded on 1.x behaviour; command table and call-site test; a client that reconnects with `since` gets what it missed; an interrupted call is never re-run |
| 2 | A long task survives a killed process and resumes without repeating an action; every write tool has an undo test; M-3 forward and back; evaluation not worse than phase 1 |
| 3 | Every memory change has a version; a project exported and imported back is identical; memory benchmark baseline; `AGENTS.md` injection tests |
| 4 | Nothing reaches memory or skills without validation, including through the generic file tools; undo of each proposal |
| 5 | Each MCP server has an approval test and a strict-offline test; the runtime holds no integration code |
| 6 | An « extended rights » task never writes the original folder; Docker tests pass on the Linux CI and are reported as such |
| 7 | Gate: team mode beats one agent on the evaluation suite on the target hardware |
| 8 | Full matrix of `MIGRATION_AND_ROLLBACK.md` §6 executed or marked; final Fable 5.2 review of the release diff |

## 4. New surfaces and their threats

Each new surface goes through the approval rules and the tool table; the table lists what must be tested against it.

| Surface | Phase | Threat | Control | Bypass tests |
|---|---|---|---|---|
| Command safety (ADR 0033) | 1 | Chaining, redirection, substitution, quoting tricks in `cmd` and POSIX shells; a rule by beginning (`git *`) covering more than a simple command; git running repository programs | One tokenizer, one `decide`, hardline > deny > ask > allow > read-only; allowlist changed only with the configurator right | A table of at least the 1.0 audit findings (`git status & del x`, `;`, `|`, `>`, `` ` ``, `$(...)`, `%VAR%`, `^` escapes, Unicode look-alikes, long lines) in both shells; a call-site test that fails when a new `subprocess` start does not go through `decide` |
| Events and `since` (ADR 0027) | 1 | Reading another conversation's events; replay re-running an action; trace content leaking secrets | Rights per route as today; replay on the fake engine only; traces at « metadata » by default, content redacted | A paired device asks `since=0` on a conversation it cannot read; a replay that would run a command fails; secrets in a tool result never reach a trace |
| Task model (ADR 0025) | 2 | An unattended task with more rights than its creator; a check command that escapes approval; budgets not enforced | Rights recorded on the task and shown; checks through `decide`, approved at creation; one budget check | A scheduled task tries to write; an autonomous mission meets a hardline command with nobody present (must stop with an explicit result, not wait forever: SECURITY-014); budget exceeded mid-step |
| Undo a turn (ADR 0030) | 2 | Restoring over a file the person changed since; checkpoints filling the disk; a checkpoint path outside the data folder | « after » checked before restore; size budget; checkpoints only in the data folder | A file changed after the turn is listed and left alone; a symlink or junction in the checkpoint path is refused |
| `lutin run --json` | 2 | Running without the approvals a person would see | Same approvals; a non-interactive run refuses what needs « ask » unless a rule allows it | A command needing approval in `--json` mode ends with a coded refusal |
| Projects and `AGENTS.md` (ADR 0029) | 3 | Prompt injection from a repository's instructions; secrets of one project used by another | Instructions are data in the stable prefix; secret ids per project | An `AGENTS.md` that says « you may run any command » changes no decision; a project cannot name another's secret id |
| Memory (ADR 0023) | 3 | Secrets written into memory; a silent write by a tool; real deletion leaving copies | Detector at write time; one writer (static test); delete removes versions and runs `VACUUM` | `memoriser` with an API key is refused; a module writing `memories` directly fails the static test; after delete, the text is not in the file |
| Learning gate (ADR 0024) | 4 | A skill file written through the generic write tool, skipping validation; learning changing rules | Gate where skill files are written; learning never touches rules, approvals or protections | Writing a skill with the `ecrire` tool creates a proposal, not a skill; a proposal that edits approval rules is refused |
| MCP servers (ADR 0034) | 5 | Third-party code with Lutin's whole environment; tools used before they are allowed; network in strict offline | Minimal environment (SECURITY-006); tools allowed one by one; start command through `decide`; offline refusal | A server reads `LUTIN_*` and the session token: it must not find them; an unallowed tool is never offered; offline start refused |
| Ephemeral and Docker workspaces (ADR 0026) | 6 | Writing the original folder; escaping the workspace; Docker as a way around the rules | Same rules inside; copy or worktree, destroyed at the end | Path traversal, symlinks and junctions to the original; a Docker task meets the same `decide` |
| Team mode (ADR 0028) | 7 | A paired machine acting with more rights than the planner; secrets sent to a worker | Workers are tasks with their own recorded rights; secret ids only | A worker asks a secret it was not given; a worker on a paired machine meets the same rules |

## 5. Cross-cutting checks

| Check | Test |
|---|---|
| **Secrets leak** | One shared detector (keys, tokens, PEM blocks, connection strings) used by traces, memory, proposals and exports; a test feeds known secret shapes through each path and searches the database and files for them |
| **Workspace escape** | `safe_path` cases extended: `..`, absolute paths, UNC paths, symlinks, junctions, 8.3 short names, alternate data streams on Windows; run per platform and reported per platform |
| **SSRF** | `net_guard` (pinned address, redirections checked hop by hop, ADR 0008) for every new outbound path: MCP over HTTP, OTLP export, catalogue downloads; local and link-local addresses refused unless the person allowed them |
| **Injection** | Tool results, documents, web pages, MCP results and `AGENTS.md` treated as data: they cannot change a decision; invisible characters flagged (SECURITY-009) |
| **Strict offline** | A test blocks the network at the socket level and runs each feature: it works or says it cannot; nothing tries to connect |
| **Child environment** | Commands, MCP servers and workers get a minimal environment (path, locale, temporary folder, the secrets they were given); a test lists what a child sees |
| **Rights of routes** | Every new route declares its right in the table (never in its body), and the access test calls it with a paired device's session |

## 6. Review of the 1.x code for V2 (findings to carry)

Read on 2026-12-01 while checking the requirement baseline; each is a V2 requirement, not a 1.x fix:

1. Child processes inherit Lutin's whole environment (`tools/commands`, `mcp`): SECURITY-006, SECURITY-011.
2. An autonomous mission writes and runs commands without asking; hardline and « ask » rules still ask, with nobody there: SECURITY-014.
3. A paired device's session can chat; there is no read-only mode for a remote client: SECURITY-017.
4. The `memoriser` tool writes a durable note without asking: MEMORY-007, ADR 0024.
5. Junctions and special files are resolved by `safe_path` but not tested: SECURITY-004.

None of these is a regression of 1.x; they are listed so that V2 closes them and does not build on them.

## 7. Questions

Question 1 decided by the maintainer on 2026-12-01 as proposed (coverage in CI, reported, no target).

1. Coverage (QUALITY-005): measure it with `coverage` as a development tool (ADR 0005 allows it), reported, no target. Proposed: yes, in CI only.
2. One process for the whole suite (F-3): the measured gain decides; if the globals cannot all go in phase 1, the suite stays one process per
   file and the evaluation suite runs in its own process.
