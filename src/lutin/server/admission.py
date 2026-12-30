"""Who may reach what: decided once, before any handler runs (ADR 0054).

`decide` is the only door. It looks at the headers alone, never at the body: the host name (DNS rebinding), the origin
(another site), then the right the address declares, in `ADDRESSES` below or in the table of `api_v1`. An address that
declares nothing is never handed to a handler: it answers 404, or 401 first under /api/. The ASGI application applies it
as a middleware (`lutin.asgi.app`), the server of 2.x calls it first in every verb (`handler.py`); the handlers behind it
check no access again.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from .. import api_v1 as _api_v1
from .. import attachments, openai_endpoint
from .. import machines as _machines
from .. import standalone_pages as _standalone
from .. import web_app as _web_app

# The rights of the addresses outside /api/v1:
#   public    nothing asked: pairing (it asks its own code), the files of the installed application
#   page      a session, or the sign-in page is what answers: the page carries the token
#   session   a session, without the page token: what a browser tag fetches (<img>, <script>, a download link)
#   node      the token of a paired machine
#   lead      the same, and the owner lets paired machines lead conversations here; closed list of inner addresses
#   endpoint  the OpenAI-compatible endpoint is on, and the caller has a token of it or a session with the page token
PUBLIC, PAGE, SESSION, NODE, LEAD, ENDPOINT = "public", "page", "session", "node", "lead", "endpoint"
RIGHTS = (PUBLIC, PAGE, SESSION, NODE, LEAD, ENDPOINT)
NO_SESSION = {"erreur": "authentification requise"}
NOT_FOUND = {"erreur": "introuvable"}
NOT_A_MACHINE = {"erreur": "machine non autorisée"}


@dataclass(frozen=True)
class Address:
    method: str
    pattern: object  # matched on the whole address, query included
    right: str
    limit: int = _api_v1.BODY_MAX  # the largest body its handler takes; it answers the 413 itself


def _address(method, pattern, right, limit=_api_v1.BODY_MAX):
    assert right in RIGHTS, f"{method} {pattern}: a right nobody checks"
    return Address(method, re.compile(pattern), right, limit)


_LED = max(attachments.MAX_SIZE, _api_v1.BODY_MAX)
ADDRESSES = [
    _address("GET", r"/(index\.html)?(\?|$)", PAGE),
    _address("GET", r"/app/(index\.html)?(\?|$)", PAGE),
    # The page that takes a code, for a device already paired that wants more (from « reads only » to « may write »).
    _address("GET", r"/connexion(\?|$)", PUBLIC),
    _address("GET", r"/app/assets/", SESSION),
    _address("GET", re.escape(_web_app.PREFIX + _web_app.DIAGRAM) + r"(\?|$)", SESSION),
    _address("GET", re.escape(_web_app.PREFIX + _web_app.CREATION) + r"(\?|$)", SESSION),
    _address("GET", r"/(image|piece|fichier)/", SESSION),
    _address("GET", r"/open/(?:[0-9a-f]{8}|@[^/?]+)\?", SESSION),
    # The key in the address is the right: a page without an origin sends no session (lutin.shown_files).
    _address("GET", r"/shown/[A-Za-z0-9_-]{20,}/", PUBLIC),
    _address("GET", r"/(manifest\.webmanifest|service-worker\.js|icone\.svg|logo\.svg)(\?|$)", PUBLIC),
    _address("GET", r"/icone-(180|192|512)\.png(\?|$)", PUBLIC),
    _address("GET", r"/v1/", ENDPOINT),
    _address("POST", r"/v1/", ENDPOINT, openai_endpoint.BODY_MAX),
    _address("GET", r"/api/noeud/relais/", LEAD),
    _address("POST", r"/api/noeud/relais/", LEAD, _LED),
    _address("GET", r"/api/noeud/etat(\?|$)", NODE),
    _address("POST", r"/api/noeud/(chat|partage|capacites|eteindre|maj|demande)$", NODE),
    _address("POST", r"/api/(noeud/)?appairer$", PUBLIC),
]


@dataclass(frozen=True)
class Admitted:
    """The request may go to its handler."""

    limit: int = _api_v1.BODY_MAX  # up to this size the body is read before the handler runs
    api: object = None  # the `api_v1` route and what its address says, None for the other addresses


@dataclass(frozen=True)
class Answer:
    """The request goes no further: this is the answer."""

    status: int
    body: object
    content_type: str = "application/json; charset=utf-8"
    headers: dict = field(default_factory=dict)

    def send(self, handler):
        return handler._send(self.status, self.body, self.content_type, self.headers)


def _foreign(handler, method):
    """The refusal of a request that does not come through one of Lutin's own names, or comes from another site."""
    refused = handler._foreign(method not in ("GET", "OPTIONS"))
    if refused is None:
        return None
    code, message = refused
    if handler.path.startswith("/api/v1/"):
        return Answer(403, _api_v1.error(code, message))
    if handler.path.startswith("/v1/"):
        return handler._openai_refusal(openai_endpoint.Refused(403, "invalid_request_error", code, message))
    return Answer(403, {"erreur": message})


def _undeclared(handler, method):
    """An address no table knows. Under /api/ it tells nothing to a caller without a session."""
    if method == "POST" or (method == "GET" and handler.path.startswith("/api/")):
        if not handler._is_authenticated():
            return Answer(401, NO_SESSION)
        if not handler._token_is_valid():
            return Answer(403, {"erreur": "jeton invalide : recharge la page"})
        if method == "POST" and handler._body_size() > _api_v1.BODY_MAX:
            return Answer(413, {"erreur": "message trop gros"})
    return Answer(404, NOT_FOUND)


def decide(handler, method):
    """`Admitted`, or the `Answer` of the refusal, for the request `handler` holds. Reads the headers only."""
    refused = _foreign(handler, method)
    if refused is not None:
        return refused
    if handler.path.startswith("/api/v1/"):
        try:
            found = _api_v1.admit(handler, method)
        except _api_v1.ApiError as error:
            return Answer(error.status, _api_v1.error(error.code, error.message))
        return Admitted(found.limit, found)
    address = next((a for a in ADDRESSES if a.method == method and a.pattern.match(handler.path)), None)
    if address is None:
        return _undeclared(handler, method)
    return _check(handler, method, address.right) or Admitted(address.limit)


def _check(handler, method, right):
    """The refusal of an address outside /api/v1, None when the caller has its right."""
    if right == PUBLIC:
        return None
    if right == PAGE:
        return (
            None if handler._is_authenticated() else Answer(200, _standalone.login_page(), "text/html; charset=utf-8")
        )
    if right == SESSION:
        return None if handler._is_authenticated() else Answer(401, NO_SESSION)
    if right == ENDPOINT:
        return handler._openai_admission(method)
    # What a machine token opens. Its name is kept for the handler: the log, the rights it may ask for.
    handler._machine = _machines.node_token_valid(handler.headers.get("X-Noeud")) or ""
    if not handler._machine:
        return Answer(401, NOT_A_MACHINE)
    return None if right == NODE else handler._lead_refusal(method)
