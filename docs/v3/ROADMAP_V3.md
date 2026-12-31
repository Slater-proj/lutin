# Lutin 3.0 — roadmap

> **Design page.** Phase 0 written on 2026-12-19, reworked on 2026-12-22 after the maintainer's answers, on `lutin/v3.0`
> (base `23aaa17a`, release 2.2.0). It orders the work of [ARCHITECTURE_V3.md](ARCHITECTURE_V3.md) and
> [MIGRATION_V3.md](MIGRATION_V3.md) from the facts of [AUDIT_V2.md](AUDIT_V2.md) and the findings of
> [RESEARCH.md](RESEARCH.md). Dates are not promised: a workstream ends when its exit criteria are true, with proof.

## 1. Rules for every step

- A screen that is redone keeps its browser tests, rewritten with it, never removed or loosened. **Every 2.2 feature is
  kept**; the inventory of AUDIT_V2.md §E1–E17 is the checklist.
- Everything that sends model text out of the process goes through the outbound gate as soon as it exists.
- Every agent or router feature is measured on a small local model (7–8 B) before it is called finished, or is shipped
  "cloud only" and says so.
- `ruff`, the full suite and the CI (Linux and Windows, Python 3.12 and 3.14) are green at every stable point; what ran
  and on which commit is written down, and what did not run (installers, real hardware) is said.
- Fluidity is tested, not hoped for: frame budgets in browser tests (§4 workstream C).
- A new dependency enters only through the policy of ADR 0053, in its own commit, with its ADR line.
- Nothing is published before 3.0.0rc (D-14); 2.x gets serious fixes only, on a maintenance branch, carried into 3.0
  (D-13). Nothing is merged into `main`.
- No real key in a test, a fixture or a committed log (D-21): fake servers only. Measures from the maintainer's machines
  stay local (D-19).
- **Stops for the maintainer**: the choice between the three mock-ups, and every data migration (run on a copy first).
  Every other decision is taken, written in an ADR or in §2, and reported.

## 2. Decisions recorded

### 2.1 Answers of 2026-12-19 (audit questions)

| # | Question | Answer |
|---|---|---|
| 1 | Rollback of the secrets migration (S-1) | **Rewrite at once**: each value goes into the store, checked, and the file keeps only the name; an encrypted backup first; a return to 2.2 asks the person to type the keys again |
| 2 | Remote engines configured in 2.2 (the generic engine on a cloud URL) | **Cloud from 3.0 on**: they answer again once the project allows the cloud and a budget is set |
| 3 | "Local" for the gate | **A paired machine is local; any other address of the local network must be allowed by the project**, like the cloud |
| 4 | Strict offline mode and host commands | **Blocked by the command decision**: known network programs refused, an unknown program asked; said to be not watertight |
| 5 | Defects found in 2.2 | **The secret in a file name in a 2.2.1**; the other three in 3.0 |
| 6 | Claude Code with a Pro / Max plan | **API key only**: `claude -p --bare` with the Anthropic key from the store |
| 7 | OpenAPI and WebSocket | **OpenAPI yes** (generated from the route table). WebSocket: not needed by any planned feature; the ASGI move (2.2 #2) makes it possible later without a new decision on the server |
| 8 | Unified search index (M-11) | **In 3.0**: memory and project files first. Built as a cache beside the database (2026-12-24, MIGRATION_V3.md): one ranking over the existing indexes, no data update |
| 9 | Map prototypes | **cosmos.gl and Sigma.js** on the same data; Cytoscape.js left out |

### 2.2 Answers of 2026-12-22 (scope, architecture, engines, cloud)

| # | Question | Answer |
|---|---|---|
| 1 | Scope of 3.0 | **Everything in 3.0**: foundations, intelligence, the new interface and the engine work; one rc at the end |
| 2 | Server | **Starlette + uvicorn**, migrated route by route behind an adapter; the rights table becomes a middleware (ADR 0054) |
| 3 | Python dependencies | **Minimal core**: `cryptography`, `pypdf`, `numpy` (+ `starlette`, `uvicorn` from answer 2); everything else as optional modules (ADR 0053) |
| 4 | Front-end dependencies | **Broad modernisation**: GPU graph library, Motion, Lucide, TanStack Virtual, micromark, Shiki, KaTeX, bits-ui (ADR 0058) |
| 5 | Python versions | **Two versions only: 3.12 minimum and the latest the dependencies support (3.14; 3.15 too young)**; 3.10 and 3.11 dropped (ADR 0055) |
| 6 | Mock-ups | **Three clickable mock-ups** (Atelier, Cockpit, Mission Control) in `docs/v3/mockups/`, dark and light; the maintainer chooses, then the screens are coded one by one |
| 7 | Desktop | **PWA in 3.0**; a thin Tauri 2 shell studied, not built |
| 8 | Autonomy | **Large**: steps chained; stops only for the mock-up choice and for data migrations; nothing in `main`, nothing published |
| 9 | Engines for very large models | **All of them**: llama.cpp is the main engine and does the placement; Colibri, Strata and Basalt / Basalt-Ada as optional engines marked "one maintainer" (Basalt also "own format") (ADR 0060) |
| 10 | A model predicted very slow | **Blocked under 2 tokens/s by default**, with smaller quant, shorter context or another model proposed first, and an "I understand, try anyway" button |
| 11 | Uncensored models | **A trust setting per model**, like command permissions: *not trusted* (default for a model marked uncensored: every tool call, command and file write asks, deny list on) or *trusted* (the usual rules) (ADR 0059) |
| 12 | Model licences in the catalogue | **All, with the licence shown**; a badge and a one-line summary for non-standard licences; Apache / MIT models put forward |
| 13 | "Always allow this cloud" | **Per project and per provider**; attached files and detected secrets always ask again; revocable in one click |
| 14 | Private data in a cloud send | **Pseudonymise and restore**: `[PERSON_1]`, `[EMAIL_1]`… sent, real values put back locally; each replacement visible and reversible; secrets always blocked |
| 15 | Who writes the cloud brief | **The local model, editable** in the preview; a fixed template when no local model runs |
| 16 | Default cloud budget | **No send without a budget**: the first key asks for a monthly budget (10 € proposed), alert at 80 %, stop at 100 %; per-task limits possible (revises ADR 0050: a month budget is enough, a day budget is optional) |
| 17 | Free memory kept for the rest of the PC | **A question at first launch** ("while the AI runs you also use: nothing / office / games or video") giving the RAM, VRAM and disk reserve; sliders afterwards |
| 18 | Real-trial machines | the maintainer's reference machine, a machine with no GPU, a modest machine with a 4 GB GPU and an integrated GPU |
| 19 | Where the plan lives | **`docs/v3/` only** (public, English, no personal information) |

### 2.3 The interface chosen (2026-12-23, after the three mock-ups)

| # | Point | Decision |
|---|---|---|
| 1 | Shell | **A — Atelier** (the spatial canvas) is the shell of 3.0: "a clean effect and a real wow". The timeline of Mission Control becomes a lens; the Inspector tabs and the **filters** of Cockpit are taken into Atelier |
| 2 | Model choice | The **model screen of Atelier** ("three reservoirs", estimates) is kept and must be **as beautiful for every model**: classic models that fit entirely in VRAM (a 27B dense model on a 24 GB card) as much as huge models spread over VRAM, RAM and SSD. Lutin detects the machine, proposes models, and lets the person **search and browse suggestions of every kind, sorted by category** as in 2.2 (chat, code, vision, reasoning, small, embeddings…), with the speed and fit estimates on every card |
| 3 | Project map | Atelier's visual with Cockpit's filtering, a **list mode**, and a **right-click menu** on every element: a file shows its information, links, path and size and can be opened or deleted; a conversation the same; a decision can be **revoked or edited**. Every element shows **the text behind it** (what the AI retrieves). The links between elements are logical and typed, so **models use the map to find their way** without carrying a large context. The map is a real working tool, interactive and easy |
| 4 | Conversations | Every 2.2 conversation and project option is reintegrated cleanly: allow commands, web search, tools, agents, the model and its settings, attachments, memory, the options of the current conversation… nothing lost, all easier to reach |
| 5 | Every feature | All of Lutin is kept and modernised in the new theme, easier to find one's way: a real UI/UX work over every screen, not only the scenario of the mock-ups |
| 6 | Logo | The **lutin** stays (the app's name and its character): the logo may be modernised, never replaced |
| 7 | Composer (review of Atelier v2) | The controls under the prompt are kept but must not take the whole width: a compact row of essential controls, the rest grouped; each control readable and explained |
| 8 | Vocabulary | The AI world's usual words are kept, even in French: **Skills, Connecteurs, MCP, Agents, Prompts, Instructions, Outils** |
| 9 | Scope and ownership | Every screen says what it acts on: a selected project's header above what belongs to it, global things apart. **Carte** = the visual view of one project's elements and links; **Mémoire** = what Lutin remembers, with a scope "Moi (tous les projets) / Projet"; both cross-linked. On the map, the chat panel is closed by default and opens on demand |
| 10 | Plain menus | Clear, explicit menus for a person who is not an expert: plain labels, a one-line explanation under each section, jargon only with a tooltip, the same name everywhere |
| 11 | Models shown | The real catalogue of 2.2 plus the new 3.0 models (Qwen4-35B-A3B first where it fits); the VRAM / RAM / SSD visual and the simple install flow are kept as they are |
| 12 | Quantisation | **Always offered**: every model shows its available quantisations (Q4, Q5, Q6, Q8, UD / IQ variants) with size, quality hint and fit on this machine; Lutin preselects the best that fits and says why |
| 13 | Everything 2.2 does | Every store, catalogue, library and option of 2.2 (skills store, MCP catalogue, extensions, recipes, prompt library, engines…) keeps a visible, well-named place, reviewed with a critical eye |
| 14 | Quality bar | Clean, simple, a wow effect everywhere, easy to use; models run at the top of their capacity with every modern tool they can use |
| 15 | Pace | The maintainer no longer reviews further mock-ups: Atelier v2 as corrected is the reference, and the code starts |

## 3. Phase 0 — audit and design (done)

- 2026-12-19: [AUDIT_V2.md](AUDIT_V2.md), [ARCHITECTURE_V3.md](ARCHITECTURE_V3.md), [MIGRATION_V3.md](MIGRATION_V3.md),
  ADRs 0047 to 0052, the D-5 reading, the D-6 list, the measure of the 2.2 map.
- 2026-12-22: [RESEARCH.md](RESEARCH.md), this reworked page, ADRs 0053 to 0060, the answers of §2.2.

## 4. 3.0 — workstreams

The workstreams run in this order where they depend on each other; B, D and E can advance in parallel with C once A is
chosen.

### A. Mock-ups and design system (first)

| Step | Content | Exit proof |
|---|---|---|
| A.1 | **Done** (20fab684, choice of §2.3: Atelier). Three clickable HTML mock-ups in `docs/v3/mockups/` (no build, no network, dark and light): **Atelier**, **Cockpit**, **Mission Control** (RESEARCH §3), each showing the same scenario — first launch, the model-fit assistant ("three reservoirs"), a chat that escalates to the cloud with the consent card and the preview drawer, an agent run writing files, the project map, the outbound log, settings | opened in a browser; animations honour `prefers-reduced-motion`; **the maintainer's choice** |
| A.1b | **Atelier v2**: the mock-up redone with §2.3 — the model screen for every kind of model with search and categories, the map's right-click menus, filters, list mode and text behind each element, every conversation and project option of 2.2, every 2.2 area placed in the shell, the modernised lutin logo | the maintainer's review |
| A.2 | **Built** (2026-12-23: `styles/tokens.css`, `styles/fonts.css`, `Icon.svelte`, `#/gallery`; Motion waits for a first real need, ADR 0058). Design tokens (colours, type, spacing, motion durations and easings), Inter / Geist self-hosted, icon set (Lucide plus Lutin's own), dark and light; motion rules (transform and opacity only) | token file and a gallery page; axe-core clean on the gallery |

### B. Foundations

| Step | Content | Exit proof |
|---|---|---|
| B.1 | **Python 3.12 minimum** (ADR 0055): `requires-python`, CI matrix 3.12 + 3.14, Docker on 3.14, installers, docs | CI green on both |
| B.2 | **Built** (2026-12-23, `tools/dependency_policy.py`). **Dependency policy** (ADR 0053): lock files with hashes, cooldown, SBOM, pip-audit / npm audit in CI, `.pth` check, installer wheelhouse | CI job; the installer built with the wheelhouse |
| B.3 | **Encrypted store of secrets** (D-6, D-17): `cryptography` AES-GCM, key from DPAPI / Keychain / Secret Service or a master password; S-1 migration of the five stores and the engine key; the write check of audit §E14 (prompt library, task texts, notifications, file names). **Built** (2026-12-23, ADR 0061): `sealed_store`, `secret_files`, `secret_migration`, `lutin secrets`, Settings › Safety; eight files, not six. The keychain of macOS and the Secret Service are tested with a fake program only. **Waits for the maintainer**: S-1 on a copy of real data | tests per system on the CI; S-1 tests on 2.2 data; **stop: migration run on a copy by the maintainer** |
| B.4 | **Outbound gate** (ADR 0048): one locality function; every model-text path behind it; the generic `openai` engine treated as remote; answer stamp (M-9); outbound log (JSONL, hash of the payload). **Built** (2026-12-23): `gate`, `locality`, `outbound_policy`, `outbound_log`, the Log screen and the permissions of a project. The consent card, the budgets and the `hybrid` mode come with D | an AST test proves no other path reaches a provider; strict-local scenario: nothing leaves |
| B.5 | **ASGI server** (ADR 0054): Starlette + uvicorn behind an adapter; the rights table as a middleware; routes moved by groups with the contract test unchanged; one SSE event stream for the interface (AG-UI vocabulary); OpenAPI generated from the table; cancel detection | `tests/fixtures/api_v1_routes.json` unchanged except the moved handler names; the full suite green after each group; a cancelled generation stops within 1 s (test) |

### C. Interface (after the mock-up choice)

| Step | Content | Exit proof |
|---|---|---|
| C.1 | **Shell built** (2026-12-23, `lib/areas.ts`, `Rail`, `TopBar`, `ApprovalTray`); with the service worker, the manifest in both languages and the sign-in page (`standalone_pages.py`); left: panels (C.4). **Shell and navigation** (ADR 0052) in the chosen concept: rail, command bar, trust strip, one approval queue, PWA service worker, bilingual manifest | browser tests of each migrated screen; axe-core clean in both themes |
| C.2 | **Chat**: **long chats built** (2026-12-24, `Thread.svelte`: the end is drawn, what is older comes as one goes up; measured on 2,000 messages with the processor slowed four times: no frame over 50 ms while an answer is written); **comparison of two models built** (2026-12-24, `agent/second_answer.py`, `SecondAnswer.svelte`: the same request answered by another local model, without tools). Streaming grouped per frame, tool calls as chips, citations. **Code coloured by Shiki, formulas drawn by KaTeX** (2026-12-25, ADR 0058), both fetched on demand; Lutin's own Markdown reader stays | browser tests; 2,000 streamed messages make no frame > 50 ms (CDP trace, CPU throttled) |
| C.3 | **First part built** (2026-12-23: decisions drawn from what 2.2 stores, typed links, a menu on every element, filters, a sorted list, the text behind each); 2026-12-24: the changed files are nodes, `map_files.py`, read from what each conversation keeps to put its files back, so M-10 needs no table; the whole map fits its frame. Measured at the most the server gives (200 conversations, 266 files, 100 decisions): shown in 0.3 s, pan and zoom p95 16.8 ms, so SVG stays and WebGL2 is not needed. **Project map** (D-22): paginated level-of-detail route on stored rows; file and decision nodes (M-10); WebGL2 drawing with the prototype that wins (cosmos.gl or Sigma.js); layout in a Worker; accessible list beside it | first display < 1 s and pan / zoom p95 < 16.7 ms at 5,000 nodes (browser test); the maintainer's "it shines" |
| C.4 | **Built** (2026-12-24, `ComparePanel.svelte`, `Splitter.svelte`, `page_layout.py`): each changed file kept, put back or compared side by side; the width of the panels dragged or set with the arrows and kept by the server for each device. No separate dashboard: the welcome of the chat and the approval queue do it (ADR 0052, update of 2026-12-23). **Files and diffs** (Keep / Revert / Compare), panels with a layout stored by the server | browser tests |
| C.5 | **Built** (2026-12-24): the timeline is the first part of the Log (`timeline.py`, `Timeline.svelte`): answers, agents, automations, changes and sends in lanes over 1 h to 7 days, or as a list, read from the records that exist, nothing stored for it; the canvas is the map (C.3). Not built: a replay with a playhead, to fork from the timeline (a conversation is forked from its messages). **Lenses**: the timeline (Mission Control) and the canvas (Atelier) over the same event and graph model, whichever concept is the shell | browser tests |
| C.6 | **Model-fit assistant screens** (workstream E.3) and the **Outbound** screen (D.6) The model-fit screens are built with E.3. | browser tests |
| C.7 | **Projects built** (2026-12-23: a page per project, skills and connectors chosen project by project), **list of conversations built** (grouped by date, a menu each, one project or all), **composer built** (mode, tools and model in the box of the message), **memory, machines, extensions and settings sorted** (what rules the memory, the machine or the skills is set where it is; a note is for the person or for one project; the addresses of 2.2 still lead there), **agents and automations** (what runs, then what can be started; recipes and notifications are in Automations). **Six recipes ready to use** (2026-12-24, `ready_recipes.py`). Every 2.2 screen not listed above moved into the new shell with its tests (settings, automations, machines, extensions, recipes, models, measures, memory, projects, sharing) | the 2.2 browser tests, ported, green |
| C.9 | **Built** (2026-12-25, ADR 0062, `creations.py`, `creation_passage.py`, `CreationPanel.svelte`). **Creation area** beside the chat: documents, pages in a closed frame, diagrams and code, with versions; one passage changed at a time; a library; in the backup | `test_creations.py`, `test_web_app_creations.py`; tried with real models on a 4 GB card (docs/VALIDATION.md, 2026-12-25): a page made by a 7B model of experts and by an 8B one, a passage changed by the 8B one |
| C.10 | **Built** (2026-12-25, ADR 0063, `research.py`, `research_steps.py`, `ResearchCard.svelte`). **Deep research**: a plan to agree on, pages read and kept as exact passages, a report written part by part, each claim checked; saved after each step | `test_research.py`, `test_web_app_research.py`; tried with real models on a 4 GB card (docs/VALIDATION.md, 2026-12-25) |
| C.11 | **Built** (2026-12-25, `prepare.py`, `Prepare.svelte`). **The first launch in one button**: the plan with its sizes, one yes, the engine, the model and the settings done by the server; the automatic choice of a model offered there and in the menu of the models, never over a model picked by hand | `test_api_v1_prepare.py`, `test_web_app_first_launch.py`. A real installation from an empty machine: to be tried |

### D. Hybrid intelligence (local and cloud)

| Step | Content | Exit proof |
|---|---|---|
| D.1 | **Built** (2026-12-23), the trial with a real key left to the maintainer. **Cloud adapters** (ADR 0047, D-4): Anthropic, OpenAI, OpenRouter, Gemini, Mistral behind the gate, keys from the store, capabilities declared; a machine without GPU works fully in the cloud by explicit choice (D-20) | a fake server per adapter; a real trial with one key by the maintainer |
| D.2 | **First part built** (2026-12-23, `online_advice`): after the local answer, one line offers to redo it online, by preset; « Redo online » under any answer; the filing of requests measured on 48 frozen ones (precision 0.94, recall 0.77). The score measured here decides before the size of the model (2026-12-24). The local model can reread its hard answers (`self_check`, off by default; `granite4:tiny-h` finds 75 % of the errors, `qwen3:8b` all of them, `tools/measure_self_check.py`), and a long document is read here so that only exact passages leave (`long_reading`). Four places for answers, a switch for one message and « Redo online » under every answer (2026-12-25, `answer_place`). **Built.** **Router** (ADR 0049, ADR 0057): hard rules, then local classification, then the local model's measured score per class on this machine, then the speed; presets Economy / Balanced / Quality; AutoMix self-check and "Redo in the cloud"; Minions pattern for long documents | routing precision on a frozen request set, measured; scenario 1 with a fake provider |
| D.3 | **Built** (2026-12-23), « always » being per project and not per provider. **Consent card and preview drawer** (ADR 0057): inline card, "always allow <provider> for this project", files and secrets ask again | browser tests |
| D.4 | **Built** (2026-12-23), names of people not recognised. **Privacy filter**: secrets blocked (gitleaks rules in Python), personal data pseudonymised and restored, map never written to disk | unit tests on a frozen corpus; a round-trip test |
| D.5 | **Built** (2026-12-23, `agent/brief.py`), the answer kept as it came. **Brief**: written by the local model from Goal / Context / Constraints / Expected output, editable; stable prefix for caching; answer merged back | tests with a fake local and cloud model |
| D.6 | **Built** (2026-12-23), with a limit per task since 2026-12-24. **Money budgets** (ADR 0050): no send without a month budget; 80 % alert; stop at 100 %; per-task limits; costs from a price table | a budget reached blocks for real (test) |
| D.7 | **Built** (2026-12-23): the other side is offered after a failure, in one line. **Fallback**: another model proposed, never a cloud model in strict mode, always told | tests |

### E. Engines and models — "big models on modest machines"

| Step | Content | Exit proof |
|---|---|---|
| E.1 | **Full GGUF reader** (**built 2026-12-23**: `lutin.gguf_model`, checked against the headers of seven published models, to the byte): tensor names and sizes, expert counts, shared experts, KV keys (heads, key/value length, full-attention interval, sliding window), engram / lazy tables, MTP head, mmproj; byte classes dense / routed experts / lazy / vision / draft | unit tests on synthetic GGUF headers for dense, MoE, hybrid-attention and engram models |
| E.2 | **Machine probe** (**built 2026-12-23**: `lutin.machine_probe`; the sysmem fallback is not read: its setting is in the driver's own base, behind an interface NVIDIA does not document for this use, so Lutin says that the card may overflow in silence and keeps a margin; the trial on the three machines is left): free and total VRAM per GPU (iGPU flagged), free and total RAM, RAM speed and channels, commit limit, disk free space, disk type (NVMe / SATA / HDD) and a 5-second direct-read measure, PCIe link, the NVIDIA sysmem-fallback setting; the **reserve** from the first-launch question (§2.2 #17) | unit tests on recorded probe outputs; a real trial on the three machines of §2.2 #18 |
| E.3 | **Placement planner and model-fit assistant** (ADR 0056): place dense + KV in VRAM (context reduced to a floor first), hot experts by expert cache, experts in RAM within the reserve, overflow and lazy tables on the SSD; speed range from the bandwidth formula; **blockers listed before any download** ("not enough disk: need 38 GB, 21 free"; "RAM short by 6 GB: experts would stream from an HDD"); fixes proposed (smaller quant, shorter context, free space); < 2 tok/s blocked with "try anyway" (§2.2 #10); confirmed by `llama-fit-params` when llama.cpp is installed; the "three reservoirs" visual **Built** (2026-12-23): every list asks the planner and shows a bar and a speed; the plan of a model opens beside the list with its precisions (one advised, with the reason), the three reservoirs, the dial, the length of the conversation, the notes with their ways out, and an exact check that reads the header of the remote file. What the PC keeps is one question (nothing else, office, games) with three sliders behind it. Left: the comparison with `llama-fit-params`. | planner tests on a table of machines × models; the preview matches `llama-fit-params` within 10 % on the trial machines |
| E.4 | **Launch flags from the plan** (llama.cpp): `--fit` with the real context and reserve as `--fit-target`, `--moe-cache-fit`, `--lazy-mode` when an engram exists, mmap kept (no `--no-mmap` above RAM), KV type from context and VRAM, `--spec-type draft-mtp` when the GGUF has an MTP head **and** the measure shows a gain, `--cache-reuse` and one prompt cache so Lutin's side calls never evict the conversation, `-b/-ub` from the measure **Started**: `--fit` with `--fit-target` and `--fit-ctx`, `--moe-cache-fit` (NVIDIA), `--lazy-mode` and the mapped file follow the plan, model by model in the router too; a refused start is tried again the 2.2 way, and a setting turns it off. The launch keeps the conversation length that is set, even when the plan would shorten it. "Optimise (5 min)" (`llamacpp_sweep`, 2026-12-24) tries `-ub` 1024 and 2048 and `--spec-type draft-mtp` (only for a file with an MTP head) on the server really started, proposes what gains at least 5 % and loses less than 2 % elsewhere, applies on a click, for that model alone, and leaves the option out when a later server refuses it. Not built on purpose: `--cache-reuse` (it moves cached tokens to new positions; its effect on the answers is not measured here). Left: KV type from the context, a trial on real machines. | tests on the command line built; a real trial |
| E.5 | **Partly built** (2026-12-23): a measure keeps what the planner had predicted and corrects the predictions of the other models of that engine (`measured_speed`), « Mesurer sa vitesse ici » on the plan of an installed model, the router avoids a model measured under 3 tokens/s; a measure also times the reading of texts never read before (about 500 and 3,000 tokens, the longer one only when it takes less than a minute), shown as the wait before the first word (2026-12-24); **left**: the hit rate of the expert cache (no engine gives it through its API), a trial on real machines. Built since (2026-12-24): the least RAM and VRAM left free during a measure (`memory_peak`), shown on the plan, and the 5-minute sweep (E.4). **Install benchmark and per-machine score**: cold and warm runs (pp512, pp4096, tg128, TTFT), expert-cache hit rate, VRAM / RAM peaks; stored per model and machine; feeds the planner's calibration, the router (D.2) and the context; "Optimise (5 min)" runs the tuning sweep | tests with a fake server; real trials |
| E.6 | **Catalogue v8**: several quants per model, licence and badge, MoE / engram / MTP flags, Qwen4-35B-A3B, Mistral Small 4, Mistral 5 Nano and the other models of RESEARCH §1.5; "uncensored" flag. **Built**: models published in several files (`-00001-of-0000N`) are listed, downloaded and removed as one, with their image projector; the catalogue gives the files of Hugging Face with their real layers, experts and tables (`tools/catalogue_facts.py`), and the placement planner chooses the model and its precision | catalogue tests; signatures |
| E.7 | **Built** (2026-12-24, `optional_engines.py`), tried with a fake Basalt and a fake converter only: what the card allows (RTX 50 for Basalt, RTX 40 for Basalt-Ada), Basalt started and stopped by Lutin on this machine only, a GGUF converted into a separate file once its room was shown, Strata found at its address. The person installs them: Basalt needs `uv` and the CUDA 13 libraries, Basalt-Ada has no archive to download. Colibri was there (2.x). **Left**: one real trial per engine on an RTX 40 or 50 card; their own plan command beside Lutin's. **Optional engines** (ADR 0060): Colibri, Strata, Basalt / Basalt-Ada behind the OpenAI-compatible adapter, each marked "one maintainer"; an own-format engine converts into a separate file and keeps the GGUF, space shown first | a fake engine per adapter; trials where the hardware allows |
| E.8 | **Built** (2026-12-23). **Ollama**: stop treating a VRAM shortfall as critical; leave `num_gpu` unset so fit places experts; context saved from setup | tests |
| E.9 | **Watchers**: sysmem fallback detected and guided; commit charge watched; re-tuning offered when the GPU, driver or engine version changes; pinned known-good engine builds. **Built**: a measure keeps the card, its driver and the version of the engine, a change of one asks for another measure, and an update that made a model clearly slower is named with the version to go back to (llama.cpp already had a pinned version, the Health page the commit charge); the overflow of the card into the memory is told apart from what the engine put there itself, with the NVIDIA setting for its exact program. Left: seen on a real overflow; the driver of AMD and Intel cards | tests on recorded data |
| E.10 | **Built** (2026-12-24, `model_limits`): « How far it follows » on the plan of an installed model hides three codes in longer and longer texts; the conversation is kept to the last length held (`effective_window`), and the measure can be ignored. Eight problems with one right answer, with and without thinking, say whether thinking pays: advice, never switched alone. The instructions and the tools of a request are held under 5,400 tokens by a test (550 and 4,100 today). Helpers of an agent are capped (F.1). **Agent settings from measures** (the Reddit lessons): compaction at the measured useful context, not the maximum; reasoning effort from a measure; a small system prompt for local models; sub-agents capped | tests; tried with one real model up to 15,666 tokens (docs/VALIDATION.md, 2026-12-25) |
| E.11 | **Per-model trust** (ADR 0059): trusted / not trusted, default not trusted for uncensored models. **Built** on 2026-12-23 (`model_trust.py`, the model's card) | `test_model_trust`, `test_agent_turn`, `test_mcp` |

### F. Agents and memory

| Step | Content | Exit proof |
|---|---|---|
| F.1 | **Built** (2026-12-24), not measured, so off by default and experimental: agent profiles, 1 to 4 agents at once as far as the machine holds them (`team_room`), bounded helpers, pause / resume / review per agent, the plan edited before approval, the graph and the figures of each agent. The loops are merged into one clock (`scheduler`, 2026-12-24). **Left**: the real runs of the gate (`tests/eval/team_gate.py`, eight frozen tasks), the maintainer's, on H1 and H2. **Supervisor** (ADR 0051, D-9): the gate harness of ADR 0028 first; profiles, bounded sub-agents, parallel workers, pause / resume / cancel / validate, dependency graph, resume after restart; the eight loops merged into one scheduler; editable plan before running | scenario 2 (sample repository, local and cloud); scenario 10 (hard stop simulated) |
| F.2 | **Partly built** (2026-12-24, `project_meaning`): the files of a project are found by words and by meaning, merged, when the meaning search is on; `rappeler` gives each passage the mark to cite it by (`file:path:12-40`, `conv:id`), shown as a chip that opens on the lines. Built on the tables that exist, no migration. The documents and the past conversations too (`recall_meaning`), in the background; the recall that nobody asked for keeps its rule of two common words, the meaning only orders it, the measure below keeps that rule. Each passage and note says its tier (`provenance`: the person, a file, an exchange, a model), from the role that wrote it, and `rappeler` says which one wins. What the recall cut is kept from one start to the next (`recall_cache`, M-11). Measured (`tools/measure_recall.py --meaning`): with no word in common, words find 0 %, the meaning 50 %, both 33 %; on rephrased questions 96, 92 and 96 %. **Memory**: one chunk index (M-11) for memory and project files, words and vectors fused (numpy), citations everywhere; provenance tiers | scenario 3 with a recall measure |
| F.3 | **Built** (2026-12-24, `external_agents.py`), tried with fake programs only: Aider, Claude Code (API key only) and Codex as the program of an agent profile, in the agent's own copy, never picked by a model, with an amount per run reserved on the budget, the files that usually hold keys taken out, one line per run in the journal of what left. OpenHands is left out: its command line is no longer maintained by its makers (their documentation, read on 2026-12-24). **Left**: one real trial per program, the maintainer's. **External coding agents** (D-5): Aider, OpenHands, Claude Code (API key only) and Codex through their official CLI, in an isolated copy, changes reviewed | a fake CLI in tests; a real trial per agent by the maintainer |
| F.4 | **Built** (2026-12-23). **Rewind and fork** of a run, aligned between conversation and files | tests |

### G. Data, packaging, release

| Step | Content | Exit proof |
|---|---|---|
| G.1 | **Ready to be tried** (2026-12-24, `tools/try_migration.py`): no migration of the database is left to do, S-1 passes on data written by 2.2.0, there and back. **Migrations** M-8 to M-11 and S-1 (MIGRATION_V3.md) with backup and diagnosis | **stop**: a real copy of 2.2 data migrated and read back without loss, rollback tried, by the maintainer |
| G.2 | **Installers**: Windows (embedded Python 3.12 + hashed wheelhouse), Linux, Docker; SBOM attached | CI builds; an install trial on Windows |
| G.3 | **Built** (2026-12-24, `tools/captures.py`). **Docs**: README, guides FR/EN, screenshots of the new interface | doc tests |
| G.4 | **3.0.0rc**: the full suite, the CI, the trials of §2.2 #18 | the maintainer's decision to publish |

**3.0 exit = 3.0.0rc** (first publication of 3.0, D-14), then the maintainer's trials, then the decision to publish.

## 5. 2.2.1

The secret in a file name (`storage.copy_name` slugs the unmasked title): a failing test first, the fix on a maintenance
branch from `main`, carried into 3.0; publication only with the maintainer's agreement.

## 6. After 3.0

The order proposed since, and what 4.0 would be: [ROADMAP_V4](../v4/ROADMAP_V4.md).

| Version | Content | Exit |
|---|---|---|
| 3.1 | Advanced RAG (OCR, tables, pages), document connectors, visual workflow studio, development studio (editor, terminal, LSP, Git); verified skills; personal benchmark from the project's documents; recipe inbox; remote idle jobs on paired machines; Tauri shell if the study says so | scenarios 5 and 6 |
| 3.2 | Computer control: browser, then Windows UI Automation, then vision; off by default (D-10); signed run receipts | scenario 4 by real trials on Windows |
| 3.3 | Multimedia studio, video by VRAM, tasks routed to another machine over an encrypted link, multi-user on the owner fields of D-8; NPU engines (Foundry Local, Lemonade) | scenarios 7 and 8 by real trials |
| 3.4 | Extension permission manifests, a signed catalogue (D-11), advanced MCP, Python SDK, guides | a third-party extension does nothing it did not declare (test) |

## 7. Ideas kept from the research, by version

| Idea | Source | When |
|---|---|---|
| Provenance tiers and bi-temporal facts | Graphiti / Zep | 3.0 (F.2) |
| Rewind and fork aligned between conversation and files | Cline, OpenHands | 3.0 (F.4) |
| Explainable local / cloud router | RouteLLM, Minions, AutoMix | 3.0 (D.2) |
| AG-UI event vocabulary | AG-UI 1.0 | 3.0 (B.5) |
| Relevant tools only; staged skill index | AnythingLLM, Hermes Agent | 3.0 (F.1) |
| Sub-agent invariants (inherit approvals, no nested spawning, caps) | Goose | 3.0 (F.1) |
| Grammar-constrained tool calls on llama.cpp, still validated by Lutin | llguidance | 3.0 (E.4) |
| Untrusted-data labels in approvals | CaMeL | 3.0 labels, 3.1 policy |
| Sleep-time consolidation that writes proposals with evidence | Letta | 3.1 |
| Connector manifests with a permission diff | MCPB | 3.4 |
| Signed run receipts | research 2026 | 3.2 |
