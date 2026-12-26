"""A connection that failed, in the words of a person: « <urlopen error [WinError 10061] …> » says nothing to anybody.

`i18n` uses it for every error put in a text; `plain` alone is for a message that is the error itself."""

import socket
import ssl
import urllib.error

from .i18n import t as _t


def plain(error):
    """What went wrong, in a few words, for an error of the network; the error's own text for any other."""
    cause = error
    while isinstance(cause, urllib.error.URLError) and not isinstance(cause, urllib.error.HTTPError):
        cause = cause.reason
    if isinstance(cause, socket.gaierror):
        return _t("adresse introuvable, ou pas de connexion à Internet")
    if isinstance(cause, ssl.SSLError):
        return _t("la connexion sécurisée a été refusée")
    if isinstance(cause, ConnectionRefusedError):
        return _t("la connexion est refusée")
    if isinstance(cause, TimeoutError):
        return _t("pas de réponse à temps")
    if isinstance(cause, ConnectionError):
        return _t("la connexion a été coupée")
    if isinstance(cause, OSError) and getattr(cause, "winerror", None) in (10051, 10060, 10065):
        return _t("pas de connexion")
    return str(cause)
