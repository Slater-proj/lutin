# Lutin 1.0 — audit before V2

Written on 2026-11-24 on `modernization`, from `026f149` (start) to `1f0aa53` (end of the review). It is the baseline V2 starts from. Committed with
the rest of the study in `docs/v2/` when V2 started (2026-12-01).

How it was done: three read-only reviews of the tracked files (back-end `src/`; front-end, CI, packaging; documentation), each finding then checked
in the code by hand before any change; a deterministic inventory by script; the full suite run on this machine (Windows, Python 3.14).
What is **verified** below was run; what is **reported** was read, not run.

## 1. Inventory (script, at `1f0aa53`)

| Area | Count |
|---|---|
| Python modules in `src/lutin/` | 124 files, about 40,400 lines |
| Largest modules | `api_v1.py` 4,372 · `agent.py` 2,403 · `llamacpp_engine.py` 1,857 · `machines.py` 1,363 · `core.py` 1,118 |
| HTTP routes `/api/v1` | 243 (`tests/fixtures/api_v1_routes.json`) |
| Test files | 178 run by `tests/lancer_tests.py`, one process each, about 15 min |
| Front-end | Svelte 5 + TypeScript, 236 files checked by svelte-check, 29 Vitest files (157 tests) |
| ADRs | 0001 to 0022 |
| Runtime dependencies | none (`dependencies = []`) |

## 2. Defects found and fixed in this review (all verified)

Each fix has a test that failed on the old code, except where said. Commits on `modernization`.

| # | Defect | Severity | Commit |
|---|---|---|---|
| 1 | `allow git *` also allowed what a shell runs after `&`, `;`, a pipe, a redirection or a substitution: `git status & del x` ran with no question | Security, high | `d86b55b` |
| 2 | An upload (up to 1 GiB) was read into memory before the right was checked: a few requests without a session could exhaust the memory | Security / DoS, high | `3a1c51b` |
| 3 | `git status`/`diff`/`log`/`show` run without approval applied the repository's own config (fsmonitor, pager, external diff, textconv) | Security, medium | `0e96b45` |
| 4 | Tar extraction (llama.cpp, Colibri, external programs) without Python's `data` filter: chained symlinks could write outside the folder before 3.14 | Security, medium (test checks the call, not the escape: Windows has no unprivileged symlinks) | `e0b0de4` |
| 5 | `LOG_MAX` defined twice in `core.py`: `lutin.log` turned at 5 MB, not 1 MB | Low | `116f958` |
| 6 | A refused turn could **delete an existing conversation and its history** (`ident` reused for the machine id) — reproduced | Data loss, high | `b4a7776` |
| 7 | No timeout per HTTP connection: idle or trickling clients held one thread each forever | Robustness, medium | `3971cd6` |
| 8 | Docker entrypoint read only `LUTIN_NIVEAU/ECOUTE/URL_PUBLIQUE`: the English names the docs give did nothing in Docker | Medium | `303c716` |
| 9 | The monthly image cleanup would delete published pre-releases (`1.0.0rc1`) and never cleaned `.devN` branch candidates | Release, high | `b8250bb` |
| 10 | PUBLISHING named a required check no job carries; the real one is `tests / ci (résultat)` (a skipped same-repo PR check counts as passed) | Release, high (docs) | `bc82af0` |
| 11 | CI: Python 3.14 untested; the shell syntax step only checked the last file; README badge watched a workflow that never runs on main | Medium | `bc82af0` |
| 12 | Deprecated licence metadata (build would break at setuptools' deadline); four compose files and `.gitleaksignore` in the sdist; `web/*` would ship old-page leftovers | Medium | `4bac930` |
| 13 | Interface: clicking two conversations quickly could show the first and leave a watcher stopping the second's | Medium | `95126f8` |
| 14 | Three compose files mounted `./travail` while the docs create `./workspace`: the container refused to start on Linux | Medium | `349b510` |
| 15 | Five obsolete documents, false statements in README, CHANGELOG, CONTRIBUTING, SECURITY.fr (missing paragraph), docstrings stating a removed rule | Docs | `0397d34`, `1e05321`, `1f0aa53` |

Full suite: 178 files, 0 failed on `026f149` and on `303c716` (this machine, Python 3.14). On `1f0aa53` (end of the review): 178 files, 0 failed.

## 3. Found, not fixed (decision or work for the maintainer)

| Item | Why not fixed | Proposal |
|---|---|---|
| `PATCH /settings` (session right) could change the commands that run without approval | **Fixed 2026-11-24** on the maintainer's decision: `PATCH /settings/tool-safety`, right configurator (`796ff1e`) | The allowlist of programs stays for ADR 0033 |
| `release.yml`: the image could be pushed for a release that failed; rocm built apart with an undeclared argument | **Fixed 2026-11-24** on the maintainer's decision (`1c5b9df`), **not run**: check on a test branch before any merge into main | — |
| `veille.yml` opens PRs with `GITHUB_TOKEN`, which starts no workflow: those PRs never get CI | Needs a GitHub App or PAT secret | Document the manual re-push, or add the secret |
| Windows installer downloads the embedded Python without checking its hash | Needs the published SHA-256 per version | Pin and check with `Get-FileHash` |
| `docker-compose.slim.yml` is redundant with `moteurs.yml --profile ollama`; images are amd64 only | Users may rely on it | Remove in 1.x with a CHANGELOG line; add `platforms:` or say amd64 in DOCKER.md |
| `docs/FEATURES` and fourteen docs named the old page's menus | **Fixed 2026-11-24** (`9b2f538`) | — |
| Dead code: `Handler.REFLEXION`, `_catalogue_colibri`, four unused constants, five test-only helpers, legacy GET `/image/ /piece/ /fichier/` not gated on the relay | Low value before release | 1.x cleanup with the English renaming |
| `/api/memoire-choix` always answers 409, kept for old peers | Protocol compatibility | Remove with a node-protocol version |

## 4. What the review says about the architecture

1. **Command safety has four overlapping layers** (`READ_COMMANDS` regex, `safe_commands`, `approval_rules`, `tool_settings`), each with its
   own idea of a simple command. Findings 1 and 3 and the open item on `PATCH /settings` all live in the gaps. **One tokenizer and one decision
   function** would remove the class of bug (ADR draft 0033).
2. **Global mutable state drives everything** (`core.ROOT`, `ACTIVE_TURNS`, `COMMANDS_WITHOUT_APPROVAL`, class attributes of `Handler`). It is
   why every test file needs its own process and the suite takes 15 minutes, and why concurrency holds by convention. ADR 0014 (one application
   context) started the cure; V2 must finish it before adding concurrent sessions.
3. **`server.Handler` mixes three generations**: the v1 dispatcher, the French relay and node routes, and old-page leftovers. Rights are checked
   in three places. The node and relay protocol deserves its own module and its own rights table.
4. **Two files are too large to review line by line** (`api_v1.py`, `agent.py`), and the `_m.NAME` indirection hides the call graph from ruff and
   grep (it is why test-only helpers survive). Split `api_v1` by domain; replace `_m.X` by explicit imports as names become English.
5. **The engine surface is wide** (Ollama, llama.cpp with its own installer and manager, ExLlamaV3/TabbyAPI, LM Studio, Colibri, Docker engines):
   about 4,000 lines for installing and running engines, more than the agent itself. See the V2 plan, decision D-3.
6. **What is solid**: one entry runs a turn (ADR 0015); one tool table; rights declared per route and fixed by a contract test; hermetic tests;
   the front-end (no `{@html}`, CSP-clean, every listener torn down, 1,627 keys identical in both languages); the CI builds once and publishes
   what it tested.
