**English** · [Français](REFERENCE.fr.md)

# Reference

What one looks up once Lutin is installed: the commands, the doors for a script, the levels of security, the folders, how to build it.
To discover Lutin: [the README](../README.md).

## In the terminal

| Command | Role |
|---|---|
| `lutin` | opens Lutin: [the console](#the-console) here, the page in the browser |
| `lutin serve` | the server alone, without the console (service, script) |
| `lutin chat` | the console without opening the browser; `lutin chat "question"` for a direct answer |
| `lutin run "task"` | one task with nobody to answer: what asks for an approval is refused and said; `--json` prints the events (NDJSON) then a `result` line; exit code 0 done, 1 failed, 2 Lutin not running, 3 something was refused; `--auto-writes`, `--auto-commands` to allow them |
| `lutin batch "instruction" --folder … --output …` | one instruction applied to many files, one answer file each ([batch mode](SCRIPTING.md#4-the-batch-mode)); `lutin batch-status <id>` says where it is |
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

### The console

`lutin` opens a console in the terminal: the server starts behind it (or the one that already runs is joined), and the page opens in the
browser when the machine has a screen. Leaving with Ctrl+C twice stops the server this console started, never another one. In a service, a script
or a pipe, `lutin` still starts the server alone, like `lutin serve`.

| In the console | What it does |
|---|---|
| type, then Enter | your message; Alt + Enter (or `\` at the end) goes to the next line, ↑ brings back what you sent |
| Esc | stops the answer; what is written is kept |
| `/new` · `/conversations` | begin a conversation, or take one up again (typing searches) |
| `/model` · `/download` | the model that answers, or a new one suited to this machine, with its progress |
| `/place` · `/settings words` | where this conversation is answered (here or online), and every setting, found by words, explained, then changed |
| `/files` | the files of the last request: open one, or put them all back |
| `/folder` · `/attach file` | where Lutin works (the folder you are in can be added), a file for the next message |
| `/mode` · `/think` | general, technical, writing, research or chat; let the model think first |
| `/state` · `/page` · `/help` · `/quit` | the machine and the engine, the page, every key, the way out |

Before it writes a file or runs a command, Lutin shows the whole change and waits: Enter allows, Esc refuses. The commands have their French
names too. Colours go away with `NO_COLOR=1`. When an answer meets a limit, the console offers the setting to change and goes on after your yes; when a
request would go online, it asks first, and can show word for word what would leave. The first start asks the few choices that matter most.

**On Linux, without a screen.** Everything needed every day is in the terminal: installing, choosing and downloading models, talking with the
tools and the approvals, the settings, the files made, and the commands above (backup, tasks in a script, batches, benchmarks, update). What needs a page to be seen stays in the
page: agents, automations, the map, the memory centre, creations, deep research. A page Lutin made has an address to open in the browser of another device. `/page` gives the one line to type on
your own computer to open it through SSH, without opening the server to the network.

## From a script

Four doors let a program use Lutin without its page, each documented with examples that the tests run:
[SCRIPTING.md](SCRIPTING.md).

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
| 2. Local network | the devices you paired | a 6-digit pairing code (10 min, 5 attempts), a session per device (30 days without use, one year at most) you can revoke |
| 3. Proxy | what your proxy lets through | an identity is trusted only from the proxy address you declared |

Automatic approvals are unticked by default at every level and set per conversation: whoever is admitted can tick them. In strict offline mode only this machine and its engine are reached. Details:
[SECURITY.md](SECURITY.md) · what was reviewed and what is open: [SECURITY_AUDIT.md](SECURITY_AUDIT.md) · what Lutin may
contact: [PRIVACY.md](PRIVACY.md) · updating and going back: [ROLLBACK.md](ROLLBACK.md).

## Where are my files?

| What | Windows | Linux |
|---|---|---|
| Configuration, memory, conversations, log | `%APPDATA%\Lutin` | `~/.config/lutin`, `~/.local/share/lutin` |
| Cache (can be deleted) | `%LOCALAPPDATA%\Lutin\cache` | `~/.cache/lutin` |
| Workspace folders | the ones you chose (`~/Lutin` by default) | same |

`LUTIN_HOME=<folder>` puts everything in a single folder (portable mode). `LUTIN_CONFIG` is set by Lutin itself for the programs it starts: to use another configuration, choose its folder with `LUTIN_HOME`.

## Building and contributing

```bash
python tests/run_tests.py                        # every test, one process per file (Chrome is used when it is installed)
python -m pip install ruff && python -m ruff check src tests tools
cd frontend && npm ci --ignore-scripts && npm run check && npm test && npm run build   # the new interface, into src/lutin/web/app/
python tools/captures.py && python tools/film.py && python tools/console_picture.py      # the pictures of the README, from a demonstration server with no real data
```

How it is built is written down: [the architecture of 2.0](v2/ARCHITECTURE.md), [the versioned API](modernization/API_V1.md),
[the decision records](adr/README.md), and the [history of 1.x](modernization/PLAN.md). Every merge into `main` publishes a version (tag,
GitHub Release, Docker images): [PUBLISHING.md](PUBLISHING.md). Contributions in English or French are welcome:
[CONTRIBUTING.md](../CONTRIBUTING.md).
