"""An OpenAI-compatible endpoint (V2 API-006, ADR 0035): `POST /v1/chat/completions` and `GET /v1/models`, off by default.

What it is: a plain door to the models of the engine Lutin runs, in the shape other programs already speak, so an editor or
a script that knows OpenAI's API can use a local model through Lutin's own engine. What it is not: the agent. Nothing the
agent has is reachable through it: no tools (a request that offers some is refused, never ignored), no memory, no
conversation, no file, no project, no command. The messages the caller sends are the whole prompt, and the answer is the
model's text.

Who may call, once the person has turned it on (a setting that only the configurator changes, off at every start until it is
turned on):

- a token made for it, `Authorization: Bearer lutin-...`: shown once when made, kept only as a fingerprint, always with an
  expiry, revoked at once, and good for these two routes and nothing else;
- or a session of Lutin's own page (a paired device, the browser of this machine) with the page token, as for any write; a
  device paired read-only is refused.

It listens where Lutin listens, no further: the same address, port and access level, the same Host and Origin checks. A
caller that has no token and no session learns nothing: the endpoint answers as if it were not there when it is off.

This module holds what needs no connection: the token store, the reading of a request, and the shapes of the answers. The
connection is `lutin.server.openai_api`.
"""

import base64
import binascii
import hashlib
import json
import secrets
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

from .config import replace_retrying
from .i18n import t as _t

PREFIX = "lutin-"
DEFAULT_DAYS, MAX_DAYS = 30, 365
MAX_TOKENS = 20  # tokens kept at once
NAME_MAX = 60
# Failed attempts per address and minute before a caller is told to wait.
FAILURES_PER_MINUTE = 10
# What a request may hold.
MAX_MESSAGES, MAX_CHARS, MAX_ANSWER_TOKENS = 200, 400_000, 32768
# Images carried by a request (ADR 0042): at most this many, and this many bytes once decoded, in all.
MAX_IMAGES, MAX_IMAGE_BYTES = 8, 20 * 1024 * 1024
# The body of a request: the images in base64 (4/3 of their bytes) and the text. A body over the bound of /api/v1 is read
# only once the caller is known (lutin.server.openai_api).
BODY_MAX = 28_000_000
# How long an expired token stays in the list (to be seen and revoked) before it is dropped.
EXPIRED_KEPT_S = 30 * 86400
SAVE_SEEN_EVERY_S = 60


class Refused(Exception):
    """A request refused, in OpenAI's shape: a status, a type, a code a program can read, a message, the parameter at fault."""

    def __init__(self, status, type_, code, message, param=None, headers=None):
        super().__init__(message)
        self.status, self.type, self.code, self.message, self.param = status, type_, code, message, param
        self.headers = dict(headers or {})

    def body(self):
        return {"error": {"message": self.message, "type": self.type, "param": self.param, "code": self.code}}


def invalid(code, message, param=None):
    return Refused(400, "invalid_request_error", code, message, param)


# ------------------------------------------------------------------------------------------------------------ tokens


class Tokens:
    """The switch of the endpoint and its tokens.

    Only the fingerprint of a token is kept on disk: the file cannot be used to call. Without a file (tests) everything
    stays in memory. The switch is off until someone turns it on."""

    def __init__(self, file=None, clock=time.time):
        self.file, self.clock = (Path(file) if file else None), clock
        self.lock = threading.Lock()
        stored = self._read()
        self.on = stored.get("enabled") is True
        tokens = stored.get("tokens")
        self.entries = tokens if isinstance(tokens, dict) else {}
        self.failed = {}
        self.saved_at = 0.0

    # -- the file
    def _read(self):
        if self.file and self.file.is_file():
            try:
                stored = json.loads(self.file.read_bytes().decode("utf-8"))
                return stored if isinstance(stored, dict) else {}
            except (OSError, ValueError):
                pass
        return {}

    def _write(self):
        if self.file:
            self.file.parent.mkdir(parents=True, exist_ok=True)
            temporary = self.file.with_suffix(".tmp")
            temporary.write_bytes(
                json.dumps({"enabled": self.on, "tokens": self.entries}, ensure_ascii=False, indent=1).encode("utf-8")
            )
            replace_retrying(temporary, self.file)
            self.saved_at = self.clock()

    # -- the switch
    @property
    def enabled(self):
        return self.on

    def set_enabled(self, enabled):
        with self.lock:
            self.on = bool(enabled)
            self._write()

    # -- the tokens
    @staticmethod
    def _digest(secret):
        return hashlib.sha256(secret.encode("utf-8")).hexdigest()

    def _view(self, digest, entry):
        now = self.clock()
        return {
            "id": digest[:10],
            "name": entry["name"],
            "created": entry["created"],
            "expires": entry["expires"],
            "last_used": entry.get("last_used"),
            "expired": now >= entry["expires"],
        }

    def create(self, name, days=DEFAULT_DAYS):
        """(secret, view) of a new token. The secret is returned here and nowhere else.

        ValueError (a text for the person) when the name is empty, the duration is not between 1 and MAX_DAYS days, or
        MAX_TOKENS tokens are already there."""
        name = " ".join(str(name or "").split())[:NAME_MAX]
        if not name:
            raise ValueError(_t("Donne un nom au jeton (le programme qui l'utilisera)."))
        if isinstance(days, bool) or not isinstance(days, int) or not 1 <= days <= MAX_DAYS:
            raise ValueError(_t("La durée d'un jeton va de 1 à {} jours.").format(MAX_DAYS))
        with self.lock:
            self._drop_old()
            if len(self.entries) >= MAX_TOKENS:
                raise ValueError(
                    _t("Il y a déjà {} jetons : révoque-en un avant d'en faire un autre.").format(MAX_TOKENS)
                )
            secret = PREFIX + secrets.token_urlsafe(32)
            now = self.clock()
            digest = self._digest(secret)
            self.entries[digest] = {"name": name, "created": now, "expires": now + days * 86400, "last_used": None}
            self._write()
            return secret, self._view(digest, self.entries[digest])

    def _drop_old(self):
        now = self.clock()
        old = [d for d, e in self.entries.items() if now - e["expires"] > EXPIRED_KEPT_S]
        for digest in old:
            del self.entries[digest]

    def listing(self):
        """The tokens, newest first: id, name, creation, expiry, last use, expired. Never a secret."""
        with self.lock:
            self._drop_old()
            return sorted(
                (self._view(d, e) for d, e in self.entries.items()), key=lambda view: view["created"], reverse=True
            )

    def revoke(self, ident):
        """Revokes a token by its id; False when there is none. A call with it is refused from now on."""
        with self.lock:
            found = [d for d in self.entries if ident and len(ident) >= 6 and d.startswith(ident)]
            for digest in found:
                del self.entries[digest]
            if found:
                self._write()
            return bool(found)

    def valid(self, secret):
        """The view of the token this secret is, or None: unknown, revoked or expired."""
        if not isinstance(secret, str) or not secret.startswith(PREFIX):
            return None
        with self.lock:
            digest = self._digest(secret)
            entry = self.entries.get(digest)
            if entry is None or self.clock() >= entry["expires"]:
                return None
            now = self.clock()
            entry["last_used"] = now
            if now - self.saved_at > SAVE_SEEN_EVERY_S:
                self._write()
            return self._view(digest, entry)

    # -- the wrong guesses
    def blocked(self, address):
        """True when this address failed too many times in the last minute."""
        now = self.clock()
        recent = [stamp for stamp in self.failed.get(address, []) if now - stamp < 60]
        self.failed[address] = recent
        return len(recent) >= FAILURES_PER_MINUTE

    def failure(self, address):
        if len(self.failed) > 1000:
            self.failed.clear()
        self.failed.setdefault(address, []).append(self.clock())


# ------------------------------------------------------------------------------------------------------- the request


@dataclass
class Completion:
    """What a valid request asks, in Ollama's format (the one Lutin keeps inside)."""

    model: str
    messages: list
    options: dict
    stream: bool
    fmt: object = None  # "json", a schema (a dict), or None
    include_usage: bool = False
    stopped: list = field(default_factory=list)
    images: int = 0  # images carried by the messages


def image_kind(data: bytes) -> str | None:
    """« png », « jpeg », « gif » or « webp » from the first bytes of an image, whatever its name or declared type."""
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if data.startswith(b"\xff\xd8\xff"):
        return "jpeg"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "gif"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    return None


def _image_of(part, param, room):
    """(base64, bytes) of an image part carried by the request; `room`: the bytes still allowed. Refused otherwise."""
    value = part.get("image_url")
    url = value.get("url") if isinstance(value, dict) else value
    if not isinstance(url, str) or not url.strip():
        raise invalid("invalid_value", _t("Une image donne son contenu dans « image_url.url »."), param)
    head, comma, data = url.strip().partition(",")
    if not (comma and head.lower().startswith("data:") and head.lower().endswith(";base64")):
        raise invalid(
            "image_url_not_supported",
            _t(
                "Seules les images envoyées dans la requête sont lues (data:image/…;base64,…) : ce point d'accès ne va "
                "chercher aucune adresse."
            ),
            param,
        )
    data = "".join(data.split())
    if len(data) * 3 // 4 - (len(data) - len(data.rstrip("="))) > room:  # the decoded size, before decoding
        raise invalid(
            "images_too_large",
            _t("Les images d'une requête font au plus {} Mo en tout.").format(MAX_IMAGE_BYTES // (1024 * 1024)),
            param,
        )
    try:
        raw = base64.b64decode(data, validate=True)
    except (binascii.Error, ValueError):
        raw = b""
    if not raw or image_kind(raw) is None:
        raise invalid("invalid_image", _t("L'image doit être un PNG, un JPEG, un GIF ou un WebP en base64."), param)
    return data, len(raw)


def _content_of(content, param, images_allowed, room):
    """(text, images, bytes of the images) of a message's content: a string, or a list of text parts and, when
    `images_allowed`, image parts carried by the request. Anything else (a file, audio) is refused."""
    if content is None:
        return "", [], 0
    if isinstance(content, str):
        return content, [], 0
    if isinstance(content, list):
        pieces, images, used = [], [], 0
        for part in content:
            if isinstance(part, dict) and part.get("type") == "text" and isinstance(part.get("text"), str):
                pieces.append(part["text"])
            elif isinstance(part, dict) and part.get("type") == "image_url" and images_allowed:
                data, size = _image_of(part, param, room - used)
                images.append(data)
                used += size
            elif isinstance(part, dict) and part.get("type") == "image_url":
                raise invalid(
                    "unsupported_content",
                    _t("Une image n'est acceptée que dans un message de la personne (user)."),
                    param,
                )
            else:
                raise invalid("unsupported_content", _t("Un message contient du texte et des images seulement."), param)
        return "".join(pieces), images, used
    raise invalid("invalid_type", _t("Le contenu d'un message est un texte."), param)


def _number(body, key, low, high):
    value = body.get(key)
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not low <= value <= high:
        raise invalid("invalid_value", _t("« {} » doit être un nombre entre {} et {}.").format(key, low, high), key)
    return value


def parse(body, default_model, installed):
    """The `Completion` a chat-completions body asks for, or `Refused`.

    `default_model`: the model of Lutin's settings, used when none is named (or the name `lutin`). `installed`: the models
    of the engine; any other is refused (a model is never downloaded or started on a caller's word)."""
    if not isinstance(body, dict):
        raise invalid("invalid_json", _t("Le corps de la requête doit être un objet JSON."))
    for key in ("tools", "functions", "tool_choice", "function_call", "parallel_tool_calls"):
        if body.get(key) not in (None, "none", [], False):
            raise invalid(
                "tools_not_supported",
                _t(
                    "Ce point d'accès ne lance aucun outil : « {} » est refusé. Il répond par du texte seulement."
                ).format(key),
                key,
            )
    if body.get("n") not in (None, 1):
        raise invalid("unsupported_parameter", _t("Une seule réponse à la fois : « n » doit valoir 1."), "n")
    requested = body.get("model")
    if requested is not None and not isinstance(requested, str):
        raise invalid("invalid_type", _t("Le modèle est un nom."), "model")
    model = default_model if requested in (None, "", "lutin") else requested
    if model not in installed:
        raise Refused(
            404,
            "invalid_request_error",
            "model_not_found",
            _t("Le modèle « {} » n'est pas installé sur ce moteur (GET /v1/models les liste).").format(model),
            "model",
        )
    raw = body.get("messages")
    if not isinstance(raw, list) or not raw:
        raise invalid("invalid_value", _t("« messages » est une liste de messages, au moins un."), "messages")
    if len(raw) > MAX_MESSAGES:
        raise invalid("invalid_value", _t("Au plus {} messages.").format(MAX_MESSAGES), "messages")
    messages, size, images, image_bytes = [], 0, 0, 0
    for index, message in enumerate(raw):
        param = "messages[%d]" % index
        if not isinstance(message, dict):
            raise invalid("invalid_type", _t("Un message est un objet."), param)
        role = message.get("role")
        if role == "developer":
            role = "system"
        if role not in ("system", "user", "assistant"):
            raise invalid(
                "unsupported_role",
                _t("Le rôle « {} » n'est pas accepté (system, user, assistant).").format(role),
                param,
            )
        if message.get("tool_calls") or message.get("function_call"):
            raise invalid("tools_not_supported", _t("Aucun appel d'outil n'est accepté."), param)
        text, seen, used = _content_of(
            message.get("content"), param + ".content", role == "user", MAX_IMAGE_BYTES - image_bytes
        )
        size += len(text)
        images, image_bytes = images + len(seen), image_bytes + used
        if images > MAX_IMAGES:
            raise invalid(
                "too_many_images", _t("Au plus {} images par requête.").format(MAX_IMAGES), param + ".content"
            )
        messages.append(dict({"role": role, "content": text}, **({"images": seen} if seen else {})))
    if size > MAX_CHARS:
        raise invalid("context_length_exceeded", _t("La conversation envoyée est trop longue."), "messages")
    options = {}
    temperature = _number(body, "temperature", 0, 2)
    if temperature is not None:
        options["temperature"] = temperature
    top_p = _number(body, "top_p", 0, 1)
    if top_p is not None:
        options["top_p"] = top_p
    seed = body.get("seed")
    if isinstance(seed, int) and not isinstance(seed, bool):
        options["seed"] = seed
    limit = body.get("max_completion_tokens", body.get("max_tokens"))
    if limit is not None:
        if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
            raise invalid("invalid_value", _t("« max_tokens » est un entier d'au moins 1."), "max_tokens")
        options["num_predict"] = min(limit, MAX_ANSWER_TOKENS)
    fmt = None
    wanted = body.get("response_format")
    if isinstance(wanted, dict) and wanted.get("type") == "json_object":
        fmt = "json"
    elif isinstance(wanted, dict) and wanted.get("type") == "json_schema":
        schema = (wanted.get("json_schema") or {}).get("schema")
        fmt = schema if isinstance(schema, dict) else "json"
    streaming = body.get("stream")
    if streaming not in (None, True, False):
        raise invalid("invalid_type", _t("« stream » vaut true ou false."), "stream")
    stream_options = body.get("stream_options")
    usage = isinstance(stream_options, dict) and stream_options.get("include_usage") is True
    return Completion(model, messages, options, bool(streaming), fmt, usage, images=images)


# ------------------------------------------------------------------------------------------------------ the answers


def new_id():
    return "chatcmpl-" + secrets.token_hex(12)


def _finish(reply):
    return "length" if (reply.get("done_reason") or "") == "length" else "stop"


def _usage(reply):
    prompt, written = int(reply.get("prompt_eval_count") or 0), int(reply.get("eval_count") or 0)
    return {"prompt_tokens": prompt, "completion_tokens": written, "total_tokens": prompt + written}


def completion(model, reply, ident, created):
    """The one-piece answer, in OpenAI's shape, from an engine's answer in Ollama's format. The model's thinking is never
    part of it."""
    text = (reply.get("message") or {}).get("content") or ""
    return {
        "id": ident,
        "object": "chat.completion",
        "created": created,
        "model": model,
        "choices": [{"index": 0, "message": {"role": "assistant", "content": text}, "finish_reason": _finish(reply)}],
        "usage": _usage(reply),
    }


def chunk(model, ident, created, delta, finish=None, usage=None):
    """One event of a streamed answer."""
    event = {
        "id": ident,
        "object": "chat.completion.chunk",
        "created": created,
        "model": model,
        "choices": [{"index": 0, "delta": delta, "finish_reason": finish}],
    }
    if usage is not None:
        event["usage"] = usage
    return event


def stream_events(model, events, ident, created, include_usage=False):
    """The events (Ollama's format) of an engine's stream as the chunks of OpenAI's, then the usage if asked for.

    The model's thinking is dropped. Yields dicts; the connection writes `data: <json>` and the final `[DONE]`."""
    yield chunk(model, ident, created, {"role": "assistant", "content": ""})
    last = {}
    for event in events:
        if event.get("error"):
            raise RuntimeError(str(event["error"]))
        text = (event.get("message") or {}).get("content") or ""
        if text:
            yield chunk(model, ident, created, {"content": text})
        if event.get("done"):
            last = event
    yield chunk(model, ident, created, {}, _finish(last))
    if include_usage:
        final = chunk(model, ident, created, {}, None, _usage(last))
        final["choices"] = []
        yield final


def models(installed, created):
    """`GET /v1/models`: the installed models of the engine, plus the name `lutin` for the model of the settings."""
    return {
        "object": "list",
        "data": [
            {"id": name, "object": "model", "created": created, "owned_by": "lutin"} for name in ["lutin", *installed]
        ],
    }
