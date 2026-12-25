"""Claude, through the Messages API of Anthropic, translated from and to Ollama's format at this border.

What differs from the other providers, and is handled here:

- the instructions are apart from the messages (`system`), and a conversation starts and ends with the person's turn;
- a tool call is a block of the assistant's turn, and the results of all its calls come back in ONE turn right after it;
  a call without its result (a turn that was stopped) is refused, so it gets one that says so;
- the sampling settings are refused by this version of the API: none is sent;
- the reflection cannot be switched off on the recent models: « no reflection » asks for the lowest effort instead, and
  the longest answer keeps room for it. Its blocks are not sent back: they are valid only in an unchanged conversation,
  and Lutin shortens the old turns;
- the start of the conversation is cached on their side (`cache_control`): a long conversation costs about a tenth to read
  again.
"""

from __future__ import annotations

import json

from .. import engine_capabilities, engines
from ..i18n import t as _t
from ..openai_engine import _count, _dict, _loads, _text, arguments_json, image_type
from . import base

VERSION = "2026-10-21"
THINKING_ROOM = 4_000  # tokens kept for the reflection of a small task, which counts in the longest answer
_KEPT = (
    "type",
    "properties",
    "required",
    "items",
    "enum",
    "const",
    "anyOf",
    "allOf",
    "$ref",
    "$defs",
    "description",
    "title",
)
_FORMATS = ("date-time", "time", "date", "duration", "email", "hostname", "uri", "ipv4", "ipv6", "uuid")


def _blocks(message):
    """The text and the pictures of a turn, as blocks; an empty text is refused, so it is left out."""
    text = str(message.get("content") or "")
    found = [
        {"type": "image", "source": {"type": "base64", "media_type": image_type(image), "data": image}}
        for image in message.get("images") or []
    ]
    return [*found, {"type": "text", "text": text}] if text.strip() else found


def _put(turns, role, blocks):
    """Add blocks to the last turn when it has the same role, else open one."""
    if not blocks:
        return
    if turns and turns[-1]["role"] == role:
        turns[-1]["content"].extend(blocks)
    else:
        turns.append({"role": role, "content": list(blocks)})


def conversation(messages):
    """(system, turns) from messages in Ollama's format."""
    system, turns, waiting, counter = [], [], [], 0

    def close_calls():
        # a result for every call, before anything else is said
        _put(
            turns,
            "user",
            [
                {
                    "type": "tool_result",
                    "tool_use_id": ident,
                    "content": _t("(pas de résultat : l'outil a été interrompu)"),
                }
                for ident in waiting
            ],
        )
        waiting.clear()

    for message in messages or []:
        role = message.get("role")
        if role == "tool":
            text = str(message.get("content") or "")
            if waiting:
                block = {"type": "tool_result", "tool_use_id": waiting.pop(0), "content": text or "-"}
            else:
                # its call is no longer in the conversation (its start was shortened)
                block = {"type": "text", "text": "[{} : {}]".format(message.get("tool_name") or "outil", text[:4000])}
            _put(turns, "user", [block])
            continue
        close_calls()
        if role == "system":
            text = str(message.get("content") or "")
            if text.strip() and turns:
                _put(turns, "user", [{"type": "text", "text": text}])
            elif text.strip():
                system.append(text)
        elif role == "assistant":
            blocks = _blocks({"content": message.get("content")})
            for call in message.get("tool_calls") or []:
                function = call.get("function") or {}
                counter += 1
                waiting.append(f"call_{counter}")
                blocks.append(
                    {
                        "type": "tool_use",
                        "id": waiting[-1],
                        "name": function.get("name", ""),
                        "input": arguments_json(function.get("arguments")),
                    }
                )
            _put(turns, "assistant", blocks)
        else:
            _put(turns, "user", _blocks(message))
    close_calls()
    if turns and turns[0]["role"] == "assistant":
        turns.insert(
            0, {"role": "user", "content": [{"type": "text", "text": _t("(début de la conversation retiré)")}]}
        )
    if not turns or turns[-1]["role"] == "assistant":
        turns.append({"role": "user", "content": [{"type": "text", "text": _t("(continue)")}]})
    return "\n\n".join(system), turns


def plain_schema(schema):
    """A schema reduced to what the API takes, or None when it cannot be (an object with free keys)."""
    if not isinstance(schema, dict):
        return None
    result = {key: schema[key] for key in _KEPT if key in schema}
    if schema.get("format") in _FORMATS:
        result["format"] = schema["format"]
    for group in ("properties", "$defs"):
        if isinstance(result.get(group), dict):
            result[group] = {name: plain_schema(inner) for name, inner in result[group].items()}
            if None in result[group].values():
                return None
    for group in ("anyOf", "allOf"):
        if isinstance(result.get(group), list):
            result[group] = [plain_schema(inner) for inner in result[group]]
            if None in result[group]:
                return None
    if "items" in result:
        result["items"] = plain_schema(result["items"])
        if result["items"] is None:
            return None
    if result.get("type") == "object" or "properties" in result:
        if not result.get("properties"):
            return None
        result["additionalProperties"] = False
    return result


def counts(usage):
    """The figures of an answer in Ollama's names. What was found in the cache, or put in it, counts in what was read."""
    usage = _dict(usage)
    fresh, kept, found = (
        _count(usage.get(key)) or 0
        for key in ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")
    )
    return {
        "prompt_eval_count": fresh + kept + found,
        "eval_count": _count(usage.get("output_tokens")) or 0,
        "prompt_cached_count": found,
        "prompt_cache_write_count": kept,
    }


def _refusal(reason):
    """What the person reads when the answer ended without one, or ''."""
    if reason == "refusal":
        return _t("Claude a refusé de répondre à cette demande. Reformule-la, ou choisis un autre modèle.")
    if reason == "schema_enforcement_failed":
        return _t("Claude n'a pas respecté la forme demandée : réessaie.")
    return ""


def _finish(reason):
    return "length" if reason in ("max_tokens", "model_context_window_exceeded") else "stop"


class MessagesStream:
    """The events of a streamed answer, in Ollama's format. Closing it closes the connection: Claude stops."""

    def __init__(self, reponse):
        self.reponse = reponse

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.reponse.close()
        return False

    def __iter__(self):
        calls, usage, reason, ended = {}, {}, "", False
        for raw in self.reponse:
            line = raw.decode("utf-8", "replace").strip() if isinstance(raw, (bytes, bytearray)) else str(raw).strip()
            if not line.startswith("data:"):
                continue
            try:
                event = _dict(_loads(line[5:].strip()))
            except ValueError:
                continue
            kind = event.get("type")
            if kind == "error":
                yield {
                    "error": _text(_dict(event.get("error")).get("message")) or _t("Claude a coupé la réponse."),
                    **counts(usage),
                }
                return
            if kind == "message_start":
                usage.update(_dict(_dict(event.get("message")).get("usage")))
            elif kind == "content_block_start":
                block = _dict(event.get("content_block"))
                if block.get("type") == "tool_use":
                    calls[event.get("index")] = (_text(block.get("name")), [], block.get("input"))
            elif kind == "content_block_delta":
                delta = _dict(event.get("delta"))
                if _text(delta.get("text")):
                    yield {"message": {"role": "assistant", "content": delta["text"]}, "done": False}
                elif _text(delta.get("thinking")):
                    yield {"message": {"role": "assistant", "thinking": delta["thinking"]}, "done": False}
                elif _text(delta.get("partial_json")) and event.get("index") in calls:
                    calls[event["index"]][1].append(delta["partial_json"])
            elif kind == "message_delta":
                usage.update({key: value for key, value in _dict(event.get("usage")).items() if value is not None})
                reason = _text(_dict(event.get("delta")).get("stop_reason")) or reason
            elif kind == "message_stop":
                ended = True
                break
        if _refusal(reason):
            yield {"error": _refusal(reason), **counts(usage)}
            return
        if not (ended or reason):
            yield engines.cut_answer()
            return
        cut_calls = bool(calls) and _finish(reason) == "length"  # a call cut by the longest answer is not whole
        if calls and not cut_calls:
            yield {
                "message": {
                    "role": "assistant",
                    "tool_calls": [
                        {
                            "function": {
                                "name": name,
                                "arguments": arguments_json("".join(pieces) or json.dumps(start or {})),
                            }
                        }
                        for _, (name, pieces, start) in sorted(calls.items())
                    ],
                },
                "done": False,
            }
        cut = {"cut_calls": True} if cut_calls else {}
        yield {"done": True, "done_reason": _finish(reason), **cut, **counts(usage)}


class AnthropicEngine(base.OnlineEngine):
    """Claude, by Anthropic."""

    id = "anthropic"
    name = "Anthropic (Claude)"
    base = "https://api.anthropic.com/v1"
    key_page = "https://platform.claude.com/settings/keys"
    site = "https://www.anthropic.com"
    writes_cache = True  # what is read may be put in the cache, which is billed more (`prices.CACHE_WRITE`)

    def _identity(self):
        return {"x-api-key": self.api_key(), "anthropic-version": VERSION}

    def _read_list(self):
        found, after = [], ""
        while True:
            page = self._json("/models?limit=1000" + (f"&after_id={after}" if after else ""), None, 15)
            for entry in page.get("data") or []:
                able = _dict(entry.get("capabilities"))

                def supported(*path, able=able):
                    for step in path:
                        able = _dict(able.get(step))
                    return able.get("supported") is True

                described = base.model(
                    str(entry["id"]),
                    _text(entry.get("display_name")),
                    entry.get("max_input_tokens"),
                    entry.get("max_tokens"),
                    ["tools"]
                    + ["vision"] * supported("image_input")
                    + ["thinking"] * supported("thinking", "types", "adaptive"),
                )
                described["effort"] = supported("effort", "low")
                described["schema"] = supported("structured_outputs")
                found.append(described)
            after = _text(page.get("last_id"))
            if not page.get("has_more") or not after:
                return found

    def wire(self, method, body):
        if method == "embeddings":
            return body
        name = str(body.get("model") or "")
        entry = self._entry(name) or {}
        system, turns = conversation(body.get("messages"))
        sent = {
            "model": name,
            "max_tokens": self.longest_answer(body),
            "messages": turns,
            "stream": method == "chat_stream",
            "cache_control": {"type": "ephemeral"},
        }
        if system:
            sent["system"] = system
        if body.get("tools"):
            sent["tools"] = [
                {
                    "name": function.get("name", ""),
                    "description": function.get("description") or "",
                    "input_schema": function.get("parameters") or {"type": "object", "properties": {}},
                }
                for function in (tool.get("function") or {} for tool in body["tools"])
            ]
        settings = {}
        if "thinking" in (entry.get("capabilities") or ()):
            sent["thinking"] = {"type": "adaptive", "display": "summarized"}
            if body.get("think") is False and entry.get("effort"):
                settings["effort"] = "low"
            elif body.get("effort") and entry.get("effort"):
                settings["effort"] = body["effort"]
        schema = plain_schema(body.get("format")) if entry.get("schema") else None
        if schema:
            settings["format"] = {"type": "json_schema", "schema": schema}
        if settings:
            sent["output_config"] = settings
        return sent

    def longest_answer(self, body):
        longest = super().longest_answer(body)
        entry = self._entry(str(body.get("model") or "")) or {}
        if "thinking" not in (entry.get("capabilities") or ()):
            return longest
        room = longest + THINKING_ROOM if longest < THINKING_ROOM else longest
        return min(room, entry.get("output") or room)

    def chat(self, body, timeout=60):
        reply = _dict(self._json("/messages", self.wire("chat", body), timeout))
        reason = _text(reply.get("stop_reason"))
        if _refusal(reason):
            raise ValueError(_refusal(reason))
        message = {"role": "assistant", "content": ""}
        for block in reply.get("content") or []:
            if block.get("type") == "text":
                message["content"] += _text(block.get("text"))
            elif block.get("type") == "thinking" and _text(block.get("thinking")):
                message["thinking"] = message.get("thinking", "") + block["thinking"]
            elif block.get("type") == "tool_use" and _finish(reason) == "stop":
                message.setdefault("tool_calls", []).append(
                    {"function": {"name": _text(block.get("name")), "arguments": arguments_json(block.get("input"))}}
                )
        return {"message": message, "done": True, "done_reason": _finish(reason), **counts(reply.get("usage"))}

    def chat_stream(self, body, timeout=900):
        return MessagesStream(self._request("/messages", self.wire("chat_stream", body), timeout, True))

    def embeddings(self, model, texts, timeout=60):
        return engines.Engine.embeddings(self, model, texts, timeout)

    def grid(self):
        return dict(super().grid(), embeddings=("non", _t("Anthropic n'en propose pas.")))

    def loop_capabilities(self):
        record = super().loop_capabilities()
        return engine_capabilities.EngineCapabilities(
            **dict(record.as_dict(), embeddings=engine_capabilities.NO, prompt_cache=engine_capabilities.ON_REQUEST)
        )
