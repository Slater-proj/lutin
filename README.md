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

**Lutin is an AI assistant that runs on your own computer, and sets itself up.** No account, no subscription, no telemetry. It looks at your
machine, **chooses the models that fit**, installs them with their engine, then works with you: it talks, searches the web and cites its pages, writes
documents and small applications, changes the files of a folder you choose, **always with your approval**. In English and French, in the browser,
on the phone and in the terminal.

<p align="center">
  <img src="assets/capture-app-creation.png" alt="A conversation on the left; on the right, the page Lutin has just made: a chart of photos per month with three buttons for the years" width="94%">
</p>

<p align="center">
  <a href="#get-started">Get started</a> · <a href="#what-it-does">What it does</a> · <a href="#on-a-modest-machine">Modest machine</a> ·
  <a href="#security-in-brief">Security</a> · <a href="docs/README.md">Documentation</a>
</p>

> **The stable version is 2.2; this page shows 3.0, in preparation** (`rc` channel). The commands below install the stable version; to try 3.0,
> take the installer of its pre-release in the [releases](https://github.com/Slater-proj/lutin/releases), once it is there, or the image `:next`. Your data is
> migrated only when you agree, with a backup, and can go back ([ROLLBACK](docs/ROLLBACK.md)). Tested on Windows and Linux; macOS, AMD and Intel
> cards are not verified yet: [what is and what is not](docs/DECISIONS.md#known-but-not-verified).

## Get started

1. **Install**, without administrator rights. [The installer](https://github.com/Slater-proj/lutin/releases/latest) for Windows, or one command:
   ```powershell
   irm https://raw.githubusercontent.com/Slater-proj/lutin/main/installateur/install.ps1 | iex
   ```
   Linux and macOS (Python 3.12 or later):
   ```bash
   curl -fsSL https://raw.githubusercontent.com/Slater-proj/lutin/main/installateur/install.sh | bash
   ```
2. **Press Enter.** Your browser opens. **Set Lutin up for me** says what will be installed and how big it is, then does it all after one yes.
3. **Talk to it.** “Make a page that…”, “Search the web for…”, “Fix this file”: every change and every command waits for your approval.

For a server or a NAS: [Docker](#installation).

## What it does

### Research in depth, with proof

A question becomes a plan you can change; Lutin reads the pages one by one, writes a report and checks each claim against the passage it cites. A
click on a number opens that passage. Sentences without a source are counted, not hidden.

<p align="center">
  <img src="assets/capture-app-research.png" alt="A research report open beside the conversation, each sentence followed by the number of its source" width="94%">
</p>

### Create beside the conversation

A letter, a web page, a diagram, a script: the creation opens in a panel, with its last versions. Select a passage and ask for a change of that
passage only. A page runs in a closed frame, with no access to your data.

### Work on your files, without surprises

The differences are shown before each change, and each change is kept or put back, file by file. The last ten turns can be undone too.

<p align="center">
  <img src="assets/capture-app-compare.png" alt="A changed file, before on the left and now on the right, the changed letters marked, with the buttons Keep and Undo this file" width="94%">
</p>

### Say what your machine can carry

Before any download: where the model goes (graphics card, memory, SSD), which precision to take, the speed to expect. A measure on your machine
then corrects the estimate. “Automatic” picks the model for each question.

<p align="center">
  <img src="assets/capture-app-models.png" alt="The recommended models: Qwen 4 with the precisions to choose from, the space it takes on the graphics card, in memory and on the disk, and the speed to expect" width="94%">
</p>

### And also

<!-- WHY-LUTIN: differentiators table. Keep every row true and tied to something docs/v3/ROADMAP_V3.md marks as done. -->

| | |
|---|---|
| **A memory you read and correct** | Each note has its author, its source and its history. What Lutin learns waits for your validation. |
| **The map of a project** | Its topics, conversations and decisions, drawn; the model consults it instead of asking you everything again (off by default). |
| **It works while you are away** | Scheduled tasks, long missions, goals never called done without evidence; the result on Gotify, ntfy, Telegram or a webhook. |
| **All your computers, one assistant** | The laptop uses the graphics card of the desktop, continues its conversations and wakes it up, **if you accepted it on the desktop** ([how](docs/CLUSTER_ARCHITECTURE.md)). |
| **Your engine, your choice** | Ollama, llama.cpp, LM Studio, ExLlamaV3, Colibri or any OpenAI-compatible server, installed, updated and compared. |
| **Online models, if you want them** | Five providers with your key. A card shows the exact text before it goes, known secrets are masked, the budget is a limit, the Log keeps what left. |
| **Extensible, safely** | MCP connectors, Telegram, mail, ComfyUI, skills: off until you turn them on, and looked into before they are copied. |
| **Your history comes with you** | ChatGPT, Claude, a Claude Code project or another assistant, one category at a time, nothing overwritten. |
| **Agents as a team** | Experimental and off: 1 to 4 agents, each in its own copy of the project, whose work you review. Nothing says yet that a team does better than one. |

Everything, with what was tried and what was not: [FEATURES](docs/FEATURES.md) · [CHANGELOG](CHANGELOG.md) · [roadmap](docs/v3/ROADMAP_V3.md).

## On a modest machine

Lutin is made for a card of 4 GB, or no card at all, as much as for a large one. What to ask of each size of model:

| Model | For what |
|---|---|
| `qwen3:1.7b` | short answers, at once |
| `granite4:tiny-h` | the everyday model of a small card: files, web, deep research |
| `qwen3:8b` | more careful texts and code, with some patience on a small card |

Lutin says the speed to expect on yours before it downloads anything, and a measure takes a minute. A small model is wrong more often than a
large one: Lutin catches some of its mistakes (a source left out, a “done” with nothing done), not all.
[What was tried, and what small models get wrong](docs/VALIDATION.md#tried-with-real-models).

## Installation

| | |
|---|---|
| **Windows** | `lutin-setup-*.exe` or the command [above](#get-started); Python is brought if needed |
| **Linux, macOS** | the command [above](#get-started), with Python 3.12 or later |
| **Docker** | one image with Lutin alone; the page installs the engine ([docs/DOCKER.md](docs/DOCKER.md)) |

```bash
docker run -d --name lutin -p 127.0.0.1:8777:8777 -v lutin-data:/data -v lutin-models:/models -v lutin-engines:/engines -v "$PWD/workspace":/workspace ghcr.io/slater-proj/lutin:latest
```

The installer puts Lutin in its own environment and adds the `lutin` command. Four Python dependencies, pinned and checked by hash. Running it again is
safe: it updates without touching your settings, conversations or models. Without a screen, or if you prefer the terminal, `lutin setup` asks the
same questions there.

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
