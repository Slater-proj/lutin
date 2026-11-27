"""Calls from this machine to a node over HTTP.

Requests carry the node token (redirects are never followed, so the token goes nowhere else); the relay passes a
request to a conversation run on the other machine.
"""

import json
import re
import urllib.request

from ..i18n import t as _t
from .state import PROBE_TIMEOUT_S


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Refuse every redirect."""

    def redirect_request(self, *args, **kwargs):
        """Return no new request: the redirect is not followed."""
        # A redirect would send the token elsewhere.
        return


def request(m_ou_adresse, chemin, corps=None, jeton="", delai=PROBE_TIMEOUT_S, ouvrir=None):
    """Call a node and return the open response.

    `m_ou_adresse` is a machine of the registry, or an address. No redirect is followed.
    """
    address = m_ou_adresse["adresse"] if isinstance(m_ou_adresse, dict) else m_ou_adresse
    jeton = jeton or (m_ou_adresse.get("jeton", "") if isinstance(m_ou_adresse, dict) else "")
    headers = {"Content-Type": "application/json"}
    if jeton:
        headers["X-Noeud"] = jeton
    req = urllib.request.Request(
        address + chemin,
        data=None if corps is None else json.dumps(corps).encode("utf-8"),
        headers=headers,
        method="GET" if corps is None else "POST",
    )
    return (ouvrir or urllib.request.build_opener(_NoRedirect).open)(req, timeout=delai)


def _json(m_ou_adresse, chemin, corps=None, jeton="", delai=PROBE_TIMEOUT_S, ouvrir=None):
    """Call a node and return the JSON answer (read up to 2 MB)."""
    with request(m_ou_adresse, chemin, corps, jeton, delai, ouvrir) as response:
        return json.loads(response.read(2_000_000).decode("utf-8", "replace") or "{}")


RE_RELAY_PATH = re.compile(r"^/[A-Za-z0-9_\-./%?=&]{1,300}$")


def open_relay(m, methode, chemin, corps=None, type_contenu="application/json", nom="", ouvrir=None):
    """Pass a request from THIS page to the conversation driven on the other machine.

    Uses `/api/noeud/relais` and the "piloter" right. Returns the response as a stream; HTTPError, URLError and OSError
    go to the caller. The conversation, the tools, the add-ons and the files stay on the other machine: here the bytes
    only pass through.
    """
    if not RE_RELAY_PATH.match(chemin) or ".." in chemin:
        raise ValueError(_t("Chemin invalide."))
    headers = {"X-Noeud": m.get("jeton", ""), "Content-Type": type_contenu}
    if nom:
        headers["X-Nom"] = nom
    req = urllib.request.Request(
        m["adresse"] + "/api/noeud/relais" + chemin,
        data=corps if methode == "POST" else None,
        headers=headers,
        method=methode,
    )
    return (ouvrir or urllib.request.build_opener(_NoRedirect).open)(req, timeout=RELAY_TIMEOUT_S)


# A silence longer than this (the host machine sends a heartbeat every few seconds) means the machine is lost.
RELAY_TIMEOUT_S = 180
