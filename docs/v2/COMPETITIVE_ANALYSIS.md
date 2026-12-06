# Lutin V2 — the nine reference projects

Study 3 of the V2 study (level 1 of M §5: a one-page profile per project), written on 2026-11-19. Level 2, reading the code of the innovations
that pass triage, is listed at the end and **not done yet**.

## Sources and their limits

- **Repository metadata** (licence, language, size, dates, stars) comes from the public GitHub API on 2026-11-19. It is **verified**.
- **Features** come from each project's README and official documentation. They were read through a model that summarised the pages, so
  wording and numbers may be off. They are **documented, not verified in code**: no source file of these projects was read, cloned or run.
- **Atomic Agent** reuses `docs/modernization/ATOMIC_AGENT.md` (same limits) and is not studied again.
- **No project is scored** (C-18): a score without a measure is an opinion.

## Metadata (verified, GitHub API, 2026-11-19)

| Project | Repository | Licence | Language | Stars | Size (MB) | Created | Last push |
|---|---|---|---|---|---|---|---|
| Atomic Agent | AtomicBot-ai/atomic-agent | MIT | TypeScript | 3,596 | 65 | 2026-04-21 | 2026-11-18 |
| Hermes Agent | NousResearch/hermes-agent | MIT | Python | 264,730 | 1,524 | 2025-07-22 | 2026-11-19 |
| Goose | aaif-goose/goose | Apache-2.0 | Rust | 56,793 | 997 | 2024-08-23 | 2026-11-19 |
| Agent Zero | agent0ai/agent-zero | MIT (LICENSE file; GitHub says NOASSERTION) | Python | 19,928 | 69 | 2024-06-10 | 2026-11-19 |
| OpenHands SDK | OpenHands/software-agent-sdk | MIT | Python | 1,414 | 83 | 2025-08-23 | 2026-11-19 |
| OpenHands | OpenHands/OpenHands | MIT | TypeScript | 93,846 | 719 | 2024-03-13 | 2026-11-19 |
| Letta Code | letta-ai/letta-code | Apache-2.0 | TypeScript | 3,875 | 116 | 2025-10-25 | 2026-11-19 |
| Deep Agents | langchain-ai/deepagents | MIT | Python | 31,449 | 402 | 2025-07-27 | 2026-11-19 |
| Microsoft Agent Framework | microsoft/agent-framework | — | — | — | — | — | — |
| Open Interpreter Workstation | openinterpreter/interpreter-workstation | Apache-2.0 | TypeScript | 49 | 51 | 2026-08-01 | 2026-11-19 |

**Microsoft Agent Framework.** The repository URL given in the sources, and in Microsoft's own documentation, answered 404 on 2026-11-19, both
on the API and on github.com. Related repositories exist: `microsoft/agent-framework-go` (MIT, Go) and `microsoft/agent-framework-durable-extension`.
The profile below comes from learn.microsoft.com only. Check the URL again before level 2.

The licences are permissive (MIT, Apache-2.0). Ideas may be taken freely. Copying code would need the notice, and Apache-2.0 also asks to state changes. The rule of M §5 stands: no code copied without a reason.

---

## Hermes Agent (Nous Research)

- **What it is.** A self-improving agent, in Python (3.14 according to its installer) with a Node terminal and web UI. It is installed by a piped
  shell script, or `irm | iex` on Windows. Front ends: terminal, a messaging gateway (Telegram, Discord, Slack, WhatsApp, Signal), cron, sub-agents, 40+ tools. Its providers are mostly cloud (OpenRouter, OpenAI, Nous Portal, custom endpoints).
- **Skills.**
  - Stored in `~/.hermes/skills/`, one folder per skill with `SKILL.md`, `references/`, `scripts/`, `templates/` and `assets/`.
  - Progressive disclosure in three calls: an index (about 3k tokens), the body, then one file.
  - **The agent writes skills itself, with no approval by default** (`skills.write_approval: false`). When approval is on, writes are staged in `pending/skills/` and applied with `/skills approve`.
- **Curator.** Only for skills the agent created.
  - It runs after an idle check (every 7 days, after 2 idle hours).
  - **It acts by itself:** 14 days unused makes a skill stale, 30 days moves it to `.archive/`. It is restorable and never deleted.
  - Model-based consolidation is off by default and takes a snapshot first.
  - Pinned skills, skills used by cron and installed skills are skipped.
- **Memory.** Two small Markdown files (2,200 and 1,375 characters), injected as a snapshot at session start, with add, patch and remove tools. Approval of writes is off by default. Sessions are in SQLite with FTS5; the docs contradict each other on whether recall is summarised.
- **Security.** Command approval, terminal backends (local, Docker, SSH and hosted sandboxes), a skills hub scanner with trust tiers (a « dangerous » verdict cannot be forced), quarantine of untrusted project skills, an injection and exfiltration scan of memory entries.
- **For Lutin.**
  - **Staged writes plus an approve command** is the right shape for ADR 0024: Lutin makes it the default, where Hermes keeps it opt-in.
  - The curator's **deterministic rules** (time unused; never touch pinned or scheduled skills) are worth taking, as proposals.
  - A fixed character budget for always-in-context memory matches the stable prefix of ADR 0013.
  - Lutin's install-time skill analysis and its session search by FTS5 are already at par.

## Goose (Agentic AI Foundation, Linux Foundation)

- **What it is.** An extensible agent in Rust: desktop (macOS, Linux, Windows), CLI and an ACP/API server; 15+ providers, Ollama among them.
- **Extensions.** Everything is MCP: stdio, streamable HTTP, built-in. They are declared in YAML with a command, arguments, the environment keys passed, a timeout and the available tools. An allowlist of extensions exists, but **any MCP server is allowed by default**, and a malware check runs on locally run servers.
- **Recipes.**
  - YAML or JSON, with fields `version`, `title`, `instructions` or `prompt`, typed `parameters`, `extensions` and `settings` (provider, model, temperature, max turns).
  - **`response.json_schema`** validates the output.
  - **`retry` with shell checks** (`max_retries`, `on_failure`).
  - `sub_recipes`, templates and inheritance.
  - Loaded from folders or a GitHub repository.
- **Security.** Prompt-injection detection is **off by default**: regex patterns plus an optional classifier that sends tool calls to an endpoint. Flagged calls pause for « allow once » or « deny ». A warning on new or changed recipes and on invisible Unicode tag characters. An « adversary mode » reviewer watches tool calls. The docs say « a safeguard, not a guarantee ».
- **For Lutin.**
  - The recipe schema is a good model for LEARNING-011 (a task template, ADR 0025), especially **acceptance by shell checks with bounded retries** and **output validated by a JSON schema**. JSON is accepted, so no YAML is needed (C-24).
  - The invisible-character check belongs in SECURITY-009.
  - Lutin's deny-by-default MCP is stricter than Goose's allow-any default: keep it.

## Agent Zero

- **What it is.** An agent with « its own Linux computer », Python (inferred from the repository), MIT. The documented path is Docker
  (`docker run … -p 127.0.0.1:5080:80`), with a launcher that helps install Docker.
- **Projects.** They isolate workspace, instructions, memory, secrets, knowledge, repositories and model presets; a Git repository can be cloned into a project.
- **Time Travel.** Snapshots of the workspace under `/a0/usr`: see changes, compare, inspect a past state, roll back. The project says it « is not a replacement for Git or backups ».
- **Sub-agents.** Delegation to agents that have their own instructions and conversation and report back. MCP and A2A are both mentioned.
- **Security.** Advice rather than mechanism: run it in Docker, do not mount the home folder, keep secrets in the project, review account, money and production actions.
- **For Lutin.**
  - **Per-project isolation of secrets and model presets** fits EXECUTION-003 and C-27.
  - **Time Travel** confirms EXECUTION-007 as a complement to Git and backups (ADR 0026).
  - Its security relies on the container. Lutin's relies on code (approval rules, network guard), and that stays the position (C-04).

## OpenHands Software Agent SDK

- **Packages.**
  - `openhands-sdk`: agent, LLM, conversation, tool and workspace base classes, events, security, condenser;
  - `openhands-tools`: bash, file editor;
  - `openhands-workspace`: Docker and remote API workspaces;
  - `openhands-agent-server`: FastAPI, multi-user.
  - Plus a TypeScript client.
- **Events.** Immutable Pydantic models in an **append-only log** that the conversation owns and persists: message, action (a tool call that carries its risk), observation, user rejection, agent error, condensation summary, state update, pause. A terminal error event exists.
- **Workspaces.** Local (same process), Docker (it starts an agent-server container), remote API. Used as a context manager that sets up and tears down.
- **Security.**
  - **The model rates the risk of its own calls** (LOW, MEDIUM, HIGH, UNKNOWN), with no separate analysis.
  - The policies are « always confirm », « never confirm » and « confirm risky » (the default: HIGH and UNKNOWN ask).
  - Sandboxing comes only from the Docker and remote workspaces.
- **Condenser.** An LLM summary when history passes 120 events: the first 4 are kept and it targets 60. A manual trigger on window errors. Summaries can use a cheaper model.
- **Agent server.** REST and WebSocket for conversations, shell, files, events, desktop and VS Code; **OpenAI-compatible** `/v1/chat/completions` and `/v1/responses`; API-key authentication.
- **Development.** `uv`, `make lint` and `make format`, pre-commit with type checking, `pytest` per package.
- **For Lutin.**
  - **The append-only event log, with typed action and observation events and a terminal error event,** is the model for ADR 0027 and EXECUTION-002. Lutin writes it as dataclasses (C-03).
  - The **self-rated risk is weaker than Lutin's rules in code** (ADR 0009): do not take it.
  - Lutin's condenser (the progress sheet merged by code, ADR 0019) was measured better than a summary of a summary on small models; the count-based trigger is not needed.
  - The OpenAI-compatible endpoint confirms that the idea is common, and it stays deferred (C-08).

## Letta Code

- **What it is.** A stateful agent harness, TypeScript on Bun (inferred), installed through npm or Python wheels that bundle Node. Front ends: CLI, browser, chat apps. **The default backend is Letta Cloud**, which keeps memory and conversations; a local mode exists, and whether it works offline with a local model is not documented.
- **MemFS.**
  - One Git repository per agent, as a local checkout.
  - Markdown files with a YAML front matter (`name`, `description`) and a `MEMORY.md` index per folder.
  - The root or `system/` files are always in context (the docs and the blog disagree on which); the other folders are discoverable.
  - Every edit is committed. Cloud agents push; local agents commit locally and must be backed up by the user.
- **Reflection (« dreaming »).** A background job reviews recent conversations, writes memory in a worktree and **merges back automatically**; **no review or proposal step is documented**. Automatic reflection is **off by default on native Windows**.
- **Defragmentation.** A backup first, then a sub-agent splits large files, merges duplicates and restructures to 15-25 files. `/doctor` investigates behaviour; its scope is unclear.
- **Concurrency.** One worktree per memory sub-agent, merged by Git; what happens on an unresolved conflict is not documented.
- **Skills.** Global, project and per-agent skills, versioned and stored with the agent's memory.
- **For Lutin.**
  - The documented behaviour (automatic merge, no review, cloud by default) is what C-01 and C-02 decided against.
  - What to take is **the index-per-scope and the always-in-context set kept small** (MEMORY-012), and **defragmentation as a backed-up, diffed proposal** (MEMORY-016, ADR 0024).

## Deep Agents (LangChain)

- **What it is.** An « agent harness » in Python (also in JavaScript), MIT, **built on LangChain and the LangGraph runtime**: durable execution, streaming, human in the loop, persistence.
- **Planning.** A `write_todos` tool with the statuses pending, in progress and completed, kept in the agent state. It has been opt-in since 0.7.
- **Files.** Pluggable backends (memory, local disk, LangGraph store, composite, custom) with ls, read, write, edit, delete, glob and grep; `execute` only with a sandbox backend. Permission rules are first-match-wins and do not apply to sandboxes. **Large tool results are offloaded to files.**
- **Sub-agents.** A `task` tool, synchronous by default (one final report), or asynchronous (launch, check, update, cancel). `isolated` mode gives a fresh context and `fork` inherits the history.
- **Other.** Automatic compression of history and large results (the thresholds are not given); `interrupt_on` per tool to approve, edit or reject; skills in the Agent Skills format with progressive disclosure; `AGENTS.md` always loaded.
- **For Lutin.**
  - **Offloading large tool results to a file the model can read in parts** is a cheap, measurable gain on small windows (ADR 0018). Lutin truncates today, so it is a candidate for level 2.
  - **Isolated against forked sub-agent contexts** gives RUNTIME-018 its options. Isolated is the default.
  - LangGraph is a dependency Lutin cannot take: only the ideas.

## Microsoft Agent Framework

- **What it is** (learn.microsoft.com only, the repository answered 404). Agents and multi-agent workflows in .NET, Python and Go (Go in preview), « the next generation of both Semantic Kernel and AutoGen ». Ollama is among its providers.
- **Orchestrations.** Sequential, concurrent, handoff, group chat and « Magentic » (a manager agent coordinates specialists); graph workflows; human in the loop through tool approval; checkpoints and resume (page not read).
- **Middleware.** Agent, function and chat middleware chained with `call_next`, able to stop a run.
- **Observability.** Telemetry is listed, with an OpenTelemetry middleware in Go; DevUI is not found in the pages read.
- **For Lutin.**
  - Its orchestration patterns are a **vocabulary for team mode** (ADR 0028). The « manager coordinates specialists » pattern is the planner of ATOMIC_AGENT.md §8.
  - Middleware chains are what C-07 decided against as a plug-in point. Inside the runtime they become fixed stages.

## Open Interpreter Workstation

- **What it is.** « An open, neutral AI workspace for your computer », Apache-2.0, TypeScript and Rust, an **Electron** desktop app. It is young (created 2026-08, 49 stars, releases without numbers).
- **Host and access.** They are separate settings. A headless sidecar can run on another machine, with renderers connecting over HTTP and SSE.
- **Goals.** `/goal <objective>`, one per thread. Statuses: active, paused, blocked, usageLimited, budgetLimited, complete. An optional token budget, none by default. Goals persist across restarts; automatic resume only after model-capacity errors.
- **Permissions.**
  - A **read-only host rejects every mutation (HTTP 403)**, though it is not a redaction boundary.
  - A bind other than loopback needs explicit access and a password.
  - An anonymous publication is read-only and limited to one conversation, a subtree and some files.
- **Computer use.** A browser extension and a computer-use driver; their scope is not documented in the pages read.
- **For Lutin.**
  - The **goal statuses that separate « limited by usage » from « limited by budget » from « blocked »** are a precise list for RUNTIME-014 and ADR 0025.
  - **Read-only access enforced by the server, whatever the client,** confirms SECURITY-017 (paired devices).
  - Electron is rejected (C-13).

---

## Triage of the innovations

| Innovation | Project (documented) | In Lutin 1.0? | Compatible with M §1? | Decision | Requirement |
|---|---|---|---|---|---|
| Staged learning writes plus an approve command | Hermes (opt-in) | No | Yes | **Integrate**, as the default (ADR 0024) | LEARNING-002, MEMORY-007 |
| Deterministic curator rules: unused for N days → stale → archive proposal; pinned and scheduled skills skipped | Hermes | No | Yes, as proposals | **Integrate** | LEARNING-007 |
| Recipe: typed parameters, output JSON schema, retry with shell checks, sub-recipes | Goose | No | Yes, in JSON | **Integrate** in ADR 0025 | LEARNING-011, RUNTIME-015 |
| Warning on invisible Unicode tag characters | Goose | ? | Yes | **Integrate** (cheap) | SECURITY-009 |
| Per-project secrets and model presets | Agent Zero | Partial | Yes | **Integrate** with C-27 | EXECUTION-003 |
| Workspace snapshots that complement Git | Agent Zero | Partial (backup before an edit) | Yes | **Integrate** (ADR 0026) | EXECUTION-007 |
| Append-only typed event log with a terminal error event | OpenHands SDK | Partial | Yes, dataclasses | **Integrate** (ADR 0027) | RUNTIME-005, EXECUTION-002 |
| The model rates the risk of its own calls | OpenHands SDK | No | Weaker than ADR 0009 | **Reject** | — |
| Count-based LLM condenser | OpenHands SDK | Lutin measured better (ADR 0019) | — | **Reject** | — |
| Large tool results offloaded to a file read in parts | Deep Agents | No (truncation) | Yes | **Code reading**, then measure on small windows | MEMORY-010, EXECUTION-011 |
| Sub-agent context isolated or forked | Deep Agents | No | Yes | **Integrate** in team mode, isolated by default | RUNTIME-018 |
| Small always-in-context set plus an index per scope | Letta Code | Partial | Yes | **Integrate** | MEMORY-012 |
| Reflection that merges memory automatically | Letta Code | No | No (C-02) | **Reject** | — |
| Defragmentation with a backup first | Letta Code | No | Yes, as a proposal | **Defer** to MEMORY-016 | MEMORY-016 |
| Manager-and-specialists orchestration and handoff | MS Agent Framework | No | Yes | **Vocabulary** for ADR 0028 | RUNTIME-016 |
| Goal statuses (usage-limited, budget-limited, blocked) | OI Workstation | No | Yes | **Integrate** in ADR 0025 | RUNTIME-014 |
| Read-only access enforced by the server, separate from the host | OI Workstation | Partial | Yes | **Covered**, check | SECURITY-017 |
| Allow-any MCP by default; injection detection off by default | Goose | — | Weaker than Lutin | **Reject** | — |

## Level 2 — code read (2026-11-19)

**How it was read.**
- Each repository was cloned shallow, with no checkout (`--depth 1 --filter=blob:none --no-checkout`, hooks disabled), into its own temporary folder.
- Files were read with `git show HEAD:<path>`. Nothing was installed or run.
- Below, the facts are **verified in the code at the commit given**. The « For Lutin » lines are this study's reading of them.

| Project | Commit read | Date |
|---|---|---|
| Deep Agents | `c6bde125f5974a12f64d56e0fb1058100ed7d59b` | 2026-11-19 |
| Hermes Agent | `caafe5389ae585ef77387a962aee05b1bcf17029` | 2026-11-19 |
| Goose | `71ad49d2c6cc26be05d59a6280bd4b1150d2cbe6` | 2026-11-19 |
| OpenHands SDK | `ee062ba887043ab3aadac4aef5eb62645a781442` | 2026-11-19 |
| Microsoft Agent Framework | not read: the repository answers 404 | — |

### 1. Deep Agents — large tool results offloaded to a file

Files: `libs/deepagents/deepagents/middleware/filesystem.py`, `_message_eviction.py`.

- **Threshold.** A tool result is offloaded when its text reaches `NUM_CHARS_PER_TOKEN (4) × tool_token_limit_before_evict` (default **20,000 tokens**, so 80,000 characters). A human message is offloaded at 50,000 tokens.
- **Where it goes.** The full text is written to `<root>/large_tool_results/<tool_call_id>`. If the write fails, **the original message is kept** (`None` is returned).
- **What the model sees instead.** A fixed message: « Tool result too large… saved… at this path… read only part of it at a time with offset and limit ». Then a line-numbered preview: the **first 5 and last 5 lines**, each line clipped at 1,000 characters.
  The note mentions only the losses that really happened (lines omitted, lines clipped), so the model is never told to look for a marker that is not there. Images and other media blocks are kept.
- **No loop.** The tools that read and search files (`ls`, `glob`, `grep`, `read_file`, `edit_file`, `write_file`, `delete`) are **excluded from offloading**. `read_file` truncates at the same limit and says so.
- **For Lutin.** The mechanism is small and fits the standard library. Its threshold is meant for large windows: on 4,096 or 8,192 tokens it must be **a share of the window**, not a fixed count.
  Lutin truncates tool results today; this study did not read how, so that is to check in 1.0 step 7. The head and tail preview, the honest note and the exclusion of reading tools are worth taking as they are.
  A candidate for 1.0 step 7 (small windows, ADR 0018), measured on `tests/test_evaluation.py`.

### 2. Hermes — staged writes and curator rules

Files: `tools/write_approval.py`, `hermes_cli/write_approval_commands.py`, `agent/curator.py`.

- **Staged writes.** One switch per subsystem (`memory`, `skills`), **off by default**. When it is on, a write is never applied directly: it becomes `pending/<subsystem>/<id>.json` with a summary and its origin (a foreground turn or a `background_review` job, tagged `[auto]`). `/skills diff <id>` shows the full diff, and `approve <id>` or `reject <id>` decides.
- **A gap the project names itself.** The gate is enforced **only by the memory and skill tools**. The generic file tools (`write_file`, `patch`) do not consult it, so the model can change a skill by writing its file (issue #60440 cited in the code).
- **Curator.**
  - It runs on inactivity: every 7 days by default, after 2 idle hours. It is **on by default**.
  - Its deterministic part always applies when it runs: 14 days without activity makes a skill stale, 30 days archives it, a new use reactivates it.
  - It never touches pinned skills, locked skills, or skills referenced by any cron job (paused ones included).
  - It never archives a never-used skill younger than the stale delay.
  - It starts a fresh clock for a built-in skill seen for the first time.
  - It only archives, never deletes. The model-based consolidation is opt-in, and a dry run exists.
- **For Lutin.**
  - (a) The staged-write shape is right, and ADR 0024 makes it the default.
  - (b) **The gap is a real lesson:** a gate placed in one tool is bypassed by another. Lutin's skills live in the working folder (`.claude/skills`), where the ordinary write and edit tools can reach. The gate must sit where the data is written, as ADR 0023 decision 2 says for memory, and **writes to skill folders by the generic tools must go through the same proposal or approval** (added to ADR 0024).
  - (c) The curator's protections (pinned, locked, used by a scheduled task, never-used and young) are a ready list. In Lutin they produce archive **proposals**.

### 3. Goose — recipe retry with checks

Files: `crates/goose/src/recipe/mod.rs`, `crates/goose/src/agents/types.rs`, `crates/goose/src/agents/retry.rs`, `crates/goose/src/agents/state_machine/ops_retry.rs`.

- **Schema.** `retry` holds `max_retries` (more than 0), `checks` (a list of `{type: shell, command}`), an optional cleanup command `on_failure`, and two timeouts: 300 s for each check and 600 s for the cleanup. `response.json_schema` is checked to be a valid schema for the final output tool.
- **Run.**
  - When a turn ends, every check runs through `sh -c` (or `cmd /c` on Windows) with its timeout and a bounded tail of stderr. All must exit with 0.
  - On success the turn ends.
  - On failure, if the attempts reached `max_retries`, an error message ends the run. Otherwise `on_failure` runs and **the conversation is reset to its kickoff message**, with the attempt counter in the message metadata, and the agent starts again.
- **Two weaknesses.**
  - The check and cleanup commands come from the recipe file, which may come from a GitHub repository. They **run directly in a shell, with no approval**.
  - The reset **drops everything about the failed attempt**: the model does not see which check failed or why.
  - Also seen: an optional PostHog telemetry event on « max retries exceeded » (a build feature).
- **For Lutin** (added to ADR 0025).
  - Acceptance checks are commands like any other: they go through the approval rules. Only the commands that need no approval (ADR 0006) run without asking; any other check is approved once, when the recipe is imported or the task created, and shown.
  - A new attempt receives **the name and a bounded tail of the output of the failed check**, so that it is not blind.
  - Attempts and their results are written in the task history.

### 4. OpenHands SDK — event log and resume

Files: `openhands-sdk/openhands/sdk/conversation/event_store.py`, `persistence_const.py`, `state.py`, `impl/local_conversation.py`.

- **Storage.**
  - One JSON file per event, `events/event-{idx:05d}-{event_id}.json`, plus `base_state.json`.
  - A lock file serialises appends. The code warns that the lock is unreliable on network file systems.
  - An append refuses a duplicate id or a missing parent, and **never reuses an index**, even after a lost file, so the reload order cannot depend on ids.
  - The index is the event's `seq`, and `index_after_seq` gives what follows a known sequence: this is the « since » of ADR 0027.
- **A damaged event file** (empty, truncated, invalid) is replaced by a **stand-in error event** that keeps its id and its place. It is not sent to the model and says what was lost. The rest of the conversation stays readable, and the file is left untouched.
- **Resume after an interruption.** Actions that have no matching observation are found (`get_unmatched_actions`). Each receives a **synthetic error observation**, « Tool call interrupted before completion. The conversation was paused. ». The action is **never re-run**. A pending approval can be refused, and a refusal observation is written for each such action.
- **For Lutin** (added to ADR 0027).
  - A call recorded without a result after a crash gets an « interrupted » result, never a second run. It answers « never repeat a non-idempotent action blindly » (RUNTIME-009) in a few lines.
  - A damaged record becomes a visible stand-in and does not make the conversation unopenable.
  - Lutin stores events in SQLite (ADR 0017), so one file per event is not needed, but the rules (no index reused, refuse duplicates) apply as they are.

### 5. Microsoft Agent Framework

Not read: `github.com/microsoft/agent-framework` answers 404 on 2026-11-19, although Microsoft's documentation still links to it. Read its workflow checkpoints when the repository is reachable, or skip it: team mode (ADR 0028) does not depend on it.


---

## Local AI applications: where Lutin stands (2026-12-06)

The nine projects above are agent frameworks. People who choose a local AI tool compare Lutin with **applications**: a window or a web page where
they chat with models they run themselves. This section covers those, and the agentic coding assistants closest to Lutin's agent side.

### Sources and their limits

- Read on **2026-12-06**: the public GitHub pages (README, releases) of Open WebUI, Jan, AnythingLLM, GPT4All, LibreChat, Ollama (releases),
  Cline and Continue; the documentation sites of Open WebUI, LM Studio, Jan, Msty and Goose; the Ollama download and docs pages; the home
  pages of LM Studio and Msty. Page texts were summarised by a model, so **wording and numbers can be off**; each cell below is
  **documented on the page named, not tried by running the product**.
- **"not stated" is not "absent".** A page that does not mention web search does not prove the product has none. Where the pages were
  silent, the cell says so, and the ranking below does not rely on them.
- The **Lutin column** was checked against this repository at commit `6390aef` (code, `docs/FEATURES.md`), before the gaps below were worked on.
- The home page of LM Studio, on that day, mostly presented a new agent product built on its runtime (Windows download only); the LM Studio
  column therefore comes from its documentation pages, not from that page. Msty's home page described its newer Studio / Go / Nexus
  products; its documentation (Msty Studio 3.x) was used.
- Stars and releases (GitHub pages, 2026-12-06): Open WebUI 160k stars; GPT4All 77k (latest release listed v3.10.0, February, no newer one
  shown: **it looks unmaintained, not verified**); AnythingLLM 69k; Cline 72k; LibreChat 48k; Jan 46k (v0.8.8, 28 October 2026);
  Continue 37k (repository read-only, "no longer actively maintained"); Ollama v0.40.21 (4 December 2026).

### Feature matrix

Legend: **yes** documented; *part* partly or with a limit; `n/s` not stated on the pages read; **no** the page says it is not there. The
last column is Lutin 2.0 at `6390aef`.

| | Open WebUI | LM Studio | Jan | AnythingLLM | Msty Studio | GPT4All | LibreChat | Ollama app | Goose / Cline | **Lutin** |
|---|---|---|---|---|---|---|---|---|---|---|
| **Kind** | web app, self-host (Docker, pip) + desktop app | desktop app + CLI + headless | desktop app | desktop app + Docker | desktop app | desktop app | web app (Docker, Helm) | desktop app + CLI | Goose: desktop + CLI; Cline: VS Code | local server + browser page, terminal |
| **Chat UX** | fork a chat, regenerate with versions, temporary chat, folders as projects, tags, share link | folders, duplicate a chat, split view (two chats) | assistants | n/s | split chats, personas | redesigned chat (3.0) | branching, presets, message search, reasoning display, artifacts | n/s | Cline: plan and act modes, checkpoints | regenerate, edit, pin a message, Ctrl+K, message search, compaction, progress sheet; *no fork, no versions* |
| **Models: find and download** | connects Ollama and OpenAI-compatible servers; pull from the page n/s | in-app search and download (Hugging Face) | download from Hugging Face; cloud keys too | n/s (local and cloud providers) | local, import, online providers | model gallery | endpoints only | `ollama` CLI and library; cloud models (`:cloud`) | Goose runs local models itself | Ollama library with "fits your machine" per size, Hugging Face search for llama.cpp, role-based picks, updates, 6 engines |
| **Documents (RAG)** | knowledge bases, 13 vector DBs, hybrid BM25 + vector, reranking | attach documents in a chat | n/s (attachments, embeddings in release notes) | core feature, citations, 9 vector DBs | Knowledge Stacks | LocalDocs | file search, separate RAG API | n/s | n/a | documents folder (PDF, Office, HTML), words + optional embeddings, page citations; *no upload-to-knowledge-base screen, no reranker* |
| **Web search** | yes (cited) | n/s | via MCP | agents browse | add-on ("Real-Time Data") | n/s | yes (providers, scrapers, rerank) | cloud web search API | Cline: browser use | yes (built in, SearXNG compose) |
| **Voice** | speech-to-text, text-to-speech, hands-free calls | speech transcription on its home page (not in the docs read) | n/s | text-to-speech (5 options), browser speech-to-text | n/s | n/s | speech-to-text, text-to-speech | n/s | n/a | **no voice input**; VoiceStudio add-on gives the model speak and transcribe tools |
| **Image** | generation and editing (ComfyUI, GPT-Image...) | n/s | n/s | image input to multimodal models | n/s | n/s | text-to-image, image-to-image | image input (vision models) | n/a | image input; ComfyUI add-on for generation |
| **Multi-user** | roles, groups, SSO, LDAP, SCIM | no | no | Docker version only | enterprise tier | no | OAuth2, LDAP, admin panel | no | no | no accounts: one person, paired devices with per-right grants |
| **Plugins / MCP** | Python tools, functions, OpenAPI, MCP | MCP | MCP | MCP, agent skills | MCP toolbox | n/s | MCP, agents, skills | `launch` integrations | Goose: 70+ MCP extensions; Cline: MCP | MCP connectors (catalogue), add-ons, third-party skills in quarantine |
| **Agents, automation** | agents through ACP, terminal | n/s | agent with subagents (v0.8.7) | agent builder, scheduled tasks | Agent Mode | no | no-code agents, marketplace | `launch` of coding agents | Goose: recipes (YAML), subagents; Cline: auto-approve | missions, goals, heartbeats, scheduled tasks, recipes, team mode, `lutin run`; approvals and undo throughout |
| **Memory** | yes (facts across chats) | n/s | agent memory and skills | n/s | n/s | n/s | listed, no detail | n/s | n/s | durable store, readable and correctable: centre, check-up, versions, export and import |
| **Local-first, privacy** | "runs entirely offline" option | local | "100% offline" | local embedder and vector DB by default | stored on the device | local, "no API calls" | self-host; cloud endpoints by default | local; cloud models need credits | Goose: 85+ cloud providers | strict offline mode, no telemetry, no account, three access levels |
| **Install ease** | `docker run` / `pip` / desktop app | installer | installer, Store, Flathub | installer or Docker | installer | installer | Docker Compose | one command or installer | VS Code marketplace / installer | one command, or Docker; *no signed installer or native window* |
| **Platforms** | Win, macOS, Linux (desktop app + Docker) | Win, macOS, Linux (Apple Silicon: MLX) | Win, macOS, Linux | Win, macOS, Linux, Android | desktop | Win (x64, ARM), macOS, Linux (x86-64) | any Docker host | Win, macOS, Linux | Goose: Win, macOS, Linux | Windows and Linux tested in CI; macOS not verified |

Not in the matrix, found while reading: LM Studio ships an `lms` command line, a headless `llmster` and Python and TypeScript SDKs; Open WebUI
has an evaluation arena (blind A/B with ELO), channels (shared human and AI rooms) and typed-variable prompt templates; AnythingLLM
has an embeddable chat widget and advertises that its agent skill selection cuts tokens per query; Jan's v0.8.8 made server-side MCP
execution opt-in and checks the origin of browser requests to its local API (the same concerns Lutin's token and origin rules answer).

### What a person choosing a tool would miss, ranked

The order follows how often the item is in the first screen of a comparison (the feature lists above), then how much its absence stops a person
from trying Lutin, then the size of the work.

| # | Gap | Who has it | Size | State |
|---|---|---|---|---|
| 1 | **A native installer and window** (signed `.exe` / `.dmg`, no browser tab, no terminal). Every desktop competitor has one; Lutin's route is a script or Docker. | LM Studio, Jan, AnythingLLM, GPT4All, Msty, Ollama | L (signing, notarisation, a shell around the page) | not built; `installateur/lutin.iss` exists for Windows |
| 2 | **macOS verified.** Most of the field lists it first. | all desktop apps | M (a CI runner and the fixes it shows) | not built, said openly in the README |
| 3 | **Voice**: dictate a question, hear the answer. Browser speech recognition sends audio to the browser vendor, which breaks "at home"; a local transcription server is needed. | Open WebUI, LibreChat, AnythingLLM | M | not built |
| 4 | **Compare models side by side** in the same conversation. | Open WebUI (multi-model chat), Msty (split chats), LM Studio (split view), LibreChat | M to L | not built (Lutin measures engines, not answers) |
| 5 | **Bring your history**: import conversations from ChatGPT or Claude exports. | LibreChat (ChatGPT, Chatbot UI), Open WebUI | S to M | built in this round |
| 6 | **Fork a conversation** from a message, to try another way without losing the first. | Open WebUI, LibreChat (branching), LM Studio (duplicate) | S | built in this round |
| 7 | **A prompt library**: saved prompts with a name, called with a slash. | Open WebUI, Msty, LM Studio (presets), LibreChat (presets) | S to M | built in this round |
| 8 | **Multi-user accounts**, roles, SSO. | Open WebUI, LibreChat, AnythingLLM (Docker) | L | **by design not built**: Lutin is one person and their devices ; say so plainly |
| 9 | **Documents: an upload screen per project, hybrid ranking with a reranker.** Lutin reads a folder and quotes pages; the others have a "knowledge base" page and tune the retrieval. | Open WebUI, AnythingLLM, Msty | M | not built |
| 10 | **Share a conversation as one HTML file** (Markdown export exists). | Open WebUI (share link), LibreChat (screenshot, Markdown, JSON) | S | not built |
| 11 | **Temporary chat** (nothing stored). | Open WebUI | S | not built |
| 12 | **Code and page artifacts rendered in the chat**, a code interpreter. | LibreChat, Open WebUI | L | partly: page preview, commands with approval |

Lutin has what the field has on: MCP, web search, images (add-on), cloud and local engines, an OpenAI-compatible endpoint, a model catalogue with
download from the page, an update path, bilingual interface. Items 1 and 2 are the two that no amount of features hides.

### What Lutin has that none of these pages describe

"None of these pages describe" is the claim that was checked; it is weaker than "no competitor has it". Ordered by how much it sets Lutin apart:

1. **It chooses for you, with a reason and a measure.** Per role (general, fast, code, creative, images) the best model that fits the memory
   and the disk, with a sentence on why, then a benchmark of speed, tool use, code and instructions on this machine. LM Studio and Ollama list
   models; none of the pages read ranks them for the machine and then measures them.
2. **Six engines, managed.** Ollama, llama.cpp, ExLlamaV3, LM Studio, Colibri, any OpenAI-compatible server: installed, started, updated, measured
   against each other. The others bundle one runtime or connect to a server you started.
3. **Nothing happens without your approval, and you can go back.** Every file change and command waits, with the differences shown; the last
   ten turns can be undone; ephemeral copies, snapshots, an optional Docker workspace; a log of every action. Cline has approvals and
   checkpoints; the chat apps (Open WebUI, LibreChat, Jan) run tools with far less ceremony.
4. **A memory you can read, correct and take away.** Each note has an author, a source and a history; a check-up finds duplicates and contradictions
   without a model; export and import. Open WebUI and Jan mention memory, none describes a place to audit it.
5. **Work that continues when you leave.** Scheduled tasks, goals checked with evidence, heartbeats, long missions, recovery after a crash, results
   sent to your phone (Gotify, ntfy, Telegram). AnythingLLM has scheduled agent tasks and Goose has recipes; none of the pages says what
   happens after a crash.
6. **All your computers as one assistant.** Pair machines, use the big graphics card from the laptop, continue a conversation held elsewhere, wake
   a machine; every right asked and accepted on the machine concerned.
7. **A strict offline mode, no telemetry, no account, no dependency.** Python standard library only: the whole thing can be read, and the
   installer changes nothing that already works. Open WebUI offers an offline option; the others rely on a bundled runtime and signed binaries.
8. **It takes over your Claude Code project** (`CLAUDE.md`, `.claude/`, commands) and the data of another Lutin, one category at a time,
   nothing overwritten. No other page read mentions it.

### What was built from this analysis

Three of the gaps above, each in its own commit on the branch `v2/compete`, each with tests (hermetic, in the usual test files) and its user documentation
(`docs/FEATURES.md` and `.fr.md`):

- **Gap 5, bring your history in.** Projects › "Bring your history in" reads a ChatGPT or Claude export (`conversations.json` or the `.zip`), says what it holds, then
  writes the conversations with their dates. Only the person's messages and the answers are kept, importing twice adds nothing, nothing is overwritten. The two formats follow
  their public description and were tested on made-up files of that shape, **not on a real export**.
- **Gap 6, branch a conversation.** "Branch" under an answer opens a new conversation that starts as this one up to that answer, never cutting a tool call from its result.
- **Gap 7, saved prompts.** `/prompt save recap Summarise: $ARGUMENTS` then `/recap the meeting`; they join the `/` list next to the commands of a Claude project, are kept in the
  backup, and only the person at the machine writes them.

What stays open, with the size of the work: gaps 1 and 2 (native installer, macOS) L and M, outside the code of the application; gap 3 (voice) M; gap 4 (side-by-side models) M to L;
gap 9 (a documents screen per project, reranking) M; gaps 10 and 11 (HTML sharing, temporary chat) S each; gap 12 (artifacts, a code interpreter) L; gap 8 is a choice, not a gap.
