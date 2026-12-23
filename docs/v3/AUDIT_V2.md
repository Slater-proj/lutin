# Lutin 3.0 — audit of the 2.2 starting point

Phase 0 of Lutin 3.0, written on 2026-12-19 on `lutin/v3.0`, created from `main` at `23aaa17a` (release 2.2.0). Nothing
here changes code: it is the inventory the 3.0 design starts from ([ARCHITECTURE_V3.md](ARCHITECTURE_V3.md),
[MIGRATION_V3.md](MIGRATION_V3.md), [ROADMAP_V3.md](ROADMAP_V3.md)).

Method: the code was read domain by domain (E1 to E17, the modules of the 3.0 mission); each claim names the source file
and, when one exists, the test that proves it. "Works" means a test fixes the behaviour; "partial", "stub" and
"documented but absent" are said as such. No test was run for this audit: the last full suite ran on `ab0692a1`
(352 files, 2 failures, one fixed by `442bae63`, one known on the author's workstation) and the CI was green on
`442bae63`; `23aaa17a` adds only the release commit and the engine watch of `main`.

Legend: **W** works (test named) · **P** partial · **S** stub or not enforced · **D** documented but absent · **X** absent.

## 1. Summary

- **Lutin 2.2 is large and mostly real**: 328 Python modules (about 95,000 lines, standard library only), 397 `/api/v1`
  routes frozen by a contract test, 352 test files, about 199 browser tests and 469 interface unit tests. No
  placeholder screen, no stub found that is presented as working. The 3.0 work is to **fill real gaps, unify what is
  scattered, and redo the interface**, not to rewrite.
- **The cloud is the one new axis, but a cloud path already exists**: the generic `openai` engine sends a bearer key to
  any address (E4). It is guarded only in strict offline mode, its key is in clear in `moteurs.json`, and nothing tells
  the person that text left the machine. The single outbound gate of phase 1 must absorb this path first.
- **Nothing proves "one way out" for model text**: about twenty call sites reach `Engine.chat`, `chat_stream` or
  `embeddings`, half of them around `side_chat`; four definitions of "local" disagree; strict offline mode does not
  cover commands run on the host (E4, E14). The model for the proof exists: `tests/test_command_call_sites.py`.
- **Secrets live in five stores plus one engine file**, only one encrypted and only on Windows (E14). D-6 (one encrypted
  store) has to migrate all of them.
- **Team mode ships but was never measured**: its gate has no harness, and workers run one at a time (E6). D-9 builds
  the supervisor on it; the gate harness comes first.
- **Duplication is the main debt**: four planners, three judges, six retry counters, eight background threads (E6);
  four search engines, four chunkers, two BM25 (E7); two Ollama clients, two unloaders (E5); two telemetry stores (E16).
- **The interface has five areas, no dashboard, no panels, no service worker, a fixed accent, and a hand-made SVG map**
  that does O(links × stars) work and returns every node with no cap (E1, E2, E7).

## 2. The earlier review, checked

The 3.0 framing (written before this audit) listed what 2.2 already had. Checked against the code:

| Claim | Verdict |
|---|---|
| Palette, themes, design tokens | **Confirmed** (accent colour fixed, icons partly glyphs) |
| Dashboard: health, local metrics, engines, no widgets | **Confirmed, sharper**: there is no Dashboard screen at all; metrics sit behind advanced mode |
| Assistant: conversations, search, projects, attachments, Markdown, code, export, branches, saved prompts, temporary chat, imports done; maths to check | **Confirmed; maths done** (LaTeX subset to MathML). Citations exist (chips, side panel) |
| Multi-panels, terminal: absent | **Confirmed** |
| Engines Ollama, llama.cpp, LM Studio, vLLM, ExLlamaV3, Docker "in two tiers (ADR 0031)" | **Corrected**: ADR 0031 was withdrawn; all engines are managed one way (ADR 0020). vLLM only through the generic engine; ExLlamaV3 and LM Studio not tried on hardware |
| Cloud providers, costs, fallback: absent | **Corrected**: no adapter, no cost, no money budget; but a de-facto cloud path (generic `openai` engine with a key) and a fallback chain (`provider_retry.py`) exist |
| OpenAI-compatible endpoint, off by default | **Confirmed** (SSE streaming, images) |
| Agents: missions, plan (0032), task tree, goals, heartbeats, experimental team mode with a gate not passed | **Corrected**: the gate is not "not passed", it is **not built**; team mode ships behind a switch; workers are sequential |
| Memory: store, scopes, decisions, proposals, tree of summaries, map, FTS5, embeddings; missing re-ranking, OCR, page citations | **Corrected**: page citations exist (PDF page, slide, sheet); hybrid search covers memories and the current conversation only; re-ranking and OCR absent |
| Development: ephemeral copies, Docker, followed jobs, review, Git screen; missing editor, terminal, LSP | **Confirmed**; no external coding agent either |
| Automations: recipes, cron, workflows by API, batch | **Confirmed, sharper**: workflows have no executor inside Lutin and no screen; no inbound webhook |
| Computer: absent | **Confirmed** for desktop control; a headless page screenshot (`page_preview.py`) and opt-in Playwright / DevTools MCP connectors exist |
| Multimedia: ComfyUI, ACE-Step, voice, Blender; video and transcription new | **Corrected**: video (ComfyUI) and transcription (VoiceStudio) exist as tools on external services |
| Machines: paired machines, lending, devices, Telegram | **Confirmed**; only inference crosses machines, over plain HTTP |
| Extensions: modules, skills, store, MCP; missing manifest, signatures, catalogue | **Corrected**: a catalogue exists (MCP connectors, skills directory), add-ons have a host manifest, Ed25519 signs the engine catalogue; MCP and skill permission manifests and their signatures are missing |
| Security: approvals, hard list, one decision, per-project permissions, store of secrets, detector, strict offline, web guard, snapshots, trash, action log | **Confirmed**; add: five stores of secrets, strict offline does not reach host commands, prompt-injection flags skip files, command output and attachments |
| API: documented, contract frozen; missing OpenAPI, WebSocket, webhooks, SDK | **Confirmed, with nuance**: WebSocket and OpenAPI were **rejected on purpose** (ADR 0027, C-03); outbound webhooks exist |
| Observability: events, traces, OTLP, replay, metrics; missing costs and board | **Confirmed**; a metrics panel exists behind advanced mode |
| Migrations versioned with a backup (M-1…M-7) | **Confirmed**: one database `donnees/lutin.db`, M-2 to M-7 |
| "About 110 browser tests" | **Corrected**: about 199 browser tests (110 in the chat file alone) and about 469 unit tests |

## 3. Cross-cutting findings

1. **Stale documents**: ADR 0028 (says nothing merged, yet it ships), ADR 0025 (says goals and heartbeats have no
   page), `docs/v2/MASTER_REQUIREMENTS.md` (status column frozen at the 1.0 baseline; PROVIDER-002 marked covered
   though neither price nor privacy routing exists), route counts in five documents. The 3.0 docs must not cite them as
   current.
2. **Defects found**, none of them a data-loss or security hole in use today: broken "›" in the palette, fixed by its own
   test (E1); a probable secret in a file name of the work folder (E14); a paired-machine request that falls back to the
   local engine silently by default (E12); four "local" predicates that disagree (E4). D-13 decides which, if any, go to
   a 2.2.x.
3. **What the 3.0 can reuse as is**: the engine contract and capability grid (provider interface), `OpenAIEngine` (bearer,
   SSE, tools, vision, JSON schema, embeddings), `provider_retry` (fallback), `model_router` (local rules), `budgets.py`
   (one budget authority, to extend with money), `team.py` + `task_tree.py` + `task_board.py` (supervisor),
   `test_command_call_sites.py` (the proof pattern), `schema_migrations.py` (migrations with backup), `tokens.css` +
   `tokens.test.ts` (design system), the CDP browser harness.

## 4. D-5: launching Claude Code and Codex from another program

Read on 2026-12-19; the maintainer should read the sources again before anything is built (terms change).

- **Claude Code** (proprietary, "All rights reserved", Commercial Terms). Headless mode `claude -p` and the Agent SDK
  exist. The [legal and compliance page](https://code.claude.com/docs/en/legal-and-compliance) says developers building
  products "should use API key authentication", and that Anthropic "does not permit third-party developers to offer
  Claude.ai login into their own applications, or to route requests through Free, Pro, Max, or Ultra plan credentials on
  behalf of their users", nor to "collect, store, or intermediate Claude.ai credentials or session tokens". It also says
  this does not "prevent an end user from signing in to the unmodified Claude Code binary with their own Claude
  subscription". Running Claude Code in a product means the binary is unmodified, no authentication method is removed,
  and each user authenticates with their own key or plan. The name may be used in plain text ("runs Claude Code"),
  never in a product or feature name.
- **Codex** (open source, Apache-2.0, [github.com/openai/codex](https://github.com/openai/codex)). `codex exec` and the
  Codex SDK exist. An API key is the documented default for automation. OpenAI's "Sign in with ChatGPT" guide, as read by this audit,
  makes ChatGPT plan usage available to "open-source projects, personal projects that run locally", and says that
  app-server authentication "has never been permitted for commercial or hosted services".
- **Aider** (Apache-2.0, `--message` / `--yes`, Python API not supported) and **OpenHands** (MIT, `--headless`, which
  always auto-approves; its CLI is reported as no longer actively maintained; Windows needs WSL).

What this means for D-5:

| Case | Reading |
|---|---|
| Lutin starts the user-installed, unmodified `claude -p` or `codex exec`, with the user's own API key from Lutin's store, in an isolated copy | allowed |
| Codex with the user's own ChatGPT sign-in, done through Codex's own flow, Lutin never reading its tokens | allowed for a free, local, open-source app |
| Lutin reading, storing or passing on Claude.ai or ChatGPT session tokens; modifying or redistributing the Claude Code binary; naming a feature "Claude Code" | not allowed |
| Lutin starting the user's `claude`, already signed in with a Pro / Max plan | **unclear**: "an end user signing in to the unmodified binary" is allowed, "routing requests through plan credentials on behalf of users" is not; the maintainer chose **API key only** (2026-12-19) |
| OpenHands headless | allowed, but it auto-approves every action: only inside the isolated copy, with no network beyond the model |

## 5. Project map: measure

Measured on 2026-12-19 on `23aaa17a`, in headless Chrome driven by the CDP harness of the browser tests
(`tests/test_web_app_chat.py`, `tests/cdp.py`), against a real server on 127.0.0.1 with a temporary data folder. Each
project had N conversations (one part each) and about √N topics; map rows were written with `map_jobs._plan` and the SQL
of `run_one`, without a model, summaries of about 300 characters, nothing pending. Laptop with an integrated GPU and an
entry-level 4 GB discrete GPU; Chrome in software rendering (as the tests run) and with the discrete GPU. Three runs;
first display varied by about 15 %. The script is not in the repository (phase 0 adds no code); phase 1 turns it into
the browser test that D-22 asks for.

**The 2.2 map holds at most 200 conversations** (`map_jobs.MAX_CONVERSATIONS`); the 1,000 and 5,000 rows raise that
constant in the measuring process to show what the view would do without it.

| Conversations (stars) | First display (ms) | SVG nodes | Payload gzip / raw (KB) | Server (ms) | fps, buttons and keys | fps, drag | fps, wheel | Longest task (ms) |
|---|---|---|---|---|---|---|---|---|
| 100 (111) | 121–181 | 556 | 5 / 102 | 42 | 49–60 | 52–60 | 53–60 | 72 |
| 200 (215) | 96–107 | 1,076 | 10 / 202 | 38–46 | 52–60 | 53–60 | 53–60 | none |
| 1,000 (1,033) | 392–448 | 5,166 | 48 / 995 | 189–230 | 24–25 | 52–60 | 43–52 | 107–125 |
| 5,000 (5,072) | 2,793–3,142 | 25,361 | 269 / 4,969 | 1,178–1,347 | 4–5 | 31–33 | 14–18 | 1,090–1,402 |

Headless Chrome caps near 60 fps in software and 52 with a GPU; **the GPU changed nothing**, because the cost is on the
main thread and the server. At 5,000 a frame takes about 450 ms with the buttons.

Bottlenecks, in order:

1. **The server recomputes on every read**: `GET /projects/{id}/map` → `map_jobs.tree()` → `pending()` → `_plan()`
   reads every conversation with its messages and hashes its parts again, on each request, including the 8 s polling.
   That is the 1.3 s at 5,000.
2. **Payload the drawing does not use**: half the nodes are parts with their summaries, never drawn (about 1 KB per
   conversation before compression).
3. **First render is one long task**: five SVG elements, six listeners and an accessible label per star, and each link
   looks its stars up with `Array.find` (677 ms alone at 5,000).
4. **Every pan or zoom repaints everything on the CPU**: the transform moves an SVG `<g>`, which gets no compositor
   layer; the eased transition of the buttons repaints on every frame.
5. **Pointing at a star is O(N)**: `pathToRoot` rebuilds a map of all stars and every element checks whether it is lit.
6. **The drawing does not fit its frame**: view box ±520, zoom 0.5 to 4, pan clamped to 520 × zoom; at 1,000 the outer
   ring reaches radius 1,040 (365 of 1,033 stars visible at rest), at 5,000 radius 3,460, and 2,757 of 5,072 stars can
   never be brought on screen.

The layout itself is cheap (`frontend/src/lib/constellation.ts`, radial, a sort and one pass: 7 ms at 5,000). D-22's
target, "several thousand files", is also a **data** change: files are not map nodes in 2.2.

### Three ways to draw it

Not measured yet: each needs a prototype on the same data, which is the work of the mock-up step of phase 1. Compared on
what their documentation and published measures say, and on two constraints of Lutin: the page's CSP (`script-src
'self'`, no `blob:` worker, no inline style element) and no runtime dependency outside what is built into the page.

| | Sigma.js + graphology | cosmos.gl | Cytoscape.js |
|---|---|---|---|
| Rendering | WebGL, instanced | WebGL 2, layout **and** drawing in shaders | canvas; WebGL renderer as a preview since 3.31 |
| Scale it is known to hold | tens of thousands of nodes at 60 fps (published projects) | hundreds of thousands of points | canvas slows past a few thousand; WebGL preview 3 → 10 fps on 3,200 nodes / 68,000 edges |
| Layout | ForceAtlas2 in a worker; Barnes-Hut above ~1,000 nodes; **its worker loads from `blob:`**, so Lutin must ship its own module worker | GPU force layout built in, no worker needed | many layouts on the main thread or extensions |
| Labels, interaction | label grid (one label per cell), node and edge events, custom WebGL programs | **no labels** in the MIT engine (the labelled product, Cosmograph, is CC BY-NC); labels are to draw ourselves | rich styles, selectors, events, accessibility tools |
| Licence | MIT | MIT (`@cosmos.gl/graph`; not the older `@cosmograph/cosmos`, CC BY-NC) | MIT |
| Fallback without WebGL 2 | WebGL 1 | none | canvas |
| Fit for D-22 | **best balance**: fast, labels, events, mature; the radial layout of 2.2 can be kept as positions | most "wow" and the largest scale, but labels and accessibility are to build | richest styling, weakest at scale |

Whatever the library, the measure points first at the data path: a paginated, level-of-detail map route that reads
stored rows instead of planning, drops parts and full summaries, and sends positions in batches; a layout in a worker
served by Lutin; one accessible list next to the drawing (keyboard and screen readers cannot use a WebGL canvas).

## E1. Interface

### Navigation and screens

A hand-written hash router (`#/<area>/<sub>`) in `frontend/src/App.svelte` with a fixed `AREAS` list of **five areas**:
chat, agents, projects, models, settings (plus the first-launch guide, `screens/Setup.svelte`). Chat loads eagerly, the
others lazily; the rail becomes a bottom bar at 720 px and below. Sub-menus: `lib/menu_groups.ts` (Agents: overview,
automation, tasks, goals, missions, team, jobs, store, add-ons, connectors; Models: installed, recommended, search,
measures, engines, machines; Settings: daily, safety, machine, and an expert group hidden without advanced mode).
Tests: `tests/test_web_app_scenarios.py` (`test_10_every_link_of_the_navigation…`), `menu_groups.test.ts`. No
placeholder screen and no "coming soon" text: all 129 components are used.

Where the thirteen 3.0 spaces stand:

| 3.0 space | Today |
|---|---|
| Dashboard | no screen (see E2) |
| Assistant | Chat |
| Projects | Projects (Git, map) |
| Memory | Settings › Knowledge |
| Agents | Agents |
| Automations | Agents › automation, tasks |
| Computer | none |
| Development | none (parts in Projects) |
| Studio | the ComfyUI panel inside Agents › add-ons |
| Models | Models |
| Server and network | spread over Settings (devices, API, machine) and Models › machines |
| Extensions | Agents › store, add-ons, connectors |
| Settings | Settings |

### Inventory

| Item | State | Proof |
|---|---|---|
| Svelte 5 + TypeScript, built ahead (ADR 0002); **no runtime JavaScript dependency** (Markdown, highlighting, MathML, charts, icons are hand-written) | W | `frontend/package.json` (dev only: svelte 5.59, vite 8, typescript 6, vitest, svelte-check, axe-core) |
| Design tokens (colours with `light-dark()`, type, spacing, radii, shadows, motion, 44 px targets), raw values refused in components | W | `styles/tokens.css`, `base.css`, `charts.css`; `lib/tokens.test.ts` |
| Themes system / light / dark, remembered | W | `lib/theme.ts`; `tests/test_web_app_chat.py` (`test_5_the_theme_changes_and_is_remembered`) |
| Motion setting system / full / reduced / none | W | `lib/motion.ts`; `tests/test_web_app_motion.py` |
| Accent colour choice | X | one fixed green |
| Icons | P | `components/Icon.svelte`, 21 hand-drawn shapes; many text glyphs (✓ ✕) |
| Command palette Ctrl/Cmd+K | W | `components/Palette.svelte`, `lib/palette.ts`; `palette.test.ts`, `test_web_app_chat.py` (`test_3zd_…`) |
| Keyboard: send, history ↑/↓, Y/O/N on the approval card, Ctrl+Enter in forms, map keys | W | `lib/recall.ts`, `lib/approval_keys.ts`; no global shortcut map, no customisation |
| Responsive (720, 900, 600, 520 px, 40 rem) | W | `tests/test_web_app_chat.py` (`test_6_nothing_overflows_at_360_px…`) |
| Multi-panels, splitters, remembered layout, embedded terminal | X | fixed widths (`--rail-width`, `--list-width`); one fixed-width `SourcePanel.svelte` |
| PWA | P | manifest generated by the server (`server/pages.py` `_pwa_static`), linked by `index.html` (`tests/test_server_routes.py`); **no service worker, no offline cache**; manifest French-only, `theme_color` hard-coded |
| i18n | W / debt | one file `lib/messages.ts` (about 6,000 lines), `en` complete, `fr` a `Partial` falling back to English, about 2,970 keys each; **no parity test**; `tests/test_web_app_scenarios.py` (`test_11`) |
| Accessibility: axe-core on every screen in both themes | W | `tests/test_web_app_chat.py` (`test_5c_…`), `test_web_app_health.py` (`test_axe_finds_nothing_in_either_theme`), `test_web_app_map.py`; screen-reader and keyboard-only use not verified (`docs/modernization/INTERFACE.md`) |
| Live channel to the interface | P | the shell polls `/status` every 5 s, `/health` and `/node` every 15 s; per-conversation NDJSON with `?since=` |
| Browser tests | W | 13 `tests/test_web_app_*.py` files, **195 tests** (110 in `test_web_app_chat.py`), plus `test_web_saved_prompts.py` and `test_web_temporary_chat.py`: about 199, driven through CDP (`tests/cdp.py`), not Playwright; 77 vitest files, about 469 tests |

Defects and debt:

- **Broken text in the palette**: `lib/palette.ts` joins settings groups with `" â€º "` (a "›" read in the wrong
  encoding), so entries show "Settings â€º general"; `lib/palette.test.ts` asserts the broken string and so fixes the bug.
- UI preferences (theme, motion, seen) live in the browser's `localStorage`; no server-side store, which a remembered
  layout across devices would need.
- `App.svelte` and the router assume five areas: "a space appears only when it has a function" needs an area registry.

## E2. Dashboard

No Dashboard screen and no widgets. The pieces exist, scattered: machine health with gauges and sparklines
(`components/Health.svelte`, Settings › Health; `tests/test_web_app_health.py`), a health dot and the face's mood on the
rail (`test_3la`), local metrics (`LocalMetrics.svelte`, Settings › Diagnostics, expert group), engine and activity
status (`ActivityBar.svelte`, banners), what runs (Agents › overview, the task centre, `test_3zg`).

## E3. Assistant

| Item | State | Proof |
|---|---|---|
| Several conversations, answers keep running when switching | W | `tests/test_web_app_chat.py` (`test_3g`, `test_3gb`) |
| Message search, rename, pin, automatic title | W | `MessageSearch.svelte`, `agent/summaries.py` `proposed_title`; `test_3n`, `test_3b`, `test_auxiliary_models.py` |
| Attachments by drag and drop: text formats of `text_extraction` plus about 46 text and code extensions, 20 MB, 5 per message; images for vision models | W | `attachments.py`, `api_v1/files.py`, `chat_attachments.svelte.ts`; `test_3f`, `attachments.test.ts`, `tests/test_api_v1_files.py` |
| Preview of an attachment | P | thumbnail for images only; documents are "always a download, never displayed" |
| Markdown with tables, code highlighting without dependency | W | `lib/markdown.ts`, `lib/highlight.ts`; `markdown.test.ts`, `highlight.test.ts` |
| **Formulas**: a LaTeX subset turned into native MathML (no KaTeX, no MathJax); unknown LaTeX shown as written | W | `lib/math.ts`, `Formula.svelte`; `math.test.ts`, `test_3j_formulas_are_laid_out_by_the_browser_and_prices_stay_text` |
| Export Markdown and HTML, regenerate, edit a message, branch from an answer | W | `export.ts`, `export_html.ts`, `lib/fork.ts`; `test_3o`, `test_3c`, `tests/test_api_v1_conversation_import_fork.py` |
| Saved prompts, temporary chat | W | `lib/prompts.ts`; `tests/test_web_saved_prompts.py`, `test_temporary_chat.py`, `test_web_temporary_chat.py` |
| Import of ChatGPT and Claude exports (JSON or zip, idempotent) | W | `conversation_import.py`; `test_api_v1_conversation_import_fork.py` (`test_importing_the_same_file_twice_changes_nothing`) |
| Source citations (chips and side panel) | W | `lib/sources.ts`, `SourceChips`, `SourcePanel`; `tests/test_web_app_chat_motion.py` (`test_4`) |
| Grouping of the conversation list by project or folder | P | a conversation belongs to a project; the list does not group |
| Generation parameters per conversation | P | mode, reasoning, web, auto-approvals; temperature and context are global |
| Tool choice | P | global `disabled_tools` only |
| Side-by-side model comparison, parallel conversations view | X | "compare" in Models compares engine benches |

## E15. API

| Item | State | Proof |
|---|---|---|
| `/api/v1`: 44 modules, **397 routes** (149 GET, 166 POST, 44 DELETE, 33 PATCH, 5 PUT); every route declares its right in the table (`@route`, `routing.py`): session 192, configurator 192, local 7, read 6 | W | `tests/test_api_v1.py` (`test_the_route_table_is_the_recorded_contract`, against `tests/fixtures/api_v1_routes.json`), `test_api_v1_contract.py` (401 / 403 / 413, rights only in the table) |
| Console token, local command-line client | W | `server/guards.py`, `client.py` `LocalClient`; `tests/test_end_to_end.py`, `test_install_cli.py` |
| OpenAI-compatible endpoint `/v1/chat/completions`, `/v1/models`: off by default, `lutin-…` bearer tokens, **SSE** streaming, images | W | `openai_endpoint.py`, `server/openai_api.py`; `tests/test_openai_endpoint.py` (56 tests); `ApiCentre.svelte`, `test_3zj` |
| Streaming of the interface: NDJSON with sequence numbers and `?since=` | W | `api_v1/events.py`, `server/chat_stream.py` |
| WebSocket, OpenAPI | X, **rejected on purpose** | ADR 0027 §3, `docs/v2/CONFLICTS_AND_DECISIONS.md` C-03 |
| Webhooks | P | outbound notifications only; inbound absent (API-005) |
| Python SDK | X | `docs/SCRIPTING.md` gives curl and stdlib examples |

Stale documents: the route count is 131, 184, 243, 244 or 284 depending on the page (`docs/modernization/PLAN.md`,
`API_V1.md`, `REVIEW_1_1.md`, `docs/v2/BASELINE_AND_FEATURE_MAPPING.md`, `MASTER_REQUIREMENTS.md`, `PROGRESS.md`); the
code has 397. `MASTER_REQUIREMENTS.md` still marks API-006 (built, ADR 0035) "Absent".

## E16. Observability

| Item | State | Proof |
|---|---|---|
| Event envelope with per-conversation sequence (ADR 0027) | W | `events.py`; `tests/test_events.py` |
| Traces at three levels (metadata, content with secrets redacted, off) | W | `traces.py`; `tests/test_traces.py` |
| OTLP/HTTP JSON export: off by default, refused in strict offline mode, loopback unless allowed, manual per conversation (configurator) | W | `otlp_export.py`; `tests/test_otlp_export.py` |
| Read-only replay (screen and `lutin replay`) | W | `replay.py`, `Replay.svelte`; `tests/test_replay.py`, `test_3q` |
| Metrics: turns, tools, models, failures, tokens (`GET /api/v1/metrics`, `lutin metrics`) | W | `metrics.py`, `cli/observability.py`; `tests/test_metrics.py` |
| Observatory (`observatoire.jsonl`, 2,000 events, read by Health) | W | `observatory.py`; `tests/test_router_observatory.py` |
| Cost, RAM, CPU, GPU, workers as events | X | `metrics.py` says so in its docstring |
| A visible observability board | P | metrics and replay in Settings › Diagnostics, behind advanced mode |

Debt: two telemetry stores overlap (the observatory's JSONL for `/health`, the traces in SQLite for `/metrics` and
replay); Python `logging` is used nowhere ("structured logs" are JSONL files).

## E4. Providers and router

### Does 2.2 call a cloud provider?

**No built-in provider, but a de-facto cloud path.** Nothing in `src/` names `api.openai.com`, `api.anthropic.com`,
OpenRouter, Gemini or Mistral (the only `x-api-key` is the Exa web search, `web_search.py`). But the generic engine
`openai` (`llamacpp_engine/external.py`, `ExternalEngine`, editable address) reads `url` and `cle` from `moteurs.json`,
and `openai_engine.OpenAIEngine._request` sends `Authorization: Bearer <key>` to that address. Pointing it at
`https://api.openai.com/v1`, OpenRouter, or the OpenAI-compatible URL of Mistral or Gemini works today for chat,
streaming, tools, images, JSON schema and embeddings. `_template()` already withholds `chat_template_kwargs` from a
remote server (`tests/test_openai_engine.py`, `test_without_reasoning_the_local_server_gets_it_and_a_remote_one_nothing_more`;
`tests/test_llamacpp_router.py`, `test_external_server_keeps_its_own_key`). The earlier review's "the 2.2 calls no cloud
provider" is therefore true of built-in adapters only.

Consequences for 3.0:

- **The key of that engine is kept in clear in `moteurs.json`**, not in the store of secrets (ADR 0046).
- **Outside strict offline mode nothing marks a remote engine as cloud**: no consent, no badge, no log line
  (`outbound.record` and `sorties.jsonl` log web-search queries only).
- **Strict offline mode does guard it**, in four places: `OpenAIEngine._request` / `_get_json` refuse a non-local address
  (`tests/test_llamacpp_engine.py`, `test_external_server_without_address_or_offline`); `provider_retry.allowed` /
  `next_in_chain` drop remote entries of the fallback chain (`test_provider_retry.py`,
  `test_offline_mode_forbids_a_cloud_fallback`; `test_offline_v2.py`, `test_strict_mode_never_tries_a_remote_engine_of_the_chain`);
  `agent/engine.side_choices` drops remote auxiliary models (`test_auxiliary_models.py`,
  `test_a_remote_engine_is_never_called_in_strict_offline_mode`); `offline.install_net`, an audit hook, refuses public
  addresses (`test_offline_v2.py`, `test_a_call_that_leaves_is_seen_and_refused`).
- **Four definitions of "local" disagree**: `engines.is_local` (loopback only), `offline.address_allowed` (loopback,
  private, link-local, CGNAT, and `OLLAMA_URL` by name), `otlp_export` (loopback), `provider_retry.allowed` (Ollama is
  local whatever `OLLAMA_URL` says). A llama-server on the LAN is refused in strict mode while a remote `OLLAMA_URL` is
  allowed.

### Every path that sends model text over the network

They do not share one function. Almost all reach `Engine.chat`, `chat_stream` or `embeddings`, implemented twice
(`agent/ollama.py` for Ollama, `openai_engine.py` for the rest); about half go through `side_chat` / `side_choices`, the
other half call `current_engine(...).chat` directly.

| Path | Call |
|---|---|
| Chat turn (and missions, team, heartbeats, scheduled tasks through `turn_runner`) | `agent/model_call.py` `chat_stream` |
| Scribe / progress sheet | `agent/scribe.py` via `side_choices` |
| Handover summary, titles, web-query rewrite | `agent/summaries.py` (`side_chat`, `current_engine().chat`) |
| Tree of summaries | `map_jobs.py` `side_chat` (never a remote engine in the background: `test_map_tree.py`, `test_a_remote_engine_gets_no_job_in_the_background`) |
| Source reading | `source_reading.py` |
| Background jobs, batches | `background_jobs.py`, `batches.py` |
| Goals judge, change review | `goals.py`, `change_review.py` |
| Auto-reply / Telegram | `auto_reply.py` |
| Add-ons | `addons.py`, `addons_x.py` |
| Health trial, benches, tuning | `health.py`, `bench.py`, `engine_bench.py`, `engine_trial.py`, `capability_bench.py`, `llamacpp_tuning.py` |
| Embeddings | `embeddings.py` `current_engine().embeddings` |
| Lutin as a server | `server/openai_api.py`, `server/node.py` |
| Paired machines | `machines/routing.py` (`/api/noeud/chat`), `api_v1/remote.py` |
| Web search (the query leaves to Tavily, Exa, Perplexity, Brave…) | `web.py` with `outbound.clean_query` |

The curator calls no model. **The seam for a single outbound gate is the `Engine` layer** (wrap `chat`, `chat_stream`,
`embeddings`), not `side_chat`, which ten or more callers bypass.

### Inventory

| Item | State | Proof |
|---|---|---|
| Engine contract and capability grid (`engines.Engine`, `CONTRACT`, `FUNCTIONS`, `engine_capabilities.py`) | W | `tests/test_engine_conformance.py` (`test_every_engine_plays_the_suite`, `test_grid_is_complete_and_honest`) |
| Router `model_router.py`: **local only, off by default** (setting `routage`); regex classes images / code / reasoning / fast; picks among installed or paired-machine models by size, catalogue role, tools and reasoning abilities, never above 95 % of VRAM; switches only for a clear gain; one step-up after an empty or looping answer; says what it took and why | W | `tests/test_router_observatory.py` (`test_profiles`, `test_a_model_too_big_for_the_machine_is_never_offered`, `test_routing_is_off_by_default_and_does_not_change_the_setting`, `test_resumption_with_a_bigger_model_only_once`) |
| Router weighs privacy, cost, measured latency, context size | X | — |
| `budgets.py` | W, **not money** | task budgets (hours, turns, errors, attempts, steps, machines) for missions, jobs, goals and team, with stop / pause / block / fail; its docstring says money and tokens are not counted on purpose |
| Retry with backoff and `Retry-After`; fallback chain `repli_fournisseurs` with a `fournisseur` event | W | `provider_retry.py`, `model_call._fall_back_to_chain`; `tests/test_provider_retry.py` (`test_the_next_engine_of_the_chain_answers_and_an_event_says_so`, `test_the_matrix`) |
| Auxiliary models per function (9 functions) | P / S | `auxiliary_models.py`, `tests/test_auxiliary_models.py`; MEMORY, CURATION, JUDGE, RANKING, EXTRACTION resolve a model that nothing calls |
| OpenAI-compatible endpoint (Lutin as a server), off by default (ADR 0035, 0042) | W | `openai_endpoint.py`, `server/openai_api.py`; `tests/test_openai_endpoint.py` (`test_it_is_off_by_default_for_everyone`); a plain proxy, no tools |
| Provenance of an answer | P | the `fournisseur` event appears only on a fallback; the observatory's `tour` keeps model and machine, not the engine; `metrics.py` files most turns under `default` |
| Cloud adapters, price table, cost tracking, day / month money budgets, local / cloud / hybrid modes | X | `modes.py` holds tool modes (polyvalent, technique, scenario, recherche, discussion, mission), not provider modes |
| PROVIDER-002 "price and privacy routing: covered" (`docs/v2/MASTER_REQUIREMENTS.md`) | **Wrong** | the code has neither |

## E5. Local models

| Item | State | Proof |
|---|---|---|
| Ollama | W | `agent/ollama.py`, `ollama_client.py` |
| llama.cpp, router mode | W | `llamacpp_engine/`; `tests/test_llamacpp_router.py`, `test_llamacpp_engine.py` |
| ExLlamaV3 (TabbyAPI), LM Studio, Colibri as managed servers | W in tests, **not tried on hardware** (cards say `non_teste`) | `llamacpp_engine/external.py` `ManagedServerEngine`; `tests/test_exllamav3.py`, `test_lmstudio.py`, `test_experimental_engines.py` |
| vLLM, SGLang | P | only through the generic `openai` engine (`max_model_len` probe) |
| Docker engines (Ollama, llama.cpp in a volume; Compose profiles cpu / cuda / vulkan / intel) | W / P | `docker_engines.py`, `tests/test_docker_engines.py`; the Compose file says the llama.cpp profiles are not verified on hardware |
| Hardware detection (nvidia-smi, WMI, sysctl) | W | `hardware.py` |
| Fit, load estimate, KV cache, quantisation variants, GGUF header and split files | W | `model_fit`, `model_selection`, `memory_estimate`, `kv_cache`, `model_variants`, `gguf_header`, `gguf_parts`; `tests/test_model_fit.py`, `test_kv_cache.py`, `test_load_estimate.py`, `test_model_variants.py`, `test_robustness_gguf.py` |
| Download (Ollama, Hugging Face), delete, llama.cpp reusing Ollama's blobs | W | `api_v1/local_models.py`, `llamacpp_engine/model_files`, `ollama_shared_models.py` |
| Benches: quality, engines, capabilities, calibration, tuning | W | `bench.py`, `engine_bench.py`, `capability_bench.py`, `engine_metrics.py`, `calibration.py`, `llamacpp_tuning.py` |
| Signed engine catalogue | W | `engine_catalog.py`, `data/moteurs.json` |
| Favourites, an explicit "import this GGUF file" action, named model profiles | X | catalogue roles and `vision_model` only |

**Correction**: ADR 0031 (engines in two tiers) was **withdrawn** on 2026-11-24; every engine is managed the same way
(ADR 0020). The earlier review's "two tiers, ADR 0031" is wrong.

## E17. Performance

| Item | State | Proof |
|---|---|---|
| Bounded concurrency: `CONCURRENT_TURNS = 2`, one turn per conversation with a FIFO queue of 4, 2 slots for the OpenAI endpoint and for a node | W | `core.py`, `turn_runner.py`; `tests/test_turn_queue.py` (`test_the_queue_is_bounded`) |
| Background work yields to conversations (jobs, batches, map jobs after `IDLE_S`, never unloading a model, never a remote engine) | W | `background_jobs.py`, `batches.py`, `map_jobs.py` |
| Guard before a request: unloads other engines when RAM or VRAM is critical | W | `health.check_before_request`; `tests/test_engine.py` (`test_guards_before_the_request`, `test_not_enough_memory_request_kept_and_resumed_when_room_returns`), `test_vram_release.py` |
| Unload when ComfyUI generates; Ollama `keep_alive` | W | `tests/test_engine.py` (`test_unloads_model_when_comfy_generates`) |
| Q8 KV cache (Ollama, llama.cpp, TabbyAPI); streaming end to end; caches (window probe, web, recall, embeddings, stable prompt prefix ADR 0013) | W | `kv_cache.py`, ADR 0013 |
| Priority queue beyond "turns before background"; a global "one big model at a time" policy | X | relies on the engines' own limits and the critical-level guard |

Duplicates and debt (E4, E5, E17): two Ollama HTTP clients (`ollama_client.Ollama`, `agent/ollama.OllamaEngine`); two
unloaders (`engine_memory.free_vram`, `loaded_resources.unload`); six overlapping bench and measure modules;
`model_selection`, `model_fit` and `memory_estimate` overlap; a request for a paired machine falls back to the local
engine silently by default (`agent/engine.current_engine`, `tests/test_machine_no_fallback.py`).

## E6. Agents

### What team mode is today

`src/lutin/team.py` (about 1,300 lines), routes in `src/lutin/api_v1/team.py`, screen `frontend/src/components/Team.svelte`
(a tab of `screens/Agents.svelte`). A team run is a `team` node of the task tree that moves through planning →
waiting_plan → working → judging → waiting_merge → merging → done.

- **Planner**: one read-only turn (`PLANNER_TOOLS`) that answers a JSON plan, validated by `normalise_plan`: 2 to 4
  workers, each with a write set and dependencies, checks and commands; write sets of workers that can run together must
  not overlap; cycles are refused; one retry, then a one-worker plan. The person approves (exact text and hash kept),
  edits or refuses. A plan without a check does not start.
- **Workers** are missions (`mission.create` with the `equipe` field), each in an ephemeral workspace opened from an
  integration workspace. `WORKER_TOOLS` only: no delegation, memory, web or MCP; no command on their own.
- **Judge**: the project's own checks (`recipes.run_checks`), in each worker's workspace and in the integration workspace
  after each merge. A model never decides a check. Only the person merges into the original (`team.merge` →
  `ephemeral.merge`, snapshot first).
- **Switch**: `team_mode` (stored `mode_equipe`), off by default (`core.py`), configurator right to change it; off, every
  route answers 404 `team_mode_off`.
- **Limits**: `MAX_WORKERS=4`, 2 attempts per worker, one team at a time, 4 h and 300 steps by default. **Workers run one
  after the other**: `_work_phase` advances only `running[0]`.
- **Other machines**: only the model call can go to a paired machine (`_place`, `mission._turn`), with no silent fallback
  (`Routing(fallback=False)`, `MachineLost`). Workspaces and tools stay local.
- **Measurement gate** (ADR 0028 §8): one agent against the team on 8 tasks, 40 runs per arm, pass at +10 points of
  success within 1.5× time and 2× tokens, or a 25 % faster parallel run. **Not coded, not run**: no
  `tests/eval/team_tasks/`, no `docs/v2/TEAM_GATE.md`; `tests/test_eval_real.py` is a generic opt-in run with no team arms.

### Inventory

| Item | State | Proof |
|---|---|---|
| Team mode (plan, workers, judge, merge by the person, budget stop, restart mid-merge, lost machine) | W | `tests/test_team.py` (`test_four_workers_merge_without_loss_and_the_original_waits_for_the_person`, `test_a_spent_budget_blocks_the_team_and_never_completes_it`, `test_a_restart_in_the_middle_of_the_final_merge_offers_it_again_and_never_finishes_it_alone`, `test_a_machine_that_stops_answering_is_an_event_and_a_notice_not_a_fallback`), `test_team_turns.py`, `test_api_v1_team.py`, `test_web_app_team.py` |
| Missions: persisted, resumed after restart, budgets (72 h, 400 turns), pause after 3 errors, checks with attempts, budget stop ≠ success | W | `mission.py`; `tests/test_mission.py` (`a_mission_is_resumed_after_a_restart`, `a_mission_stopped_by_its_budget_does_not_end_like_a_success`, `after_a_hard_stop_an_uncertain_action_asks_and_a_safe_step_resumes`) |
| Task tree: dependencies, attempts, budgets, `task_events` history, survives restart | W | `task_tree.py`; `tests/test_task_tree.py` (`test_the_tree_survives_a_restart_and_a_running_node_is_paused_not_run_again`) |
| Task board: claims with TTL, heartbeat, reclaim, independent review | W | `task_board.py`; `tests/test_task_board.py` |
| Goals judged on evidence ids, failing judge → needs review | W | `goals.py`; `tests/test_goals.py` (`test_the_model_saying_it_is_done_is_not_evidence`) |
| Heartbeats (off by default, read-only, idle only) | W | `heartbeats.py`; `tests/test_heartbeats.py` |
| Plan approved before long work (ADR 0032), off by default | W | `plan_step.py`; `tests/test_plan_step.py`, `test_structured_plan.py` |
| Loop detection, failure categories, false claims, turn states, stages | W | `test_loops.py`, `test_failures.py`, `test_false_claims.py`, `test_turn_state.py`, `test_stages.py` |
| Real cancellation of a process tree | W for followed jobs only | `followed_jobs.py`; `tests/test_followed_jobs.py`; elsewhere stopping is cooperative (stop events) |
| Supervision screen: tokens, cost, per-worker logs, dependency graph | P | `team.view` shows phase, steps, hours, attempts, machine, merge log, checks; none of the four |
| Replan | S | `MAX_REPLANS` declared, unused |
| Skills and tools chosen by the planner | X | only from recipes the person picks |
| `machines` budget, parallel workers across machines | S | stored, not built |
| Plan `commands` granted to workers | S | validated and shown, never granted |
| "No cloud engine for workers" (ADR 0028) | S | written, not enforced (there is no cloud engine yet, see E4) |
| Agent profiles (identity, preferred model/provider, own memory, token budget, success criteria) | X | searched `profile`, `persona`, `subagent`: nothing; every worker uses the configured model |
| Pause / resume per worker | X | stop, discard, retry, drop only |
| Gate harness, review turn, per-worker secret list (G-7), `before-merge/` copy | D | ADR 0028 |

### Defects, duplicates, debt

- **ADR 0028 is stale**: §8 says nothing user-visible ships without the gate and its "Implementation" section says
  "branch `v2/team`, nothing merged", yet 2.1 and 2.2 ship the switch, routes and screen (`CHANGELOG.md`). ADR 0025 says
  goals and heartbeats have no page, but `Goals.svelte` and `HeartbeatPanel.svelte` exist.
- **Four planners** (`plan_step`, the team planner, `workflows`, the progress sheet's plan), **three judges**
  (`mission._verify`, the team judge, the goals judge), **six retry counters** (task tree, board, team, recipes,
  scheduled tasks, `provider_retry`), **eight background threads** (missions, goals, team, scheduled tasks, background
  jobs, heartbeats, map jobs, followed jobs).
- Missions are written twice: a JSON file and the `tasks` table after migration M-3 (`mission.py`).
- Board claims are atomic inside one process only.
- `CONCURRENT_TURNS=2` (`core.py`) caps parallel work on one machine.

## E7. Memory and knowledge

### Inventory

| Item | State | Proof |
|---|---|---|
| Durable memory: scopes user / project / agent / shared; kinds fact, preference, decision, lesson, procedure, reference; every change versioned and restorable; a text holding a secret refused | W | `memory_store.py` (M-4); `tests/test_memory_store.py` (`test_change_forget_and_restore_each_add_a_version_and_nothing_is_lost`, `test_a_secret_is_refused_and_nothing_is_written`, `test_the_word_index_finds_and_can_be_rebuilt_to_the_same`) |
| Metadata checked at write; duplicates and contradictions found by rules, never merged; doctor; sealed export / import | W | `memory_metadata.py`, `memory_hygiene.py`, `memory_doctor.py`, `memory_portability.py`; `tests/test_memory_metadata.py`, `test_memory_hygiene.py`, `test_memory_doctor.py`, `test_memory_portability.py` |
| Memory core in the prompt (5 % of the window, 600 to 6,000 characters) | W | `memory_core.py`; `tests/test_memory_core.py` (`test_with_ten_thousand_notes_only_the_core_and_the_index_are_read`) |
| Proposals, curator, learning timeline | W | `proposals.py` (M-6), `curator.py`, `learning.py`; `tests/test_proposals.py`, `test_curator.py`, `test_learning.py` |
| Project file index: incremental (size / mtime then SHA-256), resumable, secrets and binaries left out, FTS5 words + trigram fused | W | `project_index.py`, `map_store.py` (M-7); `tests/test_project_index.py` (`test_a_part_of_an_identifier_is_found`) |
| Tree of summaries written at rest (part → conversation → topic → project), `lire_source`, `sous_question`, decisions through proposals, source panel | W | `map_tree.py`, `map_jobs.py`, `source_reading.py`, `decision_log.py`, `api_v1/sources.py`; `tests/test_map_tree.py`, `test_map_tool.py`, `test_source_reading.py`, `test_decision_log.py`, `test_api_v1_sources.py` |
| Code map (PageRank of files and symbols; `ast`, regex fallback, optional tree-sitter) | W | `code_map.py`, `project_map.py`; `tests/test_code_map.py` |
| Past-conversation search without a model (date, project, type) | W | `session_search.py`; `tests/test_session_search.py` |
| Text extraction, stdlib only: PDF (own parser: FlateDecode, object streams, ToUnicode; one part per page), DOCX, ODT/ODS/ODP, PPTX, XLSX (one part per sheet), HTML; 30 MB / 80 MB limits | W | `text_extraction.py`; `tests/test_extraction.py` (`test_pdf_unicode_font_object_stream_and_pages_in_order`, `test_xlsx`, `test_pptx_one_part_per_slide_in_order`) |
| **Citation to the page** (PDF page, slide, sheet) | **W** (the earlier review said absent) | `tests/test_access_page.py` (`test_search_pdf_and_word_then_read_with_citation`) |
| Embeddings and vectors (off by default; current engine's embeddings endpoint; brute-force cosine in Python) | W | `embeddings.py`, `vector_store.py` (M-5); `tests/test_embeddings.py` (`test_passage_without_common_word_found_by_meaning`), `test_vector_store.py`, `test_migration_m5.py` |
| Hybrid search (BM25 + vectors) | P | memories and the current conversation only; documents, project files and other conversations by words only |
| Hierarchical search | P | the model navigates the tree (`carte`, then `lire_source`); no ranked hierarchical retrieval |
| Configurable chunking | X | fixed in code: 800 (`recall`), 1,200 / 2,400 (`project_index`), 6,000 (`map_tree`) |
| Duplicates among documents | X | memories only |
| Project map on by default | P | per project (`carte_projets`); ADR 0041 leaves the verdict to a run on a real model (`tools/map_measure.py`, not run yet) |
| Connectors: folders, Word / Excel outside `docs/` and `documents/`, web sites, Git, e-mail, cloud drives | P / X | `docs/`, `documents/` and the project folder only; `project_index.BINARY_EXTENSIONS` excludes `.docx` and `.xlsx` from the file index; the IMAP add-on (`addons_mail.py`) is not linked to recall |
| Re-ranking (P-8 "closed, nothing added", `docs/v2/PROGRESS.md`), OCR (a scan gets a message saying OCR is needed), table structure, images in documents | X | — |
| Graph of relations between documents, decisions, tasks, agents and files | X | MEMORY-020 deferred (C-14); the map has no file nodes (ADR 0038, "later steps") |
| Page-level source **preview** (documents are a download, never shown) | X | `tests/test_api_v1_files.py` (`test_a_document_is_downloaded_as_it_was_sent_and_never_displayed`) |

### How search works today: four engines

| What is searched | How | Vectors |
|---|---|---|
| `docs/`, `documents/`, skills, memory files, `CLAUDE.md`, every conversation (`recall.py`) | BM25 written in Python, index in RAM per process and per root, 800-character chunks | no |
| The current conversation (`recall.thread_passages`) | that BM25 + vectors, reciprocal-rank fusion (k = 60) | yes |
| Memories (`memory_core._fused`) | FTS5 `bm25()` + vectors, reciprocal-rank fusion | yes |
| Project files (`project_index`) | FTS5 words + trigram, interleaved with recall (`project_index.merge`) | no |

### One database

There is **one SQLite database, `donnees/lutin.db`**, owned by `store.py` (one shared connection and a lock), with linear
migrations M-2 to M-7 in `schema_migrations.py` and a zip backup before they apply. Tables: `conversations`, `messages`,
`migrations`, `search` (`store.py`); `events` (M-2); `tasks`, `task_events` (M-3); `memories*`, `projects`,
`project_folders` (M-4); `vectors` (M-5); `proposals`, `skill_versions` (M-6); `map_nodes`, `map_sources`,
`map_chunks*` (M-7). Files outside SQLite: settings JSON, `donnees/cache-documents/*.json`, `donnees/skill_usage.json`,
`donnees/pieces/`, `MEMOIRE.md` (export and sync), the legacy `donnees/embeddings/*.json` read once by M-5.

### Defects, duplicates, debt

- Three searches over the same conversations: `store.search` (FTS5), `session_search` (FTS5 then Python), `recall.py`
  (its own BM25 in RAM). Four chunkers, two BM25 implementations.
- Name clash: `project_map.py` is the **code** map put in the prompt; "project map" in ADRs 0036–0041 is `map_*`.
- Vectors scored by brute force on every query (`memory_core._by_meaning`); no approximate index; rows of an old
  embedding model stay until removed.
- `docs/v2/MASTER_REQUIREMENTS.md` still marks built items (MEMORY-006, MEMORY-016…) "Absent": its column is the 1.0
  baseline and is stale.

### The project map view (decision D-22)

- **Drawing**: `frontend/src/components/MapConstellation.svelte` (in `ProjectMap.svelte`, a `<details>` box with "stars"
  and "list" displays), layout in `frontend/src/lib/constellation.ts`, tree in `frontend/src/lib/project_map.ts`.
  **Plain SVG, no library, one DOM node per element**: a star is a `<g role=button tabindex=0>` with two circles and a
  text, a link a `<line>`; zoom and pan are a CSS transform of one `<g class="world">`. The layout is **radial and
  deterministic, not a force layout**: the project at the centre, topics on a ring of radius 200, conversations on a ring
  of 380 by sector, extra rows when crowded; fixed view box ±520, zoom 0.5 to 4. Parts are not drawn; **files are not
  nodes**.
- **Feed**: `GET /api/v1/projects/{id}/map` (`api_v1/project_maps.py`) returns **every node with its full summary, no
  pagination, no cap** (`map_jobs.nodes`); plus `PUT …/map/state`, `POST …/map/run`, `POST …/map/nodes/{node}/regenerate`,
  `GET /api/v1/sources`.
- **What scales badly**: each link looks its two stars up with `Array.find`, so drawing links is O(links × stars); no
  culling, level of detail or virtualisation (the list display included); every label always drawn; while summaries are
  pending the whole map is fetched again and recomputed every 8 s (`POLL_MS`); outer rows grow past `EXTENT` while panning
  stays clamped to it.
- **Tests**: `tests/test_web_app_map.py` (`test_0` to `test_6`: centre and rings, keyboard path and sources, zoom and pan,
  bloom, reduced motion, decisions tab); `frontend/src/lib/constellation.test.ts`, `project_map.test.ts`.
- `frontend/package.json` has no graph or rendering library. The measured baseline is in §"Project map: measure" below.

## E9. Automations

| Item | State | Proof |
|---|---|---|
| Recipes: typed parameters, checks approved at creation, versions, sub-recipe steps with loop detection, shareable files | W | `recipes.py`; `tests/test_recipes.py` (`save_raises_the_version_and_keeps_the_replaced_text`, `a_file_edited_by_hand_is_checked_like_an_import`), `test_recipes_steps.py`, `test_api_v1_recipes.py` |
| Cron parser | W | `cron.py`; `tests/test_cron.py` |
| Scheduled tasks: weekly / dated / cron / interval triggers, missed-run policy, retries with backoff, last 10 runs, recipe runs | W | `scheduled_tasks.py`; `tests/test_scheduled_tasks.py` (`the_history_keeps_the_last_ten`), `test_scheduled_triggers.py`, `test_scheduled_recipes.py` |
| Outbound notifications: Gotify, ntfy, Telegram, webhook | W | `notifications.py`, `api_v1/automation.py` |
| Workflows: sequence, parallel, fan-out/fan-in, conditions, checkpoints for the person | P | `workflows.py`; `tests/test_workflows.py` (`test_a_checkpoint_waits_for_the_person_and_is_never_a_workers_card`), `test_api_v1_workflows.py`. **API only**: no screen, and nothing inside Lutin runs a step (steps are board cards an outside worker claims) |
| Batch mode (ADR 0043), `lutin run` | W | `batches.py`, `run_task.py`; `tests/test_batches.py`, `test_run_command.py` |
| Inbound webhooks / event triggers / file watch | X | ADR 0025 and `CHANGELOG.md` list them as not done |
| JSON export/import of scheduled tasks or workflows | X | only recipe files and the project `.zip` (`project_transfer.py`) |
| Visual editor | X | — |

## E10. Computer control

- **Desktop control: absent.** No pyautogui, UI Automation, pywinauto, `SendInput`, window enumeration or screen capture
  in `src/`. `docs/v2/MASTER_REQUIREMENTS.md` marks EXECUTION-012 "Computer use" Absent / Defer.
- **Correction to the earlier "nothing"**: `page_preview.py` opens a local file or localhost page in headless Chrome or
  Edge and takes a screenshot (`tests/test_page_preview.py`); Playwright and Chrome DevTools exist as opt-in third-party
  MCP connectors in `src/lutin/data/mcp_catalogue.json`. Playwright as a dependency was rejected (C-06).

## E8. Development

| Item | State | Proof |
|---|---|---|
| Ephemeral copies (git worktree on `lutin/ephemeral-<id>` or a plain copy), merge with a journal and a lock, resumable | W | `ephemeral.py`; `tests/test_ephemeral.py` (`test_the_task_works_on_a_copy_and_the_original_waits_for_the_merge`), `test_ephemeral_merge.py` (`test_a_merge_killed_between_two_files_is_finished_by_running_it_again`) |
| Docker workspace: no network, capabilities dropped, read-only root, non-root user, one mount, never pulls | W | `docker_workspace.py`; `tests/test_docker_workspace.py` (49 tests); its docstring says it is "not a security boundary" |
| Followed jobs, cancelled with their process tree | W | `followed_jobs.py`; `tests/test_followed_jobs.py` (`test_cancel_stops_its_own_tree_and_nothing_else`) |
| Change review, undo of a turn, assisted commit; hooks, filters and fsmonitor neutralised | W | `change_review.py`, `git_safe.py`; `tests/test_git_safe.py` (`test_a_hook_does_not_run_on_a_commit`), `test_api_v1_conversation_tools.py` (`test_git_reads_proposes_and_commits_from_this_machine_only`) |
| Git screen | W | `frontend/src/components/ProjectGit.svelte`, `HealthGit.svelte` |
| Claude project reader: `CLAUDE.md` (one level of `@` imports) and `.claude/skills|commands|agents|rules` as context; **does not run Claude Code** | W | `claude_project.py`; `tests/test_claude_project.py` (`test_detects_everything_useful`) |
| Pinned, checksum-verified uv and Node in the data folder | W | `external_programs.py` |
| External coding agents (Aider, OpenHands, Claude Code, Codex) | X | Aider is only cited as the method of `code_map.py` |
| Editor, embedded terminal, LSP (no Monaco, CodeMirror, xterm, pty, language server) | X | the only terminal is the `lutin chat` command line (`terminal_chat.py`) |

## E11. Multimedia

| Item | State | Proof |
|---|---|---|
| ComfyUI: image, **video** and sound through `comfy_generer`; ComfyUI started with its own Python as a separate process | W | `addons_comfyui/` (9 modules); `tests/test_comfyui.py` |
| ACE-Step (music), service on 127.0.0.1 | W | `addons_acestep.py`; `tests/test_acestep.py` |
| Voice: speak, clone, **transcription** (VoiceStudio's `/v1/audio/transcriptions`) | W | `addons_voicestudio.py`; `tests/test_voicestudio.py` (`test_transcribing_sends_the_file_as_multipart`) |
| Blender, background and factory start, through `command_safety.configured` (ADR 0045) | W | `addons_blender.py`; `tests/test_blender.py` |
| MCP servers for ComfyUI and ACE-Step (`python -I`, stdio), trial of ADR 0034 | P | `mcp_servers/`; "not measured on a real service", trial ends 2027-03-31 |
| Built-in Whisper, ffmpeg, a studio screen gathering the add-ons | X | — |

**Correction**: video and transcription are not new in 3.0: both exist as tools calling external services. Add-on code
runs in Lutin's process, off by default, described by shipped manifests (`addons_livres/*/addon.json`); the heavy programs
are separate processes the user installs.

## E12. Several machines

| Item | State | Proof |
|---|---|---|
| Paired machines (ADR 0016): node off by default and refused at the `local` access level; 8-digit code, 5 minutes, single use, exchanged for a hashed node token that opens only `/api/noeud/*` | W | `machines/` (10 modules); `tests/test_machines.py` (`test_without_token_or_with_a_fake_token_nothing_passes`, `test_nothing_is_sent_to_a_machine_that_is_no_longer_the_paired_one`) |
| Machine lending; rights `piloter`, `maj`, `extinction` asked and granted by the owner; skills and memory shared only when ticked | W | `tests/test_machine_sharing.py` (`test_the_right_opens_only_what_is_ticked`) |
| Relay: a turn run in the host's conversation | W | `server/relay.py` |
| Wake-on-LAN; devices paired by PIN; Telegram owner pairing, strangers get a tool-less model | W | `machines/waking.py`, `security.Devices`, `addons_telegram.py`; `tests/test_server_security.py`, `test_telegram.py` (`test_the_model_works_read_only_and_without_tool_for_strangers`) |
| Routing of tasks or tools to another machine | X | only inference crosses machines; tools run on the host |
| Silent local fallback when a node is unreachable | defect for 3.0 | default `fallback=True`; team workers use `fallback=False` (`tests/test_machine_no_fallback.py`) |

Debt: the node link is **plain HTTP** on the local network by default (`machines/registry.py`), so the node token
travels in clear; node rights are global flags in `noeud.json`, not per machine (`machines/node.py`).

## E13. Extensions and MCP

| Item | State | Proof |
|---|---|---|
| MCP client: JSON-RPC by hand, tools allowed one by one, read-only by default, write tools asked each call and logged, results untrusted | W | `mcp.py`; `tests/test_mcp.py` (`test_authorisation_tool_by_tool_and_read_only`) |
| MCP catalogue shipped with pinned versions | W | `mcp_catalog.py`, `data/mcp_catalogue.json`; `tests/test_mcp_catalogue.py` (`test_every_entry_is_complete_and_pinned`) |
| Store screen: skills directory + connector catalogue | W | `Store.svelte`; `tests/test_web_app_store.py` |
| Third-party skills: static analysis, a click to install, quarantine with a SHA-256 seal, quarantined again if altered | W | `third_party_skills.py`, `skill_quarantine.py`, `skill_versions.py`; `tests/test_skill_quarantine.py` (`test_a_skill_changed_after_its_validation_is_quarantined_again`) |
| Add-on manifests declaring the hosts an add-on may reach | W (partial manifest) | `addons.py`; `tests/test_addons.py` |
| Ed25519 signature | W for **the engine catalogue only** | `ed25519.py`, `engine_catalog.py`, `tools/sign_engine_catalog.py` |
| Permission manifest for MCP servers and skills; signatures for skills, MCP servers, add-ons; third-party add-ons | X | the skill seal is a SHA-256, not a signature; add-ons ship with Lutin only |

**Corrections**: a catalogue exists (MCP connectors and the skills directory); add-ons have a host manifest; signatures
exist, for the engine catalogue only.

## E14. Security

### Inventory

| Item | State | Proof |
|---|---|---|
| One command decision (ADR 0033): hardline > deny > ask > allow > read-only plan > ask; `decide` for the model, `configured` for programs the person set up | W | `command_safety.py`; `tests/test_command_safety.py` |
| **No other path starts a process** | W | `tests/test_command_call_sites.py` (below) |
| Approval rules (person; project rules can only ask or deny), read-only commands without a shell (ADR 0006) | W | `approval_rules.py`, `safe_commands.py`; `tests/test_approval_rules.py` (`test_deny_beats_ask_beats_allow`), `test_safe_commands.py` |
| Per-project permissions (ADR 0044): exact commands, edits under the main folder, kept in the data folder | W | `project_permissions.py`; `tests/test_project_permissions.py` (`test_only_exact_commands_are_granted`, `test_a_file_edited_by_hand_grants_nothing_it_should_not`) |
| Store of secrets (ADR 0046): DPAPI on Windows, plain 0600 elsewhere; values as environment variables; `[secret: NAME]` in outputs | W | `secret_vault.py`; `tests/test_secret_vault.py` (`test_a_value_is_never_given_back_and_never_in_clear_on_windows`, `test_the_backup_and_the_export_carry_no_value…`) |
| Outbound web guard (ADR 0008), cleaned search queries with a log | W | `net_guard.py`, `outbound.py`; `tests/test_net_guard.py`, `test_outbound.py` |
| Strict offline mode inside Lutin's process (audit hook) | W | `offline.py`; `tests/test_offline.py`, `test_offline_v2.py` |
| File-system guard (junctions, links, device names, pipes), trash, snapshots | W | `fs_guard.py`, `trash.py`, `snapshots.py`; `tests/test_filesystem_guard.py`, `test_snapshots.py` |
| Child environment without tokens, keys, agent socket, proxy passwords; process limits (job object, `RLIMIT_AS`) | W | `child_env.py`, `process_limits.py`; `tests/test_child_env.py`, `test_process_limits.py` |
| Prompt-injection and hidden-text flags (warn the model, suspend automatic approval) | P | `prompt_injection.py`, `invisible_text.py`; `tests/test_prompt_injection.py`; covers web, MCP, memory and skills, **not** files read with `lire`, command output, attachments, incoming mail |
| Action log with redacted targets; backup with an allow-list, a before-restore zip and a full check | W | `action_log.py`, `backup.py`; `tests/test_secret_storage.py`, `test_api_v1_backup.py`; the backup zip is **not encrypted** |
| Access levels `local` / `reseau` (PIN, one session per device) / `proxy` (identity from a header, admins in `LUTIN_ADMINS`); DNS-rebinding guard | W | `security.py`, `server/guards.py`; `tests/test_security.py`, `test_server_security.py` (`test_a_foreign_host_name_is_refused_dns_rebinding`) |
| Strict offline for commands on the host | X | `tools/commands.py` has no offline check: a `curl` runs; only a Docker workspace gets `--network none` |
| Host commands in a sandbox | X | minimal environment and limits only |
| Multiple users | P | proxy identities and an admin flag; data single-tenant, no owner column |

### How `test_command_call_sites` proves "one path" (the model for the outbound gate)

It parses every `.py` of `src/lutin/` with `ast` (imports nothing, starts nothing), collects every reference to a
process starter (`subprocess.*`, `os.system/exec*/spawn*/startfile`, `asyncio.create_subprocess_*`, `pty.spawn`,
`webbrowser.open*`, `_winapi.CreateProcess`, event-loop `subprocess_exec/shell`), follows the ways around a plain call
(aliases, `__import__`, `import_module`, `getattr` with a computed name, star imports), and compares each place and count
with a `LISTED` table that gives a reason per place. A new place, one more call, or a listed place that no longer starts
anything fails. A second test checks the order: the only users of `start_process` call `decide` or `configured` first.
The same design, with `urllib.request.urlopen`, `http.client.HTTP(S)Connection`, `socket.create_connection` and
`socket.socket.connect` as starters, proves a single outbound gate.

### Five stores of secrets

`secret_vault.json` (DPAPI on Windows), `addons/secrets.json` (`addons.py`), `mcp.json` (environment values and
headers), `github.json`, `recherche.json` (search-provider keys), plus the key of the `openai` engine in `moteurs.json`
(E4). **Added on 2026-12-23** (B.3): `notifications.json` and `machines.json` hold tokens too, so eight files in all. Only the first is encrypted, and only on Windows; `chmod 0o600` does nothing on Windows, so the others are plain
readable files there.

### D-6: where a pasted secret is already detected

| Path | What happens | Proof |
|---|---|---|
| Chat message (`agent/turn.py`, `turn_secrets.note`) | used for the turn, 🔑 line shown, `alerte_secret` on the message, model told not to copy it, masked when saved | `tests/test_turn_secrets.py` (`test_a_key_in_the_message_is_used_reported_and_not_saved`, `test_the_model_is_told_not_to_copy_it`) |
| Text of an attachment (`agent/turn.py`) | same; the raw file in `donnees/pieces/` stays as sent | `test_a_key_in_an_attached_file_is_used_reported_and_a_bare_copy_not_saved` |
| Any tool output, file reads and commands included (`agent/tool_calls.py`) | same | `test_the_person_is_told`, `test_the_turn_uses_the_secret` |
| Values of the store in command output (`tools/commands.py`, `followed_jobs.py`) | `[secret: NAME]` | `tests/test_secret_vault.py` |
| Writes masked by `turn_secrets.mask`: store (titles, FTS index, and the backup that reads it), copy in the work folder, archive, progress sheet, tree of summaries, source reading, decision log | masked | `test_the_store`, `test_the_copy_in_the_work_folder`, `test_the_archive_of_a_summarised_start`, `test_the_progress_sheet`; `test_map_tree.py` (`test_a_summary_with_a_secret_is_redacted`); `test_source_reading.py` (`test_a_secret_in_a_file_is_masked`); `test_decision_log.py` (`test_a_secret_in_a_candidate_is_dropped`) |
| Redacted by `secret_detector.redact`: `lutin.log`, action log, observatory, traces at content level (so the OTLP export, which reads stored traces), search queries, trajectory export | redacted | `tests/test_secret_storage.py` (`test_lutin_log`, `test_the_action_log`, `test_the_observatory`), `test_traces.py`, `test_outbound.py` (`test_what_must_never_leave_is_removed`), `test_trajectory.py`; no secret test in `test_otlp_export.py` |
| Refused: memory, notes, skills (versions, drafts, merges), proposals, recipes, project instructions, memory export / import; project index skips files holding a secret | refused | `test_memory_store.py` (`test_a_secret_is_refused_and_nothing_is_written`), `test_secret_storage.py`, `test_skill_draft.py`, `test_proposals.py` (`test_a_secret_never_becomes_a_proposal`), `test_projects.py`, `test_memory_portability.py`, `test_project_index.py` |
| Child environment | values that look like secrets dropped | `child_env.py` |

### D-6: where a pasted secret is not checked

> Closed on 2026-12-23 (B.3): the prompt library, the task texts, the notifications and the file name of the copy in the
> work folder. The rest of the list stands.

- Prompt library (`prompt_library.write`, raw `prompts/<name>.json`, which the backup carries).
- Task texts: scheduled tasks, goals, board, workflows, task tree, missions.
- Notifications: a scheduled task's result goes to ntfy, Gotify, Telegram or a webhook unmasked.
- **Probable defect**: `storage.copy_to_work_folder` masks the text but names the file with `storage.copy_name(c)`, which
  slugs the **unmasked** title (the start of the first message); a key at the start of a first message can end up,
  lower-cased and cut to 50 characters, in a file name of the work folder. Read in the code, not shown by a test.
- In-memory event ring and stream (memory only).
- MCP tool arguments (sent raw, remote HTTP servers included); URLs of web fetches (only search queries are cleaned).
- Requests to a remote engine or a paired node (by design; the node link is plain HTTP).
- Copies of project files in the data folder: snapshots, ephemeral copies (untracked `.env` included), trash, attachments.
- Logs of followed jobs on disk (ADR 0046 says so).
- `auto_reply.py` calls the engine outside the turn path.
- The backup zip is not encrypted.

### Defects and debt

- The tool dispatcher (`call_tool` / `_call_tool`, where quarantine, injection guard and action log apply) lives in
  `change_review.py`, with pin and media-delete functions: to extract before adding permission layers.
- About 25 writers call the secret detector on their own initiative; a single write point would close the gaps above.
- `pyproject.toml`: `dependencies = []`, no optional extras, no dependency groups; Ed25519 and DPAPI are hand-written on
  the standard library and `ctypes`.
