# ADR 0056: models placed over VRAM, RAM and SSD, and a fit assistant that says what blocks

Status: **accepted** on 2026-12-22 in its principle: the maintainer asked that Lutin install models spread over the
three memories instead of calling them "too big", ask how much to keep free, and show what blocks before any install
([ROADMAP_V3.md](../v3/ROADMAP_V3.md) §2.2 #10, #17, workstream E). The formulas are to be calibrated by measure.

## Context

A mixture-of-experts model reads only its active weights per token; dense parts and the KV cache want VRAM, routed
experts can live in RAM, lazily read tables (Qwen4's engram) and overflow can live on the SSD
([RESEARCH.md](../v3/RESEARCH.md) §1). Mainline llama.cpp now does this (`--fit`, `--moe-cache-fit`, `--lazy-mode`,
a direct-I/O disk tier). Lutin 2.2 decides `--fit` from the file size alone, always passes `--no-mmap` on a GPU, never
offloads a dense model partially, and blocks a model as "too big" from a binary test.

## Decision

- **One placement planner** in Lutin, used by the catalogue, the install screen, the engine launcher and the router. It
  reads the full GGUF header (tensor classes, experts, KV keys, lazy tables, draft head), the machine probe (VRAM per
  GPU, RAM, speeds, disk free space and type, commit limit) and the **reserve** chosen at first launch.
- **Order**: dense weights + KV at the target context + reserve in VRAM (reducing the context to a floor first); hot
  experts through the expert cache; other experts in RAM within the reserve; lazy tables on the SSD; overflow on the SSD
  (mmap below 1.2× RAM, direct I/O above).
- **Speed** as a range from the bandwidth formula, calibrated by the install benchmark of this machine.
- **Blockers before any download**, each with numbers and a fix: disk (file + 10 % + 5 GB), VRAM + RAM below dense + KV
  + 30 % of experts, SSD tier on an HDD (blocked) or a SATA SSD (warned), measured disk read under 1.5 GB/s (warned),
  sysmem fallback on (warned with a guide), **predicted speed under 2 tokens/s (blocked, "try anyway" possible)**.
- **The plan is the launch**: llama.cpp gets `--fit` with the planner's context and margin, `--moe-cache-fit`,
  `--lazy-mode`, mmap kept; `llama-fit-params` confirms when available, and the screen shows the difference if any.
- **Shown as the "three reservoirs"** (VRAM, RAM, SSD to the machine's scale) with the compact bar in lists; the words
  "too big" disappear when a valid plan exists.

## Consequences

- The catalogue lists several quants per model; the planner picks the best one that passes, and says why.
- The probe needs Windows calls (WMI for memory and disks) through `ctypes` or PowerShell; Linux reads `/proc` and
  `/sys`.
- Measures are stored per machine and model; they never leave the machine.
- **Built** (2026-12-23, `measured_speed.py`): each measure keeps the uncorrected prediction of the same model; the median of measured over
  predicted, held between 0.2 and 2.5, corrects the other models of the engine, apart for those whole on the card and for those spread over
  several memories. The measure is made with a short conversation, so it is set against the top of the range.

## Alternatives rejected

- **Leave it to each engine's own fit**: no engine checks free RAM and disk, and none shows the blocking resource first.
- **Keep the "too big" verdict**: the maintainer rejected it.

## Way back

The planner only produces a plan; the 2.2 launch path can be restored by a setting while the planner is proven.
