# Lutin 3.0 — research digest

> **Design page, phase 0.** Written on 2026-12-22 on `lutin/v3.0`. It gathers the web and code research done on
> 2026-12-19 and 2026-12-22 for the 3.0 plan ([ROADMAP_V3.md](ROADMAP_V3.md)). Many 2026 facts come from blogs and
> release notes, not from primary specifications: every figure here is **to be measured again by Lutin on real
> hardware** before it drives a default. Lines marked *(3rd-party)* were not checked against a primary source.

## 1. Very large models on modest machines (VRAM + RAM + SSD)

### 1.1 Why it works

A mixture-of-experts (MoE) model reads only its **active** weights for each token. Qwen4-35B-A3B (Apache-2.0,
2026-12-03) has 35B parameters, about 3B active, 256 experts (8 routed + 1 shared per token), 40 layers of which only 10
keep a KV cache, a 1M context, and a separate ~20B-parameter **n-gram ("engram", per-layer token embedding) table**
read a few rows per token. So:

| Part | Where it can live | Why |
|---|---|---|
| Attention, norms, shared experts, output, KV cache | VRAM | read for every token |
| Hot routed experts | VRAM (expert cache) | the router reuses a small set |
| Other routed experts | RAM | only 8 of 256 per layer per token |
| Engram / lazy tables | SSD | 16 rows per token, ~11.5 GB at IQ4_NL |
| Experts that fit nowhere else | SSD (direct I/O) | slow: 1–6 tok/s for very large models |

The two SSD uses must stay apart in the interface: reading the engram from the SSD is cheap; streaming cold experts from
the SSD is slow.

**Decode-speed estimate** (bandwidth-bound; to be calibrated per machine):

```
t_token ≈ B_vram / BW_vram + B_ram / (BW_ram · 0.6) + B_ssd / (BW_ssd · η_ssd) + n_layers · (0.05…0.2 ms)
B_ram   = routed_expert_bytes_per_token · (1 − cache_hit_rate)
```

Typical bandwidths: GDDR6X ~500 GB/s; DDR4-3200 dual channel 51 GB/s; DDR5-5600 dual 90 GB/s; PCIe 4.0 x16 ~25 GB/s
real; NVMe Gen3/4/5 ~3.5/7/12 GB/s; SATA SSD 0.55 GB/s; HDD 0.2 GB/s; η_ssd 0.5–0.8 with direct I/O. Prefill is bound
by compute, not bandwidth. Lutin shows a **range**, never one number.

**KV per token** = 2 × L_kv × n_kv_heads × head_dim × bytes (f16 2, q8_0 ≈1.06, q4_0 ≈0.56); only full-attention
layers count; sliding-window layers count their window. All values come from the GGUF header.

### 1.2 The case of the maintainer's example

A user ran Qwen4-35B-A3B (an uncensored variant, UD-IQ4_XS) on a 12 GB RTX 40 card, a six-core CPU and 32 GB DDR4 with
Hermes Agent and the Basalt-Ada engine: 9.6 GiB of weights in VRAM, 8.9 GiB in RAM, 256K context, 120–170 tok/s on short
prompts (<https://www.reddit.com/r/hermesagent/s/m8DFfzxgEh>). What made it work and what Lutin generalises is in
[ROADMAP_V3.md](ROADMAP_V3.md) §4 (workstream E). The `nvfp4` KV cache used there exists only in Strata and Basalt;
mainline llama.cpp refused it ("not planned"); on an RTX 40 card it is emulated.

### 1.3 Engines

| Engine | What it brings | Health | Licence | Windows | Lutin 3.0 |
|---|---|---|---|---|---|
| **llama.cpp** (ggml-org) | `--fit` (on by default: context, layers, tensors), `--cpu-moe`/`--n-cpu-moe`, **`--moe-cache-mib` / `--moe-cache-fit`** (VRAM cache of hot experts, Oct 2026; 1.6–2.2× decode *(3rd-party)*), **`--lazy-mode`** (engram from the SSD), `--load-mode` (mmap, mlock, dio), automatic **direct-I/O disk tier** (Windows `FILE_FLAG_NO_BUFFERING`, Dec 2026), `llama-fit-params` (placement preview, no allocation), `--spec-type draft-mtp/draft-dflash2`, KV f16/bf16/f8_e4m3/q8_0/q4_0/iq4_nl, `--cache-ram`/`--cache-disk`, router `--models-memory-margin` | organisation, 446+ contributors, daily builds | MIT | official CPU/CUDA/Vulkan/ROCm zips | **main engine** |
| Ollama | runs llama-server since 0.30; with `num_gpu` unset, fit places experts in RAM | company | MIT | yes | supported as is; no expert setting upstream (issue #11772 open) |
| LM Studio | "MoE on CPU" slider, experimental expert cache, `lms load --estimate-only` | company | proprietary app | yes | reached through its OpenAI-compatible server |
| **Colibri** | experts hot on GPU, warm in RAM, cold streamed from NVMe by measured heat; `coli plan/doctor/tune`; reads GGUF via `coli import`; 300B–2.8T models from disk | one lead developer | Apache-2.0 | zip + CUDA DLL | **optional engine, "one maintainer"** |
| **Strata** | VRAM expert cache, all experts pinned in RAM with CPU compute of misses, engram on SSD; DFlash-2/MTP; KV down to nvfp4 (−45 %) | one developer, 2026-09 | MIT | setup.exe; NVIDIA, AMD, Intel | **optional engine, "one maintainer"** |
| **Basalt / Basalt-Ada** | own single-file `.basalt` pack (weights, tokenizer, drafters); `--kv nvfp4`; NVMe engram. Upstream is RTX 50 (Blackwell) only; Basalt-Ada is an RTX 40 fork | one developer; the fork is downstream of it | MIT | yes | **optional engine, "one maintainer, own format"**: keeps the original GGUF, converts into a separate file, needs the space shown first |
| ik_llama.cpp | own expert cache, strong CPU kernels | one lead | MIT | build it yourself | watch |
| KTransformers | very large MoE on one GPU | organisation | Apache-2.0 | Linux-oriented | watch |
| ExLlamaV3 / TabbyAPI | EXL3, MoE CPU split | one author | MIT | NVIDIA | watch |
| vLLM / SGLang | server-grade offload | organisations | Apache-2.0 | no native Windows | out of scope on Windows |
| PowerInfer, flash-moe | proved the ideas | stalled / Mac only | — | — | no |
| Foundry Local, Lemonade, OpenVINO | NPU and iGPU paths | Microsoft, AMD, Intel | MIT/Apache | yes | after 3.0 |

Still open upstream, to watch: streaming routed experts from disk in llama.cpp (PR #25294), nvfp4 KV upstream, Ollama
expert settings.

### 1.4 Windows traps

- **mmap and commit charge**: a read-only file mmap costs no commit charge and pages from the model file; `--no-mmap`,
  mlock and repacking copy weights into private memory. **Never `--no-mmap` when the model is larger than RAM.** Lutin
  2.2 always passes `--no-mmap` on a GPU: to change.
- **Pinned memory**: CUDA on Windows pins host experts up to about ½ RAM − 4 GiB.
- **NVIDIA "CUDA Sysmem Fallback Policy"**: the model silently spills into shared GPU memory and runs 5–20× slower. Lutin
  detects rising "GPU shared memory" while an engine is loaded and gives a one-click guide to "Prefer No Sysmem
  Fallback" for the exact `llama-server.exe`.
- **Integrated GPUs**: AMD Variable Graphics Memory and Intel's shared-memory override; `-lm auto` avoids loading twice.
- **Builds**: a bad CUDA build was measured 5–6× slower: pin known-good builds and benchmark after each update.

### 1.5 Models worth a catalogue entry (Dec 2026)

| Model | Total / active | Licence | Note |
|---|---|---|---|
| Qwen4-35B-A3B | 35B / ~3B + 20B engram | Apache-2.0 | 1M context; Unsloth quants by RAM+VRAM (IQ2_XXS for 12 GB … Q4_K_XL for 32 GB); MTP head built in |
| Mistral Small 4 (2603) | 119B / ~6.5B | Apache-2.0 | 256K context; the cleanest-licensed large MoE |
| Mistral 5 Nano (preview) | 95B / 6.7B | Mistral Ecosystem Open-Weight (modified MIT) | 1M context; llama.cpp since 2026-12-17; extra terms for service providers and very large companies |
| Qwen3.8-Flash-Next | 125B / 6B + 51B engram | Qwen Community 1.0 | ~100 GB at Q4 |
| gpt-oss-120b | 117B / ~5B | Apache-2.0 | the offload-guide reference |
| DeepSeek V4 Flash, GLM-5.3-Flash, Mistral Large 4, Kimi K3 | 284B–2.8T | various | SSD-tier only, "expert" class |

Unconfirmed: Mistral Medium 3.5 open weights; Ollama / LM Studio support for Mistral 5 Nano.

### 1.6 What Lutin 2.2 does today (code audit)

- llama.cpp: `--fit on` decided from the file size only, `-ngl 99`, a manual `--n-cpu-moe`, always `--no-mmap` on GPU,
  `-fa on -ctk/-ctv q8_0` on CUDA/Metal, `--slot-save-path`, `--spec-type ngram-cache`, router `--models-preset`. Never
  set: `-ot`, `-b/-ub`, `--parallel`, `--cache-reuse`, a draft model, the expert cache, lazy mode.
- Ollama: flash attention and q8_0 KV by environment; `num_ctx` 24576; no `num_gpu`; the health guard treats a VRAM
  shortfall as critical.
- The GGUF reader takes architecture, layers and expert counts only; `memory_estimate` assumes 48 layers; dense models
  are never partially offloaded (`trop_gros` blocks the download); the catalogue (46 models) has one quant per model; no
  measurement feeds the recommendation or the router; the context computed at setup is not saved;
  `loop_capabilities` says llama.cpp does not spill to CPU while `--fit` does.
- Fourteen gaps follow from this; they are the backlog of workstream E in the roadmap.

### 1.7 How others show it to a beginner

`llama-fit-params` (flags and projected MiB, compares with total RAM, not free RAM), gguf-parser (remote estimate by
HTTP range reads, layers only), the Hugging Face hardware panel (file size against declared memory), LM Studio's sliders,
Colibri's `plan` and Strata's `doctor`. **None shows the three tiers with a speed range and the blocking resource
before the download.** That is Lutin's place.

## 2. Mixing local and cloud after a prompt

- **Deterministic first**: policy (local-only project, strict mode, restricted data, no provider) decides before any
  model. Never a silent cloud fallback.
- **Classify locally** (the current local model with a short prompt, or Arch-Router 1.5B as an optional GGUF): chat,
  small code, large code / architecture, long document, heavy reasoning; plus the context size.
- **Capability check** against the local model's **measured score on this machine** for that class, its context and its
  speed. Below the threshold: propose the cloud. Above: answer locally, run a quick self-check (AutoMix) and show
  "Redo in the cloud" only when confidence is low.
- **Long documents** (Minions): the local model reads and extracts; the cloud gets the extracts and the question.
- **Presets** Economy / Balanced / Quality move the thresholds.
- **Consent card** inline, no modal: why, the local score, the provider, tokens and estimated cost; [Send] [See exactly
  what will be sent] [Keep local]; a checkbox "Always allow <provider> for this project".
- **Preview drawer**: the exact request; secrets blocked (gitleaks rules ported to Python `re`); personal data
  pseudonymised (`[PERSON_1]`, `[EMAIL_1]`) and restored locally in the answer; each replacement can be undone.
- **Brief**: Goal · Context · Constraints · Expected output · "You have no other context than this brief"; a stable
  prefix first for provider caching; the local model merges the answer back (PAPILLON aggregator).
- **Outbound log**: one append-only line per send (time, project, provider/model, reason, consent kind, SHA-256 of the
  exact payload, redaction counts, tokens, cost, latency, status); the redacted payload kept locally and purgeable; the
  placeholder map never written to disk; an "Outbound" screen to filter, read, export, purge.
- Presidio (now under the Data Privacy Stack organisation, MIT) only as an optional module; regex + optional GLiNER first.

## 3. Interface and fluidity

**Patterns that win in 2026**: a stable left rail; a command bar; an editable plan before agents run; one approval
queue; files and diffs as first-class objects with Keep / Revert / Compare; replay of a run; raw logs hidden by default;
a single trust strip (Local green, Cloud amber with the provider, Waiting for you pulsing).

**Technology**: View Transitions (same document, Baseline), `@starting-style`, scroll-driven animations (Baseline Oct
2026, behind `@supports`), Svelte `transition` / `animate:flip` / `spring`, Motion (MIT) for orchestration; animate only
`transform` and `opacity`; map layout in a Worker, drawing on WebGL2 (cosmos.gl, OpenJS incubation, MIT; Sigma.js as
the second prototype), WebGPU optional only; `content-visibility:auto` plus a bottom-anchored virtualizer for long chats;
`prefers-reduced-motion` honoured. Avoid GSAP (proprietary licence) and Rive (closed editor).

**Fluidity in CI**: Long Animation Frames API plus `requestAnimationFrame` frame counting or a CDP trace (p95 frame time,
dropped frames) under `Emulation.setCPUThrottlingRate`; never measure from Playwright's video. Budgets: the map at 5,000
nodes keeps p95 < 16.7 ms while panning; streaming 2,000 messages makes no long frame over 50 ms.

**Three concepts**, each keeping every feature, the left rail and the command bar:

- **A. Atelier** — an infinite zoomable canvas per project; conversations, files, memories, agents, automations as
  cards; chat docked on the right; semantic zoom; files "land" next to the agent that wrote them. Strongest wow; hardest
  accessibility.
- **B. Cockpit** — a focused chat with a live Inspector (Map, Files, Agents, Sources, Cost) that opens when something
  happens; tool calls as chips; fit dot on the model picker. Least learning, easiest to keep fast.
- **C. Mission Control** — lanes on a timeline (conversation, each agent, automations, machines, "Outside" for cloud),
  playhead replay and "Fork from here". Best answer to "what happened, who did it, what went out".
- Research recommendation: **B as the shell, A's map and C's timeline as lenses** on one event and graph model. The
  maintainer chooses from three clickable mock-ups (roadmap workstream A).

**Model-fit visual — "the three reservoirs"**: VRAM, RAM and SSD tanks drawn to the machine's scale; the model as blocks
(attention, experts, context cache, engram) that pour in on "Check fit"; a speed gauge that drops as blocks spill to
slower tanks; blocking lines in red with numbers ("Need 18 GB free disk, you have 9"); Install disabled until each red
line is resolved or acknowledged; a compact bar form for lists; one sentence for beginners: "Fast memory holds the
brain, the RAM holds the specialists, the SSD holds the reference book."

## 4. Dependencies and architecture

**Dependency policy** (written as ADR 0053): need written down; governance by a foundation or ≥ 3 active maintainers
(one-maintainer projects only as optional modules); a release in the last 12 months; licence allow-list (MIT, BSD,
Apache-2.0, ISC, PSF, MPL-2.0, Zlib; no AGPL/GPL in shipped code, SSPL/BSL or "no-charge" licences); Windows wheels for
every supported Python; hashes required; a 14-day cooldown (it would have caught both litellm compromises of 2026);
`.pth` / `sitecustomize` alert; pip-audit / npm audit / OSV; CycloneDX SBOM per release; heavy modules as extras loaded
lazily; an adapter around each dependency; a yearly review.

| Verdict | Packages |
|---|---|
| Python core (maintainer: minimal) | `cryptography` (PyCA), `starlette` + `uvicorn` (formerly Encode, one maintainer since: ADR 0054), `numpy` (NumFOCUS), `pypdf` |
| Python optional | `[ocr]` RapidOCR + onnxruntime, `[docs-pro]` Docling, `[vector]` sqlite-vec / LanceDB, `[pii]` Presidio, `[browser]` Playwright, `[mcp]` official SDK, `[cloud-<provider>]` SDKs, `[sys]` psutil + nvidia-ml-py, `[otel]` |
| Front end (maintainer: broad) | Motion, Lucide, TanStack Virtual, micromark (+ sanitiser), Shiki, KaTeX, bits-ui; on demand cosmos.gl / Sigma.js, CodeMirror 6, Mermaid (sandboxed) |
| Avoid | litellm, PyMuPDF (AGPL), llama-cpp-python, Chroma, APScheduler 4, granian, GSAP, Workbox, paneforge, Electron, Monaco |

**Architecture**: Starlette + uvicorn behind an adapter, route by route, the rights table as middleware (ADR 0054);
SQLite stays the store of record with FTS5 and numpy vector search, a vector extra beyond ~200k chunks; PWA in 3.0 with a
hand-written service worker; a thin Tauri 2 shell (Commons Conservancy) studied for tray, updates and autostart;
Windows packaging stays the python.org embeddable package plus a hashed wheelhouse (Briefcase as the alternative); Astral
(uv, python-build-standalone) now belongs to OpenAI: pin it, keep the python.org route.

## 5. Similar projects and ideas

The top 15 ideas (provenance tiers and bi-temporal facts, rewind and fork, explainable router, sleep-time consolidation
with evidence, relevant-tools-only injection, AG-UI events, connector manifests with permission diff, sub-agent
invariants, grammar-constrained tool calls, untrusted-data labels, verified skills, personal benchmark, recipe inbox,
remote idle jobs, signed run receipts) are placed by version in [ROADMAP_V3.md](ROADMAP_V3.md) §6 and §7.
