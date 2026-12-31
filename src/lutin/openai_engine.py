"""The "OpenAI-compatible" engine: llama.cpp server, LM Studio, vLLM, Strata... any server that speaks
`/v1/chat/completions`.

Lutin keeps Ollama's format internally (messages, tools, stream of events). This module translates at the border:
  - the request: messages (tool calls with their identifier, images as data URLs), options (temperature, top_p...) and
    tools;
  - the streamed answer (SSE): text, reasoning (`reasoning_content`), tool calls rebuilt piece by piece, token counts
    and durations;
  - the answer in one go.
It knows nothing about installing a server: see llamacpp_engine.py. No dependency.
"""

import base64
import json
import math
import re
import secrets
import socket
import time
import urllib.error
import urllib.parse
import urllib.request

from . import engines, message_order, model_advice, model_info
from .i18n import t as _t


# Seconds an answer about the window is kept.
WINDOW_TTL = 30


def image_type(base64_texte):
    """The MIME type of an image from the first characters of its base64 content."""
    start = str(base64_texte)[:12]
    if start.startswith("iVBOR"):
        return "image/png"
    if start.startswith("/9j/"):
        return "image/jpeg"
    if start.startswith("R0lG"):
        return "image/gif"
    if start.startswith("UklG"):
        return "image/webp"
    return "image/png"


def form(fields, data, kind):
    """(the body, its content type) of a form that sends a recording, as `/v1/audio/transcriptions` reads it."""
    limit = "lutin" + secrets.token_hex(16)
    head = "".join(
        f'--{limit}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'
        for name, value in fields.items()
    )
    head += (
        f'--{limit}\r\nContent-Disposition: form-data; name="file"; filename="recording.{kind}"\r\n'
        f"Content-Type: audio/{'mpeg' if kind == 'mp3' else kind}\r\n\r\n"
    )
    body = head.encode("utf-8") + data + f"\r\n--{limit}--\r\n".encode()
    return body, "multipart/form-data; boundary=" + limit


def to_openai(body, gabarit=False, extras=False, one_call=False, strict=None):
    """The body of a chat request in Ollama's format -> the body of `/v1/chat/completions`. `extras`: give back with each
    tool call the `extra_content` it came with (Gemini signs its calls; another server would refuse the field).
    `one_call`: the template of the model takes one call per message only (Llama 3). `strict`: the server applies the
    template of a model, which may refuse an order of the messages or a form of the calls (none: when it is local)."""
    strict = gabarit if strict is None else strict
    messages, pending, counter = [], [], 0
    for message in body.get("messages") or []:
        role = message.get("role")
        if role == "assistant" and message.get("tool_calls"):
            calls = []
            for call in message["tool_calls"]:
                function = call.get("function") or {}
                counter += 1
                # Mistral's templates want nine letters or digits, and refuse the whole conversation for another form.
                ident = "call%05d" % counter if strict else call.get("id") or "call_%d" % counter
                pending.append((ident, function.get("name", "")))
                arguments = function.get("arguments")
                calls.append(
                    {
                        "id": ident,
                        "type": "function",
                        "function": {
                            "name": function.get("name", ""),
                            "arguments": arguments
                            if isinstance(arguments, str)
                            else json.dumps(arguments or {}, ensure_ascii=False),
                        },
                        **({"extra_content": call["extra_content"]} if extras and call.get("extra_content") else {}),
                    }
                )
            messages.append({"role": "assistant", "content": message.get("content") or "", "tool_calls": calls})
            if gabarit and message.get("thinking"):
                messages[-1]["reasoning_content"] = message["thinking"]  # the template of the model reads it, or not
        elif role == "tool":
            if pending:
                ident, _ = pending.pop(0)
                messages.append({"role": "tool", "tool_call_id": ident, "content": str(message.get("content") or "")})
            else:
                # A result whose call is no longer in the conversation (pruned start): the server would refuse it,
                # so it is kept as text.
                messages.append(
                    {
                        "role": "user",
                        "content": "[{} : {}]".format(
                            message.get("tool_name") or "outil", str(message.get("content") or "")[:4000]
                        ),
                    }
                )
        elif (message.get("images") or message.get("audio")) and role == "user":
            parts = [{"type": "text", "text": message.get("content") or ""}]
            parts += [
                {"type": "image_url", "image_url": {"url": f"data:{image_type(image)};base64,{image}"}}
                for image in message.get("images") or ()
            ]
            parts += [{"type": "input_audio", "input_audio": dict(sound)} for sound in message.get("audio") or ()]
            messages.append({"role": "user", "content": parts})
        else:
            messages.append({"role": role or "user", "content": message.get("content") or ""})
    if strict:
        messages = message_order.in_order(message_order.one_call_each(messages) if one_call else messages)
    options = body.get("options") or {}
    stream = bool(body.get("stream", True))
    result = {"model": body.get("model", ""), "messages": messages, "stream": stream}
    for source, target in (
        ("temperature", "temperature"),
        ("top_p", "top_p"),
        ("top_k", "top_k"),
        ("min_p", "min_p"),
        ("repeat_penalty", "repeat_penalty"),
        ("presence_penalty", "presence_penalty"),
        ("frequency_penalty", "frequency_penalty"),
        ("seed", "seed"),
        ("stop", "stop"),
        *((("dry_multiplier", "dry_multiplier"), ("xtc_probability", "xtc_probability")) if gabarit else ()),
    ):
        if options.get(source) is not None:
            result[target] = options[source]
    if int(options.get("num_predict") or 0) > 0:
        result["max_tokens"] = int(options["num_predict"])
    if body.get("tools"):
        result["tools"] = body["tools"]
    if isinstance(body.get("grammar"), str) and body["grammar"]:
        # A GBNF grammar (llama-server reads it from the request: tools/server/README.md): the setting « tool grammar ».
        result["grammar"] = body["grammar"]
    if body.get("format") == "json":
        result["response_format"] = {"type": "json_object"}
    elif isinstance(body.get("format"), dict):
        # A schema (Ollama's format): OpenAI's form, which llama-server reads too (tools/server/README.md).
        result["response_format"] = {
            "type": "json_schema",
            "json_schema": {"name": "reponse", "schema": body["format"]},
        }
    if gabarit and body.get("think") is False:
        # "No reflection" (a commit message, a title, the scribe...): the servers Lutin runs here (llama-server,
        # TabbyAPI, vLLM, LM Studio) read it from the variables of the model's template. Without it a Qwen3 model
        # thought for minutes before a one-line answer, and the request timed out.
        result["chat_template_kwargs"] = {"enable_thinking": False}
        if body.get("reasoning_effort"):  # a model that always thinks is asked to think little
            result["chat_template_kwargs"]["reasoning_effort"] = body["reasoning_effort"]
    elif gabarit and body.get("reasoning_effort"):
        result["reasoning_effort"] = body["reasoning_effort"]
    if stream:
        result["stream_options"] = {"include_usage": True}
    return result


def arguments_json(text):
    """The arguments of a tool call (JSON text, sometimes not closed) -> dictionary ({} if unreadable)."""
    if isinstance(text, dict):
        return text
    text = str(text or "").strip()
    if not text:
        return {}
    for attempt in (text, re.sub(r",\s*([}\]])", r"\1", text), text + "}"):
        try:
            value = json.loads(attempt)
            return value if isinstance(value, dict) else {}
        except ValueError:
            continue
        except RecursionError:
            # Nested far too deep for the reader: no other form of the same text will do better.
            return {}
    return {}


def _loads(text):
    """`json.loads`, with JSON nested too deep for the reader reported as the ValueError the callers already handle."""
    try:
        return json.loads(text)
    except RecursionError as error:
        raise ValueError("JSON nested too deep") from error


def _efforts(props):
    """The efforts of reflection a recent llama-server says its model takes (`/props`, `reasoning_effort_levels`)."""
    levels = props.get("reasoning_effort_levels")
    return tuple(level for level in levels if isinstance(level, str)) if isinstance(levels, list) else ()


def _dict(value):
    """`value` if it is an object, else an empty one (a field of the wrong shape is ignored)."""
    return value if isinstance(value, dict) else {}


def _text(value):
    """`value` if it is text, else an empty text."""
    return value if isinstance(value, str) else ""


def _number(value):
    """`value` if it is a finite number that is not a boolean (JSON allows `Infinity`, and `True` is 1), else None."""
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return None
    return value


def _count(value):
    """A token count: a finite number, or a text made of digits, as an integer; None for anything else."""
    if isinstance(value, str) and value.strip().lstrip("-").isdigit():
        value = int(value)
    value = _number(value)
    return None if value is None else int(value)


def counts(usage, timings):
    """The end-of-answer figures in Ollama's format (tokens read and written, durations in nanoseconds).

    Taken from `usage` (OpenAI) and `timings` (llama.cpp). A figure that is not a finite number is ignored, and so is
    a `usage` or `timings` that is not an object.
    """
    usage, timings = _dict(usage), _dict(timings)
    prompt_tokens = _count(usage.get("prompt_tokens"))
    from_usage = bool(prompt_tokens)
    result = {
        "prompt_eval_count": prompt_tokens or _count(timings.get("prompt_n")) or 0,
        "eval_count": _count(usage.get("completion_tokens")) or _count(timings.get("predicted_n")) or 0,
    }
    if not from_usage:
        # llama.cpp's `prompt_n` is what the engine read: the cached tokens are not in it (`usage.prompt_tokens` has them).
        result["prompt_count_without_cached"] = True
    predicted_ms, prompt_ms = _number(timings.get("predicted_ms")), _number(timings.get("prompt_ms"))
    if predicted_ms and predicted_ms > 0:
        result["eval_duration"] = int(predicted_ms * 1e6)
    if prompt_ms and prompt_ms > 0:
        result["prompt_eval_duration"] = int(prompt_ms * 1e6)
    if result.get("eval_duration") or result.get("prompt_eval_duration"):
        result["total_duration"] = result.get("eval_duration", 0) + result.get("prompt_eval_duration", 0)
    # The start of the request the engine did not read again (2.1): llama.cpp's `cache_n`, or the OpenAI
    # `prompt_tokens_details.cached_tokens` (vLLM, LM Studio...). Absent when the engine does not say.
    cached = _number(timings.get("cache_n"))
    if cached is None:
        cached = _number(_dict(usage.get("prompt_tokens_details")).get("cached_tokens"))
    if cached is not None and cached >= 0:
        result["prompt_cached_count"] = int(cached)
    return result


def from_openai_full(rep):
    """The one-go answer of `/v1/chat/completions` -> {message, done, ...} in Ollama's format.

    What is not of the expected shape (an answer that is not an object, a choice, a message or a call of the wrong
    type) is ignored: the result is then an empty answer.
    """
    rep = _dict(rep)
    choices = rep.get("choices")
    choice = _dict(choices[0]) if isinstance(choices, list) and choices else {}
    source = _dict(choice.get("message"))
    message = {"role": "assistant", "content": _text(source.get("content"))}
    reasoning = _text(source.get("reasoning_content")) or _text(source.get("reasoning"))
    if reasoning:
        message["thinking"] = reasoning
    source_calls = source.get("tool_calls")
    if isinstance(source_calls, list) and source_calls:
        message["tool_calls"] = [
            {
                "function": {
                    "name": _text(_dict(call.get("function")).get("name")),
                    "arguments": arguments_json(_dict(call.get("function")).get("arguments")),
                },
                **({"extra_content": call["extra_content"]} if isinstance(call.get("extra_content"), dict) else {}),
            }
            for call in source_calls
            if isinstance(call, dict)
        ]
    return dict(
        {"message": message, "done": True, "done_reason": _text(choice.get("finish_reason")) or "stop"},
        **counts(rep.get("usage"), rep.get("timings")),
    )


def _whole(reponse):
    """Did this HTTP answer, read to its end, really reach it? Only a chunked one says so: `http.client` hides a cut from
    whoever reads by lines, but does not take the last chunk for read."""
    return getattr(reponse, "chunked", False) is True and getattr(reponse, "chunk_left", 0) is None


class OpenAIStream:
    """The events of a streamed answer (SSE), translated to Ollama's format.

    Closing the manager closes the connection: the server stops generating.
    """

    def __init__(self, reponse):
        self.reponse = reponse

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.reponse.close()
        return False

    def __iter__(self):
        calls, finish, usage, timings, ended, begun = {}, "", None, None, False, False
        for raw in self.reponse:
            line = raw.decode("utf-8", "replace").strip() if isinstance(raw, (bytes, bytearray)) else str(raw).strip()
            if not line.startswith("data:"):
                continue
            payload = line[5:].strip()
            if payload == "[DONE]":
                ended = True
                break
            try:
                event = _loads(payload)
            except ValueError:
                continue
            if not isinstance(event, dict):
                continue
            begun = True
            if event.get("error"):
                error = event["error"]
                yield {"error": str(error.get("message") if isinstance(error, dict) else error)}
                return
            if isinstance(event.get("usage"), dict) and event["usage"]:
                usage = event["usage"]
                ended = ended or not event.get("choices")  # the figures alone: `include_usage` puts them at the end
            if isinstance(event.get("timings"), dict) and event["timings"]:
                timings = event["timings"]
            choices = event.get("choices")
            for choice in choices if isinstance(choices, list) else []:
                if not isinstance(choice, dict):
                    continue
                delta = _dict(choice.get("delta"))
                reasoning = _text(delta.get("reasoning_content")) or _text(delta.get("reasoning"))
                if reasoning:
                    yield {"message": {"role": "assistant", "thinking": reasoning}, "done": False}
                if _text(delta.get("content")):
                    yield {"message": {"role": "assistant", "content": delta["content"]}, "done": False}
                delta_calls = delta.get("tool_calls")
                for call in delta_calls if isinstance(delta_calls, list) else []:
                    if not isinstance(call, dict):
                        continue
                    function = _dict(call.get("function"))
                    index = call.get("index")
                    if isinstance(index, bool) or not isinstance(index, int):
                        index = len(calls)
                    cumulated = calls.setdefault(index, {"name": "", "arguments": []})
                    cumulated["name"] = _text(function.get("name")) or cumulated["name"]
                    if isinstance(call.get("extra_content"), dict):
                        cumulated["extra"] = {"extra_content": call["extra_content"]}
                    # The pieces are joined once at the end: a text grown by `+=` for each of 100,000 deltas is quadratic.
                    if _text(function.get("arguments")):
                        cumulated["arguments"].append(function["arguments"])
                finish = _text(choice.get("finish_reason")) or finish
        # Some servers forget `[DONE]`, others `finish_reason`; a stream without any event is an empty answer.
        if begun and not (ended or finish or _whole(self.reponse)):
            yield engines.cut_answer()
            return
        cut_calls = bool(calls) and finish == "length"  # a call cut by the longest answer is not whole: it is not run
        if calls and not cut_calls:
            yield {
                "message": {
                    "role": "assistant",
                    "tool_calls": [
                        {
                            "function": {"name": call["name"], "arguments": arguments_json("".join(call["arguments"]))},
                            **call.get("extra", {}),
                        }
                        for _, call in sorted(calls.items())
                    ],
                },
                "done": False,
            }
        yield dict(
            {"done": True, "done_reason": "stop" if finish in ("", "tool_calls") else finish},
            **({"cut_calls": True} if cut_calls else {}),
            **counts(usage, timings),
        )


class OpenAIEngine(engines.Engine):
    """The conversation with an OpenAI-compatible server.

    Subclasses say where it is (`adresse`) and how to identify (`cle`); they also manage its installation if they can.
    """

    kind = "openai"

    def address(self):
        """The base address, ending with /v1 ("http://127.0.0.1:8080/v1"), or "" if it is not known."""
        return ""

    def api_key(self):
        """The API key to send, or "" for none."""
        return ""

    def _request(self, path, body=None, timeout=10, flux=False):
        base = self.address().rstrip("/")
        if not base:
            raise urllib.error.URLError(_t("aucune adresse pour ce moteur"))
        if engines.CONTEXT["hors_ligne"]() and not engines.is_local(base):
            raise urllib.error.URLError(_t("mode hors ligne : ce moteur distant n'est pas joint"))
        content_type = "application/json"
        if isinstance(body, tuple):  # a form, ready (`form`)
            body, content_type = body
        elif body is not None:
            body = json.dumps(body).encode("utf-8")
        request = urllib.request.Request(
            base + path, data=body, headers={"Content-Type": content_type}, method="GET" if body is None else "POST"
        )
        for name, value in self._identity().items():
            request.add_unredirected_header(name, value)
        return self._open(request, timeout)

    def _identity(self):
        """The headers that say who asks. They hold the key: they go to the address asked for, never to the one a redirect
        gives."""
        return {"Authorization": "Bearer " + self.api_key()} if self.api_key() else {}

    def _open(self, request, timeout):
        return urllib.request.urlopen(request, timeout=timeout)

    def _listening(self):
        """False if the server is on this machine and nobody listens on its port, seen in 0.3 s at most.

        On Windows, a request to a closed local port fails only after about 2 s: the engine list makes several per
        card. True for a remote address (the request will tell).
        """
        base = self.address().rstrip("/")
        if not engines.is_local(base):
            return True
        parts = urllib.parse.urlsplit(base)
        try:
            with socket.create_connection(
                (parts.hostname, parts.port or (443 if parts.scheme == "https" else 80)), timeout=0.3
            ):
                return True
        except OSError:
            return False

    def _json(self, path, body=None, timeout=10):
        with self._request(path, body, timeout) as response:
            return _loads(response.read().decode("utf-8"))

    def is_active(self):
        """Does the server answer on `/models`?"""
        if not self._listening():
            return False
        try:
            self._json("/models", None, 3)
            return True
        except (urllib.error.URLError, OSError, ValueError):
            return False

    def models(self):
        """The models the server lists, with their sizes when it says them."""
        if not self._listening():
            return {"actif": False, "installes": [], "tailles": {}}
        try:
            data = self._json("/models", None, 5).get("data") or []
        except (urllib.error.URLError, OSError, ValueError):
            return {"actif": False, "installes": [], "tailles": {}}
        names = [str(model.get("id")) for model in data if model.get("id")]
        return {
            "actif": True,
            "installes": names,
            "tailles": {
                str(model["id"]): int((model.get("meta") or {}).get("size") or 0)
                for model in data
                if model.get("id") and (model.get("meta") or {}).get("size")
            },
        }

    def in_memory(self, model):
        """A server of this kind keeps its model loaded: if it answers, it is ready (no "loading" to announce)."""
        return {"taille": 0, "vram": 0} if self.is_active() else None

    def embeddings(self, model, texts, timeout=60):
        """The vectors of these texts through `/v1/embeddings` (the server must have started with an embeddings model)."""
        response = self._json("/embeddings", {"model": model, "input": list(texts)}, timeout)
        data = sorted(
            (item for item in (response.get("data") or []) if isinstance(item, dict)),
            key=lambda item: item.get("index", 0),
        )
        if len(data) != len(texts) or not all(
            isinstance(item.get("embedding"), list) and item["embedding"] for item in data
        ):
            raise ValueError(_t("Réponse d'embeddings inattendue."))
        return [item["embedding"] for item in data]

    # -- what a person says
    audio_kinds = ("wav", "mp3", "flac")  # what llama-server decodes
    audio_in_chat = True

    def hears(self, model):
        """What the server says of this model: its `architecture` in `/v1/models` (a router answers it without loading
        anything), else the `modalities` of `/props`. Kept for WINDOW_TTL seconds; asked only on this machine."""
        if not engines.is_local(self.address()) or not self._listening():
            return False
        cache, now = self.__dict__.setdefault("_hears_cache", {}), time.monotonic()
        kept = cache.get(model)
        if not kept or now - kept[0] >= WINDOW_TTL:
            kept = cache[model] = (now, self._says_it_hears(model))
        return kept[1]

    def _says_it_hears(self, model):
        base = self.address().rstrip("/")
        try:
            for entry in _dict(self._get_json(base + "/models")).get("data") or []:
                reads = _dict(_dict(entry).get("architecture")).get("input_modalities")
                if _dict(entry).get("id") == model and isinstance(reads, list):
                    return "audio" in reads
            props = self._get_json(base.removesuffix("/v1") + "/props?model=" + urllib.parse.quote(model, safe=""))
            return _dict(_dict(props).get("modalities")).get("audio") is True
        except (urllib.error.URLError, OSError, ValueError, TypeError):
            return False

    def transcribe(self, data, kind, model, context=0, timeout=600):
        """The words said in a recording, through `/v1/audio/transcriptions`; a server too old to have it is asked in a
        chat."""
        try:
            fields = {"model": model, "response_format": "json"}
            said = self._json("/audio/transcriptions", form(fields, data, kind), timeout)
            return _text(_dict(said).get("text"))
        except urllib.error.HTTPError as error:
            if error.code not in (404, 405, 501):
                raise
            error.close()
        asked = {
            "role": "user",
            "content": "Write down this recording word for word, in the language spoken. Answer with these words only.",
            "audio": [{"data": base64.b64encode(data).decode("ascii"), "format": kind}],
        }
        body = {"model": model, "messages": [asked], "stream": False, "think": False, "options": {"temperature": 0}}
        answer = from_openai_full(self._json("/chat/completions", to_openai(body, self._template()), timeout))
        return answer["message"]["content"]

    def _get_json(self, url, timeout=1.0):
        """A JSON answer from an address of this server (not necessarily under /v1: llama-server and LM Studio keep their
        own routes at the root)."""
        if engines.CONTEXT["hors_ligne"]() and not engines.is_local(url):
            raise urllib.error.URLError(_t("mode hors ligne : ce moteur distant n'est pas joint"))
        request = urllib.request.Request(url)
        if self.api_key():
            request.add_unredirected_header("Authorization", "Bearer " + self.api_key())
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return _loads(response.read().decode("utf-8"))

    def window_limit(self, model):
        """The window this server gives a request, from what it says of itself (None when it does not say).

        Four ways, tried in turn, each one answered only by the server that has it: llama-server (`/props`, the window of
        a slot), LM Studio (`/api/v0/models`, the context a model was LOADED with: its maximum is not what a request gets),
        vLLM (`max_model_len` in the model list) and TabbyAPI (`/v1/model`). Kept for WINDOW_TTL seconds: a server may be
        started again with another window. Never raises: a server that does not answer gives None and the request goes as
        before.
        """
        if not self._listening():
            return None
        cache = self.__dict__.setdefault("_window_cache", {})
        now = time.monotonic()
        kept = cache.get(model)
        if kept and now - kept[0] < WINDOW_TTL:
            return kept[1]
        found = self._probe_window(model)
        cache[model] = (now, found)
        return found

    def _probe_window(self, model):
        base = self.address().rstrip("/")
        root = base[:-3] if base.endswith("/v1") else base
        for probe in (self._window_llama, self._window_lmstudio, self._window_listing, self._window_tabby):
            try:
                found = probe(root, base, model)
            except (urllib.error.URLError, OSError, ValueError, AttributeError, TypeError):
                continue
            if isinstance(found, int) and not isinstance(found, bool) and found > 0:
                return found
        return None

    def _window_llama(self, root, base, model):
        settings = (self._get_json(root + "/props") or {}).get("default_generation_settings") or {}
        return settings.get("n_ctx")

    def _window_lmstudio(self, root, base, model):
        for entry in (self._get_json(root + "/api/v0/models") or {}).get("data") or []:
            if entry.get("id") == model and entry.get("state") == "loaded":
                return entry.get("loaded_context_length")
        return None

    def _window_listing(self, root, base, model):
        for entry in (self._get_json(base + "/models") or {}).get("data") or []:
            if entry.get("id") == model:
                return entry.get("max_model_len")
        return None

    def _window_tabby(self, root, base, model):
        return ((self._get_json(base + "/model") or {}).get("parameters") or {}).get("max_seq_len")

    def _template(self):
        """A server on this machine takes `chat_template_kwargs`.

        A distant one may be a strict OpenAI-like API that refuses an unknown field.
        """
        return engines.is_local(self.address())

    def _template_facts(self, model):
        """What the template of this model says of its reflection (llama-server, `/props`): (it cannot be turned off, it
        reads an effort, the efforts it refuses, llama-server answered). Nothing (False, False, (), False) from another
        server."""
        now = time.monotonic()
        cache = self.__dict__.setdefault("_template_cache", {})
        kept = cache.get(model)
        if not kept or now - kept[0] >= WINDOW_TTL:
            root = self.address().rstrip("/").removesuffix("/v1")
            try:
                props = _dict(self._get_json(root + "/props?model=" + urllib.parse.quote(model, safe="")))
            except (urllib.error.URLError, OSError, ValueError, KeyError, TypeError):
                props = {}  # not llama-server
            template = str(props.get("chat_template") or "")
            refused = _dict(props.get("chat_template_caps")).get("reasoning_effort_rejected")
            kept = cache[model] = (
                now,
                model_info.ignores_no_thinking(template),
                "reasoning_effort" in template,
                tuple(refused) if isinstance(refused, list) else (),
                bool(props),
            )
            self.__dict__.setdefault("_template_ways", {})[model] = {
                "efforts": _efforts(props) or model_info.accepted_efforts(template),
                "one_call": "single tool-call" in template
                or _dict(props.get("chat_template_caps")).get("supports_parallel_tool_calls") is False,
            }
        return kept[1:]

    def _template_way(self, model):
        """How the template of this model wants a request: {"efforts": the only ones it accepts, "one_call": one tool call
        per message}; nothing known from a server that does not show it."""
        if not self._template():
            return {}
        self._template_facts(model)
        return self.__dict__["_template_ways"].get(model) or {}

    def goes_on(self, model):
        """Whether a last message of the assistant is one being written, from which the model goes on: llama-server does so;
        another server would answer it."""
        return self._template() and self._template_facts(str(model or ""))[3]

    def _with_room(self, body):
        """The request with room for a reflection that cannot be turned off, when llama-server says that its model has
        one (`model_info.ignores_no_thinking`): it counts in the longest answer, and a title came back empty. How long to
        think (`effort`) goes to a model that reads it."""
        wanted = body.get("effort")
        if ("think" not in body and not wanted) or not self._template():
            return body
        always, effort, refused, _ = self._template_facts(str(body.get("model") or ""))
        accepted = self._template_way(str(body.get("model") or "")).get("efforts") or ()
        if body.get("think") is not False:
            if not effort:
                return body
            if accepted and "none" in accepted:
                wanted = wanted or "high"  # Mistral thinks only when asked to
            wanted = model_advice.effort(wanted, accepted, refused)
            return dict(body, reasoning_effort=wanted) if wanted else body
        if not always:
            return body
        options = dict(body.get("options") or {})
        if int(options.get("num_predict") or 0) > 0:
            options["num_predict"] = int(options["num_predict"]) + model_info.THINKING_ROOM
        low = effort and "low" not in refused and (not accepted or "low" in accepted)
        return dict(body, options=options, **({"reasoning_effort": "low"} if low else {}))

    def wire(self, method, body):
        """The body of `/v1/chat/completions` for a chat; the one of `/v1/embeddings` is already in its form."""
        if method == "embeddings":
            return body
        several = any(len(message.get("tool_calls") or ()) > 1 for message in body.get("messages") or ())
        one_call = bool(several and self._template_way(str(body.get("model") or "")).get("one_call"))
        return to_openai(dict(body, stream=method == "chat_stream"), self._template(), one_call=one_call, strict=True)

    def chat(self, body, timeout=60):
        """A complete answer in Ollama's format."""
        return from_openai_full(self._json("/chat/completions", self.wire("chat", self._with_room(body)), timeout))

    def chat_stream(self, body, timeout=900):
        """The events of a streamed answer, in Ollama's format."""
        return OpenAIStream(
            self._request("/chat/completions", self.wire("chat_stream", self._with_room(body)), timeout, True)
        )
