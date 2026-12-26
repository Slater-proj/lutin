# ADR 0060: optional engines for very large models

Status: **accepted** on 2026-12-22: the maintainer chose to offer all of them, Basalt included, with llama.cpp as the
main engine ([ROADMAP_V3.md](../v3/ROADMAP_V3.md) §2.2 #9).

## Context

Colibri, Strata and Basalt / Basalt-Ada run very large mixture-of-experts models on modest machines, sometimes faster
than mainline llama.cpp (expert heat maps, pinned RAM with CPU compute of misses, NVMe streaming of cold experts, a
4-bit KV cache). Each is led by one person and is a few months old; Basalt uses its own `.basalt` pack and its upstream
needs an RTX 50 card, with an RTX 40 fork downstream ([RESEARCH.md](../v3/RESEARCH.md) §1.3). Lutin 2.2 already knows
Colibri and reaches Strata through the generic engine.

## Decision

- **llama.cpp is the main engine**; the placement planner (ADR 0056) targets it first.
- **Colibri, Strata, Basalt and Basalt-Ada are optional engines**, installed only on the person's request, each driven
  through its OpenAI-compatible server by one adapter; each card says "community project led by one person" and, for
  Basalt, "own model format".
- **Own formats**: a conversion writes a separate file and never replaces the GGUF; the space needed is shown and
  checked before it starts; the original stays usable by llama.cpp.
- **Hardware gates**: an engine is offered only where its hardware rules hold (Basalt: RTX 50; Basalt-Ada: RTX 40).
- **Pinned versions** with checksums, like llama.cpp builds; an update is benchmarked before it becomes the default.
- The planner uses an optional engine's own plan command (`coli plan`, `strata doctor`) when present and shows it next to
  Lutin's.

## Consequences

- More adapters to maintain; each has a fake server in the tests.
- If a project stops, its adapter is marked "no longer maintained" and the model falls back to llama.cpp.

## As built (2026-12-24, `optional_engines.py`)

- **The person installs Strata and Basalt; Lutin does not download them.** Basalt's archive needs `uv` for its Python
  environment and NVIDIA's CUDA 13 libraries beside it, Basalt-Ada publishes no archive, and Strata has its own signed
  installer and a release almost every day: a version pinned by Lutin would be old within days. Pinned versions with checksums
  stay the rule for Colibri, which Lutin installs.
- The hardware rule reads the generation from the name of the card. A card it does not know is not refused.
- They are not in the signed catalogue of engines: that file changes only with the maintainer's key.
- Not built: showing an engine's own plan beside Lutin's.

## Way back

Optional engines are add-ons; removing one leaves the GGUF and llama.cpp untouched.
