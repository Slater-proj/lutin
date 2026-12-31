"""The online providers (ADR 0047, decision D-4): Anthropic, OpenAI, OpenRouter, Gemini and Mistral.

Each one is an engine (`engines.Engine`) with a fixed address, a key the person gives (kept encrypted, ADR 0061) and the
models they chose to use. Nothing is asked of a provider before it has a key, and no text reaches it except through the
outbound gate, which wants the project's permission, a price and room in the month's budget (`budget`).

- `base`: what they share;
- `openai_like`: the four that speak `/chat/completions`;
- `anthropic`: the Messages API;
- `prices`: what a model costs, with the date and the source of the price;
- `budget`: what may be spent this month, and what was.
"""

from . import budget, prices  # noqa: F401  (read as `providers.budget` by `answer_place`, which this package imports back)
from .anthropic import AnthropicEngine
from .openai_like import GeminiEngine, MistralEngine, OpenAIOnlineEngine, OpenRouterEngine

ONLINE = (AnthropicEngine, OpenAIOnlineEngine, OpenRouterEngine, GeminiEngine, MistralEngine)
IDS = tuple(provider.id for provider in ONLINE)
