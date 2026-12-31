"""Connection plumbing of the request handler: the counted body, the bounded discard of what a refusal left unread, and the one place that writes a response (headers, gzip, translation).

Part of `lutin.server.Handler`; state and business functions stay in `core` (read as `_m.NAME` at every call).
"""

import contextlib
import gzip
import json

from .. import access
from .. import api_v1 as _api_v1
from ..core_proxy import lazy_core as _m  # core imports this module back: see core_proxy
from .. import i18n as _i18n
from ..i18n import t as _t

# Never images or archives (already compressed).
COMPRESSIBLE_TYPES = (
    "text/html",
    "application/json",
    "text/javascript",
    "application/javascript",
    "text/css",
    "image/svg+xml",
)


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


class TransportMixin:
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
        self._discard_remaining_body()

    def _discard_remaining_body(self):
        """Read what is left of the body of a request refused (401, 403...) without reading it.

        Closing the connection with those bytes pending resets it on the caller's side, which loses the response (a
        race, seen on Windows). After the response, what remains is read, within `api_v1.DISCARD_MAX` and without
        waiting more than two seconds.
        """
        corps = getattr(self, "_corps", None)
        if corps is None:
            return
        try:
            remaining = self._body_size() - corps.lus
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

    # What only a server that watches the connection can tell (`lutin.asgi.adapter`): the server of 2.x learns that the
    # caller left at its next write, no sooner.
    def _caller_left(self):
        return False

    def _while_the_caller_waits(self):
        """A `with` block whose calls to an engine are cut when the caller leaves."""
        return contextlib.nullcontext()

    def handle(self):
        try:
            super().handle()
        except (
            ConnectionError,
            TimeoutError,
        ):
            # The page was closed or reloaded during the response: unimportant.
            pass

    def _send(self, code, corps, type_="application/json; charset=utf-8", en_tetes=None):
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
                    " Pour le faire depuis un autre appareil : Machines › Appareils et accès › Administration à distance (à activer depuis cette machine)."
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

    def _body_size(self):
        """The announced size of the request body: a number, zero or more.

        An absurd value (negative or not a number) counts as "too big", never an endless read.
        """
        raw = str(self.headers.get("Content-Length") or "0").strip()
        return int(raw) if raw.isascii() and raw.isdigit() else 1 << 40
