"""The OpenAI-compatible endpoint on the connection: `POST /v1/chat/completions` and `GET /v1/models` (V2 API-006, ADR 0035).

Part of `lutin.server.Handler`. What is decided here, in this order, for every request, so that nothing is left to a route:

1. The body is read (bounded) before anything is answered: an answer with it unread resets the caller's connection. It
   is kept only once the caller is known; before that it is thrown away.
2. The endpoint is off by default: until a configurator turns it on, every address under /v1 answers 404, to everyone.
3. A caller is a token made for the endpoint, or a session of Lutin's own page with the page token (never a device paired
   read-only, never a machine driving a conversation). Neither: 401, and nothing else is told. Wrong tokens are counted per
   address.
4. The request is read by `openai_endpoint.parse`: no tools, images only carried by the request, only the models the
   engine has installed; images go only to a model the engine does not say is blind.
5. At most two answers are produced at once (429 beyond), through the engine Lutin runs, with Lutin's own window and options.

The Host and Origin checks, then 2 and the first half of 3, are made by `admission.decide`, before the body is read; the endpoint
listens where Lutin listens: it opens no port.
"""

import json
import threading
import time
import urllib.error

from .. import agent
from .. import api_v1 as _api_v1
from .. import gate, offline
from .. import openai_endpoint as endpoint
from ..core_proxy import lazy_core as _m  # core imports this module back: see core_proxy
from ..i18n import t as _t
from . import admission

# Answers produced at the same time, for every caller together.
SLOTS = threading.BoundedSemaphore(2)
STREAM_WRITE_TIMEOUT = 60
SEEING_ASKED = 40  # installed models asked whether they see, to name them in a refusal


class _CallerGone(Exception):
    """The caller closed the connection while an event was written: nothing more to say to it."""


class OpenAIMixin:
    def _openai_send(self, status, body, headers=None):
        """A JSON answer, as bytes: the interface translation of `_send` must not touch the text of a model."""
        return self._send(status, json.dumps(body, ensure_ascii=False).encode("utf-8"), en_tetes=headers)

    def _openai(self, method):
        """Answers a request whose path starts with /v1/, once `_openai_admission` has let it through."""
        path = self.path.split("?")[0].rstrip("/")
        try:
            raw = self._openai_body(method)
            if path == "/v1/models" and method == "GET":
                return self._openai_models()
            if path == "/v1/chat/completions" and method == "POST":
                with self._while_the_caller_waits():  # a caller that leaves stops the generation
                    return self._openai_chat(raw, self._openai_who)
            known = path in ("/v1/models", "/v1/chat/completions")
            raise endpoint.Refused(
                405 if known else 404,
                "invalid_request_error",
                "method_not_allowed" if known else "not_found",
                _t("Méthode non permise pour cette route.") if known else _t("Route inconnue."),
            )
        except endpoint.Refused as refused:
            return self._openai_send(refused.status, refused.body(), refused.headers)

    # ---- who may call (lutin.server.admission, before the body is read)
    _openai_who = ""  # the caller, for the log

    def _openai_admission(self, method):
        """The refusal of a caller of the endpoint, or None: on its headers alone. The body is thrown away behind it."""
        try:
            if method == "POST" and self._body_size() > endpoint.BODY_MAX:
                raise endpoint.Refused(
                    413, "invalid_request_error", "request_too_large", _t("Requête trop volumineuse.")
                )
            if not _m.API_TOKENS.enabled:
                raise endpoint.Refused(404, "invalid_request_error", "not_found", _t("Route inconnue."))
            self._openai_who = self._openai_caller(_m.API_TOKENS)
        except endpoint.Refused as refused:
            return self._openai_refusal(refused)
        return None

    @staticmethod
    def _openai_refusal(refused):
        """A refusal in OpenAI's shape, as bytes like `_openai_send`."""
        body = json.dumps(refused.body(), ensure_ascii=False).encode("utf-8")
        return admission.Answer(refused.status, body, headers=refused.headers or {})

    # ---- the body
    def _openai_body(self, method):
        """The bytes of the body, read before any answer."""
        if method != "POST":
            _api_v1.discard_body(self)
            return b""
        size = self._body_size()
        if size > endpoint.BODY_MAX:  # one that came without saying its length: known once read
            _api_v1.discard_body(self)
            raise endpoint.Refused(413, "invalid_request_error", "request_too_large", _t("Requête trop volumineuse."))
        return self.rfile.read(size) if size > 0 else b""

    # ---- who calls
    def _openai_caller(self, tokens):
        """Who makes the request, for the log; `Refused` when it may not."""
        address = self.client_address[0]
        header = self.headers.get("Authorization") or ""
        if header:
            if tokens.blocked(address):
                raise endpoint.Refused(
                    429,
                    "rate_limit_error",
                    "rate_limit_exceeded",
                    _t("Trop d'essais : attends une minute."),
                    headers={"Retry-After": "60"},
                )
            scheme, _, secret = header.partition(" ")
            view = tokens.valid(secret.strip()) if scheme.lower() == "bearer" else None
            if view is None:
                tokens.failure(address)
                raise endpoint.Refused(
                    401,
                    "invalid_request_error",
                    "invalid_api_key",
                    _t("Jeton inconnu, révoqué ou expiré."),
                    headers={"WWW-Authenticate": "Bearer"},
                )
            return "jeton « {} »".format(view["name"])
        if self._via_relais or not self._is_authenticated():
            raise endpoint.Refused(
                401,
                "invalid_request_error",
                "no_session",
                _t("Connexion requise : un jeton (Authorization: Bearer) ou une session de Lutin."),
                headers={"WWW-Authenticate": "Bearer"},
            )
        if not self._token_is_valid():
            raise endpoint.Refused(
                403, "invalid_request_error", "page_token", _t("Jeton de page invalide : recharge la page.")
            )
        if self._read_only_device():
            raise endpoint.Refused(
                403, "invalid_request_error", "read_only_device", _t("Cet appareil est en lecture seule.")
            )
        return self._identity()

    # ---- the routes
    def _openai_engine(self):
        r = _m.settings()
        engine = agent.current_engine(r)
        try:
            installed = list(engine.models()["installes"])
        except (KeyError, OSError, ValueError, urllib.error.URLError) as gone:
            raise endpoint.Refused(
                502, "api_error", "engine_unavailable", _t("Le moteur ne répond pas ({}).").format(str(gone)[:200])
            ) from gone
        return r, engine, installed

    def _openai_models(self):
        _r, _engine, installed = self._openai_engine()
        return self._openai_send(200, endpoint.models(installed, int(time.time())))

    def _openai_chat(self, raw, who):
        try:
            body = json.loads(raw or b"{}")
        except (ValueError, RecursionError):
            body = None
        if not isinstance(body, dict):
            raise endpoint.invalid("invalid_json", _t("Le corps de la requête doit être un objet JSON."))
        r, engine, installed = self._openai_engine()
        wish = endpoint.parse(body, r["modele"], installed)
        if wish.images:
            self._openai_sees(engine, wish.model, installed)
        if not SLOTS.acquire(blocking=False):
            raise endpoint.Refused(
                429,
                "rate_limit_error",
                "rate_limit_exceeded",
                _t("Deux réponses sont déjà en cours : réessaie dans un instant."),
                headers={"Retry-After": "2"},
            )
        try:
            _m.log_event(
                "Point d'accès compatible OpenAI : {} → {}{}".format(who, wish.model, " (flux)" if wish.stream else "")
            )
            options = dict(wish.options)
            request = {
                "model": wish.model,
                "messages": wish.messages,
                "stream": wish.stream,
                "think": False,
                "options": _m.model_options(r, options.pop("temperature", 0.7), **options),
            }
            if wish.fmt is not None:
                request["format"] = wish.fmt
            ident, created = endpoint.new_id(), int(time.time())
            if wish.stream:
                return self._openai_stream(engine, request, wish, ident, created)
            try:
                reply = gate.chat(engine, dict(request, stream=False), 600, gate.SERVING)
            except Exception as failure:  # noqa: BLE001 (every failure of the engine is an answer in OpenAI's shape)
                raise self._openai_failure(failure) from failure
            return self._openai_send(200, endpoint.completion(wish.model, reply, ident, created))
        finally:
            SLOTS.release()

    @staticmethod
    def _openai_sees(engine, model, installed):
        """`Refused` when the engine says `model` does not see images, with the installed models that do; nothing when
        it sees or when the engine cannot say (the engine then answers or fails, as in the chat)."""

        def capabilities(name):
            try:
                return engine.model_capabilities(name)
            except (OSError, ValueError, urllib.error.URLError):
                return None

        caps = capabilities(model)
        if caps is None or "vision" in caps:
            return
        seeing = [name for name in installed[:SEEING_ASKED] if "vision" in (capabilities(name) or ())]
        raise endpoint.Refused(
            400,
            "invalid_request_error",
            "model_not_vision",
            _t("Le modèle « {} » ne lit pas les images. Modèles installés qui les lisent : {}.").format(
                model, ", ".join(seeing) or _t("aucun")
            ),
            "model",
        )

    @staticmethod
    def _openai_failure(failure):
        """An engine's failure, in OpenAI's shape: the text is the engine's (never a path or a header)."""
        if isinstance(failure, offline.OfflineError):
            return endpoint.Refused(409, "invalid_request_error", "offline", str(failure))
        if isinstance(failure, urllib.error.HTTPError) and failure.code == 404:
            return endpoint.Refused(
                404, "invalid_request_error", "model_not_found", _t("Le moteur ne connaît pas ce modèle.")
            )
        _m.log_event(f"Point d'accès compatible OpenAI : le moteur a échoué : {failure!r}")
        return endpoint.Refused(
            502, "api_error", "engine_unavailable", _t("Le moteur n'a pas pu répondre ({}).").format(str(failure)[:200])
        )

    def _openai_stream(self, engine, request, wish, ident, created):
        """The answer as server-sent events. Once the first line is out, an error is a last event, then the end."""
        try:
            stream = gate.chat_stream(engine, request, 900, gate.SERVING)
        except Exception as failure:  # noqa: BLE001
            raise self._openai_failure(failure) from failure
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Accel-Buffering", "no")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Connection", "close")
        self.end_headers()
        self.close_connection = True
        try:
            self.connection.settimeout(STREAM_WRITE_TIMEOUT)
        except (OSError, ValueError):
            pass

        def write(payload):
            try:
                self.wfile.write(b"data: " + payload.encode("utf-8") + b"\n\n")
                self.wfile.flush()
            except (OSError, ValueError) as gone:
                raise _CallerGone from gone

        try:
            with stream as events:
                for piece in endpoint.stream_events(wish.model, events, ident, created, wish.include_usage):
                    write(json.dumps(piece, ensure_ascii=False))
            write("[DONE]")
        except _CallerGone:
            return  # the engine's stream is closed with the block
        except Exception as failure:  # noqa: BLE001
            try:
                write(json.dumps(self._openai_failure(failure).body(), ensure_ascii=False))
                write("[DONE]")
            except _CallerGone:
                pass
        return
