"""OpenAI, OpenRouter, Mistral and Gemini, through `/chat/completions` (Gemini has this door beside its own).

The request Lutin builds for a server at home (`openai_engine.to_openai`) carries fields these services refuse. Each
class keeps what its documentation lists and drops the rest: a field sent « to see » is an answer refused.
"""

from __future__ import annotations

import re

from .. import engine_capabilities
from ..i18n import t as _t
from .. import message_order
from ..openai_engine import to_openai
from . import base
from .base import OnlineEngine


class ChatCompletions(OnlineEngine):
    """The common part. `options`: the fields of `to_openai` this service takes; `limit`: how it names the longest answer."""

    options = ("temperature", "top_p")
    limit = "max_tokens"
    signed_calls = False  # Gemini's `extra_content`
    usage_option = True  # `stream_options.include_usage`: without it, some do not say what they read

    def wire(self, method, body):
        if method == "embeddings":
            return body
        stream = method == "chat_stream"
        full = to_openai(dict(body, stream=stream), extras=self.signed_calls)
        sent = {"model": full["model"], "messages": full["messages"], "stream": stream}
        sent.update({name: full[name] for name in self.options if name in full})
        sent.update({name: full[name] for name in ("tools", "response_format") if name in full})
        sent[self.limit] = self.longest_answer(body)
        if stream and self.usage_option:
            sent["stream_options"] = {"include_usage": True}
        return sent

    def _data(self, path="/models"):
        data = self._json(path, None, 15).get("data")
        return (
            [entry for entry in data if isinstance(entry, dict) and entry.get("id")] if isinstance(data, list) else []
        )


class OpenAIOnlineEngine(ChatCompletions):
    """OpenAI. Its list gives the names only: what each model can do comes from the public list, when it is there."""

    id = "openai_online"
    name = "OpenAI"
    base = "https://api.openai.com/v1"
    key_page = "https://platform.openai.com/api-keys"
    site = "https://openai.com"
    options = ()  # its reasoning models refuse the sampling settings
    limit = "max_completion_tokens"
    _CHATS = re.compile(r"^(?:gpt-|o\d|chatgpt-)")
    _OTHER = re.compile(r"audio|realtime|transcribe|tts|image|search|instruct|embedding|moderation")

    def _read_list(self):
        from . import prices

        known = prices.public_list()
        found = []
        for entry in self._data():
            name = str(entry["id"])
            if not self._CHATS.match(name) or self._OTHER.search(name):
                continue
            public = known.get("openai/" + name) or known.get("openai/" + prices._undated(name)) or {}
            found.append(described(name, public))
        return sorted(found, key=lambda entry: entry["id"])


class OpenRouterEngine(ChatCompletions):
    """OpenRouter: one key for the models of many makers."""

    id = "openrouter"
    name = "OpenRouter"
    base = "https://openrouter.ai/api/v1"
    key_page = "https://openrouter.ai/settings/keys"
    site = "https://openrouter.ai"
    free_plan = True
    options = ("temperature", "top_p", "top_k", "min_p", "seed")

    def _read_list(self):
        self._json("/key", None, 15)  # the list is public: only this says whether the key is good
        return [
            described(str(entry["id"]), entry)
            for entry in self._data()
            if "text" in (_architecture(entry).get("output_modalities") or ["text"])
            and not str(entry["id"]).endswith(":batch")
        ]

    def grid(self):
        return dict(super().grid(), embeddings=("non", _t("Pas proposé dans Lutin.")))

    def loop_capabilities(self):
        return _without_vectors(super().loop_capabilities())


class MistralEngine(ChatCompletions):
    """Mistral, in France."""

    id = "mistral"
    name = "Mistral"
    base = "https://api.mistral.ai/v1"
    key_page = "https://console.mistral.ai/api-keys"
    site = "https://mistral.ai"
    free_plan = True
    usage_option = False  # not in its documentation; the last event says what was read all the same

    def wire(self, method, body):
        sent = super().wire(method, body)
        if method == "embeddings":
            return sent
        # It refuses a message of the person right after a tool result, or two in a row, like the templates of its models.
        sent["messages"] = message_order.in_order(sent["messages"])
        # The id of a tool call: 9 letters or digits here, not the `call_1` of `to_openai`.
        idents = {}
        for message in sent["messages"]:
            for call in message.get("tool_calls") or ():
                call["id"] = idents.setdefault(call["id"], f"{len(idents) + 1:09d}")
            if "tool_call_id" in message:
                message["tool_call_id"] = idents.get(message["tool_call_id"], message["tool_call_id"])
        seed = (body.get("options") or {}).get("seed")
        return sent if seed is None else dict(sent, random_seed=seed)

    def _read_list(self):
        found = {}
        for entry in self._data():
            able = entry.get("capabilities") if isinstance(entry.get("capabilities"), dict) else {}
            if not able.get("completion_chat") or entry.get("deprecation"):
                continue
            name = str(entry["id"])
            names = {"tools": "function_calling", "vision": "vision", "thinking": "reasoning"}
            found[name] = base.model(
                name,
                str(entry.get("name") or ""),
                entry.get("max_context_length"),
                0,
                [ours for ours, theirs in names.items() if able.get(theirs)],
                [alias for alias in entry.get("aliases") or [] if isinstance(alias, str)],
            )
        return [found[name] for name in sorted(found)]


# Google's own word for a call it did not make: one of a local model earlier in the conversation, or the one Lutin makes for a
# file written in plain sight. Without it, the whole conversation is refused (« missing a thought_signature »).
UNSIGNED_CALL = {"google": {"thought_signature": "skip_thought_signature_validator"}}


class GeminiEngine(ChatCompletions):
    """Gemini, by Google. A tool call comes with a signature (`extra_content`) that must come back with it."""

    id = "gemini"
    name = "Google Gemini"
    base = "https://generativelanguage.googleapis.com/v1beta/openai"
    key_page = "https://aistudio.google.com/apikey"
    site = "https://ai.google.dev"
    free_plan = True
    signed_calls = True
    _OTHER = re.compile(r"image|tts|audio|live|embedding|aqa|robotics|computer-use|veo|lyria|imagen")

    def wire(self, method, body):
        sent = super().wire(method, body)
        for message in sent.get("messages") or ():
            calls = message.get("tool_calls") or ()
            # of several calls asked at once, only the first is signed
            if calls and not _signature(calls[0]):
                calls[0]["extra_content"] = {**(calls[0].get("extra_content") or {}), **UNSIGNED_CALL}
        return sent

    def _read_list(self):
        from . import prices

        known = prices.public_list()
        names = sorted(str(entry["id"]).removeprefix("models/") for entry in self._data())
        return [
            described(name, known.get("google/" + name) or {})
            for name in names
            if name.startswith("gemini-") and not self._OTHER.search(name)
        ]


def _signature(call):
    google = (call.get("extra_content") or {}).get("google")
    return google.get("thought_signature") if isinstance(google, dict) else None


def _without_vectors(record):
    return engine_capabilities.EngineCapabilities(**dict(record.as_dict(), embeddings=engine_capabilities.NO))


def _architecture(entry):
    found = entry.get("architecture")
    return found if isinstance(found, dict) else {}


def described(name, entry):
    """A model from its entry of OpenRouter's list; its capabilities stay unknown when it is not there."""
    if not entry:
        return base.model(name, capabilities=None)
    accepts = entry.get("supported_parameters") or []
    top = entry.get("top_provider") if isinstance(entry.get("top_provider"), dict) else {}
    able = [ours for ours, theirs in (("tools", "tools"), ("thinking", "reasoning")) if theirs in accepts]
    if "image" in (_architecture(entry).get("input_modalities") or []):
        able.append("vision")
    label = str(entry.get("name") or "")
    return base.model(name, label, entry.get("context_length"), top.get("max_completion_tokens"), able)
