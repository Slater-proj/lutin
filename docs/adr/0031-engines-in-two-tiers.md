# ADR 0031 — Engines in two tiers: managed and connected

Status: **withdrawn** on 2026-11-24: the maintainer keeps the five engines managed (docs/v2/V2_PLAN.md §0, D-3). Kept for the record.

## Context

1.0 installs, starts, updates and measures Ollama, llama.cpp, ExLlamaV3 (through TabbyAPI), LM Studio and Colibri, plus engines in Docker. About
4,000 lines do this, more than the agent itself, and each installer follows an upstream that changes its releases, archives and flags. Every runner
worth supporting now serves the OpenAI chat API (llama.cpp, LM Studio, TabbyAPI, vLLM, Jan, Ollama's `/v1`). ADR 0020 already talks to engines the
same way; what differs is who installs and runs them.

## Decision

1. **Managed engines**: Ollama and llama.cpp. Lutin installs, starts, stops, updates, measures them and chooses models for the machine. These are
   the engines the guided setup offers.
2. **Connected engines**: any server that speaks the OpenAI chat API, and paired machines (ADR 0016). Lutin needs an address (and a key id from
   the secret store if asked): it lists models, checks health, measures, and uses tool calls when the server announces them. It installs nothing.
3. ExLlamaV3/TabbyAPI, LM Studio and Colibri become connected engines. Their installers leave the core; a short guide (or an optional recipe)
   says how to run them. Docker engines stay as compose profiles.
4. The engine contract (PROVIDER-001) is one interface for both tiers: availability, models, generation, streaming, tool calls, timeout, cancel,
   errors, window, capabilities.

## Consequences

- Less code to keep alive; an upstream change breaks a guide, not Lutin.
- People using ExLlamaV3 or LM Studio start the server themselves (as many already do); the model page still shows fit and measures.
- The engine catalogue (signed) keeps entries for managed engines only, and hints for connected ones.

## Way back

The removed installers stay in the git history and in the 1.x branch; a connected engine set up by hand keeps working whatever the tier.

## Alternatives

- Keep every installer (1.0): the maintenance cost grows with each engine.
- Manage Ollama only: llama.cpp is the one engine that runs everywhere without a service, and the one Lutin measured best on small windows.
