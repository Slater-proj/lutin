# Lutin 3.0 — architecture

> **Design page, phase 0.** Written on 2026-12-19 on `lutin/v3.0` (base `23aaa17a`, release 2.2.0), before any 3.0 code.
> It is a proposal for the maintainer's review: nothing here is built. Facts about 2.2 come from
> [AUDIT_V2.md](AUDIT_V2.md); the decisions it follows are the maintainer's (D-1 to D-22, summarised in §2); the
> structuring choices are proposed ADRs 0047 to 0052 (§9).

## 1. What 3.0 is

Lutin 3.0 = phases 0 to 2 (D-12): the foundations (one outbound gate, one encrypted store of secrets), a new interface
(navigation, dashboard, assistant, the project map as a showcase), cloud providers behind the gate, a router, money
budgets that block, a supervisor of agents grown from team mode, and memory that cites its sources. Computer control,
visual workflows, the development studio, multimedia and the extension catalogue come in 3.1 to 3.4
([ROADMAP_V3.md](ROADMAP_V3.md)).

The audit's main lesson shapes everything below: 2.2 already has most pieces, often twice. **3.0 adds few modules and
merges many**; each new module sits on a seam that exists.

## 2. Decisions this design applies

| # | Decision | Where it shows here |
|---|---|---|
| D-1 | 3.0 starts from `main` after 2.2 | base `23aaa17a` |
| D-2 | Core without runtime dependency, except for security (one ADR per exception); the rest as optional modules in their own process; JavaScript libraries built into the page allowed | §7 |
| D-3 | Local only by default; cloud enabled per project; in a hybrid project everything is sensitive unless declared otherwise; every send visible | §4 |
| D-4 | Five cloud adapters: Anthropic, OpenAI, OpenRouter, Gemini, Mistral | §3 |
| D-5 | External coding agents through their official CLI or SDK, in an isolated copy, changes reviewed | §5, [AUDIT_V2.md](AUDIT_V2.md) §4 |
| D-6 | One encrypted store of secrets on every system | §6 |
| D-7 | An installable page (PWA), no native shell | §8 |
| D-8 | No multi-user in 3.0; an owner field on new tables | §6 |
| D-9 | The supervisor is team mode extended | §5 |
| D-13 | 2.x gets serious fixes only | [ROADMAP_V3.md](ROADMAP_V3.md) |
| D-15 | No cloud call without a day and a month budget; reaching it stops and asks; alert at 80 % | §4 |
| D-16 | The router chooses alone among local models; cloud only where allowed; always shown, always forceable | §4 |
| D-17, D-18 | Phase 1 order: gate and store, mock-ups in parallel, then the interface screen by screen | [ROADMAP_V3.md](ROADMAP_V3.md) |
| D-20 | A machine without GPU or local model works entirely with the cloud, by explicit choice | §4, §8 |
| D-22 | The project map redone as a fast, GPU-drawn showcase | §8 |

## 3. Invariants

The ten invariants of 2.x stay (`docs/v2/ARCHITECTURE.md` §1): one entry runs work (ADR 0015), one command decision
(ADR 0033) and one tool table (ADR 0010), one store (ADR 0017), one event format (ADR 0027), one memory engine
(ADR 0023), one engine registry (ADR 0020), off by default, protections in code, strict offline mode real. Two change and
four are added:

1. **Standard library at run time, plus `cryptography`** (D-2 amended by D-6), and nothing else in the core. A heavy
   capability is an optional module started as its own process, reached through a local protocol.
2. **One engine registry becomes one provider registry**: local engines and cloud adapters implement the same contract
   (ADR 0047).
3. **New: one outbound gate.** Every request that carries model text out of Lutin's process goes through one module, and
   a test proves no other path exists (ADR 0048).
4. **New: one store of secrets**, encrypted on every system; no other file holds a secret value (D-6).
5. **New: every answer is stamped** with the provider, the model and the place it ran (this machine, a paired machine,
   a cloud provider), and the stamp is stored with the message.
6. **New: an owner on every new table** (D-8), the single owner in 3.0.

## 4. The path of a request

```text
interface / CLI / scheduler / mission / supervisor / API / paired machine
        │
        ▼
run_turn / run_task (ADR 0015)  ──►  router (ADR 0049)  ──►  outbound gate (ADR 0048)  ──►  provider (ADR 0047)
                                       │ candidates            │ mode, project policy,        │ local engine,
                                       │ (capabilities,        │ data class, budget (0050),   │ paired machine,
                                       │  VRAM, context)       │ strict offline, stamp        │ cloud adapter
                                       ▼                       ▼
                                 shown choice            event `outbound` + cost row
```

- **Router** (ADR 0049): grows from `model_router.py` (local, rule-based, off by default today). It ranks the
  candidates the provider registry declares for the request (capabilities, context, VRAM fit, measured speed), drops
  what the project's policy forbids, and proposes; the person can force a model at any time. Off by default as today;
  turned on by the first-launch guide when more than one model fits.
- **Outbound gate** (ADR 0048): the only caller of a provider's `chat`, `chat_stream` and `embeddings`. It classifies the
  destination with **one** locality function (this machine; the local network; a paired machine; the Internet) that
  replaces the four disagreeing ones of 2.2; applies the mode (local only by default, D-3), the project's policy and the
  data class; checks the budget before the call and records the cost after it (ADR 0050); refuses in strict offline
  mode; stamps the answer; writes an `outbound` event. The ~20 call sites of 2.2 (audit E4) are moved behind it one by
  one, `side_chat` included.
- **Fallback**: `provider_retry` keeps its chain; the gate checks each step of it. A fallback to another provider is
  **proposed** to the person when it would change the class of destination (local → cloud), never taken alone.
- **Machine without local model** (D-20): the first-launch guide offers "use a cloud provider" as an explicit choice; the
  project policy then allows it for that project; nothing switches silently.

## 5. Agents

- **Supervisor = team mode extended** (D-9, ADR 0051). `team.py` keeps its phase machine, plan validation, judge by the
  project's checks and merge by the person. It gains: agent profiles (identity, instructions, preferred provider and
  model, tool set from the tool table, never all the person's rights, token and money budget, time and step limits,
  success criteria); bounded sub-agents (depth 2, fan-out 4, both settings with hard maxima); parallel workers (today
  `_work_phase` advances `running[0]` only), bounded by `CONCURRENT_TURNS` and the machine; pause and resume per worker;
  a supervision view with tokens, cost, logs per worker and the dependency graph.
- **Before the supervisor is called finished**: the gate of ADR 0028 §8 is built (harness, frozen task set) and run on a
  small local model, or the supervisor ships "cloud only" and says so (phase 2 exit, [ROADMAP_V3.md](ROADMAP_V3.md) §4).
- **One loop instead of eight**: missions, goals, team, scheduled tasks, background jobs, heartbeats, map jobs and
  followed jobs each own a thread today. They become clients of one scheduler of the task tree (`task_tree.py`, the
  task model of ADR 0025), one retry policy and one judge interface (checks first, a model judge only with evidence ids).
  This merge is done step by step, each step with the tests of the loop it absorbs.
- **External coding agents** (D-5, phase 2, last item): an agent profile of kind "external program" whose worker is a
  followed job running the user-installed CLI (`aider --message`, `claude -p --bare` with an API key only, `codex exec`,
  `openhands --headless`) in
  an ephemeral copy, through `command_safety.configured`, with the key from the store as an environment variable, its
  network limited to its provider when the workspace allows it, and its diff shown in the change review. Lutin never
  reads another program's session.

## 6. Data and secrets

- **One database stays**: `donnees/lutin.db`, additive migrations M-8 onward with a backup before them
  ([MIGRATION_V3.md](MIGRATION_V3.md)). No second database: SQLite holds until a measure says otherwise (rule D.2 of the
  mission).
- **New tables** (each with `owner`): `provider_usage` (one row per outbound call: provider, model, tokens, estimated
  and reported cost, project, agent, time), `budgets` (day, month, per provider, per agent), `agent_profiles`,
  `outbound_policy` per project (mode, declared non-sensitive folders and document types).
- **One encrypted store** (D-6): `secret_vault` becomes AES-GCM through `cryptography`, its key held by the system
  (DPAPI on Windows, Keychain on macOS, Secret Service on a Linux desktop) or derived from a master password / given at
  start on a server or in Docker. The five 2.2 stores and the key of the generic engine (audit E14, E4) move into it;
  their files then hold the secret's name, never its value. One write path checks every text the person or a model
  writes (prompt library, task texts, notifications, file names) with the secret detector, closing the gaps of
  audit §E14 "not checked".
- **Knowledge**: one chunk table with FTS5 and vectors, fused, replaces the four search paths (audit E7) in 3.0 for the
  memory and project files, so citations work everywhere; re-ranking only after a recall measure on a frozen set
  (mission E7). Vectors stay in SQLite and in Python until a measure on a large project says they are too slow.

## 7. Modules

| Module | 2.2 base | 3.0 |
|---|---|---|
| Core (turns, tools, commands, events, store) | `agent/`, `turn_runner.py`, `tool_table.py`, `command_safety.py`, `events.py`, `store.py` | kept; the tool dispatcher moves out of `change_review.py` into its own module |
| Providers | `engines.py`, `openai_engine.py`, `agent/ollama.py`, `llamacpp_engine/` | contract extended (ADR 0047); new `providers/` with five cloud adapters; one Ollama client instead of two |
| Outbound gate | `offline.py`, `net_guard.py`, `outbound.py`, `provider_retry.allowed` | new `gate.py` absorbing the model-text paths and the locality rule (ADR 0048) |
| Router | `model_router.py`, `auxiliary_models.py` | extended (ADR 0049) |
| Budgets and costs | `budgets.py` (task budgets), `metrics.py` | money budgets and the price table (ADR 0050) |
| Agents | `team.py`, `mission.py`, `task_tree.py`, `task_board.py`, `goals.py`, `workflows.py` | supervisor (ADR 0051); one scheduler |
| Memory and knowledge | `memory_*.py`, `recall.py`, `project_index.py`, `map_*.py`, `embeddings.py`, `vector_store.py` | one chunk index, citations everywhere, map nodes for files and decisions |
| Secrets | `secret_vault.py`, `secret_detector.py`, `turn_secrets.py` | encrypted store, one write check |
| API | `api_v1/` (397 routes) | new routes declare their right; OpenAPI generated from the route table and kept by a test (C-03 reversed for OpenAPI only, [ROADMAP_V3.md](ROADMAP_V3.md) §5) |
| Interface | `frontend/` | new navigation (ADR 0052), PWA service worker, panels, dashboard, map |
| Optional modules (own process) | add-ons, MCP servers | unchanged in 3.0; studio, computer and workflows in 3.1 to 3.3 |

**Dependencies** (D-2): `cryptography` is the first runtime exception, by an ADR of phase 1 that also changes the rule in
`CLAUDE.md` (the maintainer's call). The interface may build in a graph library for the map (§8) and, in 3.1, an editor
and a terminal; each is chosen by a measure written in an ADR. No Python framework for agents (LangGraph, CrewAI) unless
a measure shows what the code lacks (D-9).

## 8. Interface

- **Navigation** (ADR 0052): an area registry replaces the fixed five areas of `App.svelte`; an area declares its
  route, icon, condition to appear and its screens. 3.0 shows Dashboard, Assistant, Projects, Memory, Agents, Models,
  Settings; Automations, Extensions and "Server and network" appear when they are gathered from where they sit today
  (audit E1); Computer, Development and Studio stay hidden until 3.1 to 3.3 give them a function.
- **Design system**: `tokens.css` and its test stay the source; added: an accent colour chosen among a few that pass the
  contrast rules, an icon set drawn to one grid, panels (splitters, remembered layout stored by the server so it follows
  the person across devices).
- **PWA** (D-7): a service worker that caches the built interface only (never an API answer), a bilingual manifest whose
  colours come from the tokens. The CSP gains `worker-src 'self'`.
- **Live channel**: NDJSON with `?since=` stays for conversations; the shell's polling of `/status`, `/health` and
  `/node` becomes one event stream. WebSocket stays rejected (ADR 0027 §3, confirmed on 2026-12-19).
- **Project map** (D-22): drawn on the GPU by a graph library built into the page, fed by a paginated, level-of-detail
  API (the 2.2 route returns every node with its full summary); the layout runs in a worker served by Lutin (the CSP
  forbids `blob:` workers); every node opens its source. The library is chosen between Sigma.js and cosmos.gl from a
  prototype of each in the mock-up step ([AUDIT_V2.md](AUDIT_V2.md) §5, [ROADMAP_V3.md](ROADMAP_V3.md) §5).
- **Tests**: a screen that is redone keeps its browser tests, rewritten with it, never removed or loosened
  ([ROADMAP_V3.md](ROADMAP_V3.md) §1); axe-core on every screen in both themes; a parity test for the French and English messages.

## 9. Proposed ADRs

| # | Decision proposed |
|---|---|
| [0047](../adr/0047-one-provider-contract-for-local-and-cloud.md) | One provider contract for local engines and cloud adapters |
| [0048](../adr/0048-one-outbound-gate-and-a-privacy-policy-per-project.md) | One outbound gate and a privacy policy per project |
| [0049](../adr/0049-a-router-that-proposes-and-says-why.md) | A router that chooses among allowed models and says why |
| [0050](../adr/0050-money-budgets-that-block.md) | Money budgets that block |
| [0051](../adr/0051-a-supervisor-grown-from-team-mode.md) | A supervisor of agents grown from team mode |
| [0052](../adr/0052-a-navigation-of-spaces-that-appear-when-they-work.md) | A navigation of spaces that appear when they work |

The encrypted store of secrets (D-6, revising ADR 0046) gets its ADR at the start of phase 1, with the `cryptography`
exception.
