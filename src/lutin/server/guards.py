"""Who is calling and may they: this machine, the page token, the session, the configurator rights, the Host/Origin checks and the pairing of a browser.

Part of `lutin.server.Handler`; state and business functions stay in `core` (read as `_m.NAME` at every call).
"""

import os
from typing import ClassVar

from .. import access
from .. import api_v1 as _api_v1
from .. import core as _m
from .. import security as _sec


class GuardsMixin:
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
