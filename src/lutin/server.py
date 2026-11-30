"""Lutin's HTTP server: the request handler (pages, JSON API, conversation stream).

State and business functions stay in `core`; this module reaches them as `_m.NAME` (read at every call).
"""

import gzip
from http.server import BaseHTTPRequestHandler
from typing import ClassVar
from . import power
from . import machines as _machines
from . import engines
from . import access
from . import api_v1 as _api_v1
from . import web_app as _web_app
from . import managed_models
from . import modes as _modes
from . import attachments
from . import images as _images
from . import produced_files
from . import mission as _mission
from . import background_jobs
from . import i18n as _i18n
from . import security as _sec
from .i18n import t as _t
import json
import os
import time
import re
import subprocess
import threading
import urllib.parse
import urllib.request
from . import core as _m
from . import turn_runner as _turns


# Seconds: a page that no longer reads (frozen tab) must not freeze the response.
STREAM_WRITE_TIMEOUT = 20
# Never images or archives (already compressed).
COMPRESSIBLE_TYPES = (
    "text/html",
    "application/json",
    "text/javascript",
    "application/javascript",
    "text/css",
    "image/svg+xml",
)
# Seconds between two empty lines sent to keep the stream open behind a reverse proxy.
STREAM_HEARTBEAT = 15


class _CountedBody:
    """The input stream of a request, counting the body bytes already read.

    It tells, at the end, what a refusal answer left unread.
    """

    def __init__(self, raw):
        self.brut = raw
        self.lus = 0

    def read(self, size=-1):
        data = self.brut.read(size)
        self.lus += len(data)
        return data

    def __getattr__(self, name):
        return getattr(self.brut, name)


class Handler(BaseHTTPRequestHandler):
    server_version = "Lutin/" + _m.VERSION
    # Seconds a read or a write may wait: an idle or trickling client no longer holds a thread forever (streams set
    # their own, shorter).
    timeout = 60

    def log_message(self, fmt, *args):
        pass

    def parse_request(self):
        self._corps = None
        if not super().parse_request():
            return False
        self._corps = self.rfile if isinstance(self.rfile, _CountedBody) else _CountedBody(self.rfile)
        self.rfile = self._corps
        return True

    def handle_one_request(self):
        super().handle_one_request()
        self._jeter_corps_restant()

    def _jeter_corps_restant(self):
        """Read what is left of the body of a request refused (401, 403...) without reading it.

        Closing the connection with those bytes pending resets it on the caller's side, which loses the response (a
        race, seen on Windows). After the response, what remains is read, within `api_v1.DISCARD_MAX` and without
        waiting more than two seconds.
        """
        corps = getattr(self, "_corps", None)
        if corps is None:
            return
        try:
            remaining = self._taille_corps() - corps.lus
            if remaining <= 0 or remaining > _api_v1.DISCARD_MAX:
                return
            self.connection.settimeout(2)
            while remaining > 0:
                chunk = corps.read(min(remaining, 65536))
                if not chunk:
                    break
                remaining -= len(chunk)
        except (OSError, ValueError, AttributeError):
            self.close_connection = True

    def handle(self):
        try:
            super().handle()
        except (
            ConnectionError,
            TimeoutError,
        ):
            # The page was closed or reloaded during the response: unimportant.
            pass

    def _envoyer(self, code, corps, type_="application/json; charset=utf-8", en_tetes=None):
        if (
            code == 403
            and isinstance(corps, dict)
            and "cette machine" in str(corps.get("erreur", ""))
            and access.in_docker()
        ):
            corps = dict(
                corps,
                erreur=str(corps["erreur"])
                + _t(
                    " Dans Docker : ajoute LUTIN_ADMIN_TOUS=1 aux variables du conteneur (ou, derrière un proxy, ton identifiant dans LUTIN_ADMINS), puis redémarre-le."
                ),
            )
        elif code == 403 and isinstance(corps, dict) and "cette machine" in str(corps.get("erreur", "")):
            corps = dict(
                corps,
                erreur=str(corps["erreur"])
                + _t(
                    " Pour le faire depuis un autre appareil : Accès > Administration à distance (à activer depuis cette machine)."
                ),
            )
        if isinstance(corps, dict) and _i18n.language() != "fr":
            corps = _m.translate_json(corps)
        data = (
            corps
            if isinstance(corps, (bytes, bytearray))
            else (corps if isinstance(corps, str) else json.dumps(corps, ensure_ascii=False)).encode("utf-8")
        )
        compressible = (
            len(data) > 1400
            and type_.split(";")[0].strip() in COMPRESSIBLE_TYPES
            and "gzip" in (self.headers.get("Accept-Encoding") or "").lower()
        )
        # The page (370 KB) and the state compress to about a quarter: noticeable on a phone or on Wi-Fi.
        if compressible:
            data = gzip.compress(bytes(data), 5, mtime=0)
        self.send_response(code)
        self.send_header("Content-Type", type_)
        if compressible:
            self.send_header("Content-Encoding", "gzip")
        self.send_header("Vary", "Accept-Encoding")
        self.send_header("Content-Length", str(len(data)))
        if "Cache-Control" not in (en_tetes or {}):
            self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        for k, v in (en_tetes or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    # ---- security (see lutin.security) ----
    # Name of the paired machine whose request this is relayed from (right "piloter"), else "".
    _via_relais = ""

    def _local(self):
        """The request comes from this machine: the loopback, or the machine's address on the local network.

        A browser here that opens http://192.168.x.y:8777 arrives with that address. Another machine cannot pass for
        it: the TCP connection would not complete.
        """
        ip = self.client_address[0]
        return ip in ("127.0.0.1", "::1", "::ffff:127.0.0.1") or bool(_m.IP_LAN and ip == _m.IP_LAN)

    def _jeton_valide(self):
        if self._via_relais:
            # Already checked by the node token (see _relais).
            return True
        given = self.headers.get("X-Token") or ""
        return any(_sec.equal(given, expected) for expected in (_m.TOKEN, _m.CONSOLE_TOKEN))

    def _authentifie(self):
        if self._via_relais:
            return True
        if self._local() and _sec.equal(self.headers.get("X-Token") or "", _m.CONSOLE_TOKEN):
            # The console of this machine (file reserved to the user).
            return True
        return _sec.access_decision(_m.SECURITY, _m.DEVICES, self.client_address[0], self.headers)[0]

    def _identite(self):
        """Who makes this request, for the log: "console", "local", the name given by the proxy, or "device"."""
        if self._via_relais:
            return "machine : " + self._via_relais
        if self._local() and _sec.equal(self.headers.get("X-Token") or "", _m.CONSOLE_TOKEN):
            return "console"
        return _sec.access_decision(_m.SECURITY, _m.DEVICES, self.client_address[0], self.headers)[1]

    def _sur_cette_machine(self):
        """The browser is on this machine.

        That means: a loopback connection, a loopback host name, and no header suggesting that a relay (proxy, tunnel)
        passed on a request coming from elsewhere.
        """
        forwarding_headers = (
            "X-Forwarded-For",
            "X-Forwarded-Host",
            "X-Forwarded-Proto",
            "Forwarded",
            "Via",
            "X-Real-IP",
        )
        return (
            self._local()
            and not any(self.headers.get(h) for h in forwarding_headers)
            and (
                _sec._is_loop(_sec._without_port(self.headers.get("Host") or ""))
                or bool(_m.IP_LAN and _sec._without_port(self.headers.get("Host") or "") == _m.IP_LAN)
            )
        )

    # (engine, machine, model) -> (instant, result): /api/etat is requested very often, the engine must not be queried
    # every time.
    REFLEXION: ClassVar[dict] = {}

    @staticmethod
    def _admin_tous():
        """The owner opened the configuration to anyone the access level already admits.

        That is: Docker (LUTIN_ADMIN_TOUS=1 in docker-compose, since the browser is never "on the machine" there) or,
        everywhere, the setting Access > Remote administration (which can only be changed from the machine itself).
        """
        if access.in_docker() and os.environ.get("LUTIN_ADMIN_TOUS", "").strip().lower() in (
            "1",
            "true",
            "oui",
            "yes",
            "on",
        ):
            return True
        try:
            return bool(_m.read_config().get("admin_a_distance"))
        except (OSError, ValueError):
            return False

    def _configurateur(self):
        """May the configuration be changed from this page?

        Yes from the machine itself, or from any admitted device if the owner opened remote administration.
        """
        if self._via_relais:
            # A machine that drives a conversation never configures this one.
            return False
        if self._admin_tous():
            return self._authentifie()
        return self._configurateur_strict()

    def _configurateur_strict(self):
        """May what opens or modifies the machine be changed (work folders, access level, restore)?

        Only from this machine: at the "machine only" level, with the console token, or, at the "network" level, from
        the browser of this machine (never from a paired device). Behind a proxy, the `lutin` command only: the proxy
        is on the machine, it proves nothing.
        This is the original rule, without the remote opening (see _configurateur): it alone can enable or remove
        remote administration.
        """
        if self._via_relais:
            return False
        if _m.SECURITY.niveau == _sec.LOCAL:
            return True
        if self._local() and _sec.equal(self.headers.get("X-Token") or "", _m.CONSOLE_TOKEN):
            return True
        if _sec.is_admin_proxy(_m.SECURITY, self.client_address[0], self.headers):
            # Proxy level: a declared administrator (LUTIN_ADMINS) identified by the trusted proxy (Authelia…).
            return True
        return _m.SECURITY.niveau == _sec.RESEAU and self._sur_cette_machine()

    def _controle(self, ecriture):
        """Check the host name (against DNS rebinding) and the origin (against requests from other sites).

        Answers by itself when it refuses.
        """
        if not _sec.allowed_host(_m.SECURITY, self.headers.get("Host"), _m.IP_LAN):
            code, message = "host_not_allowed", "nom d'hôte non autorisé"
        elif ecriture and not _sec.allowed_origin(
            _m.SECURITY, self.headers.get("Origin"), self.headers.get("Host"), _m.IP_LAN
        ):
            code, message = "origin_not_allowed", "origine non autorisée"
        else:
            return True
        # The versioned API refuses in ITS form (a code, a message) and reads the body before answering.
        if self.path.split("?")[0].startswith("/api/v1/"):
            _api_v1.refuse(self, 403, code, message)
        else:
            self._envoyer(403, {"erreur": message})
        return False

    def _page_connexion(self):
        page = _m.LOGIN_PAGE
        if _i18n.language() != "fr":
            for sentence in _m.LOGIN_PAGE_TEXTS:
                page = page.replace(sentence, _t(sentence))
            page = page.replace('<html lang="fr">', f'<html lang="{_i18n.language()}">')
        return self._envoyer(200, page, "text/html; charset=utf-8")

    def _nouvelle_interface(self, chemin):
        """`/app/`: the page built from `frontend/` and its files (lutin.web_app).

        Nothing is served without a session; the page receives the token as the old one did.
        """
        remaining = chemin[len(_web_app.PREFIX) :]
        if remaining.startswith("assets/"):
            if not self._authentifie():
                return self._envoyer(401, {"erreur": "authentification requise"})
            file_data = _web_app.asset(remaining[len("assets/") :])
            if file_data is None:
                return self._envoyer(404, {"erreur": "introuvable"})
            return self._envoyer(200, file_data[0], file_data[1], {"Cache-Control": _web_app.ASSET_CACHE})
        # The isolated frame that draws the diagrams (ADR 0011): its own policy, no token or session inside.
        if remaining == _web_app.DIAGRAM:
            if not self._authentifie():
                return self._envoyer(401, {"erreur": "authentification requise"})
            frame = _web_app.diagram_page()
            if frame is None:
                return self._envoyer(404, {"erreur": "introuvable"})
            return self._envoyer(200, frame[0], "text/html; charset=utf-8", {"Content-Security-Policy": frame[1]})
        if remaining not in ("", "index.html"):
            return self._envoyer(404, {"erreur": "introuvable"})
        if not self._authentifie():
            return self._page_connexion()
        page = _web_app.page(_m.TOKEN, _m.VERSION, _i18n.language())
        if page is None:
            return self._envoyer(404, _web_app.NOT_BUILT, "text/html; charset=utf-8")
        return self._envoyer(200, page, "text/html; charset=utf-8", {"Content-Security-Policy": _web_app.CSP})

    def do_GET(self):
        chemin = self.path.split("?")[0]
        if not self._controle(False):
            return None
        # The versioned API, in English (lutin.api_v1): rights declared in its table, errors with a code.
        if chemin.startswith("/api/v1/"):
            return _api_v1.dispatch(self, "GET")
        # A paired machine leads a conversation HERE (right "piloter").
        if chemin.startswith("/api/noeud/relais/"):
            return self._relais("GET")
        # Another machine asks whether this Lutin can run a model: node token, nothing else is open.
        if chemin == "/api/noeud/etat":
            return self._noeud_etat()
        # The new interface (ADR 0002), also served at "/" since 1.0.
        if chemin.startswith("/app/"):
            return self._nouvelle_interface(chemin)
        if chemin in ("/", "/index.html") and not self._authentifie():
            return self._page_connexion()
        # The interface built from frontend/ (ADR 0002); a page says how to build it when it is missing.
        if chemin in ("/", "/index.html"):
            return self._nouvelle_interface(_web_app.PREFIX)
        if chemin.startswith("/api/"):
            if not self._authentifie():
                return self._envoyer(401, {"erreur": "authentification requise"})
            if not self._jeton_valide():
                return self._envoyer(403, {"erreur": "jeton invalide : recharge la page"})
        # Outside /api/: the <img> tag sends the session cookie, not the page token.
        if chemin.startswith("/image/"):
            if not self._authentifie():
                return self._envoyer(401, {"erreur": "authentification requise"})
            try:
                raw_bytes, mime_type = _images.read_image(chemin[len("/image/") :])
            except ValueError:
                return self._envoyer(404, {"erreur": _t("Image inconnue.")})
            return self._envoyer(200, raw_bytes, mime_type, {"Content-Security-Policy": "default-src 'none'; sandbox"})
        # Download again a file the user sent, under its real name.
        if chemin.startswith("/piece/"):
            if not self._authentifie():
                return self._envoyer(401, {"erreur": "authentification requise"})
            try:
                query = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
                raw_bytes, mime_type, name = produced_files.part_read(
                    chemin[len("/piece/") :], (query.get("nom") or [""])[0]
                )
            except ValueError as error:
                return self._envoyer(404, {"erreur": str(error)})
            return self._envoyer(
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
            if not self._authentifie():
                return self._envoyer(401, {"erreur": "authentification requise"})
            try:
                _, conversation_id, file_id = chemin.split("/", 3)[1:]
                raw_bytes, mime_type, name = produced_files.read(conversation_id, file_id)
            except ValueError as error:
                return self._envoyer(404, {"erreur": str(error)})
            return self._envoyer(
                200,
                raw_bytes,
                mime_type,
                {
                    "Content-Disposition": "attachment; filename*=UTF-8''" + urllib.parse.quote(name),
                    "Content-Security-Policy": "default-src 'none'; sandbox",
                },
            )
        if chemin in ("/manifest.webmanifest", "/icone.svg", "/logo.svg") or re.match(
            r"^/icone-(180|192|512)\.png$", chemin
        ):
            return self._statique_pwa(chemin)
        # The machine protocol: a paired machine reads a conversation it leads here.
        if chemin == "/api/conversation" and self._via_relais:
            try:
                conversation_id = (re.search(r"id=([0-9a-f]+)", self.path) or [None, ""])[1]
                # Plus the options of this conversation (automatic approvals, mode…).
                return self._envoyer(200, dict(_m.conv_read(conversation_id), options=_m.options_read(conversation_id)))
            except ValueError as error:
                return self._envoyer(404, {"erreur": str(error)})
        return self._envoyer(404, {"erreur": "introuvable"})

    def _statique_pwa(self, chemin):
        """Manifest and icons for "Add to home screen" (phone).

        The icons are drawn by the server: no image file to supply.
        """
        if chemin == "/manifest.webmanifest":
            manifest = {
                "name": "Lutin",
                "short_name": "Lutin",
                "description": "Assistant IA local",
                "start_url": "/",
                "scope": "/",
                "display": "standalone",
                "background_color": "#0b0f14",
                "theme_color": "#0b0f14",
                "icons": [
                    {"src": "/icone-192.png", "sizes": "192x192", "type": "image/png", "purpose": "any"},
                    {"src": "/icone-512.png", "sizes": "512x512", "type": "image/png", "purpose": "any"},
                ],
            }
            return self._envoyer(200, manifest, "application/manifest+json; charset=utf-8")
        if chemin in ("/icone.svg", "/logo.svg"):
            return self._envoyer(200, _m.ICONE_SVG, "image/svg+xml; charset=utf-8")
        return self._envoyer(200, _m.icon_png(int(re.search(r"(\d+)", chemin).group(1))), "image/png")

    def _taille_corps(self):
        """The announced size of the request body: a number, zero or more.

        An absurd value (negative or not a number) counts as "too big", never an endless read.
        """
        raw = str(self.headers.get("Content-Length") or "0").strip()
        return int(raw) if raw.isascii() and raw.isdigit() else 1 << 40

    def _image(self):
        """An attached image: raw body (the type is recognised from the content), at most 8 MB."""
        if not self._authentifie():
            return self._envoyer(401, {"erreur": "authentification requise"})
        if not self._jeton_valide():
            return self._envoyer(403, {"erreur": "jeton invalide : recharge la page"})
        size = self._taille_corps()
        if size > _images.MAX_SIZE:
            return self._envoyer(
                413, {"erreur": _t("Image trop grosse ({} Mo au plus).").format(_images.MAX_SIZE // (1024 * 1024))}
            )
        try:
            return self._envoyer(200, {"id": _images.save(self.rfile.read(size))})
        except ValueError as error:
            return self._envoyer(400, {"erreur": str(error)})

    def _document(self):
        """An attached document or text file: raw body, name in the X-Nom header (URL-encoded), at most 20 MB.

        The text is extracted right away.
        """
        if not self._authentifie():
            return self._envoyer(401, {"erreur": "authentification requise"})
        if not self._jeton_valide():
            return self._envoyer(403, {"erreur": "jeton invalide : recharge la page"})
        size = self._taille_corps()
        if size > attachments.MAX_SIZE:
            return self._envoyer(
                413, {"erreur": _t("Fichier trop gros ({} Mo au plus).").format(attachments.MAX_SIZE // (1024 * 1024))}
            )
        try:
            conversation_id, name, caracteres = attachments.save(
                self.rfile.read(size), urllib.parse.unquote(self.headers.get("X-Nom") or "")
            )
            return self._envoyer(200, {"id": conversation_id, "nom": name, "caracteres": caracteres})
        except ValueError as error:
            return self._envoyer(400, {"erreur": str(error)})

    def _api_v1_ecriture(self, method):
        """PATCH and DELETE only exist for the versioned API.

        Like everything that modifies, the request must come from Lutin's page (origin check).
        """
        if not self._controle(True):
            return None
        if not self.path.split("?")[0].startswith("/api/v1/"):
            # A refusal without reading the body resets the connection on the caller's side, even for two bytes.
            _api_v1.discard_body(self)
            return self._envoyer(404, {"erreur": "introuvable"})
        return _api_v1.dispatch(self, method)

    def do_PATCH(self):
        return self._api_v1_ecriture("PATCH")

    def do_DELETE(self):
        return self._api_v1_ecriture("DELETE")

    def do_POST(self):
        if not self._controle(True):
            return None
        if self.path.split("?")[0].startswith("/api/v1/"):
            return _api_v1.dispatch(self, "POST")
        if self.path.startswith("/api/noeud/relais/"):
            return self._relais("POST")
        if self.path == "/api/image" and self._via_relais:
            return self._image()
        if self.path == "/api/document" and self._via_relais:
            return self._document()
        # A machine route authenticates before its body is parsed or bounded: an unknown caller learns nothing from a
        # 400 or a 413. The body is discarded (bounded) after the answer, see `_jeter_corps_restant`.
        if self.path in self.NOEUD_JETON_REQUIS and not _machines.node_token_valid(self.headers.get("X-Noeud")):
            return self._envoyer(401, {"erreur": "machine non autorisée"})
        size = self._taille_corps()
        if size > 2_000_000:
            return self._envoyer(413, {"erreur": "message trop gros"})
        try:
            data = json.loads(self.rfile.read(size) or b"{}")
        except (ValueError, RecursionError):
            return self._envoyer(400, {"erreur": "JSON invalide"})
        if not isinstance(data, dict):
            return self._envoyer(400, {"erreur": "JSON invalide : un objet est attendu"})
        # The only POST without authentication: it serves precisely to obtain one.
        if self.path == "/api/appairer":
            return self._appairer(data)
        # Another machine exchanges the code shown here for a node token.
        if self.path == "/api/noeud/appairer":
            return self._noeud_appairer(data)
        # ... and uses it to run the engine of this machine.
        if self.path == "/api/noeud/chat":
            return self._noeud_chat(data)
        # ... or to READ what its owner agreed to share (conversations, skills, memory); never to write.
        if self.path == "/api/noeud/partage":
            if not _machines.node_token_valid(self.headers.get("X-Noeud")):
                return self._envoyer(401, {"erreur": "machine non autorisée"})
            try:
                return self._envoyer(200, _machines.node_share(str(data.get("genre", "")), data))
            except PermissionError:
                return self._envoyer(403, {"erreur": "ce nœud ne partage pas cela"})
            except (ValueError, OSError) as error:
                return self._envoyer(400, {"erreur": str(error)})
        # ... or to learn what one of its models can do (tools, images, thinking).
        if self.path == "/api/noeud/capacites":
            if not _machines.node_token_valid(self.headers.get("X-Noeud")):
                return self._envoyer(401, {"erreur": "machine non autorisée"})
            engine = engines.by_id(_m.settings().get("moteur") or engines.OLLAMA)
            return self._envoyer(200, {"capacites": _machines.node_capabilities(engine, data.get("modele"))})
        # ... or, if the owner allowed it, to shut it down (30 s, cancellable, logged).
        if self.path == "/api/noeud/eteindre":
            return self._noeud_eteindre(data)
        # ... or, if the owner allowed it, to update Lutin here (then restart if Lutin is supervised).
        if self.path == "/api/noeud/maj":
            return self._noeud_maj()
        # ... or to ASK for a right (nothing is granted: the owner of this machine answers).
        if self.path == "/api/noeud/demande":
            name = _machines.node_token_valid(self.headers.get("X-Noeud"))
            if not name:
                return self._envoyer(401, {"erreur": "machine non autorisée"})
            try:
                return self._envoyer(200, dict(_machines.node_request(name, str(data.get("droit", ""))), ok=True))
            except ValueError as error:
                return self._envoyer(400, {"erreur": str(error)})
        if not self._authentifie():
            return self._envoyer(401, {"erreur": "authentification requise"})
        if not self._jeton_valide():
            return self._envoyer(403, {"erreur": "jeton invalide : recharge la page"})
        # Below: only the routes of the machine protocol, reached through /api/noeud/relais (RELAIS_POST).
        if not self._via_relais:
            return self._envoyer(404, {"erreur": "introuvable"})
        try:
            if self.path == "/api/chat":
                return self._chat(data)
            if self.path == "/api/annuler-tour":
                return self._envoyer(200, _m.undo_turn(str(data.get("conversation", ""))))
            if self.path == "/api/epingler" and str(data.get("id", "")) in _m.ACTIVE_TURNS:
                return self._envoyer(
                    409,
                    {"erreur": _t("Une réponse est en cours dans cette conversation : attends la fin ou arrête-la.")},
                )
            if self.path == "/api/epingler":
                return self._envoyer(200, _m.pin_conversation(str(data.get("id", "")), data.get("epingle")))
            # Old answer to "follow-up sheet or summary?": the question is no longer asked (ADR 0019), always 409.
            if self.path == "/api/memoire-choix":
                if not _m.answer_memory_choice(
                    str(data.get("conversation", "")), str(data.get("choix", "")), data.get("garder")
                ):
                    return self._envoyer(409, {"erreur": _t("Plus de question en attente pour cette conversation.")})
                return self._envoyer(200, {"ok": True})
            if self.path == "/api/arreter":
                return self._envoyer(200, _m.stop_conversation(str(data.get("conversation", ""))))
            if self.path == "/api/approuver":
                _m.answer_pending(str(data.get("id", "")), data.get("ok"), bool(data.get("reactiver")))
                return self._envoyer(200, {"ok": True})
            # Otherwise the end of the response would rewrite the conversation over it.
            if (
                self.path in ("/api/supprimer", "/api/renommer", "/api/epingler")
                and str(data.get("id", "")) in _m.ACTIVE_TURNS
            ):
                return self._envoyer(
                    409,
                    {"erreur": _t("Une réponse est en cours dans cette conversation : attends la fin ou arrête-la.")},
                )
            if self.path == "/api/supprimer":
                # Its mission, if there is one, stops with it.
                _mission.forget_conversation(str(data.get("id", "")))
                _m.conv_delete(str(data.get("id", "")))
                return self._envoyer(200, {"ok": True})
            if self.path == "/api/renommer":
                renamed = _m.conv_rename(str(data.get("id", "")), str(data.get("titre", "")))
                return self._envoyer(200, {"ok": True, "titre": renamed["titre"]})
        except (ValueError, OSError, TypeError, subprocess.SubprocessError) as error:
            return self._envoyer(400, {"erreur": str(error)})
        return self._envoyer(404, {"erreur": "introuvable"})

    # ---- this Lutin lends its engine to another machine (see lutin.machines) ----

    _catalogue_colibri = staticmethod(
        lambda engine, installes, query: managed_models.colibri_catalog(engine, installes, query)
    )

    def _noeud_etat(self):
        if not _machines.node_token_valid(self.headers.get("X-Noeud")):
            return self._envoyer(401, {"erreur": "machine non autorisée"})
        engine = engines.by_id(_m.settings().get("moteur") or engines.OLLAMA)
        return self._envoyer(
            200,
            _machines.node_state(
                engine,
                engine.modeles(),
                self.request.getsockname()[0],
                _machines.node_load(bool(_m.ACTIVE_TURNS), self.NOEUD_ACTIFS["n"]),
                _machines.node_token_valid(self.headers.get("X-Noeud")) or "",
            ),
        )

    def _noeud_appairer(self, data):
        if not _m.PIN_LIMITER.autoriser(self.client_address[0]):
            return self._envoyer(429, {"erreur": "Trop d'essais : attends une minute."})
        try:
            return self._envoyer(
                200, _machines.node_exchange(data.get("code"), data.get("nom"), self.request.getsockname()[0])
            )
        except ValueError as error:
            return self._envoyer(403, {"erreur": str(error)})

    def _noeud_eteindre(self, data):
        name = _machines.node_token_valid(self.headers.get("X-Noeud"))
        if not name:
            return self._envoyer(401, {"erreur": "machine non autorisée"})
        if not _machines.node().get("extinction"):
            return self._envoyer(403, {"erreur": "l'extinction à distance n'est pas autorisée sur cette machine"})
        if data.get("annuler"):
            return self._envoyer(200, {"annulee": power.cancel_shutdown(_machines.log_event)})
        try:
            return self._envoyer(200, {"dans_s": power.schedule_shutdown(name, journaliser=_machines.log_event)})
        except ValueError as error:
            return self._envoyer(400, {"erreur": str(error)})

    def _noeud_maj(self):
        if not _machines.node_token_valid(self.headers.get("X-Noeud")):
            return self._envoyer(401, {"erreur": "machine non autorisée"})
        if not _machines.node().get("maj"):
            return self._envoyer(403, {"erreur": "la mise à jour à distance n'est pas autorisée sur cette machine"})
        try:
            _machines.log_event("mise à jour demandée par une machine appairée")
            return self._envoyer(200, {"ok": True, "maj": access.update()})
        except ValueError as error:
            return self._envoyer(400, {"erreur": str(error)})

    # The machine routes reached with a node token (everything under /api/noeud/ except pairing and the relay).
    NOEUD_JETON_REQUIS = (
        "/api/noeud/chat",
        "/api/noeud/partage",
        "/api/noeud/capacites",
        "/api/noeud/eteindre",
        "/api/noeud/maj",
        "/api/noeud/demande",
    )

    RELAIS_GET = re.compile(
        r"^/(api/conversation\?id=[0-9a-f]{8}|image/[A-Za-z0-9_.\-]{1,80}|piece/[A-Za-z0-9_.\-]{1,80}(\?nom=[^&\s]{0,300})?|fichier/[0-9a-f]{8}/[A-Za-z0-9_.\-]{1,80})$"
    )
    RELAIS_POST = (
        "/api/chat",
        "/api/arreter",
        "/api/approuver",
        "/api/annuler-tour",
        "/api/memoire-choix",
        "/api/image",
        "/api/document",
        "/api/renommer",
        "/api/epingler",
        "/api/supprimer",
    )

    def _relais(self, method):
        """This machine (the host) runs what a paired machine asks in one of ITS conversations.

        The whole turn, with its models, tools and add-ons; the files stay here.
        Right "piloter" (unchecked by default), node token, allow-list of paths; this machine's rules (folders,
        approvals) apply and nothing that changes access is reachable.
        """

        def refuse(code, corps):
            # A refusal without reading the body resets the connection on the caller's side: read it (bounded), then
            # drop it.
            if method == "POST":
                remaining = min(self._taille_corps(), 64 * 1024 * 1024)
                while remaining > 0:
                    chunk = self.rfile.read(min(remaining, 65536))
                    if not chunk:
                        break
                    remaining -= len(chunk)
            return self._envoyer(code, corps)

        name = _machines.node_token_valid(self.headers.get("X-Noeud"))
        if not name:
            return refuse(401, {"erreur": "machine non autorisée"})
        if not _machines.node().get("piloter"):
            return refuse(
                403,
                {
                    "erreur": _t(
                        "Cette machine n'accepte pas de conversations pilotées à distance : son propriétaire doit cocher « Laisser les machines appairées mener des conversations ici » dans l'onglet Machines."
                    )
                },
            )
        inner_path = self.path[len("/api/noeud/relais") :]
        chemin = inner_path.split("?")[0]
        if not (self.RELAIS_GET.match(inner_path) if method == "GET" else chemin in self.RELAIS_POST):
            return refuse(404, {"erreur": "chemin inconnu"})
        if chemin == "/api/chat":
            _machines.log_event(f"conversation menée ici par {name}")
        self._via_relais, self.path = name, inner_path
        return self.do_GET() if method == "GET" else self.do_POST()

    # At most two machine requests at a time: a single graphics card.
    NOEUD_PLACES = threading.BoundedSemaphore(2)
    # Requests from other machines in progress here (shown in the node state).
    NOEUD_ACTIFS: ClassVar[dict] = {"n": 0}
    # A request from another machine lets the user of THIS machine go first: at most this wait before going anyway.
    ATTENTE_LOCAL_S = 120

    def _laisser_passer_l_utilisateur_local(self):
        """The engine is shared: if someone uses Lutin on this machine, the other machine's request waits for the end
        of their turn (at most ATTENTE_LOCAL_S), then goes. The owner of the graphics card goes first."""
        deadline = time.monotonic() + self.ATTENTE_LOCAL_S
        while _m.ACTIVE_TURNS and time.monotonic() < deadline:
            time.sleep(0.5)

    def _noeud_chat(self, data):
        if not _machines.node_token_valid(self.headers.get("X-Noeud")):
            return self._envoyer(401, {"erreur": "machine non autorisée"})
        try:
            corps = _machines.allowed_body(data.get("corps"))
        except ValueError as error:
            return self._envoyer(400, {"erreur": str(error)})
        # The engine of THIS machine: never another machine (no chain).
        engine = engines.by_id(_m.settings().get("moteur") or engines.OLLAMA)
        if corps["model"] not in engine.modeles()["installes"]:
            return self._envoyer(404, {"erreur": "modèle absent de cette machine"})
        if not self.NOEUD_PLACES.acquire(blocking=False):
            return self._envoyer(429, {"erreur": "cette machine répond déjà à d'autres demandes"})
        self.NOEUD_ACTIFS["n"] += 1
        try:
            if not corps.get("stream"):
                self._laisser_passer_l_utilisateur_local()
                return self._envoyer(200, engine.chat(corps, 900))
            self.send_response(200)
            self.send_header("Content-Type", "application/x-ndjson")
            self.send_header("Connection", "close")
            self.end_headers()
            self.close_connection = True
            try:
                self._laisser_passer_l_utilisateur_local()
                with engine.chat_flux(corps, 900) as flux:
                    for stream_event in flux:
                        self.wfile.write(json.dumps(stream_event, ensure_ascii=False).encode("utf-8") + b"\n")
                        self.wfile.flush()
            except (BrokenPipeError, ConnectionError, OSError):
                # The other machine hung up (Stop): leaving the "with" closes the engine, which stops generating.
                pass
            except ValueError as error:
                try:
                    self.wfile.write(json.dumps({"error": str(error)}, ensure_ascii=False).encode("utf-8") + b"\n")
                except OSError:
                    pass
        finally:
            self.NOEUD_ACTIFS["n"] = max(0, self.NOEUD_ACTIFS["n"] - 1)
            self.NOEUD_PLACES.release()

    def _appairer(self, data):
        if _m.SECURITY.niveau == _sec.LOCAL:
            return self._envoyer(400, {"erreur": "Cet accès est réservé à cette machine : pas de code à saisir."})
        if not _m.PIN_LIMITER.autoriser(self.client_address[0]):
            return self._envoyer(429, {"erreur": "Trop d'essais : attends une minute."})
        name = data.get("nom")
        token = _m.DEVICES.appairer(
            str(data.get("pin", "")),
            _sec.device_name(
                name if isinstance(name, str) else "", self.headers.get("User-Agent"), self._sur_cette_machine()
            ),
        )
        if not token:
            return self._envoyer(
                403, {"erreur": "Code incorrect ou expiré. Demande-en un nouveau sur l'ordinateur (lutin pin)."}
            )
        return self._envoyer(
            200,
            {"ok": True},
            en_tetes={"Set-Cookie": _sec.set_cookie_header(token, _m.SECURITY.url_publique.startswith("https://"))},
        )

    # Set by lutin.api_v1: this response request comes from /api/v1, its refusals and events are translated at the
    # boundary.
    _flux_v1 = False

    def _refus_tour(self, status, message, code):
        """Refusal of a response request, before the stream starts.

        `code` is the /api/v1 error code; the legacy routes only return the message.
        """
        return self._envoyer(status, _api_v1.error(code, message) if self._flux_v1 else {"erreur": message})

    def _evenement_flux(self, event):
        return _api_v1.event(event) if self._flux_v1 else event

    def _chat(self, data):
        message_text = str(data.get("message", "")).strip()
        if not message_text or len(message_text) > 60000:
            return self._refus_tour(400, "Écris un message (60 000 caractères au maximum).", "invalid_request")
        try:
            images = _images.check_list(data.get("images"))
            attached_documents = attachments.check_list(data.get("pieces"))
        except ValueError as error:
            return self._refus_tour(400, str(error), "invalid_request")
        # The turn runs with THIS machine's settings: no model, mode, automatic approvals or other machine imposed from
        # outside.
        if self._via_relais:
            data = {
                k: v
                for k, v in data.items()
                if k not in ("modele", "machine", "mode", "options", "reflexion", "travail")
            }
        conversation_id = str(data.get("conversation") or "")
        # Too many responses in progress: refuse before creating anything.
        with _m.TURNS_LOCK:
            if len(_m.ACTIVE_TURNS) >= _m.CONCURRENT_TURNS and conversation_id not in _m.ACTIVE_TURNS:
                return self._refus_tour(
                    429,
                    f"Déjà {len(_m.ACTIVE_TURNS)} réponses en cours : une seule carte graphique, attends la fin de l'une d'elles (ou clique sur Arrêter).",
                    "too_many_turns",
                )
        # Background work gives way: its document in progress will be redone later.
        background_jobs.interrupt_for_user(8)
        conv = _m.conv_read(conversation_id) if conversation_id else _m.conv_new()

        def abandon():
            # A refused request does not leave an empty conversation in the list.
            if not conversation_id:
                try:
                    _m.conv_delete(conv["id"])
                except (OSError, ValueError):
                    pass

        from_index = data.get("remplacer_depuis")
        if from_index is not None:
            try:
                from_index = int(from_index)
            except (TypeError, ValueError):
                abandon()
                return self._refus_tour(400, "Indice de message invalide.", "invalid_request")
            if not (0 <= from_index < len(conv["messages"]) and conv["messages"][from_index].get("role") == "user"):
                abandon()
                return self._refus_tour(
                    400, "Ce message n'existe plus dans la conversation : recharge-la.", "invalid_request"
                )
        if isinstance(data.get("options"), dict):
            # The options shown by the page become those of this conversation (created at the first message).
            _m.options_write(conv["id"], data["options"])
        wanted_mode = (
            _m.options_read(conv["id"]).get("mode")
            or (data.get("mode") if not isinstance(data.get("options"), dict) else None)
            or _m.settings()["mode"]
        )
        # "Long mission" mode: this message is the specification (or an instruction), the conversation serves as the
        # report.
        if wanted_mode == "mission":
            running_mission = _mission.find_for_conversation(conv["id"])
            if not (running_mission and running_mission["etat"] != "terminee") and conv["id"] in _m.ACTIVE_TURNS:
                return self._refus_tour(
                    409,
                    "Cette conversation est déjà en train de répondre. Attends la fin ou clique sur Arrêter.",
                    "turn_running",
                )
            return self._mission_dans_la_conversation(
                conv, message_text, data, running_mission, abandon, not conversation_id
            )
        try:
            # The turn's seat: same rules for every launcher (ADR 0015).
            seat = _turns.reserve(conv, work=str(data.get("travail") or ""))
        except _turns.TurnRefused as refusal:
            if refusal.code == _turns.TURN_RUNNING:
                return self._refus_tour(
                    409,
                    "Cette conversation est déjà en train de répondre (autre onglet ou téléphone ?). Attends la fin ou clique sur Arrêter.",
                    "turn_running",
                )
            abandon()
            if refusal.code == _turns.WORKSPACE_CONFLICT:
                return self._refus_tour(409, refusal.message, "workspace_conflict")
            return self._refus_tour(
                429,
                f"Déjà {len(_turns.active())} réponses en cours : une seule carte graphique, attends la fin de l'une d'elles (ou clique sur Arrêter).",
                "too_many_turns",
            )
        stream_ended = threading.Event()
        try:
            r = _m.apply_options(_m.settings(), conv["id"])
            for k in ("modele", "reflexion", "mode"):
                if k in data and (k == "modele" or not isinstance(data.get("options"), dict)):
                    r[k] = data[k]
            # The model chosen in the list may be that of another machine ("": this machine).
            if "machine" in data:
                # Not `conversation_id`: abandon() reads it to know whether the conversation was created for this turn.
                machine = str(data.get("machine") or "")
                r["machine"] = machine if machine and _machines.find(machine) else ""
            if not _modes.is_valid(r["mode"]):
                abandon()
                return self._refus_tour(400, "Mode inconnu.", "invalid_request")
            self.send_response(200)
            self.send_header("Content-Type", "application/x-ndjson; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            # nginx (reverse proxy) does not wait for the end of the response to pass it on.
            self.send_header("X-Accel-Buffering", "no")
            self.end_headers()

            page_gone, stream_lock = [False], threading.Lock()
            try:
                self.connection.settimeout(STREAM_WRITE_TIMEOUT)
            except (OSError, ValueError):
                pass

            def write_stream(raw_bytes):
                # If the page is closed or frozen (background tab, locked phone, proxy that cuts), the turn goes on
                # and the conversation is saved at the end.
                # A page that no longer reads fills the network buffers: without a timeout the write would block and
                # the response would freeze with it. At the first failure we stop writing.
                if page_gone[0]:
                    return
                with stream_lock:
                    try:
                        self.wfile.write(raw_bytes)
                        self.wfile.flush()
                    except (OSError, ValueError):
                        page_gone[0] = True

            def emit(event):
                write_stream(
                    (json.dumps(self._evenement_flux(_m.translate_event(event)), ensure_ascii=False) + "\n").encode(
                        "utf-8"
                    )
                )

            def heartbeat():
                # An empty line (the page ignores it): a reverse proxy cuts a stream that stayed silent (model
                # loading, long command, waiting for an approval).
                while not stream_ended.wait(STREAM_HEARTBEAT):
                    write_stream(b"\n")

            threading.Thread(target=heartbeat, daemon=True).start()
            emit({"type": "debut", "conversation": conv["id"]})
            seat.run(
                message_text, emit, r, from_index, identite=self._identite(), images=images, pieces=attached_documents
            )
        finally:
            stream_ended.set()
            # Only if it is still its own: an abandoned turn (stop_conversation) does not remove the seat of a more
            # recent response.
            seat.release()

    def _mission_dans_la_conversation(self, conv, message_text, data, running_mission, abandon, is_new):
        """The "long mission" mode: the message starts a mission led INSIDE this conversation.

        If a mission is already running there, it brings it an answer or an instruction instead.
        """
        conv_options = _m.options_read(conv["id"])
        excerpt = message_text if len(message_text) <= 160 else message_text[:160] + "…"
        if running_mission and running_mission["etat"] != "terminee":
            try:
                _mission.action("repondre", {"id": running_mission["id"], "texte": message_text})
            except ValueError as error:
                return self._refus_tour(400, str(error), "invalid_request")
            info_text = _t("✉ Noté, Lutin en tient compte à son prochain tour : {}").format(excerpt)
        else:
            autonomous = bool(conv_options.get("auto_ecriture") and conv_options.get("auto_commandes"))
            name = " ".join(message_text.split()[:6])[:60] or _t("Mission")
            title_before = conv.get("titre", "")
            try:
                if title_before in ("", "Nouvelle conversation"):
                    conv["titre"] = "🎯 " + name
                    _m.conv_write(conv)
                new_mission = _mission.create(
                    name,
                    message_text,
                    str(data.get("travail") or conv.get("travail") or ""),
                    conv_options.get("mission_duree_h", 8),
                    autonomous,
                    conv["id"],
                )
            except ValueError as error:
                if is_new:
                    abandon()
                elif conv.get("titre") != title_before:
                    conv["titre"] = title_before
                    _m.conv_write(conv)
                return self._refus_tour(400, str(error), "invalid_request")
            info_text = (
                _t(
                    "🎯 Mission lancée : Lutin travaille seul, jusqu'à {} h, et tu suis tout ici. Pause ou arrêt avec les boutons au-dessus du champ de saisie."
                )
                if autonomous
                else _t(
                    "🎯 Mission lancée « à blanc » : Lutin montre ce qu'il ferait sans rien écrire ni lancer. Coche Fichiers auto et Commandes auto pour qu'il agisse vraiment (ça compte dès le tour suivant)."
                )
            ).format(new_mission["duree_h"])
        self.send_response(200)
        self.send_header("Content-Type", "application/x-ndjson; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        for event in (
            {"type": "debut", "conversation": conv["id"]},
            {"type": "info", "texte": info_text},
            {"type": "fin", "conversation": {"id": conv["id"], "titre": conv.get("titre", "")}},
        ):
            try:
                self.wfile.write((json.dumps(self._evenement_flux(event), ensure_ascii=False) + "\n").encode("utf-8"))
            except OSError:
                break
        return None
