import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest import mock

import context  # noqa: F401
from lutin import security as s
from lutin.security import Devices, RateLimiter, Security


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


LAN = Security(niveau=s.RESEAU)
PROXY = Security(niveau=s.PROXY, url_publique="https://lutin.exemple.fr", proxy_ips=["192.168.1.10", "10.0.0.0/24"])


class Listening(unittest.TestCase):
    def test_local_never_listens_anywhere_but_on_127(self):
        self.assertEqual(s.address_listening(Security(), "192.168.1.5"), "127.0.0.1")
        self.assertEqual(s.address_listening(Security(), ""), "127.0.0.1")

    def test_network_listens_on_the_network_address(self):
        self.assertEqual(s.address_listening(LAN, "192.168.1.5"), "192.168.1.5")

    def test_local_proxy_stays_on_127_remote_proxy_on_the_network(self):
        self.assertEqual(
            s.address_listening(Security(niveau=s.PROXY, proxy_ips=["127.0.0.1"]), "192.168.1.5"), "127.0.0.1"
        )
        self.assertEqual(s.address_listening(PROXY, "192.168.1.5"), "192.168.1.5")


class Validation(unittest.TestCase):
    def test_correct_configurations(self):
        self.assertEqual(Security().valider(), [])
        self.assertEqual(LAN.valider(), [])
        self.assertEqual(PROXY.valider(), [])

    def test_proxy_requires_https_url_and_proxy_address(self):
        self.assertTrue(Security(niveau=s.PROXY).valider())
        self.assertTrue(
            any(
                "https" in p
                for p in Security(niveau=s.PROXY, url_publique="http://x.fr", proxy_ips=["1.2.3.4"]).valider()
            )
        )
        self.assertTrue(
            any(
                "invalide" in p
                for p in Security(niveau=s.PROXY, url_publique="https://x.fr", proxy_ips=["pas-une-ip"]).valider()
            )
        )

    def test_unknown_level_or_port(self):
        self.assertTrue(Security(niveau="ouvert").valider())
        self.assertTrue(Security(port=70000).valider())


class HostAndOrigin(unittest.TestCase):
    def test_local_refuses_a_foreign_name_dns_rebinding(self):
        sec = Security()
        for ok in ("127.0.0.1:8777", "localhost:8777", "LOCALHOST", "[::1]:8777"):
            self.assertTrue(s.allowed_host(sec, ok), ok)
        for bad in ("evil.com", "evil.com:8777", "192.168.1.5:8777", "", None):
            self.assertFalse(s.allowed_host(sec, bad), bad)

    def test_network_accepts_private_addresses_not_public_ones(self):
        self.assertTrue(s.allowed_host(LAN, "192.168.1.5:8777", "192.168.1.5"))
        self.assertTrue(s.allowed_host(LAN, "10.0.0.7"))
        self.assertTrue(s.allowed_host(LAN, "monpc.local:8777"))
        self.assertFalse(s.allowed_host(LAN, "8.8.8.8:8777"))
        self.assertFalse(s.allowed_host(LAN, "evil.com"))

    def test_proxy_accepts_the_declared_public_address(self):
        self.assertTrue(s.allowed_host(PROXY, "lutin.exemple.fr"))
        self.assertFalse(s.allowed_host(PROXY, "autre.exemple.fr"))

    def test_origin(self):
        sec = Security()
        self.assertTrue(s.allowed_origin(sec, "", "127.0.0.1:8777"), "outil en ligne de commande : pas d'Origin")
        self.assertTrue(s.allowed_origin(sec, "http://127.0.0.1:8777", "127.0.0.1:8777"))
        self.assertFalse(s.allowed_origin(sec, "http://evil.com", "127.0.0.1:8777"))
        self.assertFalse(s.allowed_origin(sec, "null", "127.0.0.1:8777"))
        self.assertFalse(
            s.allowed_origin(sec, "http://localhost:8777", "127.0.0.1:8777"), "autre nom que celui de la requête"
        )


class Proxy(unittest.TestCase):
    def test_identity_accepted_only_from_the_proxy(self):
        headers = {"Remote-User": "alice"}
        self.assertEqual(s.identity_proxy(PROXY, "192.168.1.10", headers), "alice")
        self.assertEqual(s.identity_proxy(PROXY, "10.0.0.42", headers), "alice", "réseau déclaré")
        self.assertIsNone(s.identity_proxy(PROXY, "192.168.1.99", headers), "en-tête falsifié par un autre appareil")
        self.assertIsNone(s.identity_proxy(PROXY, "8.8.8.8", headers))
        self.assertIsNone(s.identity_proxy(PROXY, "pas-une-ip", headers))
        self.assertIsNone(
            s.identity_proxy(LAN, "192.168.1.10", headers), "hors niveau proxy l'en-tête n'a aucune valeur"
        )
        self.assertIsNone(s.identity_proxy(PROXY, "192.168.1.10", {}))

    def test_proxy_access_without_identity_asks_for_authentication(self):
        ok, raison = s.access_decision(PROXY, Devices(), "192.168.1.99", {"Remote-User": "admin"})
        self.assertFalse(ok)
        self.assertIn("authentification", raison)


class ProxyAdmins(unittest.TestCase):
    def test_only_a_declared_admin_identified_by_the_configured_trusted_proxy(self):
        import os

        real = os.environ.get("LUTIN_ADMINS")
        try:
            os.environ.pop("LUTIN_ADMINS", None)
            self.assertFalse(
                s.is_admin_proxy(PROXY, "192.168.1.10", {"Remote-User": "alice"}),
                "personne n'est administrateur par défaut",
            )
            os.environ["LUTIN_ADMINS"] = "Alice, bob;carol"
            self.assertEqual(s.admins(), {"alice", "bob", "carol"})
            self.assertTrue(s.is_admin_proxy(PROXY, "192.168.1.10", {"Remote-User": "ALICE"}), "à la casse près")
            self.assertFalse(s.is_admin_proxy(PROXY, "192.168.1.10", {"Remote-User": "intrus"}))
            self.assertFalse(s.is_admin_proxy(PROXY, "192.168.1.10", {}), "sans identité")
            self.assertFalse(
                s.is_admin_proxy(PROXY, "203.0.113.5", {"Remote-User": "alice"}),
                "l'en-tête n'est cru que du proxy déclaré : n'importe qui peut l'écrire",
            )
            self.assertFalse(
                s.is_admin_proxy(LAN, "192.168.1.10", {"Remote-User": "alice"}), "seulement au niveau proxy"
            )
        finally:
            if real is None:
                os.environ.pop("LUTIN_ADMINS", None)
            else:
                os.environ["LUTIN_ADMINS"] = real


class Secrets(unittest.TestCase):
    def test_a_non_ascii_character_does_not_crash_the_comparisons(self):
        self.assertTrue(s.equal("abc", "abc"))
        self.assertFalse(s.equal("abc", "abd"))
        self.assertFalse(s.equal("é", "e"))
        self.assertTrue(s.equal("é", "é"))
        self.assertFalse(s.equal(None, "x"))
        a = Devices(Path(tempfile.mkdtemp()) / "appareils.json")
        a.nouveau_pin()
        self.assertIsNone(a.appairer("é\u202e12", "Test"), "un code non ASCII est simplement un mauvais code")


class Pairing(unittest.TestCase):
    def setUp(self):
        self.h = Clock()

    def test_a_good_pin_gives_a_session_and_is_used_once(self):
        a = Devices(clock=self.h)
        pin = a.nouveau_pin()
        self.assertRegex(pin, r"^\d{6}$")
        token = a.appairer(pin, "Téléphone")
        self.assertTrue(token and a.valide(token))
        self.assertIsNone(a.appairer(pin), "PIN déjà utilisé")
        self.assertFalse(a.valide("n-importe-quoi"))
        self.assertFalse(a.valide(""))

    def test_pin_expires(self):
        a = Devices(clock=self.h)
        pin = a.nouveau_pin()
        self.h.t += s.DURATION_PIN_S + 1
        self.assertIsNone(a.appairer(pin))

    def test_five_failures_block_even_the_good_pin(self):
        a = Devices(clock=self.h)
        pin = a.nouveau_pin()
        for _ in range(s.ATTEMPTS_PIN):
            self.assertIsNone(a.appairer("000000" if pin != "000000" else "111111"))
        self.assertIsNone(a.appairer(pin), "le PIN est invalidé après trop d'échecs")
        a.nouveau_pin()
        self.assertIsNone(a.appairer(a.pin), "bloqué pendant la durée de blocage")
        self.h.t += s.LOCK_OUT_S + 1
        pin2 = a.nouveau_pin()
        self.assertIsNotNone(a.appairer(pin2))

    def test_session_expires_and_revocation(self):
        a = Devices(clock=self.h)
        j1 = a.appairer(a.nouveau_pin(), "A")
        j2 = a.appairer(a.nouveau_pin(), "B")
        self.assertEqual(len(a.liste()), 2)
        self.assertEqual(a.revoquer(a.liste()[0]["id"]), 1)
        self.assertEqual(sum(a.valide(j) for j in (j1, j2)), 1)
        self.assertEqual(a.revoquer(), 1)
        self.h.t += 1
        j3 = a.appairer(a.nouveau_pin())
        self.h.t += s.DURATION_SESSION_S + 1
        self.assertFalse(a.valide(j3))

    def test_a_disk_that_refuses_to_be_written_does_not_cut_a_device(self):
        with tempfile.TemporaryDirectory() as folder:
            a = Devices(Path(folder) / "appareils.json", clock=self.h)
            token = a.appairer(a.nouveau_pin())
            self.h.t += s.SEEN_EVERY_S + 1
            with mock.patch.object(s, "replace_retrying", side_effect=PermissionError(5, "held")) as written:
                self.assertTrue(a.valide(token))
            written.assert_called_once()

    def test_a_page_that_asks_ten_things_at_once_while_a_device_leaves(self):
        with tempfile.TemporaryDirectory() as folder:
            a = Devices(Path(folder) / "appareils.json")
            kept = a.appairer(a.nouveau_pin())
            others = [a.appairer(a.nouveau_pin()) for _ in range(20)]
            with ThreadPoolExecutor(10) as pool:
                seen = [pool.submit(a.valide, kept) for _ in range(200)]
                gone = [pool.submit(a.replaced, token) for token in others]
                self.assertTrue(all(answer.result() for answer in seen))
                self.assertEqual([left.result() for left in gone], [None] * 20)
            self.assertEqual(len(Devices(Path(folder) / "appareils.json").liste()), 1)

    def test_a_device_in_use_stays_paired_and_one_forgotten_does_not(self):
        """Paired 30 days ago and used every day: it must not be cut in the middle of its work."""
        with tempfile.TemporaryDirectory() as t:
            f = Path(t) / "appareils.json"
            a = Devices(f, clock=self.h)
            used = a.appairer(a.nouveau_pin(write=True), "Used")
            forgotten = a.appairer(a.nouveau_pin(), "Forgotten")
            for _day in range(45):
                self.h.t += 24 * 3600 + 1
                self.assertTrue(a.valide(used))
            self.assertFalse(a.valide(forgotten))
            self.assertTrue(a.one_writes())
            again = Devices(f, clock=self.h)  # a restart does not forget the last use
            self.assertTrue(again.valide(used))
            self.assertFalse(again.read_only(used))
            for _day in range(330):  # used or not, a year at most
                self.h.t += 24 * 3600
                again.valide(used)
            self.assertFalse(again.valide(used))
            self.assertFalse(again.one_writes())

    def test_a_browser_paired_again_is_one_device(self):
        a = Devices(clock=self.h)
        first = a.appairer(a.nouveau_pin(), "PC")
        second = a.appairer(a.nouveau_pin(write=True), "PC")
        a.replaced(first)
        a.replaced("unknown")
        self.assertEqual([d["ecriture"] for d in a.liste()], [True])
        self.assertTrue(a.valide(second))
        self.assertFalse(a.valide(first))

    def test_the_file_does_not_contain_the_tokens(self):
        with tempfile.TemporaryDirectory() as t:
            f = Path(t) / "appareils.json"
            a = Devices(f, clock=self.h)
            token = a.appairer(a.nouveau_pin(), "Tablette")
            self.assertNotIn(token, f.read_text(encoding="utf-8"))
            self.assertTrue(Devices(f, clock=self.h).valide(token), "la session survit à un redémarrage")
            f.write_text("{pas du json", encoding="utf-8")
            self.assertEqual(Devices(f).sessions, {}, "fichier abîmé : on repart de zéro, sans planter")

    def test_network_access_by_cookie(self):
        a = Devices(clock=self.h)
        token = a.appairer(a.nouveau_pin())
        self.assertEqual(
            s.access_decision(LAN, a, "192.168.1.7", {"Cookie": f"{s.NAME_COOKIE}={token}; autre=1"}),
            (True, "appareil"),
        )
        self.assertFalse(s.access_decision(LAN, a, "192.168.1.7", {"Cookie": s.NAME_COOKIE + "=faux"})[0])
        self.assertFalse(s.access_decision(LAN, a, "192.168.1.7", {})[0])
        self.assertTrue(s.access_decision(Security(), a, "127.0.0.1", {})[0])

    def test_cookie_secure_only_on_https(self):
        self.assertIn("Secure", s.set_cookie_header("x", True))
        self.assertNotIn("Secure", s.set_cookie_header("x", False))
        for expected in ("HttpOnly", "SameSite=Strict"):
            self.assertIn(expected, s.set_cookie_header("x", False))


class Rate(unittest.TestCase):
    def test_sliding_window(self):
        h = Clock()
        limiter = RateLimiter(3, 60, h)
        self.assertEqual([limiter.autoriser("ip") for _ in range(4)], [True, True, True, False])
        self.assertTrue(limiter.autoriser("autre"), "par adresse")
        h.t += 61
        self.assertTrue(limiter.autoriser("ip"))


if __name__ == "__main__":
    unittest.main()
