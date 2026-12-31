"""What every `/api/v1` route shares: the route table, the rights, the errors, the reading of the body and the
dispatcher.

Three rules are applied here, once, for every route: the right a route asks is declared with `route(...)` and checked by
`admit` before the handler runs and before the body is read; an error always carries a code and a message ({"error":
{"code", "message"}}); a status code means one thing. A body is always read (or thrown away, bounded) before answering,
even a refusal: answering with it unread resets the caller's connection.
"""

from __future__ import annotations

import json
import re
import traceback
import urllib.error
import urllib.parse
from dataclasses import dataclass, field

from ..core_proxy import lazy_core as _m  # core imports this module back: see core_proxy
from .. import network_words
from .. import offline
from .. import security
from ..i18n import t as _t
from .. import app_context as _context

PREFIX = "/api/v1"
PUBLIC, SESSION, CONFIGURATOR, LOCAL, READ = "public", "session", "configurator", "local", "read"
# READ: a session is enough, the page token is not asked. Only for a GET that gives back what a browser tag fetches (an
# <img> sends the cookie, never a header).
RIGHTS = (PUBLIC, SESSION, CONFIGURATOR, LOCAL, READ)
WITH_BODY = ("POST", "PATCH", "PUT")
BODY_MAX = 2_000_000
DISCARD_MAX = (
    64 * 1024 * 1024
)  # what is read and thrown away before a refusal (the bound of lutin.server for the same purpose)
ACCESS_LEVELS = {security.LOCAL: "local", security.RESEAU: "network", security.PROXY: "proxy"}
ROUTES = []


class ApiError(Exception):
    def __init__(self, status, code, message):
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


@dataclass(frozen=True)
class Route:
    method: str
    template: str
    right: str
    handler: object
    pattern: object
    raw: bool = False  # the body is a file, not JSON: the route reads `Request.raw`, bounded by `limit`
    limit: int = 0


@dataclass(frozen=True)
class Streamed:
    """What a route returns when the answer is written line by line (the turn stream): `write` is called once the checks
    of the route have passed."""

    write: object


@dataclass(frozen=True)
class Binary:
    """What a route returns when the answer is a file (an image): bytes and their content type."""

    data: bytes
    content_type: str
    headers: dict = field(default_factory=dict)


@dataclass
class Request:
    handler: object  # the HTTP request handler (lutin.server.Handler)
    params: dict = field(default_factory=dict)  # the {names} of the route template
    query: dict = field(default_factory=dict)
    body: dict = field(default_factory=dict)
    raw: bytes = b""


def route(method, template, right, raw=False, limit=0):
    """Declares a route: `@route("GET", "/conversations/{id}", SESSION)`. A {name} matches one path segment.
    `raw=True, limit=N`: the body is a file of at most N bytes (an upload), given to the handler as `Request.raw`."""
    assert right in RIGHTS and template.startswith("/")
    assert right != READ or method == "GET", "a right that skips the page token is for reading only"
    assert not raw or (method == "POST" and limit > 0)

    def register(function):
        pattern = re.compile("^" + re.sub(r"\{(\w+)\}", r"(?P<\1>[^/]+)", template) + "$")
        ROUTES.append(Route(method, template, right, function, pattern, raw, limit))
        return function

    return register


def table():
    """The contract in one list: [{method, path, right}], sorted. Compared with tests/fixtures/api_v1_routes.json by the
    tests."""
    return sorted(
        ({"method": r.method, "path": PREFIX + r.template, "right": r.right} for r in ROUTES),
        key=lambda r: (r["path"], r["method"]),
    )


def error(code, message):
    return {"error": {"code": code, "message": message}}


def refuse(handler, status, code, message):
    """A refusal decided before the route runs, in the shape of this API and with the body read."""
    discard_body(handler)
    return handler._send(status, error(code, message))


def _check_right(handler, right):
    if right == PUBLIC:
        return
    if not handler._is_authenticated():
        raise ApiError(401, "no_session", _t("Connexion requise."))
    if getattr(handler, "command", "GET") in (*WITH_BODY, "DELETE") and handler._read_only_device():
        from .. import access

        raise ApiError(
            403,
            "read_only_device",
            _t(
                "Cet appareil est en lecture seule : il suit les conversations mais ne change rien. Pour lui donner le droit d'écrire, lance « docker exec lutin lutin pin --write » sur la machine du conteneur, puis tape le code à l'adresse /connexion."
            )
            if access.in_docker()
            else _t(
                "Cet appareil est en lecture seule : il suit les conversations mais ne change rien. Sur l'ordinateur de Lutin, ouvre Machines › Appareils et accès pour lui donner le droit d'écrire."
            ),
        )
    if right == READ:
        return
    if not handler._token_is_valid():
        raise ApiError(403, "page_token", _t("Jeton de page invalide : recharge la page."))
    if right == CONFIGURATOR and not handler._configurator():
        from .. import access

        how = (
            _t(
                " Dans Docker : ajoute LUTIN_ADMIN_TOUS=1 aux variables du conteneur (ou, derrière un proxy, ton identifiant dans LUTIN_ADMINS), puis redémarre-le."
            )
            if access.in_docker()
            else ""
        )
        raise ApiError(
            403,
            "configurator",
            _t(
                "Réservé à qui peut configurer Lutin (cette machine, ou l'administration à distance si elle est ouverte)."
            )
            + how,
        )  # in Docker the browser is never « this machine »: say how to open it
    if right == LOCAL and not handler._strict_configurator():
        raise ApiError(403, "local_only", _t("Possible seulement depuis cette machine."))


def discard_body(handler):
    """Reads and throws away a body that will not be used: answering with it unread makes the caller's connection reset,
    and the answer is lost. Bounded: beyond DISCARD_MAX (or with a length that is not a number) nothing is read, since
    no one may make this server read without end; the connection is then closed after the answer."""
    left = handler._body_size()
    if left > DISCARD_MAX:
        handler.close_connection = True
        return
    while left > 0:
        chunk = handler.rfile.read(min(left, 65536))
        if not chunk:
            break
        left -= len(chunk)


def _read_body(handler):
    """The JSON object of the request. Read before any refusal: a request refused with its body unread makes the
    caller's connection reset."""
    size = handler._body_size()
    if size > BODY_MAX:
        discard_body(handler)
        raise ApiError(413, "too_large", _t("Requête trop volumineuse."))
    raw = handler.rfile.read(size) if size > 0 else b""
    try:
        body = json.loads(raw or b"{}")
    except (ValueError, RecursionError):
        body = None
    if not isinstance(body, dict):
        raise ApiError(400, "invalid_json", _t("Le corps de la requête doit être un objet JSON."))
    return body


def _read_raw(handler, limit):
    """The bytes of an upload, read before any refusal like a JSON body: over the limit, the body is thrown away
    (bounded) and the answer is 413."""
    size = handler._body_size()
    if size > limit:
        discard_body(handler)
        raise ApiError(413, "too_large", _t("Requête trop volumineuse."))
    return handler.rfile.read(size) if size > 0 else b""


@dataclass(frozen=True)
class Admission:
    """A request the table let through: its route and what its address says."""

    route: Route
    params: dict
    query: dict
    path: str

    @property
    def limit(self):
        """The largest body the route takes."""
        return self.route.limit if self.route.raw else BODY_MAX


def admit(handler, method):
    """The `Admission` of a request whose path starts with /api/v1/, or `ApiError`. Decided on the headers alone, before
    the body is parsed or kept: a caller without the right gets the 401 or 403, never a 400 or 413, and an upload of up
    to 1 GiB is kept in memory only for a caller who has the right. The caller has already checked Host and Origin."""
    parts = urllib.parse.urlsplit(handler.path)
    path = parts.path[len(PREFIX) :] or "/"
    matching = [(r, m) for r in ROUTES for m in [r.pattern.match(path)] if m]
    found = next(((r, m) for r, m in matching if r.method == method), None)
    # an unknown address asks for a session: it tells nothing to a caller without one
    _check_right(handler, found[0].right if found is not None else SESSION)
    if found is None:
        if matching:
            raise ApiError(405, "method_not_allowed", _t("Méthode non permise pour cette route."))
        raise ApiError(404, "not_found", _t("Route inconnue."))
    entry, match = found
    query = {k: v[-1] for k, v in urllib.parse.parse_qs(parts.query).items()}
    admission = Admission(entry, {k: urllib.parse.unquote(v) for k, v in match.groupdict().items()}, query, path)
    if method in WITH_BODY and handler._body_size() > admission.limit:
        raise ApiError(413, "too_large", _t("Requête trop volumineuse."))
    return admission


def dispatch(handler, method):
    """`admit` then `answer`, for a caller that does not make the two steps itself."""
    try:
        admission = admit(handler, method)
    except ApiError as refused:
        return refuse(handler, refused.status, refused.code, refused.message)
    return answer(handler, admission)


def answer(handler, admission):
    """Reads the body of an admitted request, runs its route and answers. No right is checked here."""
    entry, path, method = admission.route, admission.path, admission.route.method
    streamed = binary = None
    body, raw = {}, b""
    try:
        if entry.raw:
            raw = _read_raw(handler, entry.limit)
        elif method in WITH_BODY:
            body = _read_body(handler)
        else:
            discard_body(handler)  # a GET or a DELETE sent with a body: not used, but read
        result = entry.handler(Request(handler, admission.params, admission.query, body, raw))
        if isinstance(result, Streamed):
            streamed = result
        elif isinstance(result, Binary):
            binary = result
        else:
            status, payload = result if isinstance(result, tuple) else (200, result)
    except ApiError as refused:
        status, payload = refused.status, error(refused.code, refused.message)
    except offline.OfflineError as offline_error:  # strict offline mode: the action needs the network
        status, payload = 409, error("offline", str(offline_error))
    except ValueError as invalid:  # the functions underneath say what is wrong with a ValueError written for the user
        status, payload = 400, error("invalid_request", str(invalid))
    except (
        urllib.error.URLError,
        TimeoutError,
        ConnectionError,
    ) as gone:  # an engine or a service that does not answer (socket.timeout is TimeoutError)
        _m.log_event(f"{method} {path} : le moteur ou le service ne répond pas : {gone!r}")
        status, payload = (
            502,
            error(
                "engine_unavailable",
                _t(
                    "Le moteur ou le service appelé ne répond pas ({}). Vérifie qu'il tourne (Modèles › Moteurs), puis réessaie."
                ).format(network_words.plain(gone)[:200]),
            ),
        )
    # Any other failure gets an answer that says it: a dropped connection made the page say « Lutin does not answer ».
    except Exception as bug:  # noqa: BLE001
        _m.log_event(
            "{} {} : erreur interne : {}".format(method, path, "".join(traceback.format_exception(bug))[-2000:])
        )
        status, payload = (
            500,
            error(
                "internal",
                _t("Erreur interne de Lutin : {}. Le détail est dans le journal.").format(
                    str(bug)[:200] or type(bug).__name__
                ),
            ),
        )
    if binary is not None:
        return handler._send(200, binary.data, binary.content_type, binary.headers)
    if streamed is not None:  # outside the `try`: once the first line is sent, no error answer can follow it
        return streamed.write()
    return handler._send(status, payload)


# The state this module keeps, declared for a new context and its conformance test (ADR 0014, stage 3).
_context.register(__name__, ROUTES, keep="the route table, filled at import by @route")
