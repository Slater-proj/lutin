# Lutin V2 — master requirements

One catalogue for the six source documents, merged and traced. Draft of the V2 study (stable part), written on 2026-11-19 on the `modernization`
branch at `3a0e6b9`, **before 1.0 is released**.

## How to read it

**Sources** (the maintainer's working documents, kept outside the repository and never modified):

| Code | Document | Main subject |
|---|---|---|
| S1 | `Prompt depart` | initial vision, process (replaced by M) |
| S2 | `Lutin_Vs_AtomicAgent_For_Lutin_V2` | runtime, tasks, Fusion, judge, policy, tracing, memory |
| S3 | `Lutin_Vs_Hermes_For_Lutin_V2` | learning loop, skills, curator, bots, goals, heartbeats, cron, kanban |
| S4 | `Lutin_Vs_Letta_For_Lutin_V2` | memory engine, context compiler, reflection, memory doctor |
| S5 | `Lutin_Vs_OpenHands_For_Lutin_V2` | execution: action/observation, workspaces, Docker, processes, agent server |
| S6 | `Lutin_Vs_the9_For_Lutin_V2` | the nine projects, cross-cutting innovations, benchmarks |
| M | `Prompt depart v2 (adapte a Lutin)` | the constraints that decide (ADRs 0001-0019, offline, no dependency) |

`S2 §4.2` means section 4.2 of S2. A requirement found in several sources is merged once. The most precise wording is kept, and every source is listed.

**Base in 1.0.** First filled on 2026-11-19 at `3a0e6b9` from the ADRs, `docs/modernization/PLAN.md`, `ATOMIC_AGENT.md` and the module
headers. **Rechecked on 2026-12-01** against the code of the released 1.x line (v1.2.0, branch `lutin/v2.0` at `21858d5`) with
`tools/check_requirement_baseline.py`: every name in backticks resolves in the code, no « ? » is left, and every « Covered » cites code
or is a rule. The script proves that the cited code exists, not that it does all a requirement says; the 26 rows it flagged were read
in the code by hand and rewritten. The inventory of the code is `BASELINE_AND_FEATURE_MAPPING.md`.
- **1.0**: present, according to an accepted and implemented ADR or the plan.
- **Partial**: a part is present.
- **Absent**: nothing found.
- **?**: not verified.

**Verdict** (proposed, the maintainer decides):
- **Covered**: 1.0 already does it; V2 only checks it.
- **Retain**: built in V2 as written.
- **Adapt**: built in V2 in a form that the constraints impose, with the conflict number (C-xx, see `CONFLICTS_AND_DECISIONS.md`).
- **Defer**: after the V2 core, or only once a measure justifies it.
- **Reject**: with the reason.

**Priority**:
- **P0**: a foundation that other requirements depend on.
- **P1**: core V2 value.
- **P2**: useful, later.

Rules that apply to every requirement and are not repeated in each row: a new feature is off by default with its own switch (ADR 0003); it goes
through the tool table and the approval rules (M §6); it works in strict offline mode or says that it cannot (M §1.8); there is no runtime dependency
(ADR 0005); and it is accepted on measures, never on a feeling (M §10).

---

## RUNTIME — turns, sessions, tasks, recovery

| ID | Requirement | Sources | Prio | Base in 1.0 | Verdict | Acceptance (test) | Deps |
|---|---|---|---|---|---|---|---|
| RUNTIME-001 | One runtime owns a turn. Web, terminal, API, scheduler, missions and add-ons call it, under the same rules. | S2 §4.1, S5 §2 §10, S6 §15, M §6 | P0 | 1.0 (`turn_runner`, ADR 0015) | Covered | Each frontend reaches `run_turn` (existing tests). V2 adds no second entry. | — |
| RUNTIME-002 | Per-session FIFO with one active mutation per session. Independent sessions run in parallel without corrupting a conversation. | S2 §4.2, S6 §6A | P0 | Partial (`turn_runner`: one turn per conversation, a second one is refused, not queued; at most `CONCURRENT_TURNS` at once) | Retain | Concurrency test: two sends on the same session are serialised; two sessions do not interfere; the store stays consistent. | RUNTIME-001 |
| RUNTIME-003 | Explicit turn and agent lifecycle states with controlled transitions. Nothing stays RUNNING forever after an error. | S2 §5.2, S5 §10.3 | P0 | 1.0 (`turn_state`, ADR 0012: running, waiting for approval, stalled, cancelled) | Covered, extend | Transition test; a crash or timeout ends in a terminal state. | — |
| RUNTIME-004 | Cancellation, interruption and timeout at every level (turn, tool, process, worker). | S2 §4.2, S5 §11.2 | P0 | Partial (`stop_conversation` stops a turn between calls; `turn_state` marks stalled and cancelled turns; commands have `COMMAND_TIMEOUT_S`; the timeouts of the other tools and of workers are not inventoried) | Retain | Each level has a stop test that leaves no orphan process. | RUNTIME-003 |
| RUNTIME-005 | Typed internal events, persisted and correlated (id, timestamp, session, task, correlation, version, payload, provenance). Forward-compatible: a client ignores an unknown type. | S2 §4.3, S5 §12-12.3, S6 §13B | P0 | Partial (NDJSON stream with English event names in `/api/v1`; not persisted, no sequence and no correlation id; `observatory` keeps its own JSONL log) | Adapt C-03 | Contract test on the schema; replay of missed events after reconnection; an old client survives a new type. | API-002 |
| RUNTIME-006 | Structured, persistent plans: goal, constraints, deliverables, success criteria, budgets; checked step by step. | S2 §5.1, S6 §16 | P1 | Partial (progress sheet: goal, plan, step, done; ADR 0019) | Adapt: extend the progress sheet, no second plan store | The plan survives a restart and a context cut (evaluation suite). | MEMORY-001 |
| RUNTIME-007 | Hierarchical task tree (id, criteria, dependencies, budget, attempts, result, history). States pending, planning, running, waiting_approval, waiting_dependency, paused, retrying, completed, failed, cancelled. | S2 §5.2, S3 §14 (kanban), S6 §18 | P1 | Partial (missions, scheduled tasks, background jobs: three separate models) | Adapt C-12: **one** task model behind missions, goals, cards and scheduled runs | Every kind of task reads and writes the same table; dependency gating test. | RUNTIME-003 |
| RUNTIME-008 | No-progress guard: repeated calls, commands, errors, searches; calls without observable change. Warn, then veto, then controlled stop. Contextual: re-running tests after an edit is not a repeat. Thresholds are settings. | S2 §5.3, S6 §6D | P0 | Partial (`loop_detection`: 3rd identical call warned, 5th stops; repeated answers) | Retain (extend coverage) | Fixtures: identical calls; same error N times; test re-run after an edit does not trip. | — |
| RUNTIME-009 | Checkpoints and recovery after a crash: find the plan, the steps done and the results; resume only safe actions; ask when an external state cannot be verified; never repeat a non-idempotent action blindly. | S2 §5.4 §12.6, S5 §11.4, S6 §12D §18, M §14 | P0 | Partial (`mission` writes its state after each turn and resumes after a stop; nothing tells whether an interrupted tool call ran) | Retain | Kill test during a mission: after restart, the run is visible, the done steps are not redone, an uncertain action asks. | RUNTIME-005, EXECUTION-002 |
| RUNTIME-010 | Centralised budgets: steps, cycles, time, tokens, money, CPU/RAM, workers, per provider. When reached: stop new work, end cleanly, keep the state, report. | S2 §7.4, S3 §11.3, S6 §20 | P0 | Partial (missions bounded in hours; steps 4-40) | Retain | Each budget kind has a test that stops cleanly and writes a report. | RUNTIME-007 |
| RUNTIME-011 | Failure taxonomy (transport, provider, model, tool, validation, permission, security, timeout, cancel, persistence, context overflow, rate limit, dependency, internal), each with a handling strategy. | S2 §9.2 | P1 | Partial (`/api/v1` errors carry a code: `invalid_request`, `not_found`, `local_only`, `offline`, `engine_unavailable`...; a failed turn is one `turn_failed`; no strategy per class) | Retain | Every error path maps to one category; table test. | RUNTIME-005 |
| RUNTIME-012 | Provider retries: exponential backoff with jitter, limits, rate limits, explicit fallback chain. Never retry a call that may have acted outside; never fall back silently to a provider that is not configured or not allowed. | S5 §20.1, S3 §16.4 | P1 | Partial (retry ladder for empty answers; router moves up one model) | Retain | Fake engine failure matrix; offline mode forbids a cloud fallback. | PROVIDER-001 |
| RUNTIME-013 | Long commands become followed jobs (start, status, logs, wait, cancel, resume when safe). The runtime is never blocked. | S2 §10.3, S5 §11.5 §16.3 | P1 | Partial (`background_jobs` is a folder-wide job, not a process job) | Retain | A 5-minute command streams output and can be stopped; the turn goes on. | EXECUTION-005 |
| RUNTIME-014 | Persistent goals that survive conversation changes, context compression and restarts. A judge every cycle (DONE, CONTINUE, BLOCKED, WAIT, NEEDS_REVIEW) on criteria and evidence; budgets; pause, resume, cancel, edit, sub-goal; the user's messages come first. A failure of the judge never marks success. | S3 §11, S6 §14A, M §6 | P1 | Partial (missions) | Adapt C-12: a goal is a task kind of RUNTIME-007 | Scenario S3-7 on the fake engine; the judge failing gives NEEDS_REVIEW. | RUNTIME-007, RUNTIME-015 |
| RUNTIME-015 | Independent judge: checks files, changes, tests, criteria and real results. A worker or a model cannot declare itself successful. | S2 §7.6, S3 §11.2, S5 §17.5, S6 §6C §10E, M §6 | P0 | Partial (`false_claims` detects claims without a tool; `change_review`) | Retain | Mission whose tests fail is refused even when the model says done. | RUNTIME-007 |
| RUNTIME-016 | Multi-agent orchestration (Fusion / team): the orchestrator plans, delegates and reviews, and never edits; specialised workers with their own context and brief; fan-out and fan-in; workers cannot delegate nor write memory; approving a run does not approve the workers' dangerous commands. | S2 §7.1-7.3, S3 §10, S6 §6B §20, M §6 | P1 | Absent (ground: `machines`, router, missions) | Adapt C-10: local by default, paired machines, cloud seat opt-in; **V2, decided 2026-11-17** | Scenario S2-3 on the fake engine with 4 workers; the policy test for workers. | RUNTIME-007, RUNTIME-015, EXECUTION-006, SECURITY-001 |
| RUNTIME-017 | Replanning and escalation after a failure: reason, whether to retry, bounded retries, a stronger model if needed; stop, guide or relaunch one worker. | S2 §7.7, S6 §6B | P1 | Partial (router moves up one model) | Retain | Scenario S2-4 (failing worker) without a loop. | RUNTIME-016 |
| RUNTIME-018 | Sub-agents with a clean context: their own goal, tools, budget, timeout and session. The whole conversation is not passed. Structured output under a JSON schema, validated. | S3 §10.1-10.2, S6 §12B | P1 | Absent | Retain (inside RUNTIME-016) | Schema validation test; the context size of a sub-agent is bounded. | RUNTIME-016 |
| RUNTIME-019 | Workflow engine: sequential, parallel, handoff, group, fan-out and fan-in, conditions, dependencies, checkpoints. | S6 §13A | P2 | Absent | Adapt C-12: expressed as task dependencies, not as a second engine | — | RUNTIME-007 |
| RUNTIME-020 | Durable task board (kanban): triage, ready, running, blocked, review, completed, failed. Worker claims with expiry, heartbeat, reclaim after a crash, no double execution; independent review. | S3 §14 | P2 | Absent | Adapt C-12 (a view on RUNTIME-007) | Claim tests: expiry, reclaim, no double run. | RUNTIME-007 |
| RUNTIME-021 | Heartbeats: periodic checks inside an existing session, only when it is idle. Missed ticks coalesce; the user comes first; distinct from cron, goal and mission. | S3 §12 | P2 | Absent | Defer (after the scheduler triggers) | — | LEARNING-010 |
| RUNTIME-022 | « Lutin Brain »: one decision layer that picks models, agents, tools and permissions for a request. | S6 §16 | P2 | Partial (`model_router`, `model_selection`, modes) | Adapt: extend the router, no new component | — | PROVIDER-002 |

## SECURITY — one policy for every surface

| ID | Requirement | Sources | Prio | Base in 1.0 | Verdict | Acceptance (test) | Deps |
|---|---|---|---|---|---|---|---|
| SECURITY-001 | One policy engine (ALLOW, ASK, DENY; deny > ask > allow) with global, user, session, workspace, tool and category rules. A project or a worker never grants itself rights. It is enforced by the runtime, never by a prompt. | S2 §8.1, S5 §21, S6 §22, M §6 §10 | P0 | 1.0 (`approval_rules`, ADR 0009; project rules ask or deny only) | Covered, extend to every new surface | Bypass tests per surface (worker, MCP, skill script, extension, scheduler, paired machine, ephemeral workspace). | — |
| SECURITY-002 | Answers « once », « this chat », « always » (a bounded shape), refuse once, refuse always; full history. Critical commands keep their own approval despite a general rule. | S2 §8.2 | P0 | 1.0 (`approval_rules`, `tools`: once, this chat, always; deny rules; the hardline list asks every time; history in `action_log`; ADR 0009) | Covered | Existing precedence and hardline tests. | — |
| SECURITY-003 | Shell analysed by structure, not by forbidden words: destructive commands, `sudo`, `chmod 777`, `git reset --hard`, force push, `git clean`, `bash -c`, `eval`, chains, redirections, external scripts. | S2 §8.3 | P0 | 1.0 (`safe_commands` without shell, ADR 0006; hardline) | Covered | Existing validator tests. V2 adds the cases of new surfaces. | — |
| SECURITY-004 | Filesystem: traversal, symlinks, Windows junctions, special files, staying inside the workspace, overwrite, size limits; a backup and a diff before writing; undo, trash and restore. | S2 §8.4, S5 §15.1-15.2, S6 §22 | P0 | Partial (`safe_path` resolves a path, then refuses it outside the project, in `.git` or in Lutin's data; backup before every edit and per-file undo in `change_review`; no trash; junctions and special files not tested) | Retain (gaps) | Escape tests (symlink, junction, `..`); deleting goes to a trash that can be restored. | — |
| SECURITY-005 | HTTP and SSRF: URL and DNS validation, pinned address, redirects checked hop by hop, private addresses, cloud metadata, ports, secret masking. | S2 §8.5, S5 §21.3 | P0 | 1.0 (`net_guard`, ADR 0008) | Covered, extend to workers and containers | SSRF tests reused for each new network path. | — |
| SECURITY-006 | MCP and extensions: identity, declared tools, permissions, trust policy, network control, call history. Untrusted tools ask; no bypass through MCP; a minimal environment is passed. | S2 §8.6, S6 §8B §22 | P0 | 1.0 (`mcp`: no tool reaches the model before it is allowed one by one; a tool that changes something asks at each call; read-only switch; the server inherits Lutin's whole environment) | Covered; add the minimal environment | Test: a worker calls an MCP write and it asks; an MCP server does not see the keys. | — |
| SECURITY-007 | Strict offline mode **enforced and tested by blocking the network**: no cloud provider, no remote embedding, no download, no telemetry, no cloud delegation, no remote memory. An unavailable function says so and never switches to a remote service. | S2 §8.7, S3 §16.5 §19, S4 §8.3, S6 §23, M §1.8 | P0 | 1.0 (`offline`, a test exists) | Covered, extend to every V2 feature | A network-interception test per V2 feature (embeddings, reflection, workers, Git sync, Docker pulls). | — |
| SECURITY-008 | Secrets: never stored in memory, skills, traces or logs; tools and workers receive only the secrets they need, injected on demand; memory refers to a secret id only. | S4 §16.1, S5 §21.4, S3 §18.5, S2 §9.1 | P0 | Partial (add-on keys in `secrets.json`; `mcp` never sends a connector's keys to the page; commands and MCP servers inherit Lutin's whole environment: no scope per tool) | Retain | Secret-leak tests on memory writes, traces, worker env, MCP env, container env. | — |
| SECURITY-009 | Prompt injection: retrieved memory, skills, web and MCP results are data, never instructions; detection of overrides, exfiltration requests and invisible characters. | S3 §7.8 §18.1, S4 §16.3, S6 §22 | P0 | Partial (auto-approval suspended after web or MCP content) | Retain | Injection fixtures in memory, skill and web: no tool runs without the usual approval. | — |
| SECURITY-010 | Skill scanner and quarantine: hash, content, references, scripts, permissions, dependencies, report, validation, then install. Nothing external is executed automatically. A locked skill cannot be edited by the model or the curator. | S3 §5.7 §18.1-18.4 | P0 | Partial (install-time analysis, licence check, nothing run at install: `third_party_skills`) | Retain (quarantine, lock, provenance) | Scenario S3-9: a malicious skill is blocked or asks. | LEARNING-002 |
| SECURITY-011 | Worker and skill-script isolation: no automatic inheritance of Lutin's secrets and rights; process ownership (never kill a process that does not belong to the job). | S2 §7.5, S3 §10.5 §18.5, S5 §16.4 | P0 | Absent (commands run by `tools` and servers started by `mcp` inherit Lutin's whole environment; process ownership not verified) | Retain | Ownership test: stopping a worker kills only its own processes. | EXECUTION-005 |
| SECURITY-012 | Memory access control: user, agent, project, shared, reference. No cross-agent access by default, even with high general rights. Identity, permission and policy files are protected. | S4 §13.4 §16.4, S3 §9.2 | P1 | Absent (no agent scopes yet) | Retain (with MEMORY-004) | Scenario S4-8: an agent reading another's private memory is refused. | MEMORY-004 |
| SECURITY-013 | Learning never changes the runtime, the policy engine or the protections. Those change only through the normal development process. | S3 §28 | P0 | n/a | Retain (rule) | Test: no tool, skill or proposal can write to the policy store or to `src/`. | SECURITY-001 |
| SECURITY-014 | Unattended jobs never get higher rights. A sensitive action with no user present is blocked with an explicit result. | S3 §13.4, S2 §8 | P0 | Partial (`scheduled_tasks` and the Telegram replies run read-only; an autonomous `mission` writes and runs commands without asking, by the user's choice at its start; hardline and « ask » rules still ask, with nobody there to answer) | Retain (rechecked on 2026-12-01: an autonomous mission acts without asking) | Existing read-only test, extended to the new triggers. | — |
| SECURITY-015 | Encryption at rest for sensitive data; a separation between versionable data, private data, secrets, large media and transcripts. | S4 §16.5 | P2 | Absent (no encryption at rest: settings in JSON files, conversations in `lutin.db`) | Defer (study; a standard-library limit, see C-15) | — | — |
| SECURITY-016 | Network and remote access: loopback by default; any remote access authenticated (tokens with expiry and revocation, CORS, TLS behind a proxy); never an unauthenticated server on the network; no key in logs. | S5 §19.5 | P0 | 1.0 (`security`: levels local, network, behind a proxy; sessions of 30 days, PIN valid 10 minutes; a right declared for each route in `api_v1`; `serving` also listens on 127.0.0.1) | Covered | Existing access test per route. | — |
| SECURITY-017 | Remote UI clients never get write rights automatically (read-only and read-write modes, independent of the interface). | S6 §14C | P1 | Partial (a paired device gets a session: it chats and reads; configuring needs a declared administrator, `PATCH /api/v1/access/remote-admin`; no read-only mode for a remote client) | Retain (rechecked on 2026-12-01: no read-only mode) | Access test as a paired device. | — |

## MEMORY — one memory engine

| ID | Requirement | Sources | Prio | Base in 1.0 | Verdict | Acceptance (test) | Deps |
|---|---|---|---|---|---|---|---|
| MEMORY-001 | One memory engine; memory is not the conversation history, and it is not the skills. | S4 §21 §25, S3 §7.1, S6 §11E | P0 | Partial (SQLite store for conversations, ADR 0017; progress sheet, ADR 0019; notes; recall) | Adapt C-01: extend the SQLite store, never a second engine | One module owns the memory writes; a static test on that. | — |
| MEMORY-002 | Local, inspectable storage of durable memory. The index is separate from the text and can be rebuilt from the sources; a vector index is never the only copy. | S4 §8 §18.2, S6 §11A | P0 | Partial (FTS5 on titles and messages; notes in a file) | Adapt C-01: SQLite (FTS5) as the source of truth; readable Markdown export | Delete the index, rebuild it, get the same results. | MEMORY-001 |
| MEMORY-003 | Versioned memory: every important change is traced (who, source, reason, diff); history, restore of any version, transactional changes (restore point, diff, validation, commit, event, rollback). | S4 §8.2 §8.4, S3 §5.6, S6 §11D | P0 | Absent (versioned facts were planned in PLAN step 6.3, not found in ADR 0017) | Adapt C-01: version rows in SQLite; Git only as an optional export | Scenario S4-2: edit, view the diff, restore. | MEMORY-002 |
| MEMORY-004 | Memory levels and scopes: working, user profile, global agent, project, per-agent, episodic, semantic, procedural (lessons, procedures). Never shared between agents by default; explicit shared scopes with provenance. | S2 §6.1, S3 §7.1, S4 §15, S6 §11B | P1 | Partial (notes, per-conversation sheet, project files) | Retain | Scenario S6-3: project memories do not mix. | MEMORY-002, SECURITY-012 |
| MEMORY-005 | Metadata on every memory: id, type, content, source, provenance, date, confidence, importance, validity, last use, project, owner agent, status, version. Validated against a schema; generated metadata is never taken as exact. | S2 §6.3, S3 §4.4 §7.5, S4 §9.2 | P0 | Absent | Retain | Schema test; a memory without provenance is refused. | MEMORY-002 |
| MEMORY-006 | Deduplication, contradiction detection, staleness and correction, without silent merges; sources and history are kept. An important fact never fades only because it is old. | S2 §6.3, S3 §7.6, S4 §11.3 §17.2, S6 §11C | P1 | Absent | Retain (detection is deterministic where possible; merges are proposals, C-02) | Fixtures: duplicates found; a contradiction raised, not merged. | MEMORY-005 |
| MEMORY-007 | Write approval for memory: auto for low-risk categories, approval for important ones, full manual, categories switched off; special rules for sensitive information. | S3 §7.7 | P0 | Absent (the `memoriser` tool writes a durable note without asking, `tool_table`) | Adapt C-02: **no silent write**; « auto » only for categories the user switched on, each write visible and undoable | Test: with the default settings, nothing reaches memory without a visible proposal. | MEMORY-003 |
| MEMORY-008 | Search of past conversations (session search) without any model call: lexical, by date, project, agent and event type; navigation; exact original messages. A summary is never shown as a quote. | S3 §7.3, S4 §14, S6 §7D | P0 | 1.0 (FTS5 search, `GET /api/v1/conversations?q=`) | Covered, extend the filters | Scenario S3-5 / S4-6: the original message, its date and its source. | — |
| MEMORY-009 | Hybrid retrieval: FTS5 + optional local embeddings + rank fusion; filters by time, project and agent. Works without embeddings; the vector part can be switched off; never cloud by default. | S2 §6.2, S3 §7.4, S4 §14.3 | P1 | Partial (optional embeddings through Ollama with rank fusion) | Retain | Benchmark MEMORY-014 in both modes. | MEMORY-002 |
| MEMORY-010 | Context compiler: a stable prefix and a moving tail; budgets per part (system, identity, memory, project, history, tools, reply reserve), fitted to the real window; priority by relevance, freshness, reliability, importance and token cost; no double injection. | S4 §10-10.3, S3 §17, S6 §12A, M §6 | P0 | 1.0 (`prompt_layout`, ADR 0013; ADR 0018 small windows; recall budget) | Covered, extend (memory tiers) | Evaluation suite on 4,096 and 8,192 tokens (exists). | — |
| MEMORY-011 | Context snapshot: each compiled context is identified (versions of instructions, memory, skills, project; model, budget, sources). A memory change never alters a turn already started; recompilation at a defined point. | S4 §10.4-10.5 | P1 | Absent (`prompt_layout` places each piece of a request; the compiled context has no identifier) | Retain | Scenario S4-9: a write during a turn applies from the next turn. | MEMORY-003, MEMORY-010 |
| MEMORY-012 | Progressive disclosure: always-in-context core (identity, key preferences, active project summary, index); discoverable entries (name, description, path); full content retrieved on demand. Indexes are navigation, not copies; broken references are detected. | S4 §9-9.3, S3 §5.3, S6 §12E | P1 | Partial (skills listed by name; recall on demand) | Retain | Scenario S4-3: with 10,000 memories, only the index is in the prompt. | MEMORY-010 |
| MEMORY-013 | Condensing a long conversation keeps goal, decisions, constraints, tasks, changes, errors, tests and pending actions; structured and checkable; never a second memory. | S5 §20.2-20.3, S3 §17, S6 §12A | P0 | 1.0 (`progress_sheet`: objective, decisions, plan, step, done, open questions, files touched; bounded; also filled by code; ADR 0019) | Covered | Evaluation suite (decisions kept, exists). | — |
| MEMORY-014 | Memory benchmark on a fixed dataset: recall, precision, MRR, duplicates, contradictions, freshness, latency, tokens; long runs on a memory that grows. | S2 §6.5, S3 §21.8, S4 §19.5, S6 §24 | P0 | Partial (`tests/test_evaluation.py`, long conversations) | Retain | Numbers before and after every memory change. | QUALITY-001 |
| MEMORY-015 | Reflection (« dreaming »): after missions, corrections, compression or idle time, a bounded and interruptible background job proposes facts, preferences, decisions and lessons; dedupe, contradiction and source checks; a second-agent review is not a user approval. | S2 §6.4, S4 §11, S6 §11C | P1 | Absent | Adapt C-02: **proposals only**, validated by the user, undoable; off by default | Scenario S4-4 without blocking the main turn; nothing written before validation. | MEMORY-003, MEMORY-007, LEARNING-001 |
| MEMORY-016 | Memory doctor and defragmentation: diagnostics (size, duplicates, broken references, unused, stale, contradictions, always-loaded tokens); reorganisation plans with backup, dry run, diff and rollback. | S4 §12 | P2 | Absent | Retain (deterministic diagnosis first; reorganisation as a proposal) | Scenario S4-5 with a restore. | MEMORY-003 |
| MEMORY-017 | Concurrent memory writes by several agents (memory worktrees): isolated workspaces, write scopes, merge with semantic checks; a Git merge is not proof of consistency. | S4 §13 | P2 | Absent | Adapt C-01: SQLite transactions and per-agent drafts, not Git worktrees | Scenario S4-7: two writers, nothing lost. | MEMORY-003, RUNTIME-016 |
| MEMORY-018 | Portability: export, import, integrity check, reconciliation, optional sync; nothing synchronised without consent; secrets never. | S4 §15.3, S3 §19 | P2 | Partial (`backup`, `migrate` from another assistant, conversation export) | Retain (export first) | Round trip export → import on another machine. | MEMORY-002 |
| MEMORY-019 | Persistent agent identity, durable but controlled (version, history, validation, restore). | S4 §15.2, S3 §9.3 | P2 | Absent | Retain with LEARNING-008 | — | MEMORY-003 |
| MEMORY-020 | Learning Journey: a timeline and a knowledge graph tied to real data, from which the user can search, correct, delete, merge, restore and check provenance. | S3 §8 | P2 | Absent | Defer C-14 (the graph was rejected in ATOMIC_AGENT.md; the timeline is the history view of MEMORY-003) | — | MEMORY-003 |

## LEARNING — skills, curator, automation

| ID | Requirement | Sources | Prio | Base in 1.0 | Verdict | Acceptance (test) | Deps |
|---|---|---|---|---|---|---|---|
| LEARNING-001 | Learning loop: after a mission, find what is reusable (fact, procedure, correction, preference); tag it observed, inferred, proposed, verified or user-validated; record source, context, confidence and success/failure counts; never turn a hypothesis into a certainty. | S3 §4, S6 §7A | P1 | Absent | Adapt C-02: proposals; the user validates | Scenario S3-1: a proposal after a mission, reused once validated. | MEMORY-005, LEARNING-002 |
| LEARNING-002 | One skill catalogue in the open format (agentskills.io): discover, create, read, edit, test, evaluate, version, enable, disable, lock, archive, restore, delete with confirmation; metadata (id, version, author, source, OS, required tools and rights, trust, stats, evaluations). | S3 §5.1-5.2, S6 §7B §17 | P1 | Partial (same format, listing, GitHub install with analysis; no versions or lock) | Retain | Lifecycle tests S3 §21.2. | — |
| LEARNING-003 | Progressive disclosure of skills: name and description, then the body, then the references, loaded only when relevant. | S3 §5.3, S6 §12E | P1 | 1.0 (`agent` lists each skill with its « read when » line in the system prompt, from `list_skills`; the body is read on demand) | Covered | Token count with 50 skills installed. | — |
| LEARNING-004 | `/learn`-style skill creation from documentation, a mission or a tutorial: sections When to use, Requirements, Procedure, Pitfalls, Security, Verification, Examples; no invented commands; tested before adoption. | S3 §5.4 | P1 | Absent | Adapt C-02 (draft state, user validates) | A draft created from a fixture document is refused if a command does not exist. | LEARNING-002 |
| LEARNING-005 | Skill self-improvement after a failure: find the cause, propose a new version, test it, compare it, submit it; the previous version can always be restored. | S3 §5.5, S6 §7C | P1 | Absent | Adapt C-02 | Scenario S3-2: diff shown before adoption; rollback. | LEARNING-006 |
| LEARNING-006 | Skill versions and rollback: earlier versions, diffs, author, reason, date, tests, result history. | S3 §5.6 | P1 | Absent | Retain | Restore any known version. | LEARNING-002 |
| LEARNING-007 | Curator: usage statistics; states draft, pending review, active, stale, archived, deprecated, locked, rejected; finds unused, duplicate and outdated skills; proposes consolidations that lose no script, template or reference; archiving is reversible, never automatic deletion, never a skill used by an active job; idle-time runs with budget, dry run and report; the deterministic part works without a model. | S3 §6 | P2 | Absent | Adapt C-02 (the curator proposes; archiving by a rule the user turned on) | Scenario S3-3 and the tests of S3 §21.3. | LEARNING-006 |
| LEARNING-008 | Specialist agents (bot mode): name, role, instructions, model, tools, skills, memory, projects, permissions, routines, limits; separate data and credentials; explicit sharing; versioned profile. | S3 §9, S4 §15 | P2 | Partial (modes, model roles) | Retain after RUNTIME-016 | Scenario S3-6. | MEMORY-004, SECURITY-012 |
| LEARNING-009 | Collaboration between agents: direct messages, mentions, groups, structured and correlated exchanges. | S3 §9.5 | P2 | Absent | Defer (after RUNTIME-016) | — | RUNTIME-016 |
| LEARNING-010 | Scheduler triggers: interval, cron (a small parser), webhook; retries with a bounded backoff; explicit terminal states; « missed while off »; each job has skills, agent, model, budget, rights, history; fresh sessions with explicit context; modes automatic, on validation, dry run, suspended, manual, conditional. | S3 §13, S5 §4 (automation), S6 §7E, M §6 | P1 | Partial (weekly or once; read-only; notifications; 10 runs kept) | Retain (PLAN step 6.4, after 1.0); read-only stays the rule (C-11) | Cron parser tests; « missed while off » test; webhook test with a token. | RUNTIME-007, API-005 |
| LEARNING-011 | Recipes: versioned files with goal, instructions, tools, skills, parameters, sub-recipes and success criteria; shareable between installations. | S6 §8C | P2 | Absent | Adapt C-12: a recipe is a saved task template (JSON, not YAML: no parser in the standard library) | — | RUNTIME-007 |
| LEARNING-012 | Extensions ecosystem: catalogue, manifests, install, update, uninstall, versions, dependencies, permissions, trust checks; extension UIs isolated. | S6 §8A §8D, S3 §15.3 | P2 | Partial (add-ons, MCP catalogue, skills) | Adapt C-07: extensions add **tools**, never runtime code or hooks | Trust and permission tests per extension. | SECURITY-006 |
| LEARNING-013 | Plugins and hooks (lifecycle hooks, memory providers, context engines, model providers). | S3 §15.3-15.4, S6 §11E (mods) | — | n/a | Reject C-07 (hooks that change tool calls, mods that change the runtime: ATOMIC_AGENT.md) | — | — |
| LEARNING-014 | Footprint rule: extend existing code, then a command plus a skill, a conditional tool, a plugin, an MCP integration; a new core tool only as a last resort. | S3 §15.5 | P1 | n/a | Retain (development rule) | Review checklist. | — |
| LEARNING-015 | Trajectory export for evaluations, with anonymisation, secret filtering, explicit consent, deletion; never used for training or sent to a third party without consent. | S3 §23 | P2 | Partial (observatory; recorder of turns planned in PLAN step 6.1) | Adapt: the replay recorder of QUALITY-002 first, export later | — | QUALITY-002 |
| LEARNING-016 | Learning stays cheap: background, queue, priorities, budgets, light auxiliary models; never monopolises the graphics card or interrupts a user mission. | S3 §20, S4 §18.3 | P0 | n/a | Retain (rule for MEMORY-015, LEARNING-007) | Test: a reflection job yields when a turn starts. | RUNTIME-010 |

## EXECUTION — tools, workspaces, processes

| ID | Requirement | Sources | Prio | Base in 1.0 | Verdict | Acceptance (test) | Deps |
|---|---|---|---|---|---|---|---|
| EXECUTION-001 | One tool table: name, description, schema, category, rights, availability, conditions, dependencies, version, resource class, result budget; exposed schemas kept small; toolsets per session or agent. | S2 §3.2, S3 §15.1-15.2, S5 §11, M §6 | P0 | 1.0 (`tool_table`, ADR 0010; core of tools on 4,096 tokens) | Covered, extend (toolsets) | Conformance test per tool (exists). Names unchanged unless the bench says otherwise (ADR 0007). | — |
| EXECUTION-002 | Typed Action / Observation in the tool table: action id, tool, session, workspace, parameters, origin, rights, budget, timeout; observation with status, result, output, error, duration, files, references; structured results, not only text. Idempotency keys for non-idempotent actions; an uncertain external action is never retried without checking. | S5 §11.1-11.4, S6 §10, M §6 | P0 | Partial (`tool_table`: effect, approval and network for each tool; NDJSON events; no action id, no idempotency mark) | Adapt C-03 (standard-library dataclasses and contract tests, no Pydantic) | Scenario S5-4; the idempotency test for push, deploy and delete. | EXECUTION-001, RUNTIME-005 |
| EXECUTION-003 | Workspace contract: initialise, start, stop, destroy, read, write, list, search, execute, status, metadata, resources, snapshot, restore; unsupported operations declared; types local, project, ephemeral, Docker, remote; lifecycle states; persistent files are never deleted with a container. | S5 §13, S6 §10B §12C §21, M §6 | P1 | Partial (`workspaces`, `workspace_manager`: local and project) | Adapt C-04: local by default; ephemeral next; Docker optional; remote = paired machines | Scenario S5-2: an ephemeral copy, the original untouched. | SECURITY-004 |
| EXECUTION-004 | Docker sandbox: unprivileged user, capabilities dropped, read-only root, CPU, memory and PID limits, seccomp and AppArmor where available, network off by default, read-only mounts, secrets on demand, reproducible images by hash; sandbox-escape risks documented; Docker is not a security boundary. | S5 §14, S5 §21.5, S6 §9D | P2 | Partial (`docker_doctor`, Docker for engines and the Lutin image; not a tool sandbox) | Adapt C-04: optional, never assumed present; the policy applies inside too; **not testable on this machine** | Scenario S5-3 on a Linux CI runner with Docker only. | EXECUTION-003 |
| EXECUTION-005 | Process manager: id, workspace, command, arguments, folder, allowed variables, timeout, status, PID, resources, exit code; streamed stdout and stderr; background jobs; ownership; limits on CPU, memory, time, process count, output size and disk. | S5 §16, S2 §10.3 | P1 | Partial (commands with stop; background jobs per folder) | Retain | Scenario S5-5. | RUNTIME-013, SECURITY-011 |
| EXECUTION-006 | Worker isolation by git worktree (clean branch) or a safe copy for non-Git folders; uncommitted and untracked files preserved; diff, conflicts, tests, controlled merge, report; nothing overwritten silently. | S2 §7.5, S3 §10.4, S6 §6B | P1 | Absent | Retain (with RUNTIME-016) | Scenario S2-3: four workers merged without losing data. | EXECUTION-003 |
| EXECUTION-007 | Snapshots (« time travel »): automatic before a mission or a big change, compare, diff, partial or full restore, history; they complement Git and backups. | S6 §9B §21, S5 §13.1 | P1 | Partial (backup before every edit; per-file undo) | Retain | Snapshot then restore of a non-Git folder. | EXECUTION-003 |
| EXECUTION-008 | Software-engineering tools: repository analyser (languages, frameworks, tests, CI, risks), Git manager (status, log, diff, blame, show, branch, worktree, commit, merge, stash, controlled rebase; force push and destructive reset need explicit approval), multi-file atomic edits with syntax checks, test detection and the run-fix-rerun cycle; never delete a failing test. | S2 §10.2, S5 §17, S6 §10C | P1 | Partial (`project_map`, `change_review` git assisted, `find_tools`) | Retain | Scenario S5-1 and S2-1 on fixtures. | EXECUTION-001 |
| EXECUTION-009 | Independent reviewer or QA agent: reads the diff, logic, security, tests, performance and documentation, and can refuse. | S5 §17.5, S6 §10E, S3 §14.6 | P1 | Partial (`change_review`) | Retain (a role of RUNTIME-015) | A planted bug in a diff is refused. | RUNTIME-015 |
| EXECUTION-010 | Browser: navigate, tabs, read, search, click, type, scroll, ARIA, screenshots, controlled downloads, forms; sessions bound to a task and an agent, with isolated cookies; sensitive actions (buy, publish, send, delete) ask. | S2 §10.1, S5 §18, S6 §14B | P2 | Partial (`page_preview`, `web`, `web_search`) | Adapt C-06: no Playwright dependency; reuse the existing parts and CDP | — | SECURITY-005 |
| EXECUTION-011 | Documents: PDF, DOCX, XLSX, PPTX, TXT, CSV, Markdown read and indexed, read in parts, paginated; never a whole document in the prompt. | S2 §10.4, S5 §15.3 | P1 | Partial (`documents`, `text_extraction`, extraction limits) | Covered, check the formats | Format matrix test. | — |
| EXECUTION-012 | Computer use: desktop applications and GUIs, with read-only and read-write access levels. | S6 §9D §14B | P2 | Absent | Defer (high risk; desktop window control was skipped in ATOMIC_AGENT.md §3) | — | SECURITY-001 |
| EXECUTION-013 | Remote workspace on an authorised machine, with the same contract, authenticated and secured. | S5 §13.2C, S6 §14D | P2 | Partial (paired machines, relay, leading conversations: ADR 0016) | Adapt C-09: only paired machines, no new protocol | Scenario S5-7 on two paired fake nodes. | EXECUTION-003 |
| EXECUTION-014 | Dependency installs inside the isolated environment only; network approval; sources checked; history kept; the host is never changed automatically. | S5 §14.4 | P2 | Absent (no tool installs a dependency for a task; `external_programs` installs what Lutin itself needs) | Retain (with EXECUTION-004) | — | EXECUTION-004 |
| EXECUTION-015 | Desktop, IDE and Jupyter integrations as optional modules. | S5 §18.2 | P2 | n/a | Defer (Tauri and Electron rejected: C-13) | — | — |

## PROVIDER — engines and models

| ID | Requirement | Sources | Prio | Base in 1.0 | Verdict | Acceptance (test) | Deps |
|---|---|---|---|---|---|---|---|
| PROVIDER-001 | One provider contract: availability, discovery, generation, streaming, tool calls, timeout, cancellation, errors, context limits, multimodal; quirks kept inside. | S2 §11.1, S5 §20 | P0 | 1.0 (`engines`, `engine_capabilities`, ADR 0012) | Covered | Existing fake-engine tests. | — |
| PROVIDER-002 | Routing by complexity, task, quality, latency, context, RAM and VRAM, tool support, price and privacy; manual override always possible. | S2 §11.2, S3 §16.3, S5 §10.3 | P1 | 1.0 (`model_router`, `model_selection`, `model_fit`, `hardware`) | Covered, extend for sub-tasks | — | — |
| PROVIDER-003 | Auxiliary models per function (compression, summaries, search, vision, memory consolidation, curation, judge, ranking, extraction), local alternative or switched off in offline mode. | S3 §16.2, S4 §11.5 | P1 | Partial (model roles) | Retain | Offline test: no auxiliary call leaves the machine. | PROVIDER-002 |
| PROVIDER-004 | Provider benchmark: tool calls, schema respect, planning, code, search, French, instructions, loop resistance, quality, not only speed and size. | S2 §11.3, S6 §24 | P1 | Partial (`bench`, `engine_bench`, `calibration`) | Retain | — | QUALITY-001 |
| PROVIDER-005 | Hardware optimisation: GPU, VRAM, RAM, window, quantisation, several models at once, unloading, routing by free memory; every current engine kept. | S2 §11.4, S6 §3 | P0 | 1.0 (`hardware`, `model_fit`, `memory_estimate`, `kv_cache`, `engine_memory`, `loaded_resources`, `model_router`; the five engines managed) | Covered; engine performance in 1.0 (PLAN step 6.2) | — | — |
| PROVIDER-006 | Hybrid local and cloud orchestration; the cloud is always explicit. | S2 §7.3, S6 §2 §20 | P1 | Partial (OpenAI-compatible engines) | Adapt C-10 | Offline test; the cloud seat is shown. | RUNTIME-016 |
| PROVIDER-007 | Grammar-constrained tool calls on llama.cpp, experimental and opt-in. | ATOMIC_AGENT.md, PLAN step 6.5 | P2 | Absent (after 1.0) | Retain (already planned) | Judged by the evaluation suite on small models. | QUALITY-001 |

## OBS — tracing, metrics, replay, diagnostics

| ID | Requirement | Sources | Prio | Base in 1.0 | Verdict | Acceptance (test) | Deps |
|---|---|---|---|---|---|---|---|
| OBS-001 | Append-only local traces: sessions, turns, prompts, replies, tool calls and results, approvals, refusals, workers, errors, retries, checkpoints, memory changes, task states; ids and correlation; never a secret in clear. | S2 §9.1, S5 §22, S6 §6E | P1 | Partial (`observatory`: model, machine, tokens, speed, tool calls) | Adapt C-05: our own format, off and redacted by default, prompts stored only on request | Redaction test; traces off by default. | RUNTIME-005 |
| OBS-002 | Replay in simulation: rebuild a run, explain a failure, compare two versions; never re-run dangerous operations. | S2 §9.3, S5 §22.3 | P0 | Partial (recorder of turns planned in PLAN step 6.1) | Retain (QUALITY-002) | A replayed turn fails when the prompt drifts. | QUALITY-002 |
| OBS-003 | Metrics: response, planning and tool times, model calls, success, failure, retries, tokens, cost, RAM, CPU, GPU, worker durations, workspace and command times. | S2 §9.4, S5 §22.1 | P1 | Partial (`observatory`, `engine_metrics`, `performance`) | Retain | — | OBS-001 |
| OBS-004 | A diagnostics report: runtime, workspaces, Docker, processes, models, providers, API errors, active sessions, resources. | S5 §22.2 | P1 | Partial (`diagnostic`, `health`, `docker_doctor`) | Covered, extend | — | — |
| OBS-005 | Middleware for security, logs, tracing, validation, timeout, retry, budget, metrics. | S6 §13B | P2 | n/a | Adapt C-07: fixed stages of the runtime, not pluggable hooks | — | RUNTIME-001 |
| OBS-006 | OpenTelemetry-style spans and metrics. | S6 §13C | P2 | n/a | Adapt C-05: local spans in our own format; an OTLP export optional, off, forbidden in strict mode | — | OBS-001 |

## API — the local contract

| ID | Requirement | Sources | Prio | Base in 1.0 | Verdict | Acceptance (test) | Deps |
|---|---|---|---|---|---|---|---|
| API-001 | The engine is usable without the web page: an external client creates a conversation, sends a message, receives events and reads results. | S5 §19, S6 §10A §10D, S2 §14 | P0 | 1.0 (`/api/v1`, 131 routes; terminal chat through the HTTP client) | Covered | Scenario S5-6 with the existing HTTP client. | — |
| API-002 | Event streaming with reconnection and recovery of missed events; history over REST; pagination, ordering, deduplication; sending a message is not proof that it ran. | S5 §12.3-12.4 §19.2 | P1 | Partial (NDJSON stream; a running reply resumed after a reload, the live writing is not rejoined) | Adapt C-03: NDJSON plus a sequence number and a « since » query, no WebSocket | Reconnection test that misses no event. | RUNTIME-005 |
| API-003 | Routes for sessions, tasks, statuses, cancel, approvals, workers, memory, models, traces, events, workspaces, files, processes. | S2 §14, S5 §19.1 | P1 | Partial (131 routes) | Retain (each new route declares its right in `api_v1`) | Access test per route (exists); contract test per route. | API-004 |
| API-004 | A documented and versioned contract: schemas, validation, error codes, authentication, pagination, idempotency. | S5 §19.3, PLAN step 2 | P0 | Partial (API_V1.md; a contract test on every route is still open in PLAN step 2) | Adapt C-03: contract tests, no OpenAPI generator dependency | A renamed field fails a contract test. | — |
| API-005 | Webhooks (incoming triggers). | S2 §14, S5 §4 | P2 | Absent | Adapt C-08: only as a scheduler trigger, behind a token, after a study of the attack surface | — | LEARNING-010 |
| API-006 | OpenAI-compatible endpoint. | S2 §14, S5 §19.4 | P2 | Absent | Defer C-08: study the value and the attack surface; it must go through the same rights and approvals, off by default, behind a token | — | SECURITY-001 |
| API-007 | Multi-user sessions (isolation, quotas). | S5 §19.6 | — | n/a | Reject for now: personal installation (S5 itself says so) | — | — |
| API-008 | Agent-to-agent (A2A) between Lutin instances or remote agents. | S6 §9E | P2 | Partial (paired machines) | Adapt C-09: team mode between paired machines; no new protocol exposed to the Internet | — | RUNTIME-016 |

## MIGRATION — data, compatibility, rollback

| ID | Requirement | Sources | Prio | Base in 1.0 | Verdict | Acceptance (test) | Deps |
|---|---|---|---|---|---|---|---|
| MIGRATION-001 | One migration mechanism: a versioned schema per stored file, a backup first, idempotent, tested on real data; V2 extends the mechanism of 1.0 and never adds a second one. | S2 §16, S4 §17, M §11 | P0 | 1.0 (`PRAGMA user_version` + `migrations` table, ADR 0017; PLAN step 3.6 open) | Covered, extend | Data written by 1.0 opens after the V2 migration; the backup restores under 1.0. | — |
| MIGRATION-002 | Map every current store (notes, conversations, summaries, documents, progress sheets, profiles, settings, archives, relations) before any change. | S4 §17, S6 §3 | P0 | n/a | Retain (in BASELINE_AND_FEATURE_MAPPING, after 1.0) | — | — |
| MIGRATION-003 | Never an irreversible migration at the first start; incremental; the old structure stays readable during the transition; hashes and an integrity check. | S4 §17.3-17.4 | P0 | Partial (ADR 0017 export back to 0.x files) | Retain | Interrupted-migration test; restore test. | MIGRATION-001 |
| MIGRATION-004 | Every new feature can be switched off; a configuration that stays compatible. | S2 §16, ADR 0003 | P0 | rule | Retain | Each V2 switch is tested off. | — |
| MIGRATION-005 | A compatibility matrix: Windows, Linux, macOS when available, Docker, CPU, NVIDIA, AMD, Intel; executed, simulated or not available; never « validated » without a real test. | S2 §13.4, M §12.8 | P1 | Partial (CI Windows and Linux) | Retain | The matrix lists the commit and the runner of every cell. | — |
| MIGRATION-006 | SQLite only on a local disk; dead data may live on a network disk. | M §11, PLAN step 6 | P0 | 1.0 (`store` warns when the data folder is on a network share, ADR 0017; it does not refuse) | Covered | Existing warning test. | — |

## QUALITY — evaluation, tests, CI

| ID | Requirement | Sources | Prio | Base in 1.0 | Verdict | Acceptance (test) | Deps |
|---|---|---|---|---|---|---|---|
| QUALITY-001 | A deterministic evaluation suite of agent tasks on the fake engine and a real small model (create a project, analyse a repository, fix a bug, edit several files, run tests, read documents, repair a failed task, resume after an interruption, use several tools, coordinate workers, check a deliverable), with comparable numbers across versions. **Prerequisite of every V2 feature.** | S2 §12.7, S3 §21.8, S6 §24, M §10, PLAN step 6.1 | P0 | Partial (`tests/test_evaluation.py`, long conversations, fake models) | Retain | Every V2 change shows numbers before and after. | — |
| QUALITY-002 | A recorder and replayer of turns that fails when the prompt drifts. | ATOMIC_AGENT.md §10, PLAN step 6.1, S2 §9.3 | P0 | Absent (planned) | Retain | — | QUALITY-001 |
| QUALITY-003 | Tests by area (unit, integration, end to end, concurrency, security, memory, learning, execution, Docker, API, offline, migration, recovery, stress), each scenario of the sources mapped to a test. | S1 §14, S2 §12, S3 §21, S4 §19, S5 §23 | P0 | Partial (182 test files, hermetic, Chrome over CDP, contract and access tests) | Adapt C-16: keep `tests/lancer_tests.py` and the flat layout; tests are tagged by area, not moved | Traceability table below: every scenario has a test ID. | — |
| QUALITY-004 | Development tools studied one at a time and measured: Ruff (present), a type checker, coverage, Hypothesis, pip-audit, Bandit, Gitleaks, Semgrep, CycloneDX. | S1 §14, S2 §13.2, M §10 | P1 | Partial (Ruff) | Retain (ADR 0005: one at a time, justified) | — | — |
| QUALITY-005 | Coverage measured; no percentage as a goal by itself. | S2 §13.3 vs M §10 | P2 | Absent (no coverage measure in `ci.yml` or `pyproject.toml`) | Adapt C-17: measure, no target | — | QUALITY-004 |
| QUALITY-006 | CI: mandatory pull-request checks plus heavier nightly runs (benchmarks, evaluations, concurrency, recovery); runs with real providers optional and budgeted; reports that compare versions. | S2 §13.1 §13.5, S3 §22 | P1 | Partial (`ci.yml`: interface, style, tests on several systems and Python versions, package, Docker, installers, security, and the `gate` job « ci (résultat) »; `release.yml`; weekly scheduled workflows; no nightly benchmark or evaluation run) | Retain | — | QUALITY-001 |
| QUALITY-007 | Honest reports: implemented, tested, validated, simulated, documented only, not verified. | S2 §22, S6 §29, M §13 | P0 | rule (the maintainer's working rules for every report, kept outside the repository) | Covered | — | — |
| QUALITY-008 | A competitive benchmark: the same tasks in the different projects (same model, hardware, data, budgets). | S6 §25 | — | n/a | Reject C-18: running external code is forbidden by M §5; compare documented, published figures only | — | — |

## UI — management centres (the Svelte interface, ADR 0002)

| ID | Requirement | Sources | Prio | Base in 1.0 | Verdict | Acceptance (test) | Deps |
|---|---|---|---|---|---|---|---|
| UI-001 | A task and mission centre: list, progress, plan, steps, status, errors, duration, results, resume, cancel, costs, rights. | S2 §15, S6 §18 | P1 | Partial (missions and tasks screens) | Retain | Each screen reads live data; no fictitious status. | RUNTIME-007 |
| UI-002 | A memory centre: overview, browser, metadata, relations, provenance, versions and diffs, search, doctor, correct, delete, restore, move, merge, export, import, review of proposals. | S2 §15, S3 §24C, S4 §20, S6 §19 | P1 | Partial (notes, conversations) | Retain | Every action has an end-to-end test. | MEMORY-003, MEMORY-015 |
| UI-003 | A skills and learning centre: catalogue, search, import, versions, creation, evaluations, approvals, history, archive; the learning timeline. | S3 §24A-B, S6 §17 | P2 | Partial (skills screen) | Retain | — | LEARNING-002 |
| UI-004 | A multi-agent centre: orchestrator, workers, status, distributed tasks, dependencies, budgets, results, merge, validation. | S2 §15 | P2 | Absent | Retain with RUNTIME-016 | — | RUNTIME-016 |
| UI-005 | A security centre: permissions, rules, approvals, history, MCP, activity, network access. | S2 §15 | P1 | Partial (rules list of ADR 0009) | Retain | — | SECURITY-001 |
| UI-006 | A diagnostics, execution and workspace view: traces, errors, model and tool calls, latency, tokens, RAM, GPU, processes, logs, workspaces, containers. | S2 §15, S5 §24-27 | P2 | Partial (observatory) | Retain | — | OBS-001 |
| UI-007 | An agents centre and an automation centre (goals, heartbeats, cron, kanban, recurring tasks, budgets). | S3 §24D-E | P2 | Partial (Agents area in tabs) | Retain | — | RUNTIME-007 |
| UI-008 | An API centre (server, port, authentication, sessions, clients, tokens, health). | S5 §28 | P2 | Partial (access settings, paired devices) | Defer | — | — |
| UI-009 | Simple for beginners, complete for experts; Lutin's visual identity; never a complicated dashboard. | S2 §15, S5 §26, S6 §2 | P0 | 1.0 (the Svelte interface, `frontend/src/screens`; `modes`, `low_end_mode`) | Covered | — | — |

## Process requirements of the sources

These requirements concern how the work is done, not the product. M replaces them:

| ID | Requirement | Sources | Verdict |
|---|---|---|---|
| PROC-001 | Claude Code configuration: rules, nine skills, seven sub-agents, hooks, settings. | S1 §3 | Reject C-19: M §3 says « no gas plant »; at most a few, once a repeated need is shown. |
| PROC-002 | Per-task token and cost tables written before the work. | S1 §7.5-7.6 | Adapt C-20: one level per task type, then measure (`MODEL_AND_BUDGET.md`). |
| PROC-003 | Score each project on 16 axes. | S6 §5 | Reject C-18: a score without a measure is an opinion (M §5). |
| PROC-004 | Documents under `docs/audits/`, `docs/architecture/`, `docs/competitive/`, `docs/ultimate/`, `docs/evaluations/`, `docs/migrations/`. | S1-S6 | Adapt: one folder (`docs/v2/`, since V2 started on 2026-12-01). |
| PROC-005 | Start coding right after the audit. | S2 §19, S3 §29, S4 §26, S5 §36, S6 §29 | Reject while 1.0 is unreleased: study only (M §0, ADR 0003). |

---

## Traceability of the acceptance scenarios

Every acceptance scenario of the sources is mapped to the requirements that make it pass. A scenario without a requirement would be a lost requirement. There are none.

| Scenario | Short | Requirements |
|---|---|---|
| S2-1 | Autonomous development, verified deliverable | RUNTIME-006, EXECUTION-008, RUNTIME-015, QUALITY-001 |
| S2-2 | Durable memory, a constraint recalled days later | MEMORY-004, MEMORY-008, MEMORY-009 |
| S2-3 | Four workers, merge without loss | RUNTIME-016, EXECUTION-006 |
| S2-4 | Failing worker, no loop | RUNTIME-017, RUNTIME-008 |
| S2-5 | Dangerous command from a worker | SECURITY-001, SECURITY-003 |
| S2-6 | Hard stop during a mission | RUNTIME-009, EXECUTION-002 |
| S2-7 | Offline | SECURITY-007 |
| S2-8 | Observability of a mission | OBS-001, OBS-003, UI-006 |
| S2-9 | Non-regression of historical functions | QUALITY-003, MIGRATION-001 |
| S3-1 | Real learning, skill reused | LEARNING-001, LEARNING-004 |
| S3-2 | Skill improved, old version restorable | LEARNING-005, LEARNING-006 |
| S3-3 | Consolidation proposed, can be refused | LEARNING-007 |
| S3-4 | Durable memory in the right project | MEMORY-004 |
| S3-5 | Historical search, exact message vs summary | MEMORY-008 |
| S3-6 | Specialist agent with its own settings | LEARNING-008 |
| S3-7 | Persistent goal stops at the right time | RUNTIME-014 |
| S3-8 | Autonomous cron with its own context | LEARNING-010, SECURITY-014 |
| S3-9 | Malicious skill blocked | SECURITY-010, SECURITY-009 |
| S3-10 | Offline, no learning data leaves | SECURITY-007 |
| S3-11 | Restart during consolidation | RUNTIME-009, LEARNING-007 |
| S3-12 | Skills engine change does not regress | QUALITY-001 |
| S4-1 | Information stored and found in a new session | MEMORY-004, MEMORY-008 |
| S4-2 | Versioning and restore | MEMORY-003 |
| S4-3 | Progressive disclosure at scale | MEMORY-012 |
| S4-4 | Reflection without blocking | MEMORY-015, LEARNING-016 |
| S4-5 | Defragmentation with backup and restore | MEMORY-016 |
| S4-6 | Old decision with date and source | MEMORY-008 |
| S4-7 | Two agents write at the same time | MEMORY-017 |
| S4-8 | Private memory of another agent refused | SECURITY-012 |
| S4-9 | Snapshot of the context during a turn | MEMORY-011 |
| S4-10 | Offline | SECURITY-007 |
| S4-11 | Stop during reflection | RUNTIME-009, MEMORY-015 |
| S4-12 | Migration without loss, restorable | MIGRATION-001, MIGRATION-003 |
| S5-1 | Project analysed, environment prepared | EXECUTION-008 |
| S5-2 | Isolated development | EXECUTION-003, EXECUTION-007 |
| S5-3 | Docker sandbox | EXECUTION-004 |
| S5-4 | Action and observation for every tool | EXECUTION-002 |
| S5-5 | Long command followed and stopped | EXECUTION-005, RUNTIME-013 |
| S5-6 | Independent API client | API-001, API-002 |
| S5-7 | Remote workspace | EXECUTION-013 |
| S5-8 | Escape attempt refused | SECURITY-004, EXECUTION-004 |
| S5-9 | Container failure, safe resume | RUNTIME-009, EXECUTION-003 |
| S5-10 | Non-regression | QUALITY-003 |
| S5-11 | Diagnostics of a run | OBS-001, OBS-004 |
| S5-12 | Offline | SECURITY-007 |
| S6-1 | Autonomous software development | RUNTIME-016, EXECUTION-008, RUNTIME-015 |
| S6-2 | Continuous learning | LEARNING-001, LEARNING-005 |
| S6-3 | Memory across projects without mixing | MEMORY-004, SECURITY-012 |
| S6-4 | Local and cloud models combined | PROVIDER-006, RUNTIME-010 |
| S6-5 | Long work over compressions and restarts | MEMORY-013, RUNTIME-009, RUNTIME-014 |
| S6-6 | Worker, MCP or extension bypass refused | SECURITY-001, SECURITY-006, LEARNING-012 |
| S6-7 | Files, commands, documents in a restorable space | EXECUTION-003, EXECUTION-007, EXECUTION-011 |
| S6-8 | Offline | SECURITY-007 |
| S6-9 | Independent verification refuses a false success | RUNTIME-015 |
| S6-10 | Performance and stability on several machines | PROVIDER-005, MIGRATION-005 |

## Counts

| Domain | requirements | Covered | Retain | Adapt | Defer | Reject | Base 1.0 | Base Partial | Base Absent | Base ? | Base n/a | Base rule |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| RUNTIME | 22 | 2 | 11 | 8 | 1 | 0 | 2 | 15 | 5 | 0 | 0 | 0 |
| SECURITY | 17 | 7 | 9 | 0 | 1 | 0 | 7 | 6 | 3 | 0 | 1 | 0 |
| MEMORY | 20 | 3 | 10 | 6 | 1 | 0 | 3 | 7 | 10 | 0 | 0 | 0 |
| LEARNING | 16 | 1 | 6 | 7 | 1 | 1 | 1 | 5 | 7 | 0 | 3 | 0 |
| EXECUTION | 15 | 2 | 6 | 5 | 2 | 0 | 1 | 10 | 3 | 0 | 1 | 0 |
| PROVIDER | 7 | 3 | 3 | 1 | 0 | 0 | 3 | 3 | 1 | 0 | 0 | 0 |
| OBS | 6 | 1 | 2 | 3 | 0 | 0 | 0 | 4 | 0 | 0 | 2 | 0 |
| API | 8 | 1 | 1 | 4 | 1 | 1 | 1 | 4 | 2 | 0 | 1 | 0 |
| MIGRATION | 6 | 2 | 4 | 0 | 0 | 0 | 2 | 2 | 0 | 0 | 1 | 1 |
| QUALITY | 8 | 1 | 4 | 2 | 0 | 1 | 0 | 4 | 2 | 0 | 1 | 1 |
| UI | 9 | 1 | 7 | 0 | 1 | 0 | 1 | 7 | 1 | 0 | 0 | 0 |
| **Total** | **134** | **24** | **63** | **36** | **8** | **3** | **21** | **67** | **34** | **0** | **10** | **2** |

Recounted by `tools/check_requirement_baseline.py` on 2026-12-01, from the first word of each verdict (« Covered, extend » counts as
Covered) and of each base. The five PROC rows are not counted. Against 2026-11-19: two « Covered » became « Retain » after the code
check (SECURITY-014, SECURITY-017); the nine bases that were « ? » became Partial or Absent, and the « ? » left inside six other cells were answered.
