**English** · [Français](DECISIONS.fr.md)

# Decisions

What the project chose, why, and what is still to be decided. A decision changes when there is a better reason, not because the file is old: a dated line is then added.

> **Since modernization, decisions are recorded as ADRs** in [adr/](adr/README.md); this page keeps the earlier ones. Some rows below are superseded:
> the code is written in English ([ADR 0001](adr/0001-english-and-clean-break-at-1.0.md)); the interface is the Svelte one ([ADR 0002](adr/0002-frontend-svelte-typescript-vite.md))
> and the old page is removed ([ADR 0022](adr/0022-the-old-page-goes-at-1.0.md)); the Docker image holds Lutin alone, the page installs the engine.

## Made

| Date | Decision | Reason |
|---|---|---|
| 2026-10-25 | **Name: Lutin.** Command `lutin`. | Short, easy to type; the lutin (a house sprite) works at your place, quietly. The bare name is taken on PyPI (another project): Lutin is **not** published on PyPI, it is distributed through GitHub Releases, the install scripts and the Docker image. |
| 2026-10-25 | **Public repository** `Slater-proj/lutin` on GitHub. | Owner's request. Everything committed is public (see CONTRIBUTING.md, « Personal data »). |
| 2026-10-25 | **Standard library only**, no dependency. | Simple installation, small attack surface, nothing to keep up to date. |
| 2026-10-25 | **Two interfaces on one engine**: browser (PWA) and command line (`lutin chat`). | The terminal talks to the same local server with a token reserved to the user: same tools, same approvals, same history. |
| 2026-10-25 | **Five roles**: general, fast, creative, code, images. | « Images » = understanding images (vision), not generating them. |
| 2026-10-25 | **Unfiltered models: offered, never imposed.** « Advanced models » option, warning displayed, never chosen automatically. | The choice is the user's; the project does not push them. |
| 2026-10-25 | **No model installation without approval.** The check at launch proposes. | A model weighs 2 to 60 GB. |
| 2026-10-25 | **No telemetry.** The only network accesses: Ollama's catalogue and registry (anonymous GETs), GitHub releases (`lutin update`), requested downloads, web search if the box is ticked. All cut by strict offline mode. | Trust. |
| 2026-10-25 | ~~No automatic approval outside the « machine » level (hard rule in the code, tested).~~ **Replaced on 2026-10-31.** | Running commands remotely without approval is the worst scenario. |
| 2026-10-31 | **Automatic approvals are set per conversation, at every access level, unticked by default.** | The maintainer's decision: not to limit because one goes through a phone or a reverse proxy. The risk is documented (SECURITY.md); a web read always suspends automatic approval. |
| 2026-10-25 | **Installation by script (PowerShell / shell)** in a private environment of the user, without administrator rights; by default the latest GitHub release. Idempotent. | Simple, auditable, Windows and Linux with the same mechanism. |
| 2026-10-25 | **Strict offline mode** centralised (`offline.py`), checked by a test that watches the real connections. | A guarantee that can be audited in one place. |
| 2026-10-25 | **Several workspace folders, one active at a time**, adding reserved to this machine. | A single root at a time avoids conflicts and crossed accesses; remote adding would allow declaring `/`. |
| 2026-10-25 | **Measured ratings = indicator** (about twenty questions, no model code executed), with no automatic effect on the choice of models. | A tiny benchmark must not decide alone; it is there to challenge the editorial ratings. |
| 2026-10-25 | **Version deduced from git tags** (setuptools-scm); every merge into `main` publishes (tag, Release, image); every other branch produces a candidate **without a tag**. | Nobody sets a number by hand; candidates can be tested without polluting the version history. |
| 2026-10-25 | **Docker image**: access by PIN code, port published on `127.0.0.1` by default, non-administrator user. | « This machine only » makes no sense in a container: the port must never be opened without protection. |
| 2026-10-26 | **Two languages: French and English**, for the application (interface, messages, command line) and for the repository (README, docs). French stays the language the code is written in; every displayed text goes through a dictionary and a test fails if a translation is missing. | Lutin is written in French and used in French first; English opens it to everyone. Language: environment variable, then setting (`lutin language`, page settings), then system. |
| 2026-10-26 | **Docker: one complete image by default** (Lutin + Ollama in the same container, `:latest`), and a slim image (`:slim`, Lutin alone) for those who already run Ollama elsewhere. | « I run the image and it works »: nothing else to install. The price is size (several GB, Ollama's libraries). |
| 2026-10-26 | **Windows installer** (`lutin-setup-*.exe`, Inno Setup): per-user, no administrator rights, English and French. It uses the Python already on the computer (a private environment, like `install.ps1`) and installs nothing else; without one, it copies the Python bundled with it. Built and tested (install, re-install, bundled Python, uninstall) in CI. | The people who most need an installer are those without Python; the people who have it should not get a second one. |
| 2026-10-26 | **No signing of the Windows installer for now.** SignPath Foundation was studied and dropped. | Too much set-up (reputation, manual approvals, two-factor everywhere) for an audience of one; checksums are published. To reconsider if the project gets real users. |
| 2026-10-26 | **New Lutin version announced in the page** (a banner, once a day at most, silent offline, can be skipped): nothing is installed without the user. | Models were already checked at launch; Lutin itself was not. |
| 2026-10-26 | **Claude projects** (`CLAUDE.md`, `.claude/`) can be taken over, in place or in a copy. | Context built with Claude Code must not be lost when switching tools. |
| 2026-11-06 | **Roadmap 0.17 → 1.0**, numbering that replaces the master plan's, based on an engine study (both removed at 1.0, replaced by [modernization/PLAN.md](modernization/PLAN.md) and the ADRs; in the git history). | The plan started at 0.15.1; several of its steps were already done in 0.16. The study corrected three judgements (signed catalogue feasible in pure Python, Colibri and Strata real but experimental, llama.cpp has a native router mode). |
| 2026-11-06 | **Extra engines are data (signed catalogue), not code**: two adapter families (Ollama, OpenAI); dedicated code only for an engine whose lifecycle Lutin manages. | Adding an OpenAI-compatible engine must not need a new Lutin release, nor run remote code. |
| 2026-11-16 | **Team mode is not part of 1.0**: it waits for V2, after the 1.0 is finalised. The scheduler triggers, SQLite store and opt-in grammar tool calls (plan step 6) are allowed despite the freeze of ADR 0003. | Team mode is a new feature and only pays off with several machines; it needs the evaluation suite first. The other three are retained differentiators, not new scope. |
| 2026-11-16 | **Catalogue inversion**: survey every French literal first, then invert once, with a tool, **after plan step 5** (never piece by piece). | The large modules are split in step 5: touching them before would mean touching them twice; a partial inversion breaks both languages. |
| 2026-11-16 | **Update signing key lives in a CI secret** (not an offline key). | Releases stay automatic. Weaker: whoever takes over the CI can sign; to reconsider if the project gets real users. |
| 2026-11-16 | **Windows installer stays unsigned in 1.0**; checksums published and the SmartScreen warning documented. | Confirms the 2026-10-26 decision; cost and set-up are out of proportion for now. |
| 2026-11-16 | **No OpenAI-compatible endpoint before V2.** Turn recording exists only inside the tests, for the evaluation suite. The evaluation suite itself is postponed by the maintainer. | Avoids a new server surface during the migration; grammar tool calls stay blocked until the suite exists. |
| 2026-11-16 | **Final review before 1.0.0** (plan step 7): a deep review of how chat, prompts and tools are served to models, compared with other assistants, to fix bugs and rebuild prompt assembly. It does not start V2. | The prompts and the tool protocol grew organically; one deliberate pass should make models behave better and use tools reliably. |
| 2026-12-23 | **A few Python dependencies** replace « standard library only » in 3.0 ([ADR 0053](adr/0053-a-dependency-policy.md)). The first is `cryptography` ([ADR 0061](adr/0061-one-encrypted-store-of-secrets.md)), then `starlette` and `uvicorn` ([ADR 0054](adr/0054-an-asgi-server-behind-an-adapter.md)). | Cryptography, a server and parsers written by hand were the larger risk. |

## To be decided

- **Catalogue: who rates the models?** The ratings are editorial (1 to 10), written without measurement on real hardware. The benchmark (`lutin bench --export`) now allows proposing justified corrections; published results on a few reference machines are missing.
- **More languages.** The mechanism is in place (`src/lutin/langues/`); adding one means a dictionary for the messages and one for the page, and a code in `i18n.LANGUES`.
- **Default Docker image.** Stays "full" (Lutin + Ollama) until an engine comparison bench on real hardware (milestone 0.19.0, roadmap trials S2, S4, S5) shows better. Extra engines will be companion containers linked by address.

## Known but not verified

- **Linux**: the whole test suite runs in CI on Ubuntu (Python 3.10 to 3.13), with a fake Ollama. **Never tried with a real Ollama and a real graphics card.**
- **macOS, AMD, Intel graphics**: the code is written for them and the detection is analysed on sample outputs, but **nothing has ever run on these systems or cards**.
- **Docker images**: built and started by the CI (page, PIN code, Ollama inside the complete image) and published on ghcr.io. **Never run with a real NVIDIA card**, nor on a NAS.
- **Comparison of model fingerprints** with Ollama's registry: assumes the fingerprint displayed by Ollama is that of the manifest. To validate on a real machine.
- **Online catalogue**: read from `raw.githubusercontent.com/Slater-proj/lutin/main/…`; the weekly CI checks the catalogue, but the real fetch from an installed Lutin has not been traced.
- **`install.ps1`**: run for real on Windows (local source: installation, relaunch without change, version upgrade) and from the published address, which revealed a BOM bug (fixed in 0.1.1, with a test). `install.sh`: syntax and CI only.
- **Ollama installation** on Linux and macOS: planned (Ollama's official script, with approval), not tested.
- **Web page**: headless Chrome loads the real page without a JavaScript error in French and in English (tests), and the README screenshots come from it. The scenarios (switching conversation during an answer, green dot, search buttons) have no automatic browser test.
- **Benchmark**: tested with a fake Ollama; never run on a real model.
- **Python**: suite green on Windows with 3.10, 3.12 and 3.13, and on Ubuntu with 3.10 to 3.13.
