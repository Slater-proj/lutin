"""Calls from this machine to a node over HTTP: requests carrying the node token (redirects never followed, so the
token goes nowhere else) and the relay to a conversation run on the other machine."""

import json
import re
import urllib.request

from ..i18n import t as _t
from .state import PROBE_TIMEOUT_S


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None  # une redirection enverrait le jeton ailleurs


def request(m_ou_adresse, chemin, corps=None, jeton="", delai=PROBE_TIMEOUT_S, ouvrir=None):
    """Appelle un nœud : la réponse ouverte. `m_ou_adresse` : une machine du registre, ou une adresse. Pas de redirection suivie."""
    adresse = m_ou_adresse["adresse"] if isinstance(m_ou_adresse, dict) else m_ou_adresse
    jeton = jeton or (m_ou_adresse.get("jeton", "") if isinstance(m_ou_adresse, dict) else "")
    en_tetes = {"Content-Type": "application/json"}
    if jeton:
        en_tetes["X-Noeud"] = jeton
    req = urllib.request.Request(
        adresse + chemin,
        data=None if corps is None else json.dumps(corps).encode("utf-8"),
        headers=en_tetes,
        method="GET" if corps is None else "POST",
    )
    return (ouvrir or urllib.request.build_opener(_NoRedirect).open)(req, timeout=delai)


def _json(m_ou_adresse, chemin, corps=None, jeton="", delai=PROBE_TIMEOUT_S, ouvrir=None):
    with request(m_ou_adresse, chemin, corps, jeton, delai, ouvrir) as r:
        return json.loads(r.read(2_000_000).decode("utf-8", "replace") or "{}")


RE_RELAY_PATH = re.compile(r"^/[A-Za-z0-9_\-./%?=&]{1,300}$")


def open_relay(m, methode, chemin, corps=None, type_contenu="application/json", nom="", ouvrir=None):
    """Transmet une requête de CETTE page à la conversation pilotée sur l'autre machine (`/api/noeud/relais`, droit « piloter »). Renvoie la réponse en flux ; HTTPError/URLError/OSError à l'appelant.
    La conversation, les outils, les addons et les fichiers restent sur l'autre machine : ici on ne fait que passer les octets."""
    if not RE_RELAY_PATH.match(chemin) or ".." in chemin:
        raise ValueError(_t("Chemin invalide."))
    en_tetes = {"X-Noeud": m.get("jeton", ""), "Content-Type": type_contenu}
    if nom:
        en_tetes["X-Nom"] = nom
    req = urllib.request.Request(
        m["adresse"] + "/api/noeud/relais" + chemin,
        data=corps if methode == "POST" else None,
        headers=en_tetes,
        method=methode,
    )
    return (ouvrir or urllib.request.build_opener(_NoRedirect).open)(req, timeout=RELAY_TIMEOUT_S)


RELAY_TIMEOUT_S = 180  # un silence plus long que ça (la machine hôte envoie un battement toutes les quelques secondes) : la machine est perdue
