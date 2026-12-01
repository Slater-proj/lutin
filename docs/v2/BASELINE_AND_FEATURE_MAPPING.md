# Lutin 1.x — baseline and feature mapping

V2 study 2, written on 2026-12-01 on the branch `lutin/v2.0` at `21858d5` (the 1.2.0 release, `v1.2.0`, plus a dependency update). It is
the baseline V2 starts from; `AUDIT_1_0.md` is the review of the same code before its release.

How it is made:
- **Part 2 is generated** by `python tools/baseline_inventory.py` (no model, no judgement): modules, `/api/v1` routes, tests, stores,
  interface files. Run it again on another commit and compare.
- **Part 1 is written by hand**: each feature of 1.x, the modules that carry it and what V2 does with it.
  `python tools/baseline_inventory.py --check-mapping docs/v2/BASELINE_AND_FEATURE_MAPPING.md` checks that every top-level module of
  `src/lutin` is named in exactly one row (on 2026-12-01: 133 modules, 133 mapped).
- The « Base in 1.0 » column of `MASTER_REQUIREMENTS.md` was rechecked against the same code with
  `tools/check_requirement_baseline.py` (see its « Counts » section).

Statuses:
- **Kept**: V2 keeps it as it is (it may be touched by a shared change, such as the event format).
- **Improved**: V2 extends it for a requirement; the 1.x behaviour stays the default until the new one is switched on.
- **Refactored**: the same behaviour under a new structure, with the existing tests unchanged.
- **Replaced**: a V2 mechanism takes its place, with a versioned migration, a backup and a way back.
- **Deprecated**: removed after a transition (none at this stage).
- **Postponed**: its V2 change comes after V2.0 or waits for a measure.
- **Experimental**: stays behind its own switch.

## 1. Feature mapping

| Feature | Modules | Status | What V2 does (requirements, ADRs, decisions) |
|---|---|---|---|
| Turn runtime | `turn_runner`, `turn_state`, `app_context`, `core`, `core_proxy`, `agent/` | Improved | One runtime stays (ADR 0015). A queue per conversation instead of a refusal (RUNTIME-002), cancellation and timeouts at every level (RUNTIME-004), recovery after a hard stop (RUNTIME-009). Phase 1 |
| Request layout and model guards | `prompt_layout`, `thinking`, `loop_detection`, `false_claims` | Kept | An identifier for each compiled context (MEMORY-011, absent today). Large tool results offloaded only if measured better (D-11) |
| Long conversations | `progress_sheet`, `archive` | Improved | The progress sheet becomes a plan the user sees and approves before long work (ADR 0032, D-7); no second plan store |
| Conversation store | `store` | Improved | Next schema version for tasks, memory and events (ADR 0023, 0025, 0027), migrated with a backup (MIGRATION) |
| Notes, skills and atomic files | `storage` | Replaced | Durable notes move to the SQLite store, one version per change (ADR 0023); skills change through validated proposals (ADR 0024). Atomic writing and repair are kept |
| Recall | `recall`, `embeddings` | Improved | Memory search over the store (MEMORY), FTS5 already used for conversations |
| Missions, scheduled tasks, background jobs | `mission`, `scheduled_tasks`, `background_jobs` | Replaced | One task model (ADR 0025), with the migration of the three stores. An autonomous mission acts without asking today (SECURITY-014) |
| Notifications | `notifications` | Kept | Fed by the task model's events |
| Command safety and tool table | `approval_rules`, `safe_commands`, `tool_table`, `tool_settings` | Refactored | One command-safety decision for every path: one tokenizer, hardline > deny > ask > allow > read-only (ADR 0033, D-10). Phase 1 |
| Access, network and offline | `security`, `access`, `serving`, `net_guard`, `outbound`, `offline` | Kept | A read-only mode for remote clients (SECURITY-017); strict offline tested by blocking the network |
| Action log and observatory | `action_log`, `observatory` | Refactored | Events and traces in one local format, with a sequence (ADR 0027) |
| Agent tools | `tools/`, `find_tools`, `web`, `web_search`, `page_preview`, `documents`, `text_extraction`, `attachments`, `images`, `produced_files`, `project_map`, `qr` | Kept | Typed actions and observations (EXECUTION-002); commands without Lutin's whole environment (SECURITY-011) |
| News digest | `news` | Kept | — |
| Work folders and change review | `workspaces`, `workspace_manager`, `change_review`, `claude_project` | Improved | Projects as the unit of work, reading `AGENTS.md` then `CLAUDE.md` (ADR 0029, D-5, D-8); undo a turn (ADR 0030, D-6); ephemeral workspaces, Docker optional (ADR 0026) |
| Managed engines | `engines`, `llamacpp_engine/`, `openai_engine`, `ollama_client`, `ollama_process`, `ollama_registry`, `ollama_shared_models`, `lmstudio`, `exllamav3`, `docker_engines`, `managed_models`, `engine_capabilities`, `engine_memory`, `engine_replace`, `engine_updates`, `engine_trial` | Improved | The five engines stay managed (D-3, ADR 0031 withdrawn); one engine contract shared by them and by connected OpenAI-compatible servers |
| Engine and model catalogues | `engine_catalog`, `ed25519`, `model_catalog`, `lmstudio_catalog`, `exllamav3_catalog`, `model_discovery`, `model_info`, `model_sources`, `model_variants`, `model_compat` | Kept | — |
| Fit to the machine | `hardware`, `health`, `model_fit`, `model_selection`, `model_router`, `memory_estimate`, `kv_cache`, `loaded_resources`, `low_end_mode`, `modes`, `settings_bounds`, `local_ports` | Kept | PROVIDER-005 is covered |
| Measures | `bench`, `engine_bench`, `engine_metrics`, `calibration` | Improved | Benchmarks comparable between versions (phase 8). The evaluation suite and the turn recorder (QUALITY-001, QUALITY-002) are new code, prerequisites of every V2 feature |
| Colibri | `colibri` | Experimental | Unchanged, behind its switch |
| Paired machines and power | `machines/`, `power` | Improved | Team mode on paired machines (ADR 0028 to write, phase 7, shipped only if measured better: D-2); a remote workspace only through a paired machine (ADR 0026) |
| Add-ons | `addons`, `addons_acestep`, `addons_comfyui/`, `addons_mail`, `addons_telegram`, `addons_voicestudio`, `addons_x`, `auto_reply`, `message_rules` | Postponed | They stay as they are; ComfyUI and ACE-Step are tried side by side with an MCP server under the same approvals (ADR 0034, D-4). Replaced only if the trial passes |
| MCP client and third-party skills | `mcp`, `mcp_catalog`, `mcp_demo`, `third_party_skills` | Improved | MCP is the integration path (ADR 0034); a minimal environment for each server (SECURITY-006). Lutin as an MCP server is V2.x (D-12) |
| HTTP server and API | `server/`, `api_v1/`, `web_app`, `icons`, `ui_translation`, `i18n` | Improved | Event sequence and a `since` parameter on the stream (ADR 0027); every new route declares its right in the table |
| Command line | `cli/`, `client`, `terminal_chat`, `__init__`, `__main__` | Improved | `lutin run "task" --json`: one turn or task, NDJSON on stdout, exit code from the result (D-9) |
| Setup, start-up, updates, desktop | `setup_wizard`, `startup`, `startup_news`, `updates`, `external_programs`, `tray`, `no_console`, `config`, `environment`, `locations`, `github`, `operations`, `docker_doctor` | Kept | — |
| Data in and out | `backup`, `migrate` | Improved | A backup before each schema migration; import into the task model |

Counts (by `--check-mapping`): 26 features; Kept 8, Improved 12, Refactored 2, Replaced 2, Deprecated 0, Postponed 1, Experimental 1.

## 2. Inventory (generated)

`python tools/baseline_inventory.py` at `21858d5`. Compared with `AUDIT_1_0.md` (at `1f0aa53`: 124 files, about 40,400 lines, 243 routes,
178 test files): the audit's counting method is not recorded, so the two are not compared figure by figure; the split of the large
modules into packages (`api_v1/`, `agent/`, `llamacpp_engine/`, ...) explains part of the higher file count.

### Modules

133 top-level modules and packages, 219 files, 60,558 lines.

| Module | Files | Lines | What its docstring says |
|---|---|---|---|
| `__init__` | 1 | 56 | Lutin: a local AI assistant, simple to install, which picks the models that fit your machine. |
| `__main__` | 1 | 5 |  |
| `access` | 1 | 214 | Access page: who may connect (security level), paired devices, PIN code and QR code, restart, backup restore. |
| `action_log` | 1 | 72 | The action log: who changed what, ran which command, with which approval (`journal-actions.jsonl` in the data folder). |
| `addons` | 1 | 721 | Les addons : des fonctions facultatives livrées avec Lutin, désactivées par défaut, qu'on active une à une. |
| `addons_acestep` | 1 | 266 | L'addon ACE-Step : composer de la musique (avec ou sans voix chantée) avec ACE-Step 1.5 (https://github.com/ACE-Step/... |
| `addons_comfyui/` | 9 | 1,430 | Live part of the ComfyUI add-on. |
| `addons_mail` | 1 | 376 | Partie vivante de l'addon Courriel : lit ta boîte de réception (IMAP) et prépare des réponses (SMTP) selon tes règles... |
| `addons_telegram` | 1 | 342 | Partie vivante de l'addon Telegram : un fil qui écoute le bot de l'utilisateur et répond (voir addons.py pour le cadr... |
| `addons_voicestudio` | 1 | 381 | L'addon VoiceStudio : donner une voix à Lutin, avec VoiceStudio (https://github.com/debpalash/voicestudio) qui tourne... |
| `addons_x` | 1 | 369 | Partie vivante de l'addon X : publier sur ton compte (Lutin rédige, tu valides) et répondre aux mentions selon tes rè... |
| `agent/` | 12 | 4,509 | Talking to the model: the engines (Ollama and the others), requests to the model, the agent loop (tool rounds), the p... |
| `api_v1/` | 20 | 7,064 | `/api/v1`: the versioned English API (docs/modernization/API_V1.md). |
| `app_context` | 1 | 148 | The application context (ADR 0014): what a running Lutin reads from its environment, read once, in one place. |
| `approval_rules` | 1 | 223 | Approval rules for commands (plan step 5, item 5): decide, before a command runs, whether Lutin refuses it, asks, or ... |
| `archive` | 1 | 165 | Archive of a conversation: the messages that the automatic summary removes from the conversation. |
| `attachments` | 1 | 304 | Attachments that are not images: documents (PDF, Word, LibreOffice, PowerPoint, Excel, HTML) and text files (notes, c... |
| `auto_reply` | 1 | 108 | Have the model answer a message that came from outside (email, X...), with no tool at all. |
| `background_jobs` | 1 | 532 | Background work: one instruction applied, document after document, to a whole folder ("sort all the PDFs of the NAS",... |
| `backup` | 1 | 210 | Back up and restore your Lutin data in a single .zip file. |
| `bench` | 1 | 580 | Benchmark: measures WHAT a model does on THIS machine (speed, tool calls, code, French, instructions). |
| `calibration` | 1 | 162 | « Optimiser pour cette machine »: measure, on THIS machine, how many processor cores give the fastest generation, the... |
| `change_review` | 1 | 500 | Review of a request's changes (undo file by file) and assisted git (state, commit message, commit). |
| `claude_project` | 1 | 290 | A "Claude" project (the repository of a Claude Code user: CLAUDE.md, the .claude/ folder) as a source of context for ... |
| `cli/` | 11 | 1,762 | The `lutin` command: the entry point and the dispatch from a command name to its function. |
| `client` | 1 | 95 | Command-line client: talks to the Lutin server of THIS machine with the console token. |
| `colibri` | 1 | 470 | Colibri (an experimental engine, see docs/EXPERIMENTAL_ENGINES.md): install, start, stop, command line only. |
| `config` | 1 | 248 | Where Lutin keeps its files, and the configuration file (versioned, with migrations). |
| `core` | 1 | 880 | The Lutin engine: a conversation agent (like Claude Code) plugged into a local model (Ollama). |
| `core_proxy` | 1 | 32 | A stand-in for `lutin.core` that imports it on first use. |
| `docker_doctor` | 1 | 220 | The Docker diagnostic of `lutin doctor`. |
| `docker_engines` | 1 | 448 | The engines in Docker: Lutin's image is light (Lutin alone), the engines are installed from the page and live in a vo... |
| `documents` | 1 | 516 | Writes documents (PDF, Word) from a text in plain Markdown, without any dependency. |
| `ed25519` | 1 | 130 | Ed25519 signatures (RFC 8032) in pure Python: verify a catalogue signature without any dependency. |
| `embeddings` | 1 | 205 | Semantic search (optional): find a passage of the conversation even when it does not use the same words as the question. |
| `engine_bench` | 1 | 616 | The engine bench and the engine recommendation. |
| `engine_capabilities` | 1 | 80 | What an engine can do for the agent loop (plan step 5, item 7). |
| `engine_catalog` | 1 | 390 | The engine catalogue: signed data, never code. |
| `engine_memory` | 1 | 125 | Freeing the memory the engines hold: what each keeps loaded, and the unloading of Ollama's models, of Lutin's llama.c... |
| `engine_metrics` | 1 | 165 | What each engine REALLY delivers on this machine: one measurement per engine and per model, kept and ranked. |
| `engine_replace` | 1 | 101 | Replace the folder of an engine by its new version without Windows getting in the way: llama.cpp, Colibri and the eng... |
| `engine_trial` | 1 | 389 | A real trial of an engine: `lutin engine-trial llamacpp`. |
| `engine_updates` | 1 | 237 | Is there a newer version of an engine (llama.cpp, Ollama) than the one installed? |
| `engines` | 1 | 508 | Model engines: what actually runs a language model behind Lutin. |
| `environment` | 1 | 44 | English names for the environment variables of Lutin (plan step 3). |
| `exllamav3` | 1 | 696 | ExLlamaV3, driven by Lutin through TabbyAPI, its official OpenAI-compatible server (https://github.com/theroyallab/ta... |
| `exllamav3_catalog` | 1 | 298 | The ExLlamaV3 models: where to find them, and how to judge them for this machine. |
| `external_programs` | 1 | 343 | The external programs Lutin uses and many machines lack: **uv** (an isolated Python, MCP servers in Python, the ExLla... |
| `false_claims` | 1 | 163 | A model that tells instead of doing. |
| `find_tools` | 1 | 194 | Two small read-only tools that every reference assistant has: find files by NAME (like a glob), and calculate exactly. |
| `github` | 1 | 172 | The GitHub account (optional): lift the request limit of GitHub's API for EVERYTHING Lutin reads from GitHub. |
| `hardware` | 1 | 531 | Machine detection: graphics card and its memory, RAM, processor, disks. |
| `health` | 1 | 741 | PC health: memory, graphics card, disks; guards before each request; self-test. |
| `i18n` | 1 | 206 | Lutin's language: French or English, for the interface, the command line and the server messages. |
| `icons` | 1 | 63 | The icons the server hands out: the SVG logo and square PNG icons, drawn by hand when the file is missing. |
| `images` | 1 | 167 | Images attached to a message (screenshots, photos) for the models that can see. |
| `kv_cache` | 1 | 62 | How much memory the conversation cache of a model takes, read from its Hugging Face `config.json`. |
| `llamacpp_engine/` | 10 | 3,102 | llama.cpp (`llama-server`) and the external OpenAI-compatible servers (LM Studio, vLLM, Strata...). |
| `lmstudio` | 1 | 356 | LM Studio, driven by Lutin without its interface: the official installer of its daemon "llmster", then the `lms` comm... |
| `lmstudio_catalog` | 1 | 55 | The LM Studio models: where to find them, how to judge them for this machine. |
| `loaded_resources` | 1 | 827 | What is loaded in memory right now, and how to unload it: Ollama models, the llama.cpp server, ComfyUI, and the progr... |
| `local_ports` | 1 | 71 | Knowing at once that a local server (Ollama, ComfyUI, an engine on this machine) is not running. |
| `locations` | 1 | 475 | Where Lutin keeps its files, what each place weighs, and the Ollama models folder (visible and changeable). |
| `loop_detection` | 1 | 180 | Detect when the model goes round in circles, and get it out. |
| `low_end_mode` | 1 | 59 | The "small machine" mode: settings suited to a machine without a graphics card or with little memory, offered in one ... |
| `machines/` | 10 | 2,248 | Machines (decision D7): every Lutin is a node, with no separate agent. |
| `managed_models` | 1 | 372 | The models of the three servers Lutin manages behind its OpenAI-compatible engine: ExLlamaV3, LM Studio and Colibri. |
| `mcp` | 1 | 662 | MCP client (Model Context Protocol): plug an external tool server (Home Assistant, GitHub, files...) into the assistant. |
| `mcp_catalog` | 1 | 207 | The catalogue of MCP connectors: known servers, to connect in one click. |
| `mcp_demo` | 1 | 96 | Demonstration MCP server (stdio), to try the connectors without installing anything: `python -m lutin.mcp_demo`. |
| `memory_estimate` | 1 | 182 | Estimate BEFORE loading: the memory a model will take (weights + conversation + margin), where (graphics card, RAM), ... |
| `message_rules` | 1 | 118 | Sorting rules for incoming messages (email, X...): "if the message is like this, do that". |
| `migrate` | 1 | 449 | Take the data of another assistant into Lutin: conversations, memory, skills, settings, as chosen, overwriting nothin... |
| `mission` | 1 | 512 | Long missions: a big piece of work given to Lutin for hours ("build me a complete video game from this brief: code, t... |
| `model_catalog` | 1 | 80 | The model catalogue: a data file (never code), validated before use. |
| `model_compat` | 1 | 107 | Which catalogue models are compatible with the chosen engine, and why: the page NEVER offers a model the engine canno... |
| `model_discovery` | 1 | 177 | Browse Ollama's library: recent or popular models, without waiting for them to enter Lutin's catalogue. |
| `model_fit` | 1 | 258 | Does a model suit THIS machine? |
| `model_info` | 1 | 193 | What Ollama knows about a model (/api/show), to better judge the models the catalogue does not know (discovered in th... |
| `model_router` | 1 | 164 | The model router: pick the right model for the request, hiding nothing. |
| `model_selection` | 1 | 216 | Choice of models according to the machine. |
| `model_sources` | 1 | 551 | The models of an engine, the same way for every engine (ADR 0020, stage 2). |
| `model_variants` | 1 | 102 | The precision (quantisation) variants of an Ollama model: q4_K_M, q5_K_M, q8_0, fp16... |
| `modes` | 1 | 95 | Lutin's modes: what the "Mode" setting changes, in one place. |
| `net_guard` | 1 | 234 | Outbound web requests that cannot be turned against the local network (see docs/adr/0008-outbound-web-guard.md). |
| `news` | 1 | 441 | News with a small model: Lutin chains the steps itself. |
| `no_console` | 1 | 109 | Windows, Lutin without a console (tray icon, `pythonw`): no program started by Lutin may open a black window. |
| `notifications` | 1 | 271 | Notifications: tell the user on their phone or messaging app when a scheduled task has finished. |
| `observatory` | 1 | 133 | The observatory: what Lutin and its models did, kept to understand and debug. |
| `offline` | 1 | 182 | Strict offline mode: no connection to the Internet at all, only to this machine and the services the user configured. |
| `ollama_client` | 1 | 310 | Talk to Ollama (the engine that runs the models) and install it if needed. |
| `ollama_process` | 1 | 88 | Starting, stopping and restarting the Ollama process (needed when the models folder changes). |
| `ollama_registry` | 1 | 172 | Download a model from Ollama's library WITHOUT Ollama. |
| `ollama_shared_models` | 1 | 75 | The models already downloaded by Ollama, usable as they are by another engine (llama.cpp). |
| `openai_engine` | 1 | 369 | The "OpenAI-compatible" engine: llama.cpp server, LM Studio, vLLM, Strata... |
| `operations` | 1 | 73 | Operations that run inside one request (removing a model, deleting a conversation), shown in the activity bar of ever... |
| `outbound` | 1 | 136 | What leaves the machine: query cleaning and the log of searches sent to an outside service. |
| `page_preview` | 1 | 203 | Page preview: Lutin opens a page in a browser without a window (Chrome, Edge or Chromium, already installed), takes a... |
| `power` | 1 | 718 | Power (decision D8): wake a machine, shut it down (with consent), start Lutin when a session opens. |
| `produced_files` | 1 | 493 | Files produced during a conversation (PDF, Word, Markdown, video, sound...): a card under the message, with Open, Dow... |
| `progress_sheet` | 1 | 485 | The progress sheet: the memory of a very long conversation, kept in a file rather than summarised by the model. |
| `project_map` | 1 | 142 | The project map: the map of the files and of their functions, given to the model. |
| `prompt_layout` | 1 | 163 | Where each piece of context goes in a request to the model (ADR 0013). |
| `qr` | 1 | 273 | A QR code without dependency (byte mode, error correction M, versions 1 to 10: up to 213 bytes), to pair a phone by p... |
| `recall` | 1 | 687 | Rappel : recherche par mots dans les documents et les anciennes conversations. |
| `safe_commands` | 1 | 269 | Read-only commands the agent may run without asking the user (see docs/adr/0006-approval-free-commands.md). |
| `scheduled_tasks` | 1 | 486 | Scheduled tasks: a request that Lutin handles on its own at a fixed time ("each morning, summarise the repository cha... |
| `security` | 1 | 377 | The three access levels of Lutin and everything that enforces them. |
| `server/` | 8 | 1,171 | Lutin's HTTP server: the request handler (pages, JSON API, conversation stream). |
| `serving` | 1 | 208 | Serving Lutin: open the port, also listen on 127.0.0.1, write the console file, the sign-in page, and `main`, which s... |
| `settings_bounds` | 1 | 104 | Bounds of the numeric settings (resource guard, machine load, sampling), the functions that bring a stored value back... |
| `setup_wizard` | 1 | 430 | The first-time setup wizard (`lutin setup`): machine, security, locations, models, Ollama, downloads. |
| `startup` | 1 | 126 | Start the Lutin server: folders, security level, Ollama, and the checks of models and engines in the background. |
| `startup_news` | 1 | 57 | What the check at start-up found (see lutin.updates): a newer Lutin and model proposals, read from cache files, never... |
| `storage` | 1 | 721 | Memory, skills and conversations: reading, atomic writing, repair, safety backups. |
| `store` | 1 | 651 | The store of the conversations: one SQLite database, `donnees/lutin.db` (docs/adr/0017-conversations-in-sqlite.md). |
| `terminal_chat` | 1 | 180 | `lutin chat`: talk in the terminal, as in the web interface (same tools, same approvals, same history). |
| `text_extraction` | 1 | 580 | Text of documents (PDF, Word, LibreOffice, PowerPoint, Excel, HTML), without any dependency and without running anyth... |
| `thinking` | 1 | 95 | Separate the reflection of a model from its answer. |
| `third_party_skills` | 1 | 901 | Third-party skills: find, examine, install and update the skills published on GitHub (SKILL.md format, the open stand... |
| `tool_settings` | 1 | 186 | Settings of the basic tools (runner, reading, file search, disabled tools): one place, validated, applied without res... |
| `tool_table` | 1 | 128 | The tool table (plan step 5, item 3): for each tool the models can call, what it does to the world, in ONE place. |
| `tools/` | 14 | 2,108 | The agent's tools: list, read, search, write, edit, run a command, the images add-on, and the approvals asked of the ... |
| `tray` | 1 | 497 | Lutin in the Windows notification area (bottom right): no console window, only an icon. |
| `turn_runner` | 1 | 146 | One entry takes a seat for a turn, runs the turn and frees the seat, whoever launched it (ADR 0015). |
| `turn_state` | 1 | 154 | The state of the turns that are running (plan step 5, item 2). |
| `ui_translation` | 1 | 50 | Translation of the texts Lutin writes itself in its JSON answers and response events (never the conversation). |
| `updates` | 1 | 631 | Checks at start-up: is there an update of an installed model, or a better model for your machine? |
| `web/` | 1 | 909 | Web access (no key, no account): DuckDuckGo search and page reading, with the safeguards (local addresses refused, of... |
| `web_app` | 1 | 154 | The new interface (ADR 0002): the files Vite builds from `frontend/`, served under `/app/` and, since 1.0, at `/` (th... |
| `web_search` | 1 | 525 | Full web search: providers to choose from (SearXNG at home, Brave, Tavily, Exa or Perplexity with their key, then Duc... |
| `workspace_manager` | 1 | 415 | The working folders on the engine side: choose, add, remove, move, browse; and the takeover of the data of another as... |
| `workspaces` | 1 | 304 | Several working folders: several projects, one active at a time, and each conversation keeps its own. |

### Routes `/api/v1`

244 routes in 47 resources. Rights: session 125, configurator 106, local 7, read 6.

| Resource | Routes | Methods |
|---|---|---|
| `access` | 3 | GET 1, PATCH 2 |
| `actions-log` | 1 | GET 1 |
| `activity` | 1 | GET 1 |
| `addons` | 9 | GET 3, PATCH 2, POST 4 |
| `approval-rules` | 3 | DELETE 1, GET 1, POST 1 |
| `approvals` | 1 | POST 1 |
| `attachments` | 2 | GET 1, POST 1 |
| `background-jobs` | 5 | DELETE 1, GET 2, POST 2 |
| `backup` | 3 | GET 2, POST 1 |
| `bench` | 2 | GET 1, POST 1 |
| `calibration` | 4 | DELETE 1, GET 1, POST 2 |
| `conversations` | 26 | DELETE 4, GET 8, PATCH 4, POST 10 |
| `created-files` | 3 | GET 1, POST 2 |
| `devices` | 4 | DELETE 2, GET 1, POST 1 |
| `documents` | 2 | GET 2 |
| `engines` | 18 | DELETE 2, GET 9, PATCH 2, POST 5 |
| `git` | 3 | GET 1, POST 2 |
| `github` | 3 | GET 1, PATCH 1, POST 1 |
| `health` | 8 | DELETE 2, GET 3, POST 3 |
| `helper-programs` | 3 | DELETE 1, GET 1, POST 1 |
| `images` | 2 | GET 1, POST 1 |
| `language` | 2 | GET 1, PATCH 1 |
| `locations` | 1 | GET 1 |
| `lutin` | 7 | GET 2, PATCH 1, POST 4 |
| `machine` | 4 | GET 2, POST 2 |
| `machines` | 20 | DELETE 2, GET 6, PATCH 2, POST 10 |
| `mcp-catalog` | 2 | GET 1, POST 1 |
| `mcp-connectors` | 6 | DELETE 1, GET 1, PATCH 1, POST 3 |
| `memory` | 2 | GET 1, PATCH 1 |
| `missions` | 7 | DELETE 1, GET 1, POST 5 |
| `models` | 17 | DELETE 2, GET 8, PATCH 1, POST 6 |
| `node` | 8 | DELETE 1, GET 1, PATCH 3, POST 3 |
| `notes` | 3 | DELETE 1, GET 1, POST 1 |
| `notification-channels` | 4 | DELETE 1, GET 1, POST 2 |
| `offline` | 3 | DELETE 1, GET 1, POST 1 |
| `project-commands` | 2 | GET 2 |
| `projects` | 11 | DELETE 1, GET 4, PATCH 1, POST 5 |
| `scheduled-tasks` | 6 | DELETE 1, GET 1, PATCH 1, POST 3 |
| `search-by-meaning` | 2 | GET 1, POST 1 |
| `settings` | 3 | GET 1, PATCH 2 |
| `setup` | 2 | GET 1, POST 1 |
| `skills` | 5 | DELETE 1, GET 2, PATCH 1, POST 1 |
| `speed-test` | 2 | GET 1, POST 1 |
| `status` | 1 | GET 1 |
| `takeover` | 2 | POST 2 |
| `third-party-skills` | 12 | DELETE 2, GET 6, POST 4 |
| `web-search` | 4 | GET 1, PATCH 1, POST 2 |

### Tests

185 test files (one process each, `tests/lancer_tests.py`), 2534 `test_` methods; 6 files mention a real browser (Chrome).

### Stores

SQLite (`store`, schema version 1):
- `store`: `conversations`, `messages`, `options`, `migrations`, `search`

55 JSON, JSONL or database file names written as literals (settings, state, catalogues, logs):

| File | Modules that name it |
|---|---|
| `.lutin-skill.json` | `third_party_skills` |
| `.lutin.json` | `exllamav3` |
| `_tour.json` | `change_review`, `tools` |
| `addon.json` | `addons` |
| `addons.json` | `addons` |
| `appareils.json` | `startup` |
| `approval_rules.json` | `approval_rules` |
| `approvals.json` | `approval_rules` |
| `bench.json` | `cli`, `core`, `setup_wizard`, `startup` |
| `bench_historique.jsonl` | `bench` |
| `bench_moteurs.json` | `engine_bench` |
| `build.json` | `web_app` |
| `calibrage.json` | `calibration` |
| `catalogue.json` | `cli`, `setup_wizard`, `startup`, `updates` |
| `config.json` | `backup`, `cli`, `config`, `exllamav3`, `exllamav3_catalog`, `i18n`, `kv_cache`, `startup`, `updates` |
| `console.json` | `client`, `serving` |
| `conversations.json` | `auto_reply` |
| `conversations_importees.json` | `machines` |
| `derniere-verification.json` | `updates` |
| `dossier_modeles_vu.json` | `locations` |
| `etat.json` | `addons_mail`, `addons_telegram`, `addons_x`, `background_jobs` |
| `fichiers_crees.json` | `produced_files` |
| `flux.json` | `addons` |
| `gabarits.json` | `agent` |
| `github.json` | `github` |
| `infos-modeles.json` | `model_info` |
| `journal-actions.jsonl` | `action_log`, `backup`, `cli` |
| `lutin-version.json` | `updates` |
| `lutin.db` | `cli`, `store` |
| `machines.json` | `machines` |
| `manifeste.json` | `backup` |
| `mcp.json` | `mcp` |
| `mcp_catalogue.json` | `mcp_catalog` |
| `mesures_moteurs.json` | `engine_metrics` |
| `missions.json` | `mission` |
| `modeles.json` | `agent`, `backup`, `model_catalog` |
| `moteurs.json` | `docker_engines`, `engine_catalog`, `llamacpp_engine` |
| `moteurs_catalogue.json` | `engine_catalog` |
| `moteurs_maj.json` | `engine_updates` |
| `noeud.json` | `machines` |
| `notifications.json` | `notifications` |
| `observatoire.jsonl` | `observatory` |
| `planifie.json` | `scheduled_tasks` |
| `propositions.json` | `startup`, `updates` |
| `recherche.json` | `web_search` |
| `reglages.json` | `api_v1`, `backup`, `core`, `migrate`, `storage` |
| `resultats.jsonl` | `background_jobs` |
| `reveils.json` | `machines` |
| `secrets.json` | `addons` |
| `setup.json` | `api_v1`, `colibri` |
| `skills_origine.json` | `machines` |
| `skills_sources.json` | `third_party_skills` |
| `sorties.jsonl` | `outbound` |
| `travaux.json` | `background_jobs` |
| `version.json` | `exllamav3` |

### Interface

Files under `frontend/src`: `(top)` 2, `components` 67, `lib` 73, `screens` 6, `styles` 2; 29 Vitest files (`*.test.ts`).

### Runtime dependencies

`dependencies = []` in `pyproject.toml`.
