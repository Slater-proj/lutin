"""Who is calling and may they: this machine, the page token, the session, the configurator rights, the Host/Origin checks and the pairing of a browser.

Part of `lutin.server.Handler`; state and business functions stay in `core` (read as `_m.NAME` at every call).
"""

import os

from .. import access
from .. import api_v1 as _api_v1
from ..core_proxy import lazy_core as _m  # core imports this module back: see core_proxy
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

    def _token_is_valid(self):
        if self._via_relais:
            # Already checked by the node token (see _relais).
            return True
        given = self.headers.get("X-Token") or ""
        return any(_sec.equal(given, expected) for expected in (_m.TOKEN, _m.CONSOLE_TOKEN))

    def _is_authenticated(self):
        if self._via_relais:
            return True
        if self._local() and _sec.equal(self.headers.get("X-Token") or "", _m.CONSOLE_TOKEN):
            # The console of this machine (file reserved to the user).
            return True
        return _sec.access_decision(_m.SECURITY, _m.DEVICES, self.client_address[0], self.headers)[0]

    def _identity(self):
        """Who makes this request, for the log: "console", "local", the name given by the proxy, or "device"."""
        if self._via_relais:
            return "machine : " + self._via_relais
        if self._local() and _sec.equal(self.headers.get("X-Token") or "", _m.CONSOLE_TOKEN):
            return "console"
        return _sec.access_decision(_m.SECURITY, _m.DEVICES, self.client_address[0], self.headers)[1]

    def _read_only_device(self):
        """A device paired from elsewhere without the write right (SECURITY-017): it reads, it changes nothing.

        Never this machine's browser, the console, a proxy identity or a machine driving a conversation here."""
        if self._via_relais or self._on_this_machine():
            return False
        if self._local() and _sec.equal(self.headers.get("X-Token") or "", _m.CONSOLE_TOKEN):
            return False
        allowed, who = _sec.access_decision(_m.SECURITY, _m.DEVICES, self.client_address[0], self.headers)
        return bool(allowed and who == "appareil") and _m.DEVICES.read_only(
            _sec.cookie_session(self.headers.get("Cookie"))
        )

    def _on_this_machine(self):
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

    @staticmethod
    def _admin_everywhere():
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

    def _configurator(self):
        """May the configuration be changed from this page?

        Yes from the machine itself, or from any admitted device if the owner opened remote administration.
        """
        if self._via_relais:
            # A machine that drives a conversation never configures this one.
            return False
        if self._admin_everywhere():
            return self._is_authenticated()
        return self._strict_configurator()

    def _strict_configurator(self):
        """May what opens or modifies the machine be changed (work folders, access level, restore)?

        Only from this machine: at the "machine only" level, with the console token, or, at the "network" level, from
        the browser of this machine (never from a paired device). Behind a proxy, the `lutin` command only: the proxy
        is on the machine, it proves nothing.
        This is the original rule, without the remote opening (see _configurator): it alone can enable or remove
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
        return _m.SECURITY.niveau == _sec.RESEAU and self._on_this_machine()

    def _control(self, ecriture):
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
        elif self.path.split("?")[0].startswith("/v1/"):
            # The OpenAI-compatible endpoint: its shape, and the body read first (see lutin.server.openai_api).
            _api_v1.discard_body(self)
            self._openai_send(
                403,
                {"error": {"message": message, "type": "invalid_request_error", "param": None, "code": code}},
            )
        else:
            self._send(403, {"erreur": message})
        return False

    def _pair(self, data):
        if _m.SECURITY.niveau == _sec.LOCAL:
            return self._send(400, {"erreur": "Cet accès est réservé à cette machine : pas de code à saisir."})
        if not _m.PIN_LIMITER.autoriser(self.client_address[0]):
            return self._send(429, {"erreur": "Trop d'essais : attends une minute."})
        name = data.get("nom")
        token = _m.DEVICES.appairer(
            str(data.get("pin", "")),
            _sec.device_name(
                name if isinstance(name, str) else "", self.headers.get("User-Agent"), self._on_this_machine()
            ),
        )
        if not token:
            return self._send(
                403, {"erreur": "Code incorrect ou expiré. Demande-en un nouveau sur l'ordinateur (lutin pin)."}
            )
        return self._send(
            200,
            {"ok": True},
            en_tetes={"Set-Cookie": _sec.set_cookie_header(token, _m.SECURITY.url_publique.startswith("https://"))},
        )
