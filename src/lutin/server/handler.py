"""The request handler of Lutin: HTTP verbs and dispatch to the route families.

The families live in the mixins of this package (transport, guards, pages, node, relay, chat stream); the verbs below
only decide which family answers.
"""

import json
import re
import subprocess
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler

from .. import __version__ as _LUTIN_VERSION
from .. import api_v1 as _api_v1
from ..core_proxy import lazy_core as _m  # core imports this module back: see core_proxy
from .. import engines, produced_files
from .. import images as _images
from .. import machines as _machines
from .. import mission as _mission
from .. import web_app as _web_app
from ..i18n import t as _t
from .chat_stream import ChatStreamMixin
from .guards import GuardsMixin
from .node import NodeMixin
from .openai_api import OpenAIMixin
from .pages import PagesMixin
from .relay import RelayMixin
from .transport import TransportMixin


class Handler(
    TransportMixin, GuardsMixin, PagesMixin, NodeMixin, RelayMixin, ChatStreamMixin, OpenAIMixin, BaseHTTPRequestHandler
):
    server_version = "Lutin/" + _LUTIN_VERSION  # `core.VERSION`, read here without importing core at class creation

    # Seconds a read or a write may wait: an idle or trickling client no longer holds a thread forever (streams set
    # their own, shorter).
    timeout = 60

    def do_GET(self):
        chemin = self.path.split("?")[0]
        if not self._control(False):
            return None
        # The versioned API, in English (lutin.api_v1): rights declared in its table, errors with a code.
        if chemin.startswith("/api/v1/"):
            return _api_v1.dispatch(self, "GET")
        # The OpenAI-compatible endpoint (V2 API-006): off by default, its own credentials (lutin.server.openai_api).
        if chemin.startswith("/v1/"):
            return self._openai("GET")
        # A paired machine leads a conversation HERE (right "piloter").
        if chemin.startswith("/api/noeud/relais/"):
            return self._relay("GET")
        # Another machine asks whether this Lutin can run a model: node token, nothing else is open.
        if chemin == "/api/noeud/etat":
            return self._node_state()
        # The new interface (ADR 0002), also served at "/" since 1.0.
        if chemin.startswith("/app/"):
            return self._new_interface(chemin)
        if chemin in ("/", "/index.html") and not self._is_authenticated():
            return self._login_page()
        # The interface built from frontend/ (ADR 0002); a page says how to build it when it is missing.
        if chemin in ("/", "/index.html"):
            return self._new_interface(_web_app.PREFIX)
        if chemin.startswith("/api/"):
            if not self._is_authenticated():
                return self._send(401, {"erreur": "authentification requise"})
            if not self._token_is_valid():
                return self._send(403, {"erreur": "jeton invalide : recharge la page"})
        # Outside /api/: the <img> tag sends the session cookie, not the page token.
        if chemin.startswith("/image/"):
            if not self._is_authenticated():
                return self._send(401, {"erreur": "authentification requise"})
            try:
                raw_bytes, mime_type = _images.read_image(chemin[len("/image/") :])
            except ValueError:
                return self._send(404, {"erreur": _t("Image inconnue.")})
            return self._send(200, raw_bytes, mime_type, {"Content-Security-Policy": "default-src 'none'; sandbox"})
        # Download again a file the user sent, under its real name.
        if chemin.startswith("/piece/"):
            if not self._is_authenticated():
                return self._send(401, {"erreur": "authentification requise"})
            try:
                query = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
                raw_bytes, mime_type, name = produced_files.part_read(
                    chemin[len("/piece/") :], (query.get("nom") or [""])[0]
                )
            except ValueError as error:
                return self._send(404, {"erreur": str(error)})
            return self._send(
                200,
                raw_bytes,
                mime_type,
                {
                    "Content-Disposition": "attachment; filename*=UTF-8''" + urllib.parse.quote(name),
                    "Content-Security-Policy": "default-src 'none'; sandbox",
                },
            )
        # Download a file produced during a conversation (session cookie, like /image/).
        if chemin.startswith("/fichier/"):
            if not self._is_authenticated():
                return self._send(401, {"erreur": "authentification requise"})
            try:
                _, conversation_id, file_id = chemin.split("/", 3)[1:]
                raw_bytes, mime_type, name = produced_files.read(conversation_id, file_id)
            except ValueError as error:
                return self._send(404, {"erreur": str(error)})
            return self._send(
                200,
                raw_bytes,
                mime_type,
                {
                    "Content-Disposition": "attachment; filename*=UTF-8''" + urllib.parse.quote(name),
                    "Content-Security-Policy": "default-src 'none'; sandbox",
                },
            )
        if chemin in ("/manifest.webmanifest", "/service-worker.js", "/icone.svg", "/logo.svg") or re.match(
            r"^/icone-(180|192|512)\.png$", chemin
        ):
            return self._pwa_static(chemin)
        # The machine protocol: a paired machine reads a conversation it leads here.
        if chemin == "/api/conversation" and self._via_relais:
            try:
                conversation_id = (re.search(r"id=([0-9a-f]+)", self.path) or [None, ""])[1]
                # Plus the options of this conversation (automatic approvals, mode…).
                return self._send(200, dict(_m.conv_read(conversation_id), options=_m.options_read(conversation_id)))
            except ValueError as error:
                return self._send(404, {"erreur": str(error)})
        return self._send(404, {"erreur": "introuvable"})

    def _api_v1_write(self, method):
        """PATCH and DELETE only exist for the versioned API; PUT exists for no route, but answers in its shape.

        Like everything that modifies, the request must come from Lutin's page (origin check).
        """
        if not self._control(True):
            return None
        if not self.path.split("?")[0].startswith("/api/v1/"):
            # A refusal without reading the body resets the connection on the caller's side, even for two bytes.
            _api_v1.discard_body(self)
            return self._send(404, {"erreur": "introuvable"})
        return _api_v1.dispatch(self, method)

    def do_PATCH(self):
        return self._api_v1_write("PATCH")

    def do_PUT(self):
        # No route takes PUT: the versioned API answers it with its 401 or 405 (its body read first) instead of the
        # library's HTML 501.
        return self._api_v1_write("PUT")

    def do_OPTIONS(self):
        # Nothing answers a preflight request (no other site may call Lutin): the same 401 or 405 in the shape of the API.
        if not self._control(False):
            return None
        if not self.path.split("?")[0].startswith("/api/v1/"):
            _api_v1.discard_body(self)
            return self._send(404, {"erreur": "introuvable"})
        return _api_v1.dispatch(self, "OPTIONS")

    def do_DELETE(self):
        return self._api_v1_write("DELETE")

    def do_POST(self):
        if not self._control(True):
            return None
        if self.path.split("?")[0].startswith("/api/v1/"):
            return _api_v1.dispatch(self, "POST")
        if self.path.split("?")[0].startswith("/v1/"):
            return self._openai("POST")
        if self.path.startswith("/api/noeud/relais/"):
            return self._relay("POST")
        if self.path == "/api/image" and self._via_relais:
            return self._image()
        if self.path == "/api/document" and self._via_relais:
            return self._document()
        # A machine route authenticates before its body is parsed or bounded: an unknown caller learns nothing from a
        # 400 or a 413. The body is discarded (bounded) after the answer, see `_jeter_corps_restant`.
        if self.path in self.NOEUD_JETON_REQUIS and not _machines.node_token_valid(self.headers.get("X-Noeud")):
            return self._send(401, {"erreur": "machine non autorisée"})
        # Every other route but the two pairings below needs a session and the page token: refuse before the body is
        # parsed or bounded (what is left unread is discarded, bounded, after the answer).
        if self.path not in ("/api/appairer", "/api/noeud/appairer") and self.path not in self.NOEUD_JETON_REQUIS:
            if not self._is_authenticated():
                return self._send(401, {"erreur": "authentification requise"})
            if not self._token_is_valid():
                return self._send(403, {"erreur": "jeton invalide : recharge la page"})
        size = self._body_size()
        if size > 2_000_000:
            return self._send(413, {"erreur": "message trop gros"})
        try:
            data = json.loads(self.rfile.read(size) or b"{}")
        except (ValueError, RecursionError):
            return self._send(400, {"erreur": "JSON invalide"})
        if not isinstance(data, dict):
            return self._send(400, {"erreur": "JSON invalide : un objet est attendu"})
        # The only POST without authentication: it serves precisely to obtain one.
        if self.path == "/api/appairer":
            return self._pair(data)
        # Another machine exchanges the code shown here for a node token.
        if self.path == "/api/noeud/appairer":
            return self._node_pair(data)
        # ... and uses it to run the engine of this machine.
        if self.path == "/api/noeud/chat":
            return self._node_chat(data)
        # ... or to READ what its owner agreed to share (conversations, skills, memory); never to write.
        if self.path == "/api/noeud/partage":
            if not _machines.node_token_valid(self.headers.get("X-Noeud")):
                return self._send(401, {"erreur": "machine non autorisée"})
            try:
                return self._send(200, _machines.node_share(str(data.get("genre", "")), data))
            except PermissionError:
                return self._send(403, {"erreur": "ce nœud ne partage pas cela"})
            except (ValueError, OSError) as error:
                return self._send(400, {"erreur": str(error)})
        # ... or to learn what one of its models can do (tools, images, thinking).
        if self.path == "/api/noeud/capacites":
            if not _machines.node_token_valid(self.headers.get("X-Noeud")):
                return self._send(401, {"erreur": "machine non autorisée"})
            engine = engines.by_id(_m.settings().get("moteur") or engines.OLLAMA)
            return self._send(200, {"capacites": _machines.node_capabilities(engine, data.get("modele"))})
        # ... or, if the owner allowed it, to shut it down (30 s, cancellable, logged).
        if self.path == "/api/noeud/eteindre":
            return self._node_shutdown(data)
        # ... or, if the owner allowed it, to update Lutin here (then restart if Lutin is supervised).
        if self.path == "/api/noeud/maj":
            return self._node_update()
        # ... or to ASK for a right (nothing is granted: the owner of this machine answers).
        if self.path == "/api/noeud/demande":
            name = _machines.node_token_valid(self.headers.get("X-Noeud"))
            if not name:
                return self._send(401, {"erreur": "machine non autorisée"})
            try:
                return self._send(200, dict(_machines.node_request(name, str(data.get("droit", ""))), ok=True))
            except ValueError as error:
                return self._send(400, {"erreur": str(error)})
        if not self._is_authenticated():
            return self._send(401, {"erreur": "authentification requise"})
        if not self._token_is_valid():
            return self._send(403, {"erreur": "jeton invalide : recharge la page"})
        # Below: only the routes of the machine protocol, reached through /api/noeud/relais (RELAIS_POST).
        if not self._via_relais:
            return self._send(404, {"erreur": "introuvable"})
        try:
            if self.path == "/api/chat":
                return self._chat(data)
            if self.path == "/api/annuler-tour":
                return self._send(200, _m.undo_turn(str(data.get("conversation", ""))))
            if self.path == "/api/epingler" and str(data.get("id", "")) in _m.ACTIVE_TURNS:
                return self._send(
                    409,
                    {"erreur": _t("Une réponse est en cours dans cette conversation : attends la fin ou arrête-la.")},
                )
            if self.path == "/api/epingler":
                return self._send(200, _m.pin_conversation(str(data.get("id", "")), data.get("epingle")))
            # Old answer to "follow-up sheet or summary?": the question is no longer asked (ADR 0019), always 409.
            if self.path == "/api/memoire-choix":
                if not _m.answer_memory_choice(str(data.get("conversation", "")), str(data.get("choix", ""))):
                    return self._send(409, {"erreur": _t("Plus de question en attente pour cette conversation.")})
                return self._send(200, {"ok": True})
            if self.path == "/api/arreter":
                return self._send(200, _m.stop_conversation(str(data.get("conversation", ""))))
            if self.path == "/api/approuver":
                _m.answer_pending(str(data.get("id", "")), data.get("ok"), bool(data.get("reactiver")))
                return self._send(200, {"ok": True})
            # Otherwise the end of the response would rewrite the conversation over it.
            if (
                self.path in ("/api/supprimer", "/api/renommer", "/api/epingler")
                and str(data.get("id", "")) in _m.ACTIVE_TURNS
            ):
                return self._send(
                    409,
                    {"erreur": _t("Une réponse est en cours dans cette conversation : attends la fin ou arrête-la.")},
                )
            if self.path == "/api/supprimer":
                # Its mission, if there is one, stops with it.
                _mission.forget_conversation(str(data.get("id", "")))
                _m.conv_delete(str(data.get("id", "")))
                return self._send(200, {"ok": True})
            if self.path == "/api/renommer":
                renamed = _m.conv_rename(str(data.get("id", "")), str(data.get("titre", "")))
                return self._send(200, {"ok": True, "titre": renamed["titre"]})
        except (ValueError, OSError, TypeError, subprocess.SubprocessError) as error:
            return self._send(400, {"erreur": str(error)})
        return self._send(404, {"erreur": "introuvable"})
