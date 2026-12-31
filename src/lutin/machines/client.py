"""Calls from this machine to a node over HTTP.

Requests carry the node token (redirects are never followed, so the token goes nowhere else); the relay passes a
request to a conversation run on the other machine.
"""

import json
import re
import urllib.request

from .. import cut_calls
from ..i18n import t as _t
from .state import PROBE_TIMEOUT_S


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Refuse every redirect."""

    def redirect_request(self, *args, **kwargs):
        """Return no new request: the redirect is not followed."""
        # A redirect would send the token elsewhere.
        return


def request(m_ou_adresse, path, body=None, token="", timeout=PROBE_TIMEOUT_S, opener=None):
    """Call a node and return the open response.

    `m_ou_adresse` is a machine of the registry, or an address. No redirect is followed.
    """
    address = m_ou_adresse["adresse"] if isinstance(m_ou_adresse, dict) else m_ou_adresse
    token = token or (m_ou_adresse.get("jeton", "") if isinstance(m_ou_adresse, dict) else "")
    headers = {"Content-Type": "application/json"}
    if token:
        headers["X-Noeud"] = token
    req = urllib.request.Request(
        address + path,
        data=None if body is None else json.dumps(body).encode("utf-8"),
        headers=headers,
        method="GET" if body is None else "POST",
    )
    return (opener or urllib.request.build_opener(_NoRedirect, *cut_calls.HANDLERS).open)(req, timeout=timeout)


def _json(m_ou_adresse, path, body=None, token="", timeout=PROBE_TIMEOUT_S, opener=None):
    """Call a node and return the JSON answer (read up to 2 MB)."""
    with request(m_ou_adresse, path, body, token, timeout, opener) as response:
        return json.loads(response.read(2_000_000).decode("utf-8", "replace") or "{}")


RE_RELAY_PATH = re.compile(r"^/[A-Za-z0-9_\-./%?=&]{1,300}$")


def open_relay(m, methode, path, body=None, type_contenu="application/json", nom="", opener=None):
    """Pass a request from THIS page to the conversation driven on the other machine.

    Uses `/api/noeud/relais` and the "piloter" right. Returns the response as a stream; HTTPError, URLError and OSError
    go to the caller. The conversation, the tools, the add-ons and the files stay on the other machine: here the bytes
    only pass through.
    """
    if not RE_RELAY_PATH.match(path) or ".." in path:
        raise ValueError(_t("Chemin invalide."))
    headers = {"X-Noeud": m.get("jeton", ""), "Content-Type": type_contenu}
    if nom:
        headers["X-Nom"] = nom
    req = urllib.request.Request(
        m["adresse"] + "/api/noeud/relais" + path,
        data=body if methode == "POST" else None,
        headers=headers,
        method=methode,
    )
    return (opener or urllib.request.build_opener(_NoRedirect).open)(req, timeout=RELAY_TIMEOUT_S)


# A silence longer than this (the host machine sends a heartbeat every few seconds) means the machine is lost.
RELAY_TIMEOUT_S = 180
