# ADR 0034 — Integrations: MCP servers under a measured trial, outside the runtime

Status: **accepted** by the maintainer on 2026-12-18: the trial, its thresholds and its end date (2027-03-31) as written; he runs
`tools/integration_trial.py` on his machines. Decided in principle on 2026-11-24 (V2 plan, D-4); trial rules added 2026-11-25 after review of
the actual add-ons.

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

## Trial plan (written 2026-12-05, before any trial code)

**What runs on each path.** Lutin keeps, on both paths, what is a rule and not a service: the checks of the model's
arguments, the request for approval, the choice of the ComfyUI model and workflow, the lifecycle (free the graphics
memory, start ComfyUI, stop it after the job when `fermer_apres` is on) and the writing of the result into the
conversation. The path is the part that talks to the service: on the add-on path Lutin's own HTTP code; on the MCP
path a local MCP server (stdio) that Lutin starts on first use and stops when idle. The two servers are files of
Lutin's (`src/lutin/mcp_servers/`), written with the standard library only and started with `python -I`, so they import
nothing from Lutin and work in another MCP client. A public server can replace one later behind the same setting; none
is taken for the trial because none was tested (point 8 would apply to it). A setting `chemin` in each add-on chooses
the path (`addon` by default).

**Fixed task set.** Ten requests per service, written in `tests/fixtures/integration_trial.json` before the first run:
for ComfyUI eight images (two sizes, a seed given and not given, the model of the settings) and two failures the path
must report (a workflow with a node that does not exist, a job past a one-second delay); for ACE-Step six instrumental
pieces and two songs (10 s to 60 s, three formats) and two failures (the service stopped, a task past a one-second
wait). `tools/integration_trial.py` plays the set once per path, the add-on path first, on the same machine, with the
service already running; it chooses the path in its own process and never changes the saved setting.

**What is recorded.** Each generation on either path writes one line in `donnees/integration_trial.jsonl`: service,
path, ok or the error, seconds to the result (service start included), approvals asked, and on the MCP path the peak
memory of the server process. Graphics memory is read from the engine's report before and after (`nvidia-smi` when
present; otherwise « non mesuré »).

**Thresholds.** The MCP path is kept for a service only if all six hold on the task set; otherwise the add-on is kept.

| Criterion | Threshold for the MCP path |
|---|---|
| Success | at least as many of the ten requests complete as on the add-on path, and the two expected failures are reported as failures (not as a success, not as a hang) |
| Memory | peak RAM of the server process at most 80 MB; peak graphics memory at most 3 % above the add-on path (same lifecycle, so the same model in memory) |
| Time | median seconds to the result at most the add-on's plus 2 s on the first request (process start) and plus 0.5 s on the others |
| Approvals | no request without approval, no request asked twice: exactly one approval per generation, as on the add-on path |
| Maintenance | lines to keep (server plus Lutin's glue) at most those of the add-on's service code; no breakage after an upstream update during the trial that the add-on path did not also have |
| Security | the same security tests pass on both paths (approval refused, address other than 127.0.0.1 refused, file from an unexpected path refused, key absent from every message, strict offline mode) |

**Machines.** A modest machine (8 GB of graphics memory or less, or no graphics card for ACE-Step) and a larger one.
A measure not taken on one of them is written « non mesuré », never estimated.

**End date: 2027-03-31.** On that date the maintainer reads the records against the thresholds and one path per
service is removed in the next release. Without records from both machines, the add-on path stays and the MCP path is
removed: the trial does not run on.

## Implementation

- **ACE-Step (2026-12-05).** `mcp_servers/acestep.py` (tools `health` and `compose`), `integration_trial.py` (path, server start through `mcp.Connection`, records, summary), the setting `chemin` of the add-on, and `tools/integration_trial.py`. Every case of `tests/test_acestep.py` runs on both paths. The trial has not run on a real ACE-Step yet: « non mesuré ».
- **ComfyUI (2026-12-05).** `mcp_servers/comfyui.py` (tools `health`, `run_workflow`, `interrupt`); the add-on keeps the model choice, the workflow, the approval and the lifecycle, and only the submission and the wait go through the server. Every case of `tests/test_comfyui.py` runs on both paths. Not run on a real ComfyUI: « non mesuré ».
- **How to run the trial.** With the service running and the add-on set up: `python tools/integration_trial.py acestep` (or `comfyui`), once on each machine. The script never changes the saved setting; the records stay in `integration_trial.jsonl` for the reading at the end date.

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
