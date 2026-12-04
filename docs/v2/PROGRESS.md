# Lutin V2 study — progress

Real state only. Nothing below claims a feature or a test that was not run.

**State on 2026-12-01.** The 1.x line is released (`v1.2.0`). V2 started on the branch `lutin/v2.0`, created from `main` at `21858d5`
(prompt v3, case B). The study moved from the maintainer's untracked folder to `docs/v2/`, the ADR proposals to `docs/adr/`. No V2 code
exists in `src/`: the work so far is documents, read-only scripts, the evaluation suite (tests) and a CI step.

| Step | Work | State | Output |
|---|---|---|---|
| Study 1 | Environment, sources read in full | Done 2026-11-19 | — |
| Study 2 | Inventory of 1.0 and its review | **Done 2026-11-24** at `1f0aa53` (script inventory, three reviews, 15 defects fixed with tests) | `AUDIT_1_0.md` |
| Study 3 | Profiles of the nine projects | Done 2026-11-19 | `COMPETITIVE_ANALYSIS.md` |
| Study 3b | Similar applications beyond the nine (documented, not run) | **Done 2026-11-24** | `V2_PLAN.md` §4 |
| Study 4 | Code read of four innovations | Done 2026-11-19 | `COMPETITIVE_ANALYSIS.md` |
| Study 5 | Requirements and traceability | Draft done 2026-11-19; « Base in 1.0 » column **not yet rechecked** against the code | `MASTER_REQUIREMENTS.md` |
| Study 6 | Conflicts, decisions, ADR drafts | Done 2026-11-19; drafts **renumbered 0023-0027** on 2026-11-24 (1.0 took 0020-0022); six new proposals 0029-0034 | `CONFLICTS_AND_DECISIONS.md`, `adr/` |
| Study 7 | Architecture, migration, rollback | **First draft 2026-12-01** (N3), for the validation point | `ARCHITECTURE.md`, `MIGRATION_AND_ROLLBACK.md` |
| Study 8 | Test and security plan, with an N3 review of the new surfaces | **First draft 2026-12-01** | `TEST_AND_SECURITY_PLAN.md` |
| Study 9 | Implementation plan, model policy | Proposal 2026-11-24; **task plan first draft 2026-12-01** (phases 1-3 in tasks, F-5 found done in 1.x, F-3 split, five tasks added) | `V2_PLAN.md`, `IMPLEMENTATION_PLAN.md`, `MODEL_AND_BUDGET.md` |
| V2 start 1 | Branch from the released line | Done by the maintainer: `lutin/v2.0` at `21858d5` | — |
| V2 start 2 | Study in `docs/v2/`; ADRs 0023-0034 in `docs/adr/` as « Proposed » (0031 withdrawn, kept; 0028 kept for team mode); stale duplicate drafts 0020-0022, 0023, 0024 dropped | **Done 2026-12-01** | `docs/v2/`, `docs/adr/README.md` |
| V2 start 3 | Inventory of the released 1.x by script: 133 modules (219 files, 60,558 lines), 244 routes, 185 test files, stores; feature mapping (26 features) checked to cover every module | **Done 2026-12-01** | `BASELINE_AND_FEATURE_MAPPING.md`, `tools/baseline_inventory.py` |
| V2 start 4 | « Base in 1.0 » rechecked against the code: 26 rows flagged by script, read in the code and rewritten; no « ? » left; SECURITY-014 and SECURITY-017 go from Covered to Retain | **Done 2026-12-01** | `MASTER_REQUIREMENTS.md`, `tools/check_requirement_baseline.py` |

## Decided by the maintainer on 2026-11-24

D-1 to D-12 answered (`V2_PLAN.md` §0): **all 134 requirements in V2.0**; team mode gated by a measure; **the five engines stay managed** (ADR 0031
withdrawn); add-ons to MCP servers, projects, undo a turn, visible plan, `AGENTS.md`, `lutin run`, one command-safety module, offloading if
measured, Lutin as MCP server in V2.x. ADRs 0029, 0030, 0032, 0033, 0034 are drafts decided.

## Phase 1

| Task | State | Output |
|---|---|---|
| F-1 evaluation suite | **First increment done 2026-12-01**: 11 tasks, 35/35 on the 1.x code in about 6 s, run on Windows; a scratch mutation of the hardline check is caught. Not yet: mission resume, MCP tool not allowed, command timeout, opt-in real model | `tests/eval/`, `tests/test_eval_suite.py`, `EVAL_BASELINE.md` |
| Coverage (QUALITY-005) | **Done 2026-12-01**, green on GitHub at `fe85e92`: Linux Python 3.14 series, coverage 7.17.3, subprocesses followed; tried locally on the evaluation suite (22 % of `src/lutin` from it alone) | `ci.yml`, `pyproject.toml` |
| F-2 turn recorder | **Done 2026-12-01**: the 11 evaluation turns recorded and replayed at each run; a prefix drift (system message, tools) is named with its place; a one-word change of a mode text is caught in every task. Recorded on Windows, replayed green by the CI on Ubuntu and Windows at `fe85e92` (first Linux run found the suite took the runner's locale: fixed, language fixed to French) | `tests/eval/recorder.py`, `tests/eval/recordings/`, `EVAL_BASELINE.md` |
| F-3a work folder per turn | **Done 2026-12-01**: the seat holds the turn's folder, the code that follows the turn reads it with `app_context.root()` (set by `turn_root`; `core.ROOT` stays the process's folder, a test fails on any other read), the threads a turn starts get it (`carry`), the project map and the recall index are kept per folder; a turn in another folder no longer waits (`workspace_conflict` only for a folder that cannot be used). Two turns in two folders run step by step at the same time, each tool (write, command, reads run together) in its own folder; dropping `carry` from the grouped reads fails two tests. The first form (a `core.ROOT` property reading the turn's folder) failed on the CI's Linux 3.14 series: CPython 3.14 specialises a module attribute read to the module's dictionary; reproduced with 3.14.8 and replaced. Full suite 187 files green (195 s, Windows 3.12), F-3a and neighbouring files green on 3.12 and 3.14, evaluation 35/35 in French and English with the 11 recorded turns unchanged | `tests/test_turn_root.py`, ADR 0014 amendment |
| F-3b other globals into the context | **Done 2026-12-04: stages 3, 4 and 5 of ADR 0014.** Stage 3: `register` in the 71 modules that keep state (126 objects), `test_module_state.py`. Stage 4: `close` for the eight service loops, `close_parts` on one deadline, `test_thread_starts.py` (every thread start listed with its kind). Stage 5: `group_runner.py`, `run_tests.py --group`, 23 files grouped, `test_test_groups.py` (same counts alone and grouped, both orders): the acceptance of ADR 0014 item 1. Measured 2026-12-04 (Windows, Python 3.14): the 23 files take 70.0 s of process time one process each and 31.9 s in one process (22 s of it is `test_robustness.py`, the same both ways); full suite 199 files green in both modes. The other 175 files set environment variables at import or start a server: they join the group when they are touched (ADR 0014 item 6), which is the measured reason the whole suite is not yet one process (phase 1 exit criterion, `TEST_AND_SECURITY_PLAN.md` §3). Each stage checked with temporary mutations. **Stage 2 of ADR 0014 done 2026-12-01**: the running turns (seats, their folders, the lock, the background tasks) are `AppContext.turns`; the names of `core` read it with their mirrors, so a new context starts with no turn and the old ones come back. Tests first (`test_app_context.py`, 6 new, green on 3.12 and 3.14). Full suite 187 files green, 196 s (195 s before: no change expected until test files share a process, stage 5). Next: stage 3 (`register` in every module with state and the conformance test: a first count finds 532 module-level dicts, lists, sets and locks in 144 modules, re-exports counted more than once), then 4 and 5 | `app_context.Turns`, ADR 0014 |
| F-4 one command-safety module | **Done 2026-12-04** (ADR 0033 accepted the same day): `command_safety` owns the decision (hardline > deny > ask > allow > read-only plan > ask by default), pure `evaluate` tested by a table in cmd and sh with bypass attempts; the command tool asks it once and is the only caller of `start_process`; an MCP start goes through `configured`; every process start in `src/lutin` (68 functions, 80 references) is listed by an AST test with its reason. Same answers as 1.x for every existing test, stricter for refusals and questions (chained, redirected, prefixed, escaped or continued commands). Tests first: the end-to-end case is red on the 1.x code; four scratch mutations are caught. Review N3 (Opus 5.5; Fable 5.2 not available to the account), its findings fixed with tests or listed as out of scope in the ADR. Full suite 189 files green (Windows, Python 3.14.10), evaluation 35/35 unchanged | `command_safety.py`, `tests/test_command_safety.py`, `tests/test_command_call_sites.py`, ADR 0033 « Implementation » |
| F-7 minimal environment for children | **Done 2026-12-04**: `child_env.minimal` for the command tool (every shell), MCP servers and the page check; no `LUTIN_*`, no token, no SSH agent; an MCP server gets only what the person gave it on top. Tests first, red on the 1.x code (command, PowerShell, MCP and check each received a planted `LUTIN_*` token and `GITHUB_TOKEN`); git, python and node give the same output with the minimal environment; a scratch removal of `env=` is caught | `child_env.py`, `tests/test_child_env.py`, ADR 0033 « Implementation » |
| F-8 shared secrets detector | **Done 2026-12-04**: `secret_detector` (`find`, `contains`, `redact`, `kinds`; pure, no state) finds secrets by shape: provider-prefixed keys (19 kinds), PEM and OpenSSH private keys (an unfinished one too), JSON Web Tokens, passwords in addresses and connection strings, `Authorization` headers, and values assigned to a secret name unless they are placeholders, variable reads or sentences. A table of 31 shapes and 25 ordinary texts (commit hash, UUID, `os.environ[...]`, `<your key>`, prose); the fake secrets are built at run time for the CI's secret scan; three scratch mutations are caught. First user: the web query cleaning (`outbound`) runs it first, so a password in an address is named a secret instead of an e-mail address. Next users: traces (F-6), memory (P-2), proposals (phase 4), skill scanner | `secret_detector.py`, `tests/test_secret_detector.py`, `tests/test_outbound.py` |
| F-9 queue per conversation | **Done 2026-12-04**: a message sent with `queue: true` to a conversation that answers waits in order (at most four) instead of a 409; the stream says `queued` with its position and the page shows it; nobody passes in front of a waiting message; Stop empties the queue; two conversations do not wait for each other. Without the field the 1.x refusal stays (older clients, paired machines). Tests first (`test_turn_queue.py`, 10 cases, red on the 1.x code: no queue); four scratch mutations caught | `turn_runner`, `server/chat_stream.py`, ADR 0015 amendment |
| F-6 events | **Done 2026-12-04** (ADR 0027 accepted the same day), in four commits. (a) A tool call is written before it runs: after a crash it gets « interrupted, check the state first » and is never run again (a test kills a real child process mid-command; red on the 1.x code). (b) Every event gets the envelope and a `seq` per conversation in one memory log (`events.Log`, `AppContext.turns`), whoever launched the turn; `GET /conversations/{id}/events?since=` replays what was missed, then follows live; the v1 error event had lost its seq (fixed). (c) Migration framework and M-2 (`schema_migrations`: backup read back first, one transaction per migration, consent by the page, `lutin serve --migrate` or `auto_migrate` with the configurator right, refused on a network share; a new database gets it at once) and traces (`traces`: metadata by default with no text, content with secrets removed and a retention, off; 5,000 events per conversation, duplicate refused, seq continued after a restart, damaged row as a stand-in); the store of the `v1.2.0` tag opens, reads, writes and deletes in a migrated database. (d) The page takes a cut stream up from its last seq, follows live an answer it did not start (`since=turn`, `messages_from` in `/status`), and asks before the data update. Tests first for each part; 4 + 15 + 1 scratch mutations caught; full suite 196 files green, evaluation 35/35, frontend 171 tests. Not done of ADR 0027: replay from stored events (item 6), the OTLP export (item 7), the content level chosen per conversation (global setting only) | `events.py`, `traces.py`, `schema_migrations.py`, `lib/resume.ts`, `tests/test_events.py`, `tests/test_traces.py`, `tests/test_schema_migrations.py`, `tests/test_interrupted_call.py` |

## Phase 2

| Task | State | Output |
|---|---|---|
| L-1 one task model | **Done 2026-12-04** (ADR 0025 accepted): migration M-3 adds `tasks`, `task_events` and `checkpoints`; saves `missions.json`, `planifie.json`, `fond/travaux.json` and the jobs' `etat.json` in its zip, imports them, pauses what was running (never resumed alone, with the reason shown), rewrites the files after the commit. After M-3 the three modules read the table and write it first, then their JSON file (dual write for one release); before M-3 nothing changes. Eleven shared states, a transition table; a change outside the table is applied and recorded `state_unexpected` (the flows of the three modules make none). `GET /api/v1/tasks`, `GET /api/v1/tasks/{id}/events`. Tests first (`test_tasks.py`, 12 cases), four scratch mutations caught; full suite 200 files: three failed on the intended contract changes (route table, data version 3, a test that reset scheduled tasks by deleting their file), fixed and green | `tasks.py`, `schema_migrations.py`, `tests/test_tasks.py`, ADR 0025 « Implementation » |

## Decided by the maintainer on 2026-12-01 (validation point, step 8)

- `IMPLEMENTATION_PLAN.md` validated as written, with its corrections (§0) and the order of phase 1: F-1 first, then F-3a.
- Task migration (M-3): the three JSON files are still written for one release (dual write).
- A headless start migrates only with `--migrate` or the setting.
- Coverage is measured in CI, reported, with no target (QUALITY-005).

## Next

1. The 2.0.0a1 release on the `next` channel (end of phase 1). The first manual run (2026-12-04, at `a1583e9`) stopped on two
   checks that the push runs had not met: (a) `test_engine` on Linux 3.14: the project map, rebuilt in the background, changed the
   system message between two steps of a turn (ADR 0013); a turn now keeps the map it started with, a test reproduces it on every
   run (red before the fix); (b) the secret scan of a manual run reads the whole history of every branch (`gitleaks detect --all`)
   and found the fake image tool token of the first commit: ignored by fingerprint with its reason, built at run time since.
2. ADRs accepted one by one (step 9) before the task that builds on each.
3. Still open: `ARCHITECTURE.md` §8 questions 2 and 3 (checkpoints and 1.x file backups; one events table), decided with ADRs 0030 and 0027.

## Known limits

- Section 4 of the plan (similar applications) is documented knowledge, not verified in code or by running them.
- The baseline check proves that the code a cell cites exists, not that it does all the requirement says; the « Covered » rows the
  script did not flag were not reread one by one.
- The feature statuses of `BASELINE_AND_FEATURE_MAPPING.md` are proposals from the plan's decisions; the maintainer decides.
- The inventory is not compared figure by figure with `AUDIT_1_0.md`: the audit's counting method is not recorded.
