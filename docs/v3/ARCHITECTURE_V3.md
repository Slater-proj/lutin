# Lutin 3.0 — architecture

> **Design page.** Written on 2026-12-19 on `lutin/v3.0` (base `23aaa17a`, release 2.2.0), before any 3.0 code, and
> reworked on 2026-12-22 after the maintainer's answers ([ROADMAP_V3.md](ROADMAP_V3.md) §2). Facts about 2.2 come from
> [AUDIT_V2.md](AUDIT_V2.md), outside facts from [RESEARCH.md](RESEARCH.md); the decisions it follows are the
> maintainer's (D-1 to D-22 and the answers of 2026-12-22, summarised in §2); the structuring choices are ADRs 0047 to
> 0060 (§9).

## 1. What 3.0 is

Lutin 3.0 is **everything of the 3.0 plan in one release** (answer of 2026-12-22): the foundations (Python 3.12, a
dependency policy, an ASGI server, one outbound gate, one encrypted store of secrets), **a new interface as the central
element** (one of three concepts, animated and measured fluid, the project map as a showcase), **big models on modest
machines** (a placement planner over VRAM, RAM and SSD and a fit assistant that says what blocks), **hybrid local and
cloud work** (proposed, briefed, pseudonymised, logged, budgeted), a supervisor of agents grown from team mode, and memory
that cites its sources. Computer control,
visual workflows, the development studio, multimedia and the extension catalogue come in 3.1 to 3.4
([ROADMAP_V3.md](ROADMAP_V3.md)).

The audit's main lesson shapes everything below: 2.2 already has most pieces, often twice. **3.0 adds few modules and
merges many**; each new module sits on a seam that exists.

## 2. Decisions this design applies

| # | Decision | Where it shows here |
|---|---|---|
| D-1 | 3.0 starts from `main` after 2.2 | base `23aaa17a` |
| D-2 → ADR 0053 | Dependencies allowed through a written policy (backing, maintainers, licence, hashes, cooldown); minimal Python core: `cryptography`, `starlette`, `uvicorn`, `numpy`, `pypdf`; the rest optional | §7 |
| D-3 | Local only by default; cloud enabled per project; in a hybrid project everything is sensitive unless declared otherwise; every send visible | §4 |
| D-4 | Five cloud adapters: Anthropic, OpenAI, OpenRouter, Gemini, Mistral | §3 |
| D-5 | External coding agents through their official CLI or SDK, in an isolated copy, changes reviewed | §5, [AUDIT_V2.md](AUDIT_V2.md) §4 |
| D-6 | One encrypted store of secrets on every system | §6 |
| D-7 | An installable page (PWA) in 3.0; a thin Tauri 2 shell studied, not built | §8 |
| D-8 | No multi-user in 3.0; an owner field on new tables | §6 |
| D-9 | The supervisor is team mode extended | §5 |
| D-13 | 2.x gets serious fixes only | [ROADMAP_V3.md](ROADMAP_V3.md) |
| D-15 → ADR 0050 | No cloud call without a month budget (10 € proposed); reaching it stops and asks; alert at 80 % | §4 |
| D-16 | The router chooses alone among local models; cloud only where allowed; always shown, always forceable | §4 |
| D-17, D-18 | Phase 1 order: gate and store, mock-ups in parallel, then the interface screen by screen | [ROADMAP_V3.md](ROADMAP_V3.md) |
| D-20 | A machine without GPU or local model works entirely with the cloud, by explicit choice | §4, §8 |
| D-22 | The project map redone as a fast, GPU-drawn showcase | §8 |
| 2026-12-22 | Starlette + uvicorn (ADR 0054); Python 3.12 minimum (ADR 0055); placement over VRAM / RAM / SSD (ADR 0056); hybrid consent, brief and log (ADR 0057); front-end libraries (ADR 0058); trust per model (ADR 0059); optional engines (ADR 0060) | §4, §4b, §7, §8 |

## 3. Invariants

The ten invariants of 2.x stay (`docs/v2/ARCHITECTURE.md` §1): one entry runs work (ADR 0015), one command decision
(ADR 0033) and one tool table (ADR 0010), one store (ADR 0017), one event format (ADR 0027), one memory engine
(ADR 0023), one engine registry (ADR 0020), off by default, protections in code, strict offline mode real. Two change and
four are added:

1. **A small core of vetted dependencies** (ADR 0053): `cryptography`, `starlette`, `uvicorn`, `numpy`, `pypdf`. A
   heavy capability is an optional extra or module, loaded lazily; the app runs without it.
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
- **Hybrid proposal** (ADR 0057): the router classifies the request locally and compares it with the local model's
  measured score on this machine; below the threshold, an inline card proposes the cloud (Send / See exactly what will be
  sent / Keep local, "always allow <provider> for this project"). Before the gate, the privacy filter blocks secrets and
  pseudonymises personal data; the local model writes the brief; after the call, placeholders are restored locally and
  the send is written to the outbound log.
- **Machine without local model** (D-20): the first-launch guide offers "use a cloud provider" as an explicit choice; the
  project policy then allows it for that project; nothing switches silently.

## 4b. Engines and placement

```text
GGUF header (tensors, experts, KV keys, lazy tables, draft head)  ─┐
machine probe (VRAM per GPU, RAM, speeds, disk type, commit)      ─┼─►  placement planner (ADR 0056)  ─►  plan
reserve chosen at first launch                                    ─┘        │                              │
                                                                            ▼                              ▼
                                                     blockers + fixes + speed range        launch flags (llama.cpp
                                                     ("three reservoirs" screen)           --fit, --moe-cache-fit,
                                                                                            --lazy-mode, KV type…)
                                                                            ▲                              │
                                                     install benchmark, per-machine score ◄────────────────┘
```

- **One planner** feeds the catalogue, the install screen, the engine launcher and the router; its speed formula is
  calibrated by the install benchmark stored per machine and model.
- **llama.cpp is the main engine** (official builds, pinned, checked); Ollama is driven without overriding its fit;
  Colibri, Strata and Basalt / Basalt-Ada are optional engines behind one OpenAI-compatible adapter (ADR 0060).
- **Side calls never evict the conversation**: titles, summaries, scribe and router use their own slot or a small
  auxiliary model, with prompt-cache reuse on the main one.
- **Per-model trust** (ADR 0059) is read by the command decision before any tool call.
- **Watchers**: NVIDIA sysmem fallback, Windows commit charge, driver or engine changes that call for re-tuning.

## 5. Agents

- **Supervisor = team mode extended** (D-9, ADR 0051). `team.py` keeps its phase machine, plan validation, judge by the
  project's checks and merge by the person. It gains: agent profiles (identity, instructions, preferred provider and
  model, tool set from the tool table, never all the person's rights, token and money budget, time and step limits,
  success criteria); bounded sub-agents (depth 2, fan-out 4, both settings with hard maxima); parallel workers (as many
  as the machine holds with one model loaded once, `team_room.py`), bounded by `CONCURRENT_TURNS` and the machine; pause and resume per worker;
  a supervision view with tokens, cost, logs per worker and the dependency graph. **Built** on 2026-12-24
  (`agent_profiles.py`, `team_helpers.py`, `team_room.py`), without the cost: a team uses no online model yet.
- **Before the supervisor is called finished**: the gate of ADR 0028 §8 is built (harness, frozen task set) and run on a
  small local model, or the supervisor ships "cloud only" and says so (workstream F.1, [ROADMAP_V3.md](ROADMAP_V3.md) §4).
- **One loop instead of eight**: missions, goals, team, scheduled tasks, background jobs, heartbeats, map jobs and
  followed jobs each own a thread today. They become clients of one scheduler of the task tree (`task_tree.py`, the
  task model of ADR 0025), one retry policy and one judge interface (checks first, a model judge only with evidence ids).
  **Built** on 2026-12-24 (`scheduler.py`) for the clock and the retry of a failed step; the judges stay three (ADR 0051).
- **External coding agents** (D-5, workstream F.3): an agent profile that names a program. **Built** on 2026-12-24
  (`external_agents.py`): the step of that agent is one run of the CLI the person installed (`aider --message-file`,
  `claude -p --bare` with an API key only, `codex exec`) in the agent's ephemeral copy, with the key of the store in its
  environment alone, a private settings folder, an amount reserved on the budget, and its changes read like those of any
  agent. Its network is **not** limited to its provider: nothing on Windows does it without administrator rights, so the
  page says that the copy leaves. Lutin never reads another program's session. OpenHands is left out: its makers no longer
  maintain its command line.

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
| Server | `server.py` (`ThreadingHTTPServer`) | Starlette + uvicorn behind an adapter; rights table as a middleware; one SSE event stream (ADR 0054) |
| API | `api_v1/` (397 routes) | new routes declare their right; OpenAPI generated from the route table and kept by a test ([ROADMAP_V3.md](ROADMAP_V3.md) §2.1 answer 7) |
| Engines and placement | `llamacpp_engine/`, `model_selection.py`, `memory_estimate.py`, `gguf` reader, `colibri.py` | full GGUF reader, machine probe, placement planner, install benchmark, optional-engine adapter (ADRs 0056, 0060) |
| Hybrid | `model_router.py`, `secret_detector.py` | privacy filter (secrets, pseudonymisation), brief writer, consent grants, outbound log (ADR 0057) |
| Interface | `frontend/` | new navigation (ADR 0052), PWA service worker, panels, dashboard, map |
| Optional modules (own process) | add-ons, MCP servers | unchanged in 3.0; studio, computer and workflows in 3.1 to 3.3 |

**Dependencies** (ADR 0053): the Python core is `cryptography`, `starlette`, `uvicorn`, `numpy`, `pypdf`; the rule in
`CLAUDE.md` is changed by the maintainer. The interface libraries are those of ADR 0058. No Python framework for agents (LangGraph, CrewAI) unless
a measure shows what the code lacks (D-9).

## 8. Interface

- **Concept**: three clickable mock-ups (Atelier, Cockpit, Mission Control — [RESEARCH.md](RESEARCH.md) §3) in
  `docs/v3/mockups/`; the maintainer chooses the shell, and the two others become lenses (canvas, timeline) on the same
  event and graph model. All share a left rail, a command bar, a trust strip and one approval queue.
- **Motion and fluidity**: transform and opacity only, View Transitions, `@starting-style`, Svelte transitions and Motion;
  `prefers-reduced-motion` honoured; frame budgets proved in browser tests (CDP trace, CPU throttled).
- **Navigation** (ADR 0052): an area registry replaces the fixed five areas of `App.svelte`; an area declares its
  route, icon, condition to appear and its screens. 3.0 shows Dashboard, Assistant, Projects, Memory, Agents, Models,
  Settings; Automations, Extensions and "Server and network" appear when they are gathered from where they sit today
  (audit E1); Computer, Development and Studio stay hidden until 3.1 to 3.3 give them a function.
- **Design system**: `tokens.css` and its test stay the source; added: an accent colour chosen among a few that pass the
  contrast rules, an icon set drawn to one grid, panels (splitters, remembered layout stored by the server so it follows
  the person across devices).
- **PWA** (D-7): a service worker that caches the built interface only (never an API answer), a bilingual manifest whose
  colours come from the tokens. The CSP gains `worker-src 'self'`.
- **Live channel**: one SSE event stream in the AG-UI vocabulary (ADR 0054) replaces the shell's polling of `/status`,
  `/health` and `/node`; NDJSON with `?since=` stays for conversations until they move onto it. WebSocket is not used by
  any 3.0 feature.
- **Project map** (D-22): drawn on the GPU by a graph library built into the page, fed by a paginated, level-of-detail
  API (the 2.2 route returns every node with its full summary); the layout runs in a worker served by Lutin (the CSP
  forbids `blob:` workers); every node opens its source. The library is chosen between Sigma.js and cosmos.gl from a
  prototype of each in the mock-up step ([AUDIT_V2.md](AUDIT_V2.md) §5, [ROADMAP_V3.md](ROADMAP_V3.md) §2.1 answer 9).
- **Tests**: a screen that is redone keeps its browser tests, rewritten with it, never removed or loosened
  ([ROADMAP_V3.md](ROADMAP_V3.md) §1); axe-core on every screen in both themes; a parity test for the French and English messages.

## 9. ADRs

0047 to 0052 are proposed (their questions answered on 2026-12-19 and 2026-12-22, recorded in their "Update" sections);
0053 to 0060 were settled by the maintainer's answers of 2026-12-22.

| # | Decision |
|---|---|
| [0047](../adr/0047-one-provider-contract-for-local-and-cloud.md) | One provider contract for local engines and cloud adapters |
| [0048](../adr/0048-one-outbound-gate-and-a-privacy-policy-per-project.md) | One outbound gate and a privacy policy per project |
| [0049](../adr/0049-a-router-that-proposes-and-says-why.md) | A router that chooses among allowed models and says why |
| [0050](../adr/0050-money-budgets-that-block.md) | Money budgets that block |
| [0051](../adr/0051-a-supervisor-grown-from-team-mode.md) | A supervisor of agents grown from team mode |
| [0052](../adr/0052-a-navigation-of-spaces-that-appear-when-they-work.md) | A navigation of spaces that appear when they work |
| [0053](../adr/0053-a-dependency-policy.md) | A dependency policy instead of no dependency |
| [0054](../adr/0054-an-asgi-server-behind-an-adapter.md) | An ASGI server (Starlette and uvicorn) behind an adapter |
| [0055](../adr/0055-python-3-12-minimum.md) | Python 3.12 minimum, two versions tested |
| [0056](../adr/0056-models-placed-over-vram-ram-and-ssd.md) | Models placed over VRAM, RAM and SSD, and a fit assistant |
| [0057](../adr/0057-cloud-sends-proposed-briefed-and-logged.md) | Cloud sends proposed, briefed, pseudonymised and logged |
| [0058](../adr/0058-front-end-libraries.md) | Front-end libraries for a modern interface |
| [0059](../adr/0059-a-trust-setting-per-model.md) | A trust setting per model |
| [0060](../adr/0060-optional-engines-for-very-large-models.md) | Optional engines for very large models |

The encrypted store of secrets (D-6, revising ADR 0046) gets its ADR at the start of workstream B.3, under ADR 0053.
