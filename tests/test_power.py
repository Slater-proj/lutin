"""Power (D8): wake-up packet, states "wake sent -> reachable -> operational", shutdown allowed, cancellable and logged,
automatic start."""

import os
import socket
import tempfile
import threading
import time
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

import context  # noqa: F401

_TEMP = Path(tempfile.mkdtemp(prefix="lutin-alim-"))
for key, value in {
    "LUTIN_RACINE": str(_TEMP / "projet"),
    "LUTIN_DONNEES": str(_TEMP / "donnees"),
    "LUTIN_MEMOIRE": str(_TEMP / "memoire"),
    "LUTIN_SANS_DEMARRAGE": "1",
    "LUTIN_SANS_GARDE": "1",
}.items():
    os.environ.setdefault(key, value)
for d in ("projet", "donnees", "memoire"):
    (_TEMP / d).mkdir(exist_ok=True)

from lutin import core as _m  # noqa: E402,F401  (before the others: otherwise a circular import)
from lutin import power, machines  # noqa: E402

import test_machines as tm  # noqa: E402


class Wake(unittest.TestCase):
    def test_the_magic_packet(self):
        p = power.magic_packet("00:1A:2b:3C:4d:5E")
        self.assertEqual(len(p), 102)
        self.assertEqual(p[:6], b"\xff" * 6)
        self.assertEqual(p[6:12], bytes.fromhex("001A2b3C4d5E"))
        self.assertEqual(p[6:12] * 16, p[6:])

    def test_invalid_mac_address(self):
        for bad in ("", "zz:zz", "00:1A:2B:3C:4D", "00-1A-2B-3C-4D-5E-6F"):
            with self.assertRaises(ValueError):
                power.magic_packet(bad)
        power.magic_packet("00-1A-2B-3C-4D-5E")

    def test_broadcast_of_the_machine_network(self):
        self.assertEqual(power.broadcasts("192.168.1.20"), ["255.255.255.255", "192.168.1.255"])
        self.assertEqual(power.broadcasts("poste.local"), ["255.255.255.255"])

    def test_udp_sending_to_both_ports(self):
        sent = []

        class FakeSocket:
            def __init__(self, *a):
                pass

            def setsockopt(self, *a):
                pass

            def sendto(self, data, target):
                sent.append((len(data), target))

            def close(self):
                pass

        r = power.send_wake("00:1A:2B:3C:4D:5E", "192.168.1.20", socket_factory=FakeSocket, locales=[])
        self.assertEqual(len(r), 4)
        self.assertIn((102, ("192.168.1.255", 9)), sent)
        self.assertIn((102, ("255.255.255.255", 7)), sent)

    def test_the_packet_leaves_by_each_network_card(self):
        bound, sent = [], []

        class FakeSocket:
            def __init__(self, *a):
                self.source = ""

            def setsockopt(self, *a):
                pass

            def bind(self, address):
                self.source = address[0]
                bound.append(address[0])

            def sendto(self, data, target):
                sent.append((self.source, target))

            def close(self):
                pass

        power.send_wake(
            "00:1A:2B:3C:4D:5E", "192.168.1.20", socket_factory=FakeSocket, locales=["10.8.0.2", "192.168.1.59"]
        )
        self.assertEqual(bound, ["10.8.0.2", "192.168.1.59"])
        self.assertIn(("10.8.0.2", ("10.8.0.255", 9)), sent)
        self.assertIn(("192.168.1.59", ("192.168.1.255", 7)), sent)

    def test_a_real_packet_arrives_over_udp(self):
        receiver = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        receiver.bind(("127.0.0.1", 0))
        receiver.settimeout(3)
        port = receiver.getsockname()[1]
        orig = power.broadcasts
        with mock.patch.object(power, "broadcasts", lambda a="": ["127.0.0.1"]):
            power.send_wake("00:1A:2B:3C:4D:5E", ports=(port,))
        data, _ = receiver.recvfrom(200)
        receiver.close()
        self.assertEqual(data, power.magic_packet("00:1A:2B:3C:4D:5E"))
        self.assertTrue(orig)

    def test_the_reasons_come_after_three_minutes(self):
        self.assertEqual(power.failure_reason(30), "")
        self.assertIn("BIOS", power.failure_reason(power.REASONS_THRESHOLD_S + 1))
        self.assertIn("démarrage rapide", power.failure_reason(400))


class Shutdown(unittest.TestCase):
    def tearDown(self):
        power.cancel_shutdown()

    def test_shutdown_after_the_delay_and_logged(self):
        calls, journal = [], []
        power.schedule_shutdown(
            "Petit PC",
            launcher=lambda cmd, **k: calls.append(cmd),
            timeout=0.05,
            systeme_actuel="linux",
            journaliser=journal.append,
        )
        time.sleep(0.4)
        self.assertEqual(calls, [["systemctl", "poweroff"]])
        self.assertTrue(any("demandée par Petit PC" in j for j in journal))
        self.assertTrue(any("extinction lancée" in j for j in journal))

    def test_cancel_before_the_delay(self):
        calls, journal = [], []
        power.schedule_shutdown(
            "Petit PC",
            launcher=lambda cmd, **k: calls.append(cmd),
            timeout=0.5,
            systeme_actuel="windows",
            journaliser=journal.append,
        )
        self.assertIsNotNone(power.pending_shutdown())
        self.assertTrue(power.cancel_shutdown(journal.append))
        time.sleep(0.8)
        self.assertEqual(calls, [], "rien n'a été lancé")
        self.assertIsNone(power.pending_shutdown())
        self.assertFalse(power.cancel_shutdown())

    def test_a_new_request_replaces_the_previous_one(self):
        calls = []
        for _ in range(2):
            power.schedule_shutdown(
                "X", launcher=lambda cmd, **k: calls.append(cmd), timeout=0.1, systeme_actuel="linux"
            )
        time.sleep(0.5)
        self.assertEqual(len(calls), 1)


class AutoStart(unittest.TestCase):
    class Runner:
        def __init__(self, code=0):
            self.calls, self.code = [], code

        def __call__(self, cmd, **k):
            self.calls.append(cmd)

            class R:
                returncode, stdout, stderr = self.code, b"", b""

            return R()

    def test_linux_writes_a_user_unit(self):
        home = Path(tempfile.mkdtemp(prefix="lutin-alim-home-"))
        runner = self.Runner()
        e = power.install_startup(runner, "linux", home, commande=["/usr/bin/python3", "-m", "lutin", "serve"])
        unit = (home / ".config" / "systemd" / "user" / "lutin.service").read_text(encoding="utf-8")
        self.assertIn("ExecStart=/usr/bin/python3 -m lutin serve", unit)
        self.assertIn("WantedBy=default.target", unit)
        self.assertTrue(e["installe"])
        self.assertIn(["systemctl", "--user", "enable", "lutin.service"], runner.calls)
        e = power.remove_startup(runner, "linux", home)
        self.assertFalse(e["installe"])

    class Registry:
        """The user's "Run" key: no administrator rights, unlike a scheduled task run at logon."""

        def __init__(self, deny=False):
            self.values, self.deny = {}, deny

        def lire(self, nom):
            return self.values.get(nom, "")

        def ecrire(self, nom, valeur):
            if self.deny:
                raise PermissionError(5, "Accès refusé")
            self.values[nom] = valeur

        def supprimer(self, nom):
            self.values.pop(nom, None)

    def test_windows_registers_at_logon_without_a_scheduled_task(self):
        runner, registry = self.Runner(code=1), self.Registry()
        e = power.install_startup(
            runner, "windows", commande=["C:\\Python\\python.exe", "-m", "lutin", "serve"], registre=registry
        )
        self.assertIn("-m lutin serve", registry.values["Lutin"])
        self.assertTrue(e["installe"])
        self.assertFalse(
            any(c[:2] == ["schtasks", "/Create"] for c in runner.calls),
            "une tâche planifiée à l'ouverture de session demande les droits d'administrateur : Windows la refuse",
        )

    def test_windows_starts_with_the_icon_near_the_clock_without_opening_the_browser(self):
        """At session start, it is "zone" that runs (server + icon): "serve" alone ran with no icon."""
        registry = self.Registry()
        power.install_startup(self.Runner(code=1), "windows", registre=registry)
        self.assertIn("-m lutin zone --no-browser", registry.values["Lutin"])

    def test_windows_refusal_says_why(self):
        with self.assertRaises(ValueError):
            power.install_startup(self.Runner(code=1), "windows", commande=["x"], registre=self.Registry(deny=True))

    def test_the_limits_are_stated(self):
        self.assertIn("auto-connexion", power.limits("windows"))
        self.assertIn("enable-linger", power.limits("linux"))

    def test_unsupported_mac(self):
        self.assertFalse(power.startup_state(self.Runner(), "macos")["possible"])
        with self.assertRaises(ValueError):
            power.install_startup(self.Runner(), "macos")


class TwoServers(tm.Base):
    """The main machine wakes the other, sees "wake sent" then the machine answers; it shuts it down if it allowed it."""

    def test_wake_sent_then_reachable_then_operational(self):
        m = self.pair()
        machines.set_mac(m["id"], "00:1A:2B:3C:4D:5E")
        sent = []
        self.server.shutdown()
        self.server.server_close()
        self.server.server_close()
        machines.PROBES.clear()
        machines.wake(m["id"], envoyer=lambda mac, hote: sent.append((mac, hote)))
        self.assertEqual(sent, [("00:1A:2B:3C:4D:5E", "127.0.0.1")])
        mm = machines.find(m["id"])
        r = machines.probe(mm, "m1", force=True)
        self.assertEqual(r["etat"], "reveil_envoye")
        self.assertIn("Réveil envoyé", r["detail"])
        # the machine starts: its Lutin answers again
        self.server = ThreadingHTTPServer(
            ("127.0.0.1", self.port), __import__("lutin.server", fromlist=["Handler"]).Handler
        )
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.assertEqual(machines.probe(mm, "m1", force=True)["etat"], "operationnel")
        self.assertIn(
            m["id"],
            machines.WAKING,
            "elle vient de répondre : le réveil n'est fini que quand elle répond sans interruption",
        )
        machines.ANSWERED[m["id"]] -= machines.STABLE_ANSWER_S + 1
        self.assertEqual(machines.probe(mm, "m1", force=True)["etat"], "operationnel")
        self.assertNotIn(m["id"], machines.WAKING, "le réveil est terminé")

    def test_after_ten_minutes_the_wake_is_no_longer_announced(self):
        m = self.pair()
        self.server.shutdown()
        self.server.server_close()
        self.server.server_close()
        machines.WAKING[m["id"]] = time.monotonic() - power.WAKE_WAIT_S - 5
        machines.PROBES.clear()
        self.assertEqual(machines.probe(machines.find(m["id"]), "m1", force=True)["etat"], "injoignable")

    def test_waking_without_a_mac_address_says_what_to_do(self):
        m = self.pair()
        machines.set_mac(m["id"], "")  # the address received from the node was erased by hand
        with self.assertRaises(ValueError) as e:
            machines.wake(m["id"])
        self.assertIn("adresse MAC", str(e.exception))

    def test_shutdown_is_refused_until_the_owner_allowed_it(self):
        m = self.pair()
        with self.assertRaises(ValueError) as e:
            machines.shut_down(m["id"])
        self.assertIn("Autoriser les machines appairées", str(e.exception))

    def test_shutdown_allowed_then_cancelled_and_logged(self):
        m = self.pair()
        machines.node_allow_shutdown(True)
        calls = []
        with (
            mock.patch.object(power, "SHUTDOWN_COMMANDS", {"linux": ["echo"], "windows": ["echo"], "macos": ["echo"]}),
            mock.patch.object(power.subprocess, "run", lambda cmd, **k: calls.append(cmd)),
        ):
            reply = machines.shut_down(m["id"])
            self.assertEqual(reply["dans_s"], power.SHUTDOWN_DELAY_S)
            self.assertIsNotNone(machines.node_view()["extinction_en_attente"])
            reply = machines.shut_down(m["id"], annuler=True)
            self.assertTrue(reply["annulee"])
        self.assertEqual(calls, [])
        journal = " ".join(machines.read_log())
        self.assertIn("extinction demandée", journal)
        self.assertIn("extinction annulée", journal)

    def test_without_a_valid_token_no_shutdown(self):
        self.pair()
        machines.node_allow_shutdown(True)
        status, _ = self.http("POST", "/api/noeud/eteindre", {"annuler": False})
        self.assertEqual(status, 401)
        self.assertIsNone(machines.node_view()["extinction_en_attente"])

    def tearDown(self):
        power.cancel_shutdown()


if __name__ == "__main__":
    unittest.main()
