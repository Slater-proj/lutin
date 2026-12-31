"""The three access levels of Lutin and everything that enforces them.

  local    this machine only (127.0.0.1), no password
  reseau   local network: pairing by PIN code, one session per device
  proxy    behind a reverse proxy (Authelia, Authentik...): the identity comes from the proxy, and only from it

The module touches neither the network nor the disk (except `Devices`, which writes its file on demand): everything
can be tested without a server.
The automatic approvals (writing, commands) are set per conversation, at every level, unticked by default (decision
of 2026-10-31, docs/DECISIONS.md); reading the web always suspends them. The approval rules (approval_rules) and the
hardline list apply at every level.
"""

import functools
import hashlib
import hmac
import ipaddress
import json
import os
import secrets
import threading
import time
from contextlib import suppress
from dataclasses import dataclass, field
from pathlib import Path

from .config import replace_retrying
from .i18n import t as _t

LOCAL, RESEAU, PROXY = "local", "reseau", "proxy"
LEVELS = (LOCAL, RESEAU, PROXY)
NAME_COOKIE = "lutin_session"
DURATION_SESSION_S = 30 * 24 * 3600  # without being used: a device used every day stays paired
SESSION_MAX_S = 365 * 24 * 3600  # used or not
SEEN_EVERY_S = 24 * 3600  # how often the last use is written to disk, and the cookie renewed
DURATION_PIN_S = 600
ATTEMPTS_PIN = 5
LOCK_OUT_S = 300


@dataclass
class Security:
    niveau: str = LOCAL
    port: int = 8777
    # proxy level: "https://lutin.example.org"
    url_publique: str = ""
    # proxy level: addresses (or networks) whose identity is accepted
    proxy_ips: list = field(default_factory=list)
    en_tete_identite: str = "Remote-User"
    # Imposed listening address (container: "0.0.0.0"); forbidden at the "local" level.
    ecoute: str = ""

    def valider(self):
        """The configuration problems (empty = correct)."""
        problems = []
        if self.niveau not in LEVELS:
            problems.append("niveau inconnu : " + str(self.niveau))
        if not (1 <= int(self.port) <= 65535):
            problems.append("port invalide")
        if self.ecoute:
            if self.niveau == LOCAL:
                problems.append(
                    _t(
                        "une adresse d'écoute imposée n'est pas permise au niveau « local » (il n'écoute que sur 127.0.0.1)"
                    )
                )
            else:
                try:
                    ipaddress.ip_address(self.ecoute)
                except ValueError:
                    problems.append(_t("adresse d'écoute invalide : ") + str(self.ecoute))
        if self.niveau == PROXY:
            if not self.url_publique.startswith(("http://", "https://")):
                problems.append(_t("l'adresse publique (https://…) est obligatoire derrière un proxy"))
            elif self.url_publique.startswith("http://"):
                problems.append(
                    _t("l'adresse publique devrait être en https:// (sinon les mots de passe circulent en clair)")
                )
            if not self.proxy_ips:
                problems.append(_t("indique l'adresse du proxy de confiance (celle qui apparaît côté Lutin)"))
            for ip in self.proxy_ips:
                try:
                    ipaddress.ip_network(ip, strict=False)
                except ValueError:
                    problems.append(_t("adresse de proxy invalide : ") + str(ip))
        return problems

    @staticmethod
    def depuis_dict(d):
        """Build the settings from a stored dict; unknown keys are ignored."""
        return Security(**{k: v for k, v in (d or {}).items() if k in Security.__dataclass_fields__})


def address_listening(sec, ip_lan=""):
    """The address the server binds to.

    `local`: never anything but 127.0.0.1. `proxy`: the local interface (the proxy is on the same machine), or the
    network if a remote proxy is declared."""
    if sec.niveau == LOCAL:
        return "127.0.0.1"
    if sec.ecoute:
        return sec.ecoute
    if sec.niveau == PROXY:
        remote = [ip for ip in sec.proxy_ips if not _is_loop(ip)]
        return (ip_lan or "0.0.0.0") if remote else "127.0.0.1"
    return ip_lan or "0.0.0.0"


def _is_loop(text):
    """True if `text` is a loopback address or network."""
    try:
        return ipaddress.ip_network(text, strict=False).is_loopback
    except ValueError:
        return False


def _without_port(host):
    """The host name or address of a `Host`-like value, without its port."""
    host = (host or "").strip().lower()
    if host.startswith("["):
        return host.split("]")[0] + "]"
    return host.rsplit(":", 1)[0] if host.count(":") == 1 else host


def allowed_host(sec, entete_host, ip_lan=""):
    """Protect from "DNS rebinding": the requested name must be one of THIS application's names (not a third-party
    site that points to 127.0.0.1)."""
    host = _without_port(entete_host)
    if not host:
        return False
    allowed = {"127.0.0.1", "localhost", "[::1]"}
    if sec.niveau == RESEAU:
        if ip_lan:
            allowed.add(ip_lan.lower())
        try:
            ipaddress.ip_address(host.strip("[]"))
            # On a local network: private addresses only.
            return ipaddress.ip_address(host.strip("[]")).is_private or host in allowed
        except ValueError:
            # mDNS names and local machine names.
            return host in allowed or host.endswith(".local") or "." not in host
    if sec.niveau == PROXY:
        allowed.add(_without_port(sec.url_publique.split("://", 1)[-1].split("/")[0]))
    return host in allowed


def allowed_origin(sec, entete_origin, entete_host, ip_lan=""):
    """Requests that CHANGE something must come from Lutin's own page.

    No Origin (command-line tool): accepted, the token protects."""
    if not entete_origin:
        return True
    if entete_origin == "null":
        return False
    host = entete_origin.split("://", 1)[-1].split("/")[0]
    return allowed_host(sec, host, ip_lan) and _without_port(host) == _without_port(entete_host)


def ip_in(ip, reseaux):
    """True if `ip` belongs to one of the networks (invalid entries are skipped)."""
    try:
        address = ipaddress.ip_address(ip)
    except ValueError:
        return False
    for network in reseaux:
        try:
            if address in ipaddress.ip_network(network, strict=False):
                return True
        except ValueError:
            continue
    return False


def admins():
    """The identities (lower case) that may configure Lutin from the page at the "proxy" level.

    They come from the LUTIN_ADMINS variable ("alice,bob"). Empty by default: nobody, everything is then configured
    with the lutin command."""
    return {
        name.strip().lower()
        for name in os.environ.get("LUTIN_ADMINS", "").replace(";", ",").replace(" ", ",").split(",")
        if name.strip()
    }


def is_admin_proxy(sec, ip_client, en_tetes):
    """True if the request comes from the trusted proxy, which identified a declared administrator.

    The header is believed only from the proxy: see identity_proxy."""
    name = identity_proxy(sec, ip_client, en_tetes)
    return bool(name) and name.lower() in admins()


def identity_proxy(sec, ip_client, en_tetes):
    """The user name sent by the proxy, or None.

    The header is believed ONLY if the connection comes from the declared proxy: anybody can write
    "Remote-User: admin"."""
    if sec.niveau != PROXY or not ip_in(ip_client, sec.proxy_ips):
        return None
    name = (en_tetes.get(sec.en_tete_identite) or "").strip()
    return name[:128] or None


def equal(a, b):
    """Compare secrets in constant time, on bytes: a non-ASCII character is not an exception."""
    return hmac.compare_digest(str(a).encode("utf-8"), str(b).encode("utf-8"))


def _digest(token):
    """The fingerprint of a session token (the only form kept on disk)."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


class RateLimiter:
    """At most `maximum` events per `fenetre` seconds and per key (IP address)."""

    def __init__(self, maximum=10, fenetre=60, clock=time.monotonic):
        self.maximum, self.fenetre, self.horloge, self.evenements = maximum, fenetre, clock, {}

    def autoriser(self, cle):
        """Record an event for `cle` and say whether it is within the limit."""
        now = self.horloge()
        recent = [stamp for stamp in self.evenements.get(cle, []) if now - stamp < self.fenetre]
        if len(recent) >= self.maximum:
            self.evenements[cle] = recent
            return False
        recent.append(now)
        self.evenements[cle] = recent
        return True


def device_name(donne, agent="", sur_la_machine=False):
    """The displayed name of a paired device: the one typed, otherwise derived from the browser ("Chrome · Windows").

    A pairing by QR code or by address carries no name: it is not called "QR"."""
    donne = (donne or "").strip()
    if donne and donne.lower() != "qr":
        return donne[:60]
    systems = (
        ("iPhone", "iPhone"),
        ("iPad", "iPad"),
        ("Android", "Android"),
        ("Windows", "Windows"),
        ("Macintosh", "Mac"),
        ("Linux", "Linux"),
    )
    browsers = (
        ("Edg/", "Edge"),
        ("OPR/", "Opera"),
        ("Firefox/", "Firefox"),
        ("Chrome/", "Chrome"),
        ("Safari/", "Safari"),
    )
    agent = agent or ""
    parts = [label for key, label in browsers if key in agent][:1] + [label for key, label in systems if key in agent][
        :1
    ]
    base = " · ".join(parts) or "Appareil"
    return ("Cet ordinateur (" + base + ")") if sur_la_machine else base


def _one_at_a_time(method):
    """One thread at a time in the methods of an object that has a `_lock`."""

    @functools.wraps(method)
    def held(self, *args, **kwargs):
        with self._lock:
            return method(self, *args, **kwargs)

    return held


class Devices:
    """Pairing PIN code and device sessions.

    Only the FINGERPRINTS of the tokens are kept on disk: the file cannot be used to impersonate a session."""

    def __init__(self, fichier=None, clock=time.time):
        self.fichier, self.horloge = Path(fichier) if fichier else None, clock
        self._lock = threading.RLock()  # a page asks several things at once, each on its own thread
        self.pin = self.pin_expire = None
        self.pin_write = False  # does the device paired with the current code get the write right (SECURITY-017)?
        self.echecs, self.bloque_jusqua = 0, 0.0
        self.sessions = self._lire()
        self._written = {key: self._last_use(entry) for key, entry in self.sessions.items()}

    @staticmethod
    def _last_use(entry):
        return max(entry.get("vu") or 0, entry["cree"])

    def _lire(self):
        """The sessions stored on disk (none when the file is missing or unreadable)."""
        if self.fichier and self.fichier.is_file():
            try:
                stored = json.loads(self.fichier.read_text(encoding="utf-8"))
                return stored if isinstance(stored, dict) else {}
            except (OSError, ValueError):
                pass
        return {}

    def _ecrire(self):
        """Write the sessions to disk (atomic replace); nothing without a file."""
        if self.fichier:
            self.fichier.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.fichier.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.sessions, ensure_ascii=False, indent=1), encoding="utf-8")
            replace_retrying(tmp, self.fichier)

    @_one_at_a_time
    def nouveau_pin(self, write=False):
        """A new pairing PIN, shown on the machine itself (never sent over the network).

        The device it pairs reads only, unless `write` is true: a remote device never gets the write right by itself."""
        self.pin = f"{secrets.randbelow(1_000_000):06d}"
        self.pin_write = bool(write)
        self.pin_expire = self.horloge() + DURATION_PIN_S
        self.echecs = 0
        return self.pin

    @_one_at_a_time
    def appairer(self, pin, device=""):
        """A session token if the PIN is right, None otherwise.

        After ATTEMPTS_PIN failures the PIN is invalidated and no attempt is accepted for LOCK_OUT_S seconds."""
        now = self.horloge()
        if now < self.bloque_jusqua or not self.pin or now > (self.pin_expire or 0):
            return None
        if not equal(str(pin).strip(), self.pin):
            self.echecs += 1
            if self.echecs >= ATTEMPTS_PIN:
                self.pin, self.bloque_jusqua = None, now + LOCK_OUT_S
            return None
        token = secrets.token_urlsafe(32)
        self.sessions[_digest(token)] = {
            "nom": (device or "Appareil")[:60],
            "cree": now,
            "vu": now,
            "ecriture": self.pin_write,
        }
        # A PIN is good for one pairing only.
        self.pin, self.pin_write = None, False
        self._ecrire()
        return token

    @_one_at_a_time
    def valide(self, token):
        """True if `jeton` is a live session; an expired one is dropped."""
        if not token:
            return False
        entry = self.sessions.get(_digest(token))
        if not entry:
            return False
        now, key = self.horloge(), _digest(token)
        if now - self._last_use(entry) > DURATION_SESSION_S or now - entry["cree"] > SESSION_MAX_S:
            self.sessions.pop(key, None)
            self._written.pop(key, None)
            with suppress(OSError):  # a disk that refuses to be written never turns a request into an error
                self._ecrire()
            return False
        entry["vu"] = now
        if now - self._written.get(key, 0) > SEEN_EVERY_S:
            self._written[key] = now
            with suppress(OSError):
                self._ecrire()  # a restart does not forget that the device is in use
        return True

    @_one_at_a_time
    def replaced(self, token):
        """The browser that held `token` has just been paired again: its former session ends, it is one device."""
        if token and self.sessions.pop(_digest(token), None) is not None:
            self._ecrire()

    @_one_at_a_time
    def one_writes(self):
        """Is there a device, still paired, that may write?"""
        now = self.horloge()
        return any(
            entry.get("ecriture", True) is not False
            and now - self._last_use(entry) <= DURATION_SESSION_S
            and now - entry["cree"] <= SESSION_MAX_S
            for entry in self.sessions.values()
        )

    @_one_at_a_time
    def read_only(self, token):
        """True if `token` is the session of a device paired without the write right.

        A session stored before this right existed has no `ecriture` field: it keeps writing, as when it was paired."""
        entry = self.sessions.get(_digest(token)) if token else None
        return bool(entry) and entry.get("ecriture", True) is False

    @_one_at_a_time
    def set_write(self, identifiant, write):
        """Give or take back the write right of one device (by the first 10 characters of its id)."""
        found = [entry for key, entry in self.sessions.items() if identifiant and key.startswith(identifiant)]
        for entry in found:
            entry["ecriture"] = bool(write)
        if found:
            self._ecrire()
        return bool(found)

    @_one_at_a_time
    def liste(self):
        """The paired devices (id, name, creation and last-seen times, write right)."""
        return [
            {
                "id": key[:10],
                "nom": entry["nom"],
                "cree": entry["cree"],
                "vu": entry["vu"],
                "ecriture": entry.get("ecriture", True) is not False,
            }
            for key, entry in self.sessions.items()
        ]

    @_one_at_a_time
    def revoquer(self, identifiant=None):
        """Revoke one device (by the first 10 characters of its id), or all of them."""
        avant = len(self.sessions)
        self.sessions = (
            {} if identifiant is None else {k: v for k, v in self.sessions.items() if not k.startswith(identifiant)}
        )
        if len(self.sessions) != avant:
            self._ecrire()
        return avant - len(self.sessions)


def cookie_session(en_tetes_cookie):
    """The value of the session cookie in the Cookie header, or ''."""
    for morceau in (en_tetes_cookie or "").split(";"):
        cle, _, valeur = morceau.strip().partition("=")
        if cle == NAME_COOKIE:
            return valeur
    return ""


def set_cookie_header(token, https):
    """The Set-Cookie header value that stores the session token."""
    return "{}={}; Path=/; HttpOnly; SameSite=Strict; Max-Age={}{}".format(
        NAME_COOKIE, token, DURATION_SESSION_S, "; Secure" if https else ""
    )


def access_decision(sec, appareils, ip_client, en_tetes, jeton_local=None):
    """The access decision for a request: (allowed, identity or reason for the refusal).

    local   : any request reaching 127.0.0.1 (the server listens nowhere else); the page token protects against
              other web sites
    reseau  : session cookie obtained by PIN
    proxy   : identity sent by the trusted proxy, otherwise a session cookie
    """
    if sec.niveau == LOCAL:
        return True, "local"
    if sec.niveau == PROXY:
        name = identity_proxy(sec, ip_client, en_tetes)
        if name:
            return True, name
    if appareils.valide(cookie_session(en_tetes.get("Cookie"))):
        return True, "appareil"
    return False, "authentification requise"
