# ADR 0034 — Integrations: MCP servers under a measured trial, outside the runtime

Status: **proposed**, decided in principle by the maintainer on 2026-11-24 (V2 plan, D-4); trial rules added 2026-11-25 after review of the
actual add-ons.

## Context

1.0 has **six** add-ons in the runtime, shipped in `src/lutin/addons_livres/` ("livrés", not books): X, Courriel (e-mail), Telegram, ComfyUI,
VoiceStudio (voice) and ACE-Step (music). The shared add-on framework (`addons.py`) and the six modules total about 2,900 lines. Each add-on has
its own network code, settings and secrets, and its own release cycle tied to Lutin's.

The add-ons are not alike:

- **ComfyUI** owns a lifecycle: it frees the language model's graphics memory, starts ComfyUI, and stops it again after each image when the
  setting `fermer_apres` is on (default). This is what lets a modest machine run both. An MCP server does not do this by itself.
- **Telegram, Courriel, X** carry rules of their own: who may write (owner, other people ignored or drafted), drafts before sending, nothing sent
  without a click, simulated runs in scheduled tasks.
- **ACE-Step** and **VoiceStudio** are thin clients: they start nothing, the user runs the service. VoiceStudio also has a rule on voice cloning
  (the owner's authorisation).

MCP has become the common way to add tools (Goose, Claude, OpenHands, Open WebUI). Public MCP servers already exist for each of the six services
(search of 2026-11-25, not tested). Lutin already has an MCP client that denies servers by default, checks them and puts their tools in the tool
table, and a catalogue of nine servers pinned to exact versions. C-07 rejected plug-ins that change the runtime and kept « extensions add tools
through the tool table ».

## Decision

1. **The six integrations are kept in 1.x as they are.** Nothing leaves the runtime until the trial below decides it.
2. **Trial: two paths for the same service, side by side.** For ComfyUI and ACE-Step (the first two, lowest risk: no account, local): the
   existing add-on, and a local MCP server started by Lutin on demand. A setting chooses the path per service. The model sees one tool per
   action, whichever path runs, so the comparison measures the path and not how the model picks tools.
3. **Same rules on both paths.** Every generation asks for approval as a file change does. The command-safety decision (ADR 0033) applies to
   each server's start command. Secrets come from Lutin's one store (C-27). Strict offline mode refuses a server that needs the network.
4. **Same lifecycle on both paths.** A fair comparison needs the MCP path to get the same memory handling: Lutin frees the graphics memory,
   starts the service and stops it after use, as the add-on does. Without it the MCP path loses on memory by construction, and the trial measures
   nothing useful.
5. **Criteria, fixed before the trial starts** (thresholds written in this file first, then the trial runs):
   - success: share of requests that complete, on a fixed set of tasks (QUALITY-001);
   - memory: peak RAM and graphics memory, on a modest machine and on a larger one;
   - time: delay to the first result, service start included;
   - approvals: requests for approval that were missing or unnecessary;
   - maintenance: lines of code to keep, and breakages after upstream updates;
   - security: result of the security suite on both paths.
6. **Decision and end of trial.** At the end, one path is kept per service and the other is removed. The trial has a fixed end date, so two
   paths never run for long.
7. **Telegram, Courriel and X do not enter the trial** until their rules have a place on the MCP side (approval per action, owner-only write,
   drafts). Until then they stay in the runtime.
8. A third-party MCP server, once installed, keeps the 1.0 review (identity, declared tools, trust) and the invisible-character check
   (SECURITY-009). Each server is pinned to an exact version, as in the catalogue.

## Consequences

- During the trial, two paths are maintained for two services. The cost is known and capped by the end date.
- If the MCP path wins, the runtime shrinks and an integration can be fixed without a Lutin release. The same servers then work in other MCP
  clients.
- If the add-on wins, the trial still gives a measured reason to keep it, and the MCP route is dropped for that service.
- Starting an integration costs a process; it is started on first use and stopped when idle.

## Way back

Each add-on stays until its trial is decided. Removing an add-on is only done after its replacement passes the same tests.

## Alternatives

- Keep all six add-ons in the runtime (1.0): every integration grows the attack surface of the core and ties its fixes to Lutin's releases.
- Move all six to MCP at once, without a trial: decided against, because the lifecycle and the rules would be lost without any measure.
- A plug-in API of Lutin's own: what C-07 rejected.
- An MCP server with lifecycle hooks supplied by Lutin: a possible later design, not chosen for V2.0 until the trial shows it is needed.
