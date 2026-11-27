"""At the « network » level, the server is reachable ALSO from its own machine (127.0.0.1): otherwise neither the notification-area icon, nor `lutin pin`, nor `lutin chat` finds it."""

import http.client
import os
import socket
import tempfile
import unittest
from pathlib import Path

import context  # noqa: F401

_TEMP = Path(tempfile.mkdtemp(prefix="lutin-ecoute-"))
for cle, valeur in {
    "LUTIN_RACINE": str(_TEMP / "projet"),
    "LUTIN_DONNEES": str(_TEMP / "donnees"),
    "LUTIN_MEMOIRE": str(_TEMP / "memoire"),
    "LUTIN_SANS_DEMARRAGE": "1",
    "LUTIN_SANS_GARDE": "1",
    "OLLAMA_URL": "http://127.0.0.1:9",
}.items():
    os.environ.setdefault(cle, valeur)
for d in ("projet", "donnees", "memoire"):
    (_TEMP / d).mkdir(exist_ok=True)

from lutin import core as A  # noqa: E402


def port_libre():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class EcouteLocale(unittest.TestCase):
    def setUp(self):
        self.avant = (A.PORT, A.IP_LAN)
        A.PORT = port_libre()

    def tearDown(self):
        A.PORT, A.IP_LAN = self.avant

    def test_a_network_address_also_opens_127_0_0_1(self):
        # 127.0.0.2 plays « the local network address »: an address of the machine that is not 127.0.0.1
        local = A.also_listen_locally("127.0.0.2")
        self.assertIsNotNone(local)
        self.addCleanup(lambda: (local.shutdown(), local.server_close()))
        c = http.client.HTTPConnection("127.0.0.1", A.PORT, timeout=5)
        c.request("GET", "/", headers={"Host": "127.0.0.1:%d" % A.PORT})
        self.assertEqual(c.getresponse().status, 200, "joignable en local")
        c.close()

    def test_nothing_to_add_when_already_local_or_everywhere(self):
        for hote in ("127.0.0.1", "localhost", "::1", "0.0.0.0", ""):
            self.assertIsNone(A.also_listen_locally(hote), hote)

    def test_port_already_taken_main_server_goes_on(self):
        with socket.socket() as occupe:
            occupe.bind(("127.0.0.1", A.PORT))
            occupe.listen(1)
            self.assertIsNone(
                A.also_listen_locally("127.0.0.2"), "pas d'exception : le serveur principal ne doit pas tomber pour ça"
            )


class CetteMachine(unittest.TestCase):
    """A browser on this machine that opens http://192.168.x.y:8777 arrives with the machine's network address as origin: it is this machine."""

    def handler(self, ip_client, host="127.0.0.1:8777", **entetes):
        h = A.Handler.__new__(A.Handler)
        h.client_address = (ip_client, 50000)
        h.headers = dict({"Host": host}, **entetes)
        return h

    def setUp(self):
        self.avant = A.IP_LAN
        A.IP_LAN = "192.168.1.131"

    def tearDown(self):
        A.IP_LAN = self.avant

    def test_loopback_and_machine_network_address_are_local(self):
        self.assertTrue(self.handler("127.0.0.1")._local())
        self.assertTrue(self.handler("192.168.1.131")._local())

    def test_another_machine_is_not(self):
        self.assertFalse(self.handler("192.168.1.50")._local())

    def test_without_known_network_address_only_loopback_counts(self):
        A.IP_LAN = ""
        self.assertFalse(self.handler("192.168.1.131")._local())

    def test_on_this_machine_with_network_address_as_host_name(self):
        self.assertTrue(self.handler("192.168.1.131", host="192.168.1.131:8777")._sur_cette_machine())
        self.assertFalse(
            self.handler("192.168.1.50", host="192.168.1.131:8777")._sur_cette_machine(),
            "un autre appareil du réseau n'est jamais « cette machine »",
        )

    def test_behind_a_relay_is_no_longer_this_machine(self):
        self.assertFalse(
            self.handler(
                "192.168.1.131", host="192.168.1.131:8777", **{"X-Forwarded-For": "8.8.8.8"}
            )._sur_cette_machine()
        )


if __name__ == "__main__":
    unittest.main()
