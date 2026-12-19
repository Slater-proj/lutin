# Lutin 3.0 — roadmap

> **Design page, phase 0.** Written on 2026-12-19 on `lutin/v3.0` (base `23aaa17a`, release 2.2.0). It orders the work
> of [ARCHITECTURE_V3.md](ARCHITECTURE_V3.md) and [MIGRATION_V3.md](MIGRATION_V3.md) from the facts of
> [AUDIT_V2.md](AUDIT_V2.md). Dates are not promised: a phase ends when its exit criteria are true, with proof.

## 1. Rules for every phase

- A screen that is redone keeps its browser tests, rewritten with it, never removed or loosened.
- Everything that sends model text out of the process goes through the outbound gate as soon as it exists (phase 1).
- Every agent or router feature is measured on a small local model (7–8 B) before it is called finished, or is shipped
  "cloud only" and says so.
- `ruff`, the full suite and the CI (Linux and Windows) are green at every stable point; what ran and on which commit is
  written down, and what did not run (Linux, Docker, installers, real hardware) is said.
- Nothing is published before 3.0.0rc (D-14); 2.x gets serious fixes only, on a maintenance branch, carried into 3.0
  (D-13).
- No real key in a test, a fixture or a committed log (D-21): fake servers only.

## 2. Phase 0 — audit and design (this branch, no code)

- Done on 2026-12-19: [AUDIT_V2.md](AUDIT_V2.md), [ARCHITECTURE_V3.md](ARCHITECTURE_V3.md),
  [MIGRATION_V3.md](MIGRATION_V3.md), this page, ADRs 0047 to 0052 (proposed), the D-5 reading, the D-6 list, the
  measure of the 2.2 map.
- **Exit**: the four documents accepted by the maintainer; the proposed ADRs settled one by one. The questions of §5
  were answered on 2026-12-19.

## 3. Phase 1 — foundations (3.0)

Order (D-17): the gate and the store first, the mock-ups in parallel, then the interface screen by screen.

| Step | Content | Exit proof |
|---|---|---|
| 1.0 | **Encrypted store of secrets** (D-6): ADR for `cryptography` (first runtime exception; `CLAUDE.md` updated by the maintainer), AES-GCM, key from DPAPI / Keychain / Secret Service or a master password; S-1 migration of the five stores and the engine key; one write check closing the gaps of audit §E14 (prompt library, task texts, notifications, file names) | tests per system on the CI; S-1 tests on 2.2 data; the probable file-name leak shown by a test, then fixed |
| 1.1 | **Outbound gate** (ADR 0048): one locality function; the ~20 model-text paths moved behind it; the generic `openai` engine treated as what it is (a remote provider); answer stamp (M-9); `outbound` events | an AST test in the manner of `test_command_call_sites.py` proves no other path reaches a provider; scenario 9 (local strict: nothing leaves) proved by test |
| 1.2 | **Mock-ups** (D-18), clickable HTML, dark and light: navigation, Dashboard, Assistant, the project map, agent supervision; for the map, a prototype with Sigma.js and one with cosmos.gl on the same data, measured (§5, answer 9) | the maintainer's validation of each mock-up |
| 1.3 | **Design system and navigation** (ADR 0052): area registry, accent colours, icons, panels, PWA service worker, bilingual manifest, parity test for messages | browser tests of each migrated screen; axe-core clean in both themes |
| 1.4 | **Dashboard** from data that exists (health, engines, tasks, missions, recent projects) | browser test |
| 1.5 | **Project map** (D-22): paginated, level-of-detail route reading stored rows; file and decision nodes (M-10); GPU drawing with the chosen library; layout in a worker served by Lutin; accessible list beside it | first display < 1 s and pan / zoom at 60 fps on the reference large project (thousands of files), measured by a browser test; no long task during computation; the maintainer's "it shines" on their machine |
| 1.6 | **Assistant**: side-by-side comparison of two models, choice of tools and agents per conversation, citations kept | browser tests |
| 1.7 | **Panels**: conversation, files, preview, results; layout stored by the server | browser tests |
| 1.8 | **API**: new routes declare their right; OpenAPI generated from the route table (§5, answer 7) | contract test updated with each route |
| 1.9 | **Migrations** M-8 to M-10 with backup and diagnosis | a real copy of 2.2 data migrated and read back without loss, rollback tried, by the maintainer |

**Phase 1 exit**: the full suite and the CI green; every migrated screen's browser tests green; axe-core clean; scenario 9
proved; the map criteria met; the maintainer's real trial of the new interface.

## 4. Phase 2 — intelligence (3.0)

| Step | Content | Exit proof |
|---|---|---|
| 2.1 | **Cloud adapters** (ADR 0047, D-4): Anthropic, OpenAI, OpenRouter, Gemini, Mistral, behind the gate, keys from the store; capabilities declared per adapter, never assumed; a machine without a local model works entirely in the cloud by explicit choice (D-20) | a fake server per adapter; a real trial with at least one key by the maintainer |
| 2.2 | **Router** (ADR 0049): explicit rules first (policy, capabilities, VRAM, context), then measured speed; every answer says provider and model; the person can force | scenario 1 with a fake provider; routing precision on a frozen set of requests, measured |
| 2.3 | **Money budgets** (ADR 0050, D-15): price table, counters, day and month budgets that block, alert at 80 %, limits per agent and provider, history | a budget reached blocks for real (test) |
| 2.4 | **Fallback**: another model proposed, never a cloud model in strict mode, always told | tests |
| 2.5 | **Supervisor** (ADR 0051, D-9): the gate harness of ADR 0028 built first; profiles, bounded sub-agents, parallel workers, pause / resume / cancel / validate, dependency graph, resume after restart; the eight loops merged step by step into one scheduler | scenario 2 (real trial on a sample repository, local and cloud model); scenario 10 (hard stop simulated); the gate passed on a small local model, or shipped "cloud only" and said |
| 2.6 | **Memory**: one chunk index (M-11) for memory and project files with fused words and vectors; citations to the source everywhere; agent memory types; re-ranking only after a recall measure | scenario 3 on a frozen data set with a recall measure |
| 2.7 | **Local model profiles** on the router; one big model at a time when the machine requires it | tests on simulated hardware |
| 2.8 | **External coding agents** (D-5): Aider, OpenHands, Claude Code (API key only, §5 answer 6) and Codex through their official CLI, in an isolated copy, changes reviewed; terms read again before building | a fake CLI in tests; a real trial per agent by the maintainer |

**Phase 2 exit = 3.0.0rc** (first publication of 3.0, D-14), then the maintainer's trials, then the decision to publish.

## 5. Questions raised by the audit, and the maintainer's answers

Asked as multiple-choice questions and answered by the maintainer on 2026-12-19. The proposed ADRs still wait for their
own decision.

| # | Question | Answer |
|---|---|---|
| 1 | Rollback of the secrets migration (S-1) | **Rewrite at once**: each value goes into the store, checked, and the file keeps only the name; an encrypted backup first; a return to 2.2 asks the person to type the keys again |
| 2 | Remote engines configured in 2.2 (the generic engine on a cloud URL) | **Cloud from 3.0 on**: they answer again once the project allows the cloud and a day and a month budget are set |
| 3 | "Local" for the gate | **A paired machine is local; any other address of the local network must be allowed by the project**, like the cloud |
| 4 | Strict offline mode and host commands | **Blocked by the command decision**: in strict mode, known network programs (curl, wget, git fetch / push, pip, npm…) are refused and an unknown program is asked; no firewall; said to be not watertight |
| 5 | Defects found in 2.2 | **The secret in a file name in a 2.2.1** (shown by a test, fixed on a maintenance branch, carried into 3.0); the other three in 3.0 |
| 6 | Claude Code with a Pro / Max plan | **API key only**: Lutin starts `claude -p --bare` with the Anthropic key from the store, never the plan's sign-in |
| 7 | OpenAPI and WebSocket | **OpenAPI yes** (generated from the route table, kept by a test), **WebSocket no**: C-03 is reversed for OpenAPI only |
| 8 | Unified search index (M-11) | **In 3.0, phase 2**: memory and project files first |
| 9 | Map prototypes | **Sigma.js and cosmos.gl**, on the same data, in the mock-up step; Cytoscape.js left out |

## 5b. New directions from the maintainer (2026-12-19, afternoon) — plan to be reworked

The maintainer widened the 3.0 brief before any code. These directions **reopen** parts of this plan; the plan is not
final until they are studied and the questions below answered. Where they conflict with an earlier decision, the
direction below wins once confirmed.

1. **Dependencies (revises D-2)**: allowed when they bring real value (the encrypted store is the example); the app must
   be "of its time". Each dependency must be well maintained and not fragile (no one-person project), preferably backed
   by a foundation or a recognised organisation. → a dependency policy: backing, active maintainers, a release in the
   last 12 months, a licence allow-list, wheels for Windows on Python 3.10–3.14, pinned with hashes, an SBOM, bundled in
   the Windows installer (which today ships an embedded Python and Lutin's wheel only).
2. **Automatic local / cloud mix after a prompt**: heavy work (architecture, large reasoning, large code) proposed to a
   strong cloud model (e.g. Claude Sonnet or Opus), small requests on this machine, according to the local model and
   **its measured score on this machine**. A fluid inline proposal before any cloud send; a checkbox "always allow
   provider X" (scope to decide); an exact log of what was sent; no private data unless the person accepts; the cloud
   model gets a precise, packaged brief so it does not lose the topic. Extends ADRs 0048 and 0049.
3. **Engines at their best — the heart of the application**: use the current innovations: models spread over VRAM, RAM
   and SSD fluidly (MoE experts on the CPU, SSD streaming, tensor overrides, automatic fit), KV-cache techniques,
   speculative decoding, quantisation choice, automatic optimum settings, several models on one machine, a per-machine
   score of each model; validated, robust, simple for a beginner ("Lutin opens this world to newcomers"), with options
   for experts. Audit whether Lutin does all it should for models, memory, permissions, tools, engines, model sizes,
   proposals, analysis and tests.
   - **Case to study and generalise**: a large model run on a modest PC with Hermes Agent,
     <https://www.reddit.com/r/hermesagent/s/m8DFfzxgEh> (text given by the maintainer). What it shows:
     - *Setup*: a 35B mixture-of-experts model with 3B active parameters (Qwen4-35B-A3B, an uncensored variant), quantised
       UD-IQ4_XS, on a 12 GB RTX 40 card, a six-core CPU and 32 GB of DDR4, Windows 11; about 9.6 GiB of weights in VRAM
       and 8.9 GiB in RAM; 256K context; 120–170 tokens/s on short prompts, about 95 at 250K; first read of 100K tokens
       in 17.7 s, next turn in 0.8 s.
     - *Engine*: Basalt-Ada (an RTX 40 fork of Basalt), after trying Colibri and Strata; it needs its own model format
       (+34 GB on disk, format already changed once, a few tensors rounded); a speculative "drafter" (DFlash 2) for
       writing speed.
     - *What makes it work*: an MoE split (experts in RAM, the rest in VRAM); a 4-bit KV cache (`nvfp4`) to hold 256K on
       12 GB; a **conversation cache** so the agent's small side requests to the same model do not throw away the long
       context (each would otherwise force a full re-read); `release-vram-commit` because Windows ran out of commit
       charge; a RAM reserve kept free for the rest of the PC; compaction at about half the context (130K of 256K),
       because finding facts at 250K is not working well there; reasoning effort low by default (high was 55 % slower
       with no gain on the task); a small starting prompt (5–6K tokens, 4 skills); a hand-off prompt written after the
       second compaction; sub-agents capped at 50 steps.
     - *Safety lesson*: the uncensored model obeyed orders hidden in e-mails, pages and files; a model judging commands
       approved a force push and a disk-wide delete; manual approvals and a deny list were needed.
     - **What Lutin must generalise** (to study and measure in the engine research): detect MoE models from the GGUF
       header and place experts in RAM and the rest in VRAM automatically; choose the KV-cache type from the target
       context and the free VRAM; keep one prefix / conversation cache so Lutin's own side calls (titles, summaries,
       scribe, router) never evict the main conversation; watch the Windows commit charge and keep a RAM reserve;
       enable a draft model when one exists and the measure shows a gain; set compaction from the measured useful
       context, not the maximum; default reasoning effort from a measure; keep the system prompt small for local models;
       mark uncensored / abliterated models in the catalogue with a warning and force manual approval for them (Lutin's
       command decision is already code, never a model's judgement: keep it so). Prefer engines that load GGUF as is;
       an engine with its own format is admitted only for a measured gain, keeps the original file, and is optional.
       Lutin 2.2 already knows Colibri (`colibri.py`) and reaches Strata through the generic engine: start from there.
   - **New Mistral models**: which are open, licences, sizes, engine support (llama.cpp, Ollama, vLLM); add them to the
     catalogue, and to the cloud adapter (D-4 already has Mistral).
4. **Visual first**: 3.0's central element is the interface, with animation and guaranteed fluidity; an easy live view of
   a project or conversation (data map, generated files, control of the conversation and agents); more beautiful and
   simpler than direct competitors; carte blanche to rethink the interface and to propose **several interface concepts**,
   keeping every feature. Extends ADR 0052, D-18 and D-22.
5. **Architecture open again**: any choice that limits the above may be challenged (server, PWA vs a desktop shell, page
   framework, storage); new architectures or technologies may be proposed.

### Research done

Similar projects and experimental ideas (web, 2026-12-19; dates from secondary sources to verify):

| # | Idea | Source | When |
|---|---|---|---|
| 1 | Provenance tiers (user > validated > agent inference > outside document) and bi-temporal facts (invalidated, never deleted) | memory surveys 2026, Graphiti / Zep | 3.0 memory |
| 2 | Rewind and fork aligned between conversation and workspace; "last state where the checks passed" restorable in one click | Cline, Claude Code, OpenHands | 3.0 agents |
| 3 | Deterministic local / cloud router that explains each decision | RouteLLM, PRISM | 3.0 routing |
| 4 | Sleep-time consolidation that only writes proposals with evidence | Letta | 3.0 memory |
| 5 | Inject only the relevant tools; staged skill index | AnythingLLM, Open WebUI, Hermes Agent | 3.0 agents |
| 6 | AG-UI event vocabulary between server and interface (typed SSE events, state deltas, pauses for input) | AG-UI 1.0 | 3.0 interface |
| 7 | Connector manifests and a permission diff on every update | MCPB manifest | 3.0 foundations |
| 8 | Sub-agent invariants: inherit approvals, no nested spawning, caps, resume | Goose | 3.0 agents |
| 9 | Grammar-constrained tool calls on llama.cpp (still validated on Lutin's side) | XGrammar-2, llguidance | 3.0 foundations |
| 10 | Untrusted-data labels in approval rules ("CaMeL-lite") | CaMeL | 3.0 labels, 3.1 policy |
| 11 | Verified skills, promoted only from missions that passed the project's checks | Hermes Agent, Voyager | 3.1 |
| 12 | Personal benchmark from the project's documents + side-by-side votes, feeding the router | YourBench, Msty | 3.1 |
| 13 | Hardened recipe format with permission diff; an inbox for tasks waiting for input | Goose recipes, MCP elicitation | 3.1 |
| 14 | Remote missions and idle jobs on paired machines | LM Studio LM Link | 3.1 |
| 15 | Signed run receipts (hash-chained events, Ed25519) | research 2026 | 3.2 |

Later: OS-level Windows sandbox for agents, NPU engines (Foundry Local, Lemonade), splitting one model across machines
(llama.cpp RPC has no authentication), personal LoRA through Unsloth (export a dataset, do not embed), screen memory
(add-on only), A2A.

### Research still to do (interrupted on 2026-12-19 by the usage limit)

- Engines and tiered memory: llama.cpp offload flags and auto-fit, ik_llama.cpp, KTransformers, PowerInfer, SSD
  streaming, vLLM / SGLang offload, Ollama's engine, LM Studio, ExLlamaV3, KV techniques, speculative decoding,
  quantisation formats, auto-tuners, beginner UX of LM Studio / Jan / Msty / Lemonade / Foundry Local; maintainer health.
- Lutin's own engine code against that state of the art (flags set, fit estimate, MoE awareness, benches feeding the
  router).
- Local / cloud mixing in products and research (Apple PCC, Minions, RouteLLM, FrugalGPT, PAPILLON), redaction
  (Presidio, GLiNER), handoff briefs, prompt caching, outbound logs.
- Interface: competitors' UI patterns, knowledge and agent-run visualisations, animation technology (View Transitions,
  WebGPU, Motion, GSAP licence), Svelte design-system libraries and icon sets, three interface concepts.
- Dependencies and architecture: Python and JavaScript candidates with backing and bus factor; http.server vs ASGI; PWA
  vs Tauri 2 vs Electron; packaging.
- The Hermes Agent case and the new Mistral models.

### Questions to ask once the research is done

Where to record the plan (only `docs/v3/`, or also the maintainer's private framing folder); the dependency policy
thresholds; the scope of "always allow provider X" (per project, global, per data class); what counts as private data by
default; whether several interface concepts are mocked up to choose from before code; PWA or a desktop shell; ASGI or
the standard server; which engines are first-class in 3.0; the reference modest PC for the large-model case; whether the
3.0 scope (phases 0 to 2) still holds with the visual and engine work added.

## 6. After 3.0

| Version | Content | Exit |
|---|---|---|
| 3.1 | Advanced RAG (OCR, tables, pages), document connectors, visual workflow studio with an executor (study n8n and Dify, integrate before copying), development studio (editor, terminal, LSP, Git) | scenarios 5 and 6 |
| 3.2 | Computer control: browser first, then Windows UI Automation, then vision; off by default, allowed applications, confirmations, emergency stop, simulation, before / after captures (D-10) | scenario 4 by real trials on Windows; a prompt injection in a page read triggers no unconfirmed action (test) |
| 3.3 | Multimedia studio (gathering ComfyUI, ACE-Step, VoiceStudio, Blender), video by VRAM, tasks routed to another machine over an encrypted link, multi-user on the owner fields of D-8 | scenarios 7 and 8 by real trials |
| 3.4 | Extension permission manifests, a signed catalogue published with Lutin (D-11), advanced MCP, Python SDK, guides | a third-party extension does nothing it did not declare (test) |
