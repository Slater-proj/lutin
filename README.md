<p align="center">
  <img src="assets/banner.svg" alt="Lutin: your AI assistant, at home" width="100%">
</p>

<p align="center"><b>English</b> · <a href="README.fr.md">Français</a></p>

<p align="center">
  <a href="https://github.com/Slater-proj/lutin/actions/workflows/release.yml?query=branch%3Amain"><img alt="Tests" src="https://github.com/Slater-proj/lutin/actions/workflows/release.yml/badge.svg?branch=main"></a>
  <a href="https://github.com/Slater-proj/lutin/releases/latest"><img alt="Latest version" src="https://img.shields.io/github/v/release/Slater-proj/lutin?label=version&color=2fc08f"></a>
  <img alt="Python 3.12+" src="https://img.shields.io/badge/python-3.12%2B-2fc08f">
  <img alt="Dependencies: few, pinned and hashed" src="https://img.shields.io/badge/dependencies-few%2C%20pinned-2fc08f">
  <a href="LICENSE"><img alt="MIT licence" src="https://img.shields.io/badge/licence-MIT-2fc08f"></a>
</p>

**Lutin is an AI assistant that runs on your own computer.** No account, no subscription, no telemetry: your conversations, your files and your
models stay at home, and a strict offline mode guarantees it. Lutin looks at your graphics card, memory and disks, **chooses the models that fit**,
installs them and the engine that runs them, then works with you in the browser or the terminal: it reads, searches and changes the files of a
folder you choose, **always with your approval**. In English and French, from the interface to the command line.

<p align="center">
  <img src="assets/capture-app-chat.png" alt="The Chat of Lutin: a conversation in which it read a file, fixed a typo and offers to undo" width="94%">
</p>

> **Version 2.2 is the current stable release; 3.0 is in preparation** (release candidates on the `rc` channel, not published yet). What this
> page shows is 3.0: see [What's new in 3.0](#whats-new-in-30). Your data is migrated only when you agree, with a backup, and can go back
> ([ROLLBACK](docs/ROLLBACK.md)). Tested on Windows and Linux in CI; macOS, AMD and Intel cards are not
> verified yet: [what is verified and what is not](docs/DECISIONS.md#known-but-not-verified) and [the compatibility matrix](docs/v2/COMPATIBILITY.md).

**Quick start**, three steps:

1. **Install.** Windows (PowerShell): `irm https://raw.githubusercontent.com/Slater-proj/lutin/main/installateur/install.ps1 | iex` ·
   Linux / macOS: `curl -fsSL https://raw.githubusercontent.com/Slater-proj/lutin/main/installateur/install.sh | bash` · Docker: [below](#installation).
2. **Run `lutin`** and press Enter. It opens http://127.0.0.1:8777/ in your browser and looks at your machine: **Set Lutin up for me** says what it will install and how big it is, then does it all after one yes.
3. **Talk to it.** Pick a folder to work in, ask for something; every file change or command waits for your approval.

## Why Lutin

<!-- WHY-LUTIN: differentiators table. Keep every row true and tied to something PROGRESS.md marks as done. -->

| | |
|---|---|
| **It chooses for you** | For each role (general, fast, creative, code, images), the best model that fits in your memory, with one sentence on why. A built-in benchmark measures speed, tool use, code and instructions **on your machine** instead of guessing. |
| **Your engine, your choice** | Ollama, llama.cpp, LM Studio, ExLlamaV3, Colibri or any OpenAI-compatible server: Lutin installs, starts, updates and compares them, and offers only those that can run here. |
| **You stay in control** | Every file change and every command waits for your approval, with the differences shown. The last ten turns can be undone, with snapshots, an action log, rules for what may run without asking, one-click backups. |
| **A memory you can read and correct** | Each note has its author, its source and its history; a check-up finds duplicates and contradictions without a model; export and import. What Lutin learns waits for your validation. |
| **At home, really** | Three access levels (this machine only, your local network with a pairing code, behind your proxy), strict offline mode, no telemetry, no account. |
| **All your computers, one assistant** | Pair your PCs: use the models of the one with the big graphics card from your laptop, continue a conversation it holds, wake it up and switch it off. Nothing is granted from afar: each right is asked, then accepted on the machine concerned. |
| **It works while you are away** | Scheduled tasks (cron rules too), long missions carried out alone, goals never called done without evidence, recovery after a crash, and the result sent to Gotify, ntfy, Telegram or a webhook. |
| **Extensible, safely** | MCP connectors, add-ons (Telegram, mail, ComfyUI…) and third-party skills are off until you turn them on, reach only the sites they declare, and are looked into before anything is copied. |
| **Your context, kept** | Bring your ChatGPT or Claude history in, take over a Claude Code project (`CLAUDE.md`, `.claude/`) or the data of another assistant, one category at a time, nothing overwritten; keep your prompts under `/name`. |
| **Private when you want it** | A temporary chat that is never stored, and a conversation shared as one self-contained HTML file: no script, nothing fetched from outside. |
| **Easy to install** | One command on Windows, one on Linux, or one Docker image (Lutin alone; the page installs the engine). Its Python dependencies are few, pinned and checked by hash; running the installer again changes nothing that works. |

## What's new in 3.0

- **Larger models on a modest machine.** Before any download, Lutin shows where a model would go (graphics card, memory, SSD), which precision to
  take, the length of conversation it leaves and the speed to expect; it starts llama.cpp with the settings of that plan. A measure on your
  machine then corrects the estimates.
- **Online models, only if you want them.** Anthropic, OpenAI, OpenRouter, Gemini or Mistral with your own key. Nothing leaves by itself: each
  project says what it lets out, a card shows the exact text before it goes until you allow the project, known secrets are masked, e-mails,
  phone and account numbers are replaced by false ones and put back in the answer (names are not), a month's budget is a limit, and the **Log** keeps what left.
- **Every change kept, compared or put back**, file by file, with both versions side by side.
- **A new interface**: conversations, map, projects, memory, agents, automations, models, machines, extensions and log each have their place; one
  queue for what waits for you; panels at the width you like; light and dark; made for a phone too, where it installs as an app.
- **Keys and tokens encrypted** in one store, with the protection of your system or a master password.
- **Experimental, off by default**: a team of 1 to 4 agents, each in its own copy of the project, whose plan you edit and whose work you review;
  Aider, Claude Code (with an API key) or Codex can be one of them. Nothing measured yet says that a team does better than one agent.

The details, with what was tried and what was not: [FEATURES](docs/FEATURES.md) and the [roadmap](docs/v3/ROADMAP_V3.md).

## What's new in 2.2

The list with every detail is in the [CHANGELOG](CHANGELOG.md); the plan behind it in [docs/v2/PLAN_2_2.md](docs/v2/PLAN_2_2.md).

- **The map of a project** (off until you turn it on, Map): while the machine is idle, Lutin summarises a project's
  topics and conversations, drawn as a constellation; the model consults it, reads the exact source again before it states a fact, and
  keeps the decisions taken. A local model no longer needs the whole project repeated to it.
- **Ctrl+K** reaches any screen, setting, conversation, project or model; the sources of an answer open beside it; one bar at the top
  follows every download and installation, whatever started it.
- **From a script**: images in the OpenAI-compatible endpoint, a batch mode (`lutin batch`), permissions per project, and
  [a page with examples that the tests run](docs/SCRIPTING.md).
- **A review of every button**: nothing typed is lost, destructive actions ask once more, a device without the right sees why, and
  every screen was looked at wide and narrow, light and dark.

## What's new in 2.0

Everything here is written down, with its tests, in [docs/v2/PROGRESS.md](docs/v2/PROGRESS.md); what is not done is listed there too.

- **Memory you can read and correct**: one durable store, each note with its author, source and history; a memory centre (search, change, go
  back to a version, forget, delete for real), a check-up that finds duplicates and contradictions without a model, export and import of a
  project's memory, and a search through past messages. What Lutin learns (notes, skills) waits for your validation. Projects carry their own
  instructions, model and memory.
- **Work that lasts**: the last ten turns of a conversation can be undone, an optional « plan first » step shows the plan before the work,
  missions and scheduled tasks share one task model with budgets and recovery after a crash, scheduled tasks accept cron rules, recipes are
  saved tasks with parameters and checks, and `lutin run "task"` runs one from the terminal.
- **Safer execution**: one decision for every command, a minimal environment for what Lutin starts, limits on memory and processes, long
  commands followed in the background with their output and a cancel, ephemeral copies of a project merged file by file, snapshots, and an
  optional Docker workspace. Third-party skills wait in quarantine; content read from outside is checked for hidden instructions.
- **Diagnostics**: replay of a stored conversation, local metrics, a view of followed jobs and workspaces, and an optional trace export
  (off by default, to your own collector). Nothing leaves your machine unless you turn it on.
- **Goals and heartbeats**: a persistent goal is checked at every cycle and is never called done without evidence (it can also run your
  check commands); it is read-only unless you make it autonomous, and starts only from the page. Heartbeats are periodic read-only checks in an
  idle conversation, off by default; what needs attention shows in the conversation (and on Telegram if that add-on is on).
- **More control over models and files**: a different model per function (summaries, search, vision, memory…), an experimental tool grammar
  for llama.cpp (off by default), a capability bench, and a deletion dialog that offers to trash the files a conversation created (only
  unchanged ones, each ticked by you). Followed jobs are re-attached after a crash, but closing Lutin cleanly still stops them all.
- **An API centre and an OpenAI-compatible endpoint**: Machines > API gathers address, access level and tokens. The endpoint is off by
  default, has its own tokens and is a plain door to the models, with no tools, memory, files or thinking.
- **A paired device only reads** unless its owner gave it the write right.

Moving to 2.0: [MIGRATION](docs/v2/MIGRATION_AND_ROLLBACK.md) (what changes in your data, how to go back) and the
[CHANGELOG](CHANGELOG.md) (what changed for you).

## A look at the interface

<p align="center">
  <img src="assets/capture-app-models.png" alt="The recommended models: Qwen 4 with the precisions to choose from, the space it takes on the graphics card, in memory and on the disk, and the speed to expect" width="94%">
</p>

**Models**: those that suit this machine, and for each one where it goes and how fast it should answer, before anything is downloaded; the
whole catalogue, the installed models, the measures, the engines and the online providers.

<p align="center">
  <img src="assets/capture-app-map.png" alt="The map of a project: the project at the centre, its topics, its conversations around them and its decisions" width="94%">
</p>

**Map** (off until you turn it on): the topics, the conversations and the decisions of a project. A click opens an element, a right click shows what can be done with it.

<p align="center">
  <img src="assets/capture-app-compare.png" alt="A changed file, before on the left and now on the right, with the changed letters marked and the buttons Keep and Undo this file" width="94%">
</p>

**Changes**: what each request did to your files, side by side; keep a file or put it back, and go on to the next one.

## Several computers, one assistant

Lutin on your laptop can use the engine of the desktop that has the graphics card. On the desktop, **Machines › Lend this machine**
gives a one-time code; on the laptop, **Machines** pairs with it. From then on:

- the Chat offers the models of each machine that answers, under its name; if it goes off, this machine answers instead, without a word lost;
- a conversation held by the desktop can be continued from the laptop, with its files, tools and approvals staying on the desktop;
- the desktop can be woken up (Wake-on-LAN), updated or switched off from the laptop, **only if its owner allowed it on the desktop itself**.

How it works and what crosses the network: [docs/CLUSTER_ARCHITECTURE.md](docs/CLUSTER_ARCHITECTURE.md).

## Installation

Nothing to install first on Windows (the installer brings Python if needed); on Linux and macOS you need Python 3.12 or later. No administrator
rights.

**Windows**: `lutin-setup-*.exe` from the [latest release](https://github.com/Slater-proj/lutin/releases/latest), or in PowerShell:
```powershell
irm https://raw.githubusercontent.com/Slater-proj/lutin/main/installateur/install.ps1 | iex
```

**Linux / macOS**
```bash
curl -fsSL https://raw.githubusercontent.com/Slater-proj/lutin/main/installateur/install.sh | bash
```

**Docker** (server, NAS): one image with Lutin alone; the page installs the engine you pick into `/engines` — [docs/DOCKER.md](docs/DOCKER.md)
```bash
docker run -d --name lutin -p 127.0.0.1:8777:8777 -v lutin-data:/data -v lutin-models:/models -v lutin-engines:/engines -v "$PWD/workspace":/workspace ghcr.io/slater-proj/lutin:latest
```

The installer puts the latest version in a private environment, adds the `lutin` command, then starts the **guided setup**: language, a look at
your machine, who may use Lutin, where the folders and models go, the recommended models, and the engine if needed. Running it again is safe: up
to date, it changes nothing; otherwise it updates without touching your settings, conversations or models.

## In the terminal

| Command | Role |
|---|---|
| `lutin` | starts Lutin and opens it in the browser |
| `lutin chat` | chat in the terminal; `lutin chat "question"` for a direct answer |
| `lutin run "task"` | one task with nobody to answer: what asks for an approval is refused and said; `--json` prints the events (NDJSON) then a `result` line; exit code 0 done, 1 failed, 2 Lutin not running, 3 something was refused; `--auto-writes`, `--auto-commands` to allow them |
| `lutin batch "instruction" --folder … --output …` | one instruction applied to many files, one answer file each ([batch mode](docs/SCRIPTING.md#4-the-batch-mode)); `lutin batch-status <id>` says where it is |
| `lutin models` | the models recommended for your machine, install, remove, update |
| `lutin bench [model]` | measure a model here: speed, tools, code, French, instructions |
| `lutin update` | update Lutin and look for model updates |
| `lutin offline on\|off\|status` | strict offline mode |
| `lutin log` | what Lutin changed or ran, with which approval and for whom |
| `lutin backup` · `lutin restore` | export or put back your data as a `.zip` |
| `lutin pin` · `lutin devices` · `lutin security` | access from your other devices |
| `lutin import-project <folder>` | take over a Claude project |
| `lutin migrate <folder or .zip>` | take over the data of another assistant |
| `lutin language [fr\|en\|auto]` | the language of the application |
| `lutin doctor` | a diagnosis to paste into a problem report (no personal content) |

Every command has an English name; the older French names still work as aliases. `lutin --help` explains them in your language.

## From a script

Four doors let a program use Lutin without its page, each documented with examples that the tests run:
[docs/SCRIPTING.md](docs/SCRIPTING.md).

- **The OpenAI endpoint** `/v1` (off by default): editors, notebooks and OpenAI client libraries use the models of this
  machine, text and images, with a token you make and can revoke; no tool, no file, no memory.
- **The API** `/api/v1`: everything the page does, for a program on this machine that reads the console file.
- **The command line**: `lutin run "task" --json` for one task with nobody to answer, and the other commands above.
- **The batch mode**: one instruction applied to many files, one answer file each and a `results.jsonl`
  (`lutin batch` or `POST /api/v1/batches`).

## Security in brief

| Level | Who can reach Lutin | Protection |
|---|---|---|
| 1. This machine | you, on this computer | listens on `127.0.0.1` only; page token; host name and origin checked |
| 2. Local network | the devices you paired | a 6-digit pairing code (10 min, 5 attempts), a session per device you can revoke |
| 3. Proxy | what your proxy lets through | an identity is trusted only from the proxy address you declared |

At levels 2 and 3 the automatic approvals are off. In strict offline mode only this machine and its engine are reached. Details:
[docs/SECURITY.md](docs/SECURITY.md) · what was reviewed and what is open: [docs/SECURITY_AUDIT.md](docs/SECURITY_AUDIT.md) · what Lutin may
contact: [docs/PRIVACY.md](docs/PRIVACY.md) · updating and going back: [docs/ROLLBACK.md](docs/ROLLBACK.md).

## Where are my files?

| What | Windows | Linux |
|---|---|---|
| Configuration, memory, conversations, log | `%APPDATA%\Lutin` | `~/.config/lutin`, `~/.local/share/lutin` |
| Cache (can be deleted) | `%LOCALAPPDATA%\Lutin\cache` | `~/.cache/lutin` |
| Workspace folders | the ones you chose (`~/Lutin` by default) | same |

`LUTIN_HOME=<folder>` puts everything in a single folder (portable mode). `LUTIN_CONFIG` is set by Lutin itself for the programs it starts: to use another configuration, choose its folder with `LUTIN_HOME`.

## Documentation

Everything by topic: [docs/README.md](docs/README.md) — what Lutin does ([FEATURES](docs/FEATURES.md)), the models ([MODELS](docs/MODELS.md)),
Docker ([DOCKER](docs/DOCKER.md)), several computers ([CLUSTER_ARCHITECTURE](docs/CLUSTER_ARCHITECTURE.md)), checks on real hardware
([VALIDATION](docs/VALIDATION.md)).

## Building and contributing

```bash
python tests/run_tests.py                        # every test, one process per file (Chrome is used when it is installed)
python -m pip install ruff && python -m ruff check src tests tools
cd frontend && npm ci --ignore-scripts && npm run check && npm test && npm run build   # the new interface, into src/lutin/web/app/
python tools/captures.py                            # the screenshots of this page, from a demonstration server with no real data
```

How it is built is written down: [the architecture of 2.0](docs/v2/ARCHITECTURE.md), [the versioned API](docs/modernization/API_V1.md),
[the decision records](docs/adr/README.md), and the [history of 1.x](docs/modernization/PLAN.md). Every merge into `main` publishes a version (tag,
GitHub Release, Docker images): [docs/PUBLISHING.md](docs/PUBLISHING.md). Contributions in English or French are welcome:
[CONTRIBUTING.md](CONTRIBUTING.md).

## Licence

MIT. Lutin ships no model: each model keeps its own licence, shown in the catalogue.
