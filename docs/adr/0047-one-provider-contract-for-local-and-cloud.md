# ADR 0047: one provider contract for local engines and cloud adapters

Status: **built** on 2026-12-23 (roadmap D.1), on the maintainer's decision D-4 and answer 2 of the roadmap. What was built, and how it differs, is at
the end.

## Context

Lutin 2.2 has one engine registry (ADR 0020): Ollama, llama.cpp and the managed OpenAI-compatible servers implement
`engines.Engine`, checked by a capability grid (`engines.CONTRACT`, `FUNCTIONS`, `engine_capabilities.py`;
`tests/test_engine_conformance.py`). It has no cloud adapter, but the generic `openai` engine already sends a bearer key
to any address, so a cloud API can be used today without Lutin knowing it is one (`docs/v3/AUDIT_V2.md` §E4). The 3.0
adds five cloud providers (D-4: Anthropic, OpenAI, OpenRouter, Gemini, Mistral), each with capabilities, prices and
limits of its own; the mission asks that none be assumed interchangeable.

## Decision

- **One contract**: a provider is an `Engine` that also declares, per model: capabilities (tools, vision, streaming,
  structured JSON, files, reasoning, embeddings), context window, output limit, price per million input and output tokens
  (with the date the price was read), rate limits when known, and **where it runs**: `this_machine`, `local_network`,
  `paired_machine` or `internet`. Local engines declare what they already declare, plus `where`.
- **Five cloud adapters** in a `providers/` package. OpenAI, OpenRouter and Mistral use the OpenAI-compatible path of
  `OpenAIEngine` (bearer, SSE, tools, vision, JSON schema, embeddings) with a fixed address; Anthropic and Gemini get an
  adapter for their native API, because their tool, image and caching formats differ. DeepSeek, Groq and xAI are reached
  through OpenRouter.
- **Declared, not assumed**: a capability is declared by the adapter from the provider's documentation and checked by
  its tests against a fake server that speaks the provider's format; a capability not declared is not used.
- **Keys** come from the encrypted store only (D-6); an adapter never reads a key from a settings file.
- **The generic `openai` engine** stays for local and LAN servers; when its address is on the Internet it declares
  `internet` and is treated as a cloud provider by the outbound gate (ADR 0048).
- **One Ollama client**: `ollama_client.Ollama` and `agent/ollama.OllamaEngine` are merged behind the contract.

## Consequences

- The router (ADR 0049) and the gate (ADR 0048) work on declarations, not on engine names.
- The conformance suite grows a cloud section; each adapter has a fake server in `tests/fixtures/`, never a real key.
- Prices go stale: the price table carries its date and the person can correct it; a cost is "estimated" until the
  provider reports usage.

## Alternatives rejected

- **Everything through the OpenAI-compatible path**: Anthropic and Gemini offer it only partly; tools, images and
  caching would be lost or wrong.
- **A client library per provider**: a runtime dependency per provider (D-2).
- **A proxy such as LiteLLM**: a dependency and a second process for what five small adapters do.

## Way back

Adapters are modules behind the contract; removing one removes its provider. The contract additions are optional
fields with defaults, so 2.2 engines keep working unchanged.

## Answered questions

- Remote engines configured in 2.2 (the generic engine on a cloud URL) are **cloud from 3.0 on**: they answer again once
  the project allows the cloud and a budget is set (maintainer, 2026-12-19, `docs/v3/ROADMAP_V3.md` §5, answer 2).

## What was built (2026-12-23, roadmap D.1)

- `providers/` holds the five adapters over the standard library. `openai_like` serves OpenAI, OpenRouter, Mistral **and
  Gemini** (its compatible path now carries tools, pictures and the signature of its reflection); only Anthropic has an
  adapter for its own format. No vendor library, no proxy.
- An engine declares `online` (a provider that wants a key) and `bills` (each request costs money). The generic `openai`
  engine bills when its address is on the Internet: it needs a price the person typed, and a budget.
- **Prices** come from the person, else a dated table (Anthropic), else OpenRouter's public list, read without a key. A
  model without a price is not called.
- **An online model is chosen for one conversation**, from the menu under the field, or for one answer (« Redo online »).
  The setting of Lutin stays on this machine: titles, memory and background work never leave because of a menu.
- Not built: rate limits declared per model, embeddings at a provider's, and one single Ollama client. No trial with a real
  key has been done: the adapters are checked against fake servers only.
