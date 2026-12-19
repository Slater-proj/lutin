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
- **Exit**: the four documents accepted by the maintainer; the proposed ADRs settled one by one; the questions of §5
  answered.

## 3. Phase 1 — foundations (3.0)

Order (D-17): the gate and the store first, the mock-ups in parallel, then the interface screen by screen.

| Step | Content | Exit proof |
|---|---|---|
| 1.0 | **Encrypted store of secrets** (D-6): ADR for `cryptography` (first runtime exception; `CLAUDE.md` updated by the maintainer), AES-GCM, key from DPAPI / Keychain / Secret Service or a master password; S-1 migration of the five stores and the engine key; one write check closing the gaps of audit §E14 (prompt library, task texts, notifications, file names) | tests per system on the CI; S-1 tests on 2.2 data; the probable file-name leak shown by a test, then fixed |
| 1.1 | **Outbound gate** (ADR 0048): one locality function; the ~20 model-text paths moved behind it; the generic `openai` engine treated as what it is (a remote provider); answer stamp (M-9); `outbound` events | an AST test in the manner of `test_command_call_sites.py` proves no other path reaches a provider; scenario 9 (local strict: nothing leaves) proved by test |
| 1.2 | **Mock-ups** (D-18), clickable HTML, dark and light: navigation, Dashboard, Assistant, the project map, agent supervision; for the map, a prototype of each library kept in [AUDIT_V2.md](AUDIT_V2.md) §5 on the same data, measured | the maintainer's validation of each mock-up |
| 1.3 | **Design system and navigation** (ADR 0052): area registry, accent colours, icons, panels, PWA service worker, bilingual manifest, parity test for messages | browser tests of each migrated screen; axe-core clean in both themes |
| 1.4 | **Dashboard** from data that exists (health, engines, tasks, missions, recent projects) | browser test |
| 1.5 | **Project map** (D-22): paginated, level-of-detail route reading stored rows; file and decision nodes (M-10); GPU drawing with the chosen library; layout in a worker served by Lutin; accessible list beside it | first display < 1 s and pan / zoom at 60 fps on the reference large project (thousands of files), measured by a browser test; no long task during computation; the maintainer's "it shines" on their machine |
| 1.6 | **Assistant**: side-by-side comparison of two models, choice of tools and agents per conversation, citations kept | browser tests |
| 1.7 | **Panels**: conversation, files, preview, results; layout stored by the server | browser tests |
| 1.8 | **API**: new routes declare their right; OpenAPI generated from the route table if the maintainer reverses C-03 (§5) | contract test updated with each route |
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
| 2.8 | **External coding agents** (D-5): Aider, OpenHands, Claude Code and Codex through their official CLI, in an isolated copy, changes reviewed; terms read again before building | a fake CLI in tests; a real trial per agent by the maintainer |

**Phase 2 exit = 3.0.0rc** (first publication of 3.0, D-14), then the maintainer's trials, then the decision to publish.

## 5. Questions for the maintainer

Raised by the audit; none is settled here.

1. **Rollback of the secrets migration (S-1)**: keep the plain 2.2 files, renamed, until the person confirms, or rewrite
   them at once (2.2 then cannot read the secrets back)?
2. **Remote engines configured in 2.2** (the generic `openai` engine pointing at a cloud API with a key): after the
   upgrade, treat them as cloud providers (the project must allow the cloud and a budget must be set before they answer
   again), or keep them working as before with a warning?
3. **"Local" for the gate**: is a machine of the local network (a llama-server on another computer, a paired machine)
   local, like this machine, or a destination that the project must allow, like the cloud?
4. **Strict offline mode and host commands**: 2.2's strict mode does not stop a command such as `curl` run on the host.
   Block network commands in strict mode (by the command decision, without a firewall), or keep it as a documented limit?
5. **Defects found in 2.2** (broken "›" in the palette; a probable secret in a file name of the work folder; a
   paired-machine request that falls back to the local engine silently; four "local" rules that disagree): fix the
   secret one in a 2.2.1 (D-13, serious fixes), or everything in 3.0 only?
6. **Claude Code with a Pro / Max plan** (unclear terms, [AUDIT_V2.md](AUDIT_V2.md) §4): API key only, an explicit
   opt-in marked provisional, or ask Anthropic in writing first?
7. **OpenAPI and WebSocket**: the 3.0 phase plan asks for OpenAPI generated from the route table, which reverses C-03; confirm
   the reversal for OpenAPI, and keep WebSocket rejected?
8. **Unified search index (M-11)**: in 3.0 (phase 2, needed for citations everywhere) or in 3.1 with the advanced RAG?
9. **Map prototypes**: which libraries to prototype in the mock-up step — Sigma.js and cosmos.gl, or all three?

## 6. After 3.0

| Version | Content | Exit |
|---|---|---|
| 3.1 | Advanced RAG (OCR, tables, pages), document connectors, visual workflow studio with an executor (study n8n and Dify, integrate before copying), development studio (editor, terminal, LSP, Git) | scenarios 5 and 6 |
| 3.2 | Computer control: browser first, then Windows UI Automation, then vision; off by default, allowed applications, confirmations, emergency stop, simulation, before / after captures (D-10) | scenario 4 by real trials on Windows; a prompt injection in a page read triggers no unconfirmed action (test) |
| 3.3 | Multimedia studio (gathering ComfyUI, ACE-Step, VoiceStudio, Blender), video by VRAM, tasks routed to another machine over an encrypted link, multi-user on the owner fields of D-8 | scenarios 7 and 8 by real trials |
| 3.4 | Extension permission manifests, a signed catalogue published with Lutin (D-11), advanced MCP, Python SDK, guides | a third-party extension does nothing it did not declare (test) |
