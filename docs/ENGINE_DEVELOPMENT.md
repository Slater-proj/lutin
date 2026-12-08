# Adding an engine

Two cases, from simplest to most involved. (Version française : [ENGINE_DEVELOPMENT.fr.md](ENGINE_DEVELOPMENT.fr.md).)

## 1. The server already speaks the OpenAI interface (`/v1/chat/completions`)

No code. Add one entry to `tools/moteurs.source.json` (id, name, `"genre": "openai"`, default address, French and English description, optional strengths/limits, website), raise `version` and `date`, then run `python tools/sign_engine_catalog.py` (see [ENGINE_CATALOG.md](ENGINE_CATALOG.md)). The engine then shows up in the "Pick a known server…" list of the external server card. Lutin does not install or start it: you give its address, it manages its models itself.

## 2. Lutin must install, start or update the engine itself

Write a subclass of `OpenAIEngine` (`src/lutin/openai_engine.py`) for OpenAI-style servers, or of `Engine` (`src/lutin/engines.py`) otherwise, and register it next to the others in `agent.py`. The model is `LlamaCppEngine` in `llamacpp_engine/llamacpp.py`. What it must provide:

- `is_active`, `models`, `chat`, `chat_stream`: talk, in Ollama's message format (translation happens at the engine's borders).
- `status`, `actions` (install, uninstall, start, stop, update, each with `possible` and a `raison` when not possible), `perform`: the Settings card is built from these.
- `downloadable`, `delete_model` when Lutin can manage models for it.
- Tests with a fake server (no network, no real binary); the existing tests for llama.cpp show the pattern.
- Texts in French in the code, English in `src/lutin/langues/messages.en.json` (tests check completeness).

## Capabilities grid and conformance suite

Every engine declares a grid (`grid()` in `src/lutin/engines.py`): for each function (chat, streaming, stop button, tool calls, reasoning, images, embeddings, several models, model download, installation) one of **native** (the engine does it itself), **adapted** (Lutin translates or completes), **not supported** or **not tested**, with a one-line note. The grid is shown in the engine card (Models › Engines › "What this engine can do").

`engines.CONTRACT` writes what **every engine** answers the same way, whatever its grid: the formats of `models`, `chat` and `chat_stream`, and the errors (a refusal raises `urllib.error.HTTPError` whose body holds the server's message, a silent engine `TimeoutError` within the caller's timeout, an unreachable one `urllib.error.URLError`; `is_active` and `models` never raise). `engines.REQUIRED` lists the operations an engine writes itself.

`tests/test_engine_conformance.py` plays the **same checks on each engine** (Ollama, llama.cpp, ExLlamaV3, LM Studio, Colibri, external server) against a fake server: the contract, then every "native" or "adapted" cell of the grid, which cannot promise what the adapter cannot do. A new engine must join that file in the same change (a guard compares it with `engines.ENGINES`). Functions that a fake server alone cannot check (several models, download, installation) are listed in `CHECKED_ELSEWHERE` with the test that covers them.
