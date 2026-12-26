# Architecture decision records

One file per structuring decision of the modernization: what was chosen, what was not, and how to go back. An ADR is not edited once accepted; a later
decision supersedes it with a new file and a line in the old one. The earlier decisions of the project stay in [DECISIONS.md](../DECISIONS.md).

These records are technical documentation, written in English only (ADR 0001). The plan they belong to is in [../modernization/PLAN.md](../modernization/PLAN.md).

| # | Decision | Status |
|---|---|---|
| [0001](0001-english-and-clean-break-at-1.0.md) | English is the language of the code; a clean compatibility break at 1.0 | Accepted |
| [0002](0002-frontend-svelte-typescript-vite.md) | New interface in Svelte 5 + TypeScript + Vite, shipped prebuilt | Accepted |
| [0003](0003-scope-freeze-and-support-tiers.md) | Feature freeze during the migration; support tiers | Accepted |
| [0004](0004-release-cadence.md) | Pre-releases during the migration instead of a release per merge | Accepted |
| [0005](0005-development-dependencies.md) | Development-only dependencies allowed; none at run time | Accepted |
| [0006](0006-approval-free-commands.md) | Approval-free commands run without a shell, one validator per program | Accepted, implemented |
| [0007](0007-model-facing-language.md) | Language of tool names and system prompts: measure before switching | Accepted |
| [0008](0008-outbound-web-guard.md) | Outbound web requests: pinned address, redirections checked hop by hop | Accepted, implemented |
| [0009](0009-approval-rules.md) | Approval rules for commands: deny > ask > allow, a hardline list | Accepted |
| [0010](0010-tool-table.md) | One table says what each tool does | Accepted |
| [0011](0011-diagrams-in-an-isolated-frame.md) | Diagrams are drawn in an isolated frame; formulas by the browser | Accepted, implemented |
| [0012](0012-a-turn-says-where-it-is.md) | A turn says where it is; the loop is made of parts; an engine says what the loop may ask of it | Accepted, implemented |
| [0013](0013-a-request-has-a-prefix-that-stays-and-a-tail-that-changes.md) | A request has a prefix that stays and a tail that changes | Accepted, implemented |
| [0014](0014-one-application-context.md) | One application context holds what the modules kept for themselves | Accepted, stages 1 to 5 implemented (stage 5: a first group of test files runs in one process) |
| [0015](0015-one-entry-runs-a-turn.md) | One entry runs a turn, whoever asks for it | Accepted, implemented |
| [0016](0016-paired-machines-in-v1-and-the-new-interface.md) | Paired machines in `/api/v1` and in the new interface | Accepted, implemented (seven stages) |
| [0017](0017-conversations-in-sqlite.md) | Conversations in SQLite, settings in JSON | Accepted, implemented |
| [0018](0018-keeping-the-thread-on-a-small-window.md) | Keeping the thread of a long conversation on a small window | Accepted, decisions 1 to 10 implemented |
| [0019](0019-one-memory-for-long-conversations.md) | One memory for long conversations: the progress sheet, kept out of the way | Accepted |
| [0020](0020-every-engine-the-same-way.md) | Every engine is installed, chosen and fed with models the same way | Accepted, implemented (stages 1 to 4) |
| [0021](0021-memory-checked-at-load-engine-by-engine.md) | Memory is checked when a model loads, engine by engine | Accepted, stages 1 to 6 and the loading state implemented |
| [0022](0022-the-old-page-goes-at-1.0.md) | The old page and its routes are removed at 1.0; the machine protocol stays | Accepted, implemented |
| [0023](0023-durable-memory-in-the-sqlite-store.md) | Durable memory lives in the SQLite store, with a version for every change | Accepted (V2) |
| [0024](0024-learning-through-proposals.md) | Lutin learns through proposals that the user validates | Accepted (V2) |
| [0025](0025-one-task-model.md) | One task model for missions, goals, scheduled runs, cards and background jobs | Accepted (V2) |
| [0026](0026-workspaces-local-ephemeral-docker-optional.md) | Workspaces: local by default, ephemeral when needed, Docker optional | Accepted (V2); snapshot before a mission in 2.2 |
| [0027](0027-events-and-traces-in-one-local-format.md) | Events and traces: one local format, a sequence to catch up, nothing recorded by default | Accepted (V2) |
| [0028](0028-team-mode.md) | Team mode: a planner that never edits, workers in ephemeral workspaces, the project's checks as judge | Proposed (V2); implemented behind the switch `mode_equipe`, off by default, released since 2.1, experimental; the maintainer answered its open questions on 2026-12-18; the gate is not measured |
| [0029](0029-projects-are-the-unit-of-work.md) | Projects are the unit of work | Accepted (V2); export and import of a project in 2.2 |
| [0030](0030-a-turn-can-be-undone.md) | A turn can be undone | Accepted (V2) |
| [0031](0031-engines-in-two-tiers.md) | Engines in two tiers: managed and connected | Withdrawn on 2026-11-24, kept for the record |
| [0032](0032-a-visible-plan-approved-before-long-work.md) | A visible plan, approved before long work | Accepted (V2) |
| [0033](0033-one-command-safety-decision.md) | One command-safety decision for every path | Accepted (V2) |
| [0034](0034-integrations-are-mcp-servers.md) | Integrations: MCP servers under a measured trial, outside the runtime | Accepted (V2); trial ends 2027-03-31 |
| [0035](0035-an-openai-compatible-endpoint-off-by-default.md) | An OpenAI-compatible endpoint, off by default | Accepted (V2) |
| [0036](0036-a-project-map-of-derived-tables.md) | A project map of derived tables, indexed in the background | Accepted (2.2) |
| [0037](0037-secrets-used-in-a-turn-never-stored.md) | A secret seen in a turn is used, never stored, and reported | Accepted (2.2) |
| [0038](0038-a-tree-of-summaries-written-at-rest.md) | A tree of summaries of a project, written while Lutin rests | Accepted (2.2) |
| [0039](0039-reading-a-source-and-asking-about-sources.md) | Reading a source again, asking about sources, and the index line | Accepted (2.2) |
| [0040](0040-decisions-drawn-from-conversations-through-proposals.md) | Decisions drawn from conversations, through proposals | Accepted (2.2) |
| [0041](0041-measuring-the-project-map.md) | Measuring the project map before it is on by default | Accepted (2.2) |
| [0042](0042-images-in-the-openai-endpoint.md) | Images in the OpenAI-compatible endpoint | Accepted (2.2) |
| [0043](0043-a-batch-mode-for-scripts.md) | A batch mode for scripts | Accepted (2.2) |
| [0044](0044-permissions-per-project.md) | Permissions per project | Accepted (2.2) |
| [0045](0045-a-blender-add-on.md) | A Blender add-on | Accepted (2.2) |
| [0046](0046-a-store-of-secrets.md) | A store of secrets | Accepted (2.2) |
| [0047](0047-one-provider-contract-for-local-and-cloud.md) | One provider contract for local engines and cloud adapters | Built (3.0, 2026-12-23) |
| [0048](0048-one-outbound-gate-and-a-privacy-policy-per-project.md) | One outbound gate and a privacy policy per project | Accepted (3.0), built except `hybrid` |
| [0049](0049-a-router-that-proposes-and-says-why.md) | A router that chooses among allowed models and says why | Accepted (3.0) |
| [0050](0050-money-budgets-that-block.md) | Money budgets that block | Built (3.0, 2026-12-23) |
| [0051](0051-a-supervisor-grown-from-team-mode.md) | A supervisor of agents grown from team mode | Accepted (3.0, 2026-12-24), experimental until measured |
| [0052](0052-a-navigation-of-spaces-that-appear-when-they-work.md) | A navigation of spaces that appear when they work | Accepted (3.0, 2026-12-23), built |
| [0053](0053-a-dependency-policy.md) | A dependency policy instead of no dependency | Accepted (3.0, 2026-12-22) |
| [0054](0054-an-asgi-server-behind-an-adapter.md) | An ASGI server (Starlette and uvicorn) behind an adapter | Accepted (3.0, 2026-12-22) |
| [0055](0055-python-3-12-minimum.md) | Python 3.12 minimum, two versions tested | Accepted (3.0, 2026-12-22) |
| [0056](0056-models-placed-over-vram-ram-and-ssd.md) | Models placed over VRAM, RAM and SSD, and a fit assistant that says what blocks | Accepted (3.0, 2026-12-22) |
| [0057](0057-cloud-sends-proposed-briefed-and-logged.md) | Cloud sends proposed, briefed, pseudonymised and logged | Accepted (3.0, 2026-12-22) |
| [0058](0058-front-end-libraries.md) | Front-end libraries for a modern interface | Accepted (3.0, 2026-12-22) |
| [0059](0059-a-trust-setting-per-model.md) | A trust setting per model | Built (3.0, 2026-12-23) |
| [0060](0060-optional-engines-for-very-large-models.md) | Optional engines for very large models | Accepted (3.0, 2026-12-22) |
| [0061](0061-one-encrypted-store-of-secrets.md) | One encrypted store of secrets | Accepted (3.0, 2026-12-23) |
| [0062](0062-a-creation-area-beside-the-chat.md) | A creation area beside the chat | Accepted (3.0, 2026-12-25) |
| [0063](0063-a-deep-research-held-by-python.md) | A deep research held by Python, not by the model | Accepted (3.0, 2026-12-25) |

ADRs 0047 and later are the 3.0 decisions (0053 to 0060 settled by the maintainer's answers of 2026-12-22, recorded in [../v3/ROADMAP_V3.md](../v3/ROADMAP_V3.md) §2); the audit and design behind them are in [../v3/](../v3/). ADRs 0023 to 0046 are the V2 proposals; the study behind them is in [../v2/](../v2/). Number 0028, team mode, was
written on 2026-12-05 at level N3 because the N3+ model was not available: its N3+ validation is not done. A proposal becomes accepted only when the maintainer accepts it, one at a time.
