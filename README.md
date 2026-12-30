<p align="center">
  <img src="assets/banner.svg" alt="Lutin: your AI assistant, at home" width="100%">
</p>

<p align="center"><b>English</b> · <a href="README.fr.md">Français</a></p>

<h3 align="center">A real AI on your own computer. Free, private, ready in one click.</h3>

<p align="center">
  Talk to it as you would to someone. Lutin writes, searches, sums up, makes pages and sorts your files.<br>
  Your conversations and documents stay at home. No account, no subscription.
</p>

<p align="center">
  <a href="https://github.com/Slater-proj/lutin/releases/latest"><img alt="Download for Windows" src="https://img.shields.io/badge/Download-for%20Windows-2fc08f?style=for-the-badge"></a>
  <a href="#installation"><img alt="Linux, macOS or Docker" src="https://img.shields.io/badge/Linux%20%C2%B7%20macOS%20%C2%B7%20Docker-see%20here-15433a?style=for-the-badge"></a>
</p>

<p align="center">
  <picture>
    <source media="(prefers-reduced-motion: reduce)" srcset="assets/capture-app-creation.png">
    <img src="assets/demo.png" alt="Lutin is asked for a page that shows the photos taken each month; it makes it beside the conversation, and the year buttons change the chart" width="100%">
  </picture>
</p>

## Why Lutin?

| 🏠 At home | ✨ Nothing to set up | 🤝 You decide |
|---|---|---|
| The AI runs on your computer. Your conversations and documents stay there, and Lutin works without the Internet too. | Lutin looks at your machine, picks the AI that suits it, installs it, and tells you when there is a better one. You do not need to know what a “model” is. | Before it changes a file or runs a command, it shows you what it is about to do and waits for your approval. And you can go back. |

## What can I ask?

- 💌 “Help me answer this e-mail, politely but firmly.”
- 📄 “Sum up this 40-page PDF in five points.”
- 🔎 “Which heat pump for a house of 100 m²? Search, and give your sources.”
- 🎨 “Make me a page with a timer for my revision.”
- 🗂️ “Look at this folder and suggest how to sort it.”
- ⏰ “Every Monday at 8, prepare the menu of the week and the shopping list.”
- 💻 “Find out why this script crashes, and fix it.”

In English or French, typed or spoken, on the computer or on your phone.

## Installation

**Windows**: [download the installer](https://github.com/Slater-proj/lutin/releases/latest) (`lutin-setup-….exe`) and open it. It asks for no administrator rights.

**Linux and macOS** (with Python 3.12 or later), in a terminal:

```bash
curl -fsSL https://raw.githubusercontent.com/Slater-proj/lutin/main/installateur/install.sh | bash
```

Your browser opens. Click **Set Lutin up for me**: it says what it will download and the room it takes, then does it all. That is it, talk to it.

<details>
<summary><b>Other ways: one command on Windows, Docker, a server or a NAS</b></summary>

In PowerShell:

```powershell
irm https://raw.githubusercontent.com/Slater-proj/lutin/main/installateur/install.ps1 | iex
```

With Docker ([the guide](docs/DOCKER.md)):

```bash
docker run -d --name lutin -p 127.0.0.1:8777:8777 -v lutin-data:/data -v lutin-models:/models -v lutin-engines:/engines -v "$PWD/workspace":/workspace ghcr.io/slater-proj/lutin:latest
```

Running the installation again updates Lutin without touching your settings, conversations or models. On a server without a screen, `lutin` asks the same questions in the terminal, then opens its console there.

</details>

## What makes the difference

### It searches, and it proves

Lutin reads the pages one by one, writes a report and checks each claim against the passage it cites. Click a number: the passage opens. What has no source is pointed out, not hidden.

<p align="center">
  <img src="assets/capture-app-research.png" alt="A research report open beside the conversation, each sentence followed by the number of its source" width="94%">
</p>

### It works on your files, never behind your back

You see the before and after of every change. Keep it or undo it, file by file.

<p align="center">
  <img src="assets/capture-app-compare.png" alt="A changed file, before on the left and now on the right, the changed letters marked, with the buttons Keep and Undo this file" width="94%">
</p>

### It knows what your computer can do

Before any download, Lutin says whether the AI will fit your machine and how fast it will answer. A small graphics card is enough; without one it works too, more slowly.

<p align="center">
  <img src="assets/capture-app-models.png" alt="The recommended models: Qwen 4 with the precisions to choose from, the space it takes on the graphics card, in memory and on the disk, and the speed to expect" width="94%">
</p>

### The terminal has it too

Type `lutin`: the same assistant, the same conversations, the same approvals, on a server or through SSH as well. `/` shows the commands.

<p align="center">
  <img src="assets/capture-console.png" alt="Lutin in a terminal: a request, the file it reads, the change it shows before writing it, then its answer with a table" width="80%">
</p>

### And when you want to go further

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

All the details, with what was tried and what was not: [FEATURES](docs/FEATURES.md).

## Frequent questions

<details>
<summary><b>Is it really free?</b></summary>

Yes. Lutin is free software (MIT licence) and the AIs it installs are free to download. Each keeps its own licence, shown before you install it.
</details>

<details>
<summary><b>Does my data go anywhere?</b></summary>

Your conversations and documents stay on your computer. There is no account and no telemetry. When Lutin searches the web, the words it looks for leave, as with a browser; one click turns the web off. You can also plug in an online AI with your own key: Lutin then shows you the exact text before it leaves. A strict offline mode cuts everything. The full list: [what Lutin may contact](docs/PRIVACY.md).
</details>

<details>
<summary><b>Do I need a powerful computer?</b></summary>

No, but it helps. Small AIs run on an ordinary computer and are enough to chat, sum up or write an e-mail. Larger ones are finer and ask for a graphics card with more memory.

| AI | For what |
|---|---|
| `qwen3:1.7b` | short answers, at once |
| `granite4:tiny-h` | every day on a small card: files, web, deep research |
| `qwen3:8b` | more careful texts and code, with some patience on a small card |

A small AI is wrong more often than a large one. Lutin catches some of its mistakes, not all: [what we saw](docs/VALIDATION.md#tried-with-real-models).
</details>

<details>
<summary><b>Is it as good as ChatGPT or Claude?</b></summary>

Not on the hardest questions: those services use enormous machines. For everyday things a local AI is truly useful, free, with no message limit and nothing sent out. And when a question is beyond it, you can put it to an online AI from Lutin, with your key.
</details>

<details>
<summary><b>Can it break something on my computer?</b></summary>

It works in the folder you choose and asks for your approval before it writes or runs a command. A copy of every changed file is kept. By default nobody but you can reach it: [security in detail](docs/SECURITY.md).
</details>

<details>
<summary><b>Which systems was it tried on?</b></summary>

Windows, with and without an NVIDIA card. On Linux the whole test suite runs at each change, but an NVIDIA card has not been tried there yet. macOS, AMD and Intel cards are planned for, not verified on real hardware: [what is and what is not](docs/DECISIONS.md#known-but-not-verified).
</details>

<details>
<summary><b>How do I remove it?</b></summary>

On Windows, from the installed apps, like any other program. Your conversations and settings stay in their folder, which you can keep or delete: [where are my files](docs/REFERENCE.md#where-are-my-files).
</details>

## For the curious

[All the documentation](docs/README.md) · [the terminal commands](docs/REFERENCE.md#in-the-terminal) · [using Lutin from a script or an editor](docs/SCRIPTING.md) · [security](docs/SECURITY.md) · [what changes in each version](CHANGELOG.md)

An idea, a problem? [Open an issue](https://github.com/Slater-proj/lutin/issues), in English or French. To offer code: [CONTRIBUTING](CONTRIBUTING.md).

<p align="center">
  <a href="https://github.com/Slater-proj/lutin/actions/workflows/release.yml?query=branch%3Amain"><img alt="Tests" src="https://github.com/Slater-proj/lutin/actions/workflows/release.yml/badge.svg?branch=main"></a>
  <a href="https://github.com/Slater-proj/lutin/releases/latest"><img alt="Latest version" src="https://img.shields.io/github/v/release/Slater-proj/lutin?label=version&color=2fc08f"></a>
  <img alt="Python 3.12+" src="https://img.shields.io/badge/python-3.12%2B-2fc08f">
  <img alt="Dependencies: few, pinned and hashed" src="https://img.shields.io/badge/dependencies-few%2C%20pinned-2fc08f">
  <a href="LICENSE"><img alt="MIT licence" src="https://img.shields.io/badge/licence-MIT-2fc08f"></a>
</p>

<p align="center">If Lutin is useful to you, a ⭐ helps others find it.</p>
