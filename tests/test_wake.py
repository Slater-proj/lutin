"""Waking a machine (Wake-on-LAN), end to end and without network: "is the machine on?" independently of Lutin and its firewall,
the five-step sequence, the five-minute limit after which a wake that did not succeed goes back to "not started" with its reason,
and the sync that never stays stuck."""

import io
import json
import os
import tempfile
import time
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

import context  # noqa: F401

_TEMP = Path(tempfile.mkdtemp(prefix="lutin-reveil-"))
for key, value in {
    "LUTIN_RACINE": str(_TEMP / "projet"),
    "LUTIN_DONNEES": str(_TEMP / "donnees"),
    "LUTIN_MEMOIRE": str(_TEMP / "memoire"),
    "LUTIN_SANS_DEMARRAGE": "1",
}.items():
    os.environ.setdefault(key, value)
(_TEMP / "projet").mkdir(exist_ok=True)

from lutin import core as _m  # noqa: E402,F401  (before the others: otherwise a circular import)
from lutin import power, machines  # noqa: E402

MAC = "00:1A:2B:3C:4D:5E"


class Neighbours(unittest.TestCase):
    def test_the_neighbour_table_is_read_on_windows_and_linux(self):
        cases = [
            ("Reachable 00-1A-2B-3C-4D-5E", MAC, True),
            ("Reachable AA-BB-CC-DD-EE-FF", MAC, False),
            ("Reachable 00-1A-2B-3C-4D-5E", "", True),
            ("Unreachable 00-00-00-00-00-00", MAC, False),
            ("Incomplete", MAC, False),
            ("Stale 00-1A-2B-3C-4D-5E", MAC, None),
            ("", MAC, None),
            ("192.168.1.59 dev eth0 lladdr 00:1a:2b:3c:4d:5e REACHABLE", MAC, True),
            ("192.168.1.59 dev eth0 lladdr aa:bb:cc:dd:ee:ff REACHABLE", MAC, False),
            ("192.168.1.59 dev eth0 FAILED", MAC, False),
            ("192.168.1.59 dev eth0 lladdr 00:1a:2b:3c:4d:5e STALE", MAC, None),
            ("192.168.1.59 dev eth0 lladdr 00:1a:2b:3c:4d:5e DELAY", MAC, None),
        ]
        for text, mac, expected in cases:
            self.assertEqual(power.parse_neighbor(text, mac), expected, (text, mac))

    def test_a_missing_command_gives_no_verdict(self):
        def absent(*a, **k):
            raise FileNotFoundError("ip")

        self.assertIsNone(power.neighbor("192.168.1.59", MAC, lancer=absent))


class MachineUp(unittest.TestCase):
    def verdict(self, tcp=False, ping=False, table=None, **plus):
        return power.host_is_up(
            "192.168.1.59",
            MAC,
            8765,
            delai=0.2,
            tcp=lambda h, p, d: tcp(p) if callable(tcp) else tcp,
            ping=lambda h, d: ping,
            table=lambda h, m: table,
            **plus,
        )

    def test_the_neighbour_table_decides_when_it_knows(self):
        self.assertTrue(
            self.verdict(tcp=False, ping=False, table=True), "ARP confirme : allumée même si le pare-feu jette tout"
        )
        self.assertFalse(
            self.verdict(tcp=True, ping=True, table=False),
            "une autre machine a cette adresse (ou la résolution échoue) : pas la bonne",
        )

    def test_without_table_an_accepted_or_refused_connection_or_a_ping_prove_it_is_there(self):
        self.assertTrue(self.verdict(tcp=lambda p: p == 445))
        self.assertTrue(self.verdict(tcp=lambda p: p == 8765), "le port de Lutin est essayé aussi")
        self.assertTrue(self.verdict(tcp=False, ping=True))
        self.assertFalse(self.verdict(tcp=False, ping=False), "rien ne revient : éteinte")

    def test_a_refused_port_counts_as_an_answer_and_silence_does_not(self):
        with mock.patch.object(power.socket, "create_connection", side_effect=ConnectionRefusedError()):
            self.assertTrue(power._tcp("192.168.1.59", 445, 0.2))
        with mock.patch.object(power.socket, "create_connection", side_effect=TimeoutError()):
            self.assertFalse(power._tcp("192.168.1.59", 445, 0.2))
        with mock.patch.object(power.socket, "create_connection", side_effect=OSError(10065, "hôte inaccessible")):
            self.assertFalse(power._tcp("192.168.1.59", 445, 0.2))
        with mock.patch.object(power.socket, "create_connection", side_effect=OSError(10061, "refusé")):
            self.assertTrue(power._tcp("192.168.1.59", 445, 0.2))

    def test_windows_ping_requires_a_real_answer(self):
        def make_run(output, code):
            return lambda *a, **k: mock.Mock(returncode=code, stdout=output)

        with mock.patch.object(power.os, "name", "nt"):
            self.assertFalse(
                power._ping(
                    "192.168.1.59",
                    0.2,
                    make_run("Réponse de 192.168.1.20 : Impossible de joindre l'hôte de destination.", 0),
                ),
                "Windows rend 0 pour « inaccessible »",
            )
            self.assertTrue(
                power._ping("192.168.1.59", 0.2, make_run("Réponse de 192.168.1.59 : octets=32 temps<1ms TTL=128", 0))
            )


IDENT = "ab12cd34" * 4


def machine(ident=IDENT, mac=MAC):
    return {
        "id": ident,
        "nom": "PC du salon",
        "adresse": "http://192.0.2.7:8765",
        "jeton": "x" * 20,
        "mac": mac,
        "ajoutee": "2026-11-10 10:00",
    }


def unreachable(*a, **k):
    raise urllib.error.URLError(
        TimeoutError("timed out")
    )  # ce que renvoie un pare-feu Windows qui jette les connexions


def answers(actif=True):
    class R(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    return lambda req, timeout=None: R(
        json.dumps(
            {"id": IDENT, "actif": actif, "modeles": ["m1"], "moteur_nom": "Ollama", "droits": {}, "agir": {}}
        ).encode()
    )


class Sequence(unittest.TestCase):
    def setUp(self):
        for d in (
            machines.WAKING,
            machines.WAKE_FAILED,
            machines.POWERED_ON,
            machines.ON_SINCE,
            machines.ANSWERED,
            machines.HAS_ANSWERED,
            machines.PROBES,
            machines.SYNC,
            machines.LAST_STATE,
        ):
            d.clear()
        self.m = machine()
        machines._write_registry([self.m])
        machines._WAKES_RESUMED["fait"] = True  # pas de reprise depuis le disque, sauf dans le test qui la vérifie
        self.addCleanup(lambda: setattr(machines.waking, "HOST_ON", None))

    def probe_now(self, ouvrir=unreachable):
        machines.PROBES.clear()
        return machines.probe(self.m, "", ouvrir=ouvrir, force=True)

    def wake_ago(self, secondes):
        machines.WAKING[self.m["id"]] = time.monotonic() - secondes

    def test_firewall_dropping_everything_and_system_on_reaches_step_2(self):
        """Le défaut d'origine : seule une connexion « refusée » prouvait que la machine était allumée ; un pare-feu Windows ne refuse pas, il se tait, donc on restait bloqué sur l'étape 1."""
        self.wake_ago(40)
        machines.waking.HOST_ON = lambda hote, mac, port: False
        r = self.probe_now()
        self.assertEqual((r["etat"], r["etape"]), ("reveil_envoye", "reveil"))
        self.assertIn("Réveil envoyé il y a 40", r["detail"])
        machines.waking.HOST_ON = lambda hote, mac, port: True
        machines.POWERED_ON.clear()
        r = self.probe_now()
        self.assertEqual((r["etat"], r["etape"]), ("reveil_envoye", "allumee"))
        self.assertIn("La machine est allumée", r["detail"])
        self.assertIn("Lutin n'y répond pas encore", r["detail"])

    def test_the_machine_is_tested_with_its_address_mac_and_lutin_port_without_excess(self):
        self.wake_ago(10)
        calls = []
        machines.waking.HOST_ON = lambda hote, mac, port: (calls.append((hote, mac, port)), True)[1]
        self.probe_now()
        self.probe_now()  # two probes in a row: the check, which costs more, is not redone each time
        self.assertEqual(calls, [("192.0.2.7", MAC, 8765)])

    def test_outside_a_wake_the_machine_is_not_tested(self):
        machines.waking.HOST_ON = lambda *a: self.fail("pas de réveil en cours : rien à vérifier")
        r = self.probe_now()
        self.assertEqual((r["etat"], r["etape"]), ("injoignable", "eteinte"))

    def test_after_five_minutes_the_wake_goes_back_to_not_started_with_the_reason(self):
        self.assertEqual(power.WAKE_WAIT_S, 300)
        machines.waking.HOST_ON = lambda hote, mac, port: False
        self.wake_ago(power.WAKE_WAIT_S - 5)
        self.assertEqual(self.probe_now()["etat"], "reveil_envoye", "pas encore")
        self.wake_ago(power.WAKE_WAIT_S + 5)
        r = self.probe_now()
        self.assertEqual((r["etat"], r["etape"], r.get("reveil_echec")), ("injoignable", "eteinte", True))
        self.assertIn("Réveil non abouti", r["detail"])
        self.assertIn("5 minutes", r["detail"])
        self.assertIn("adresse IP", r["detail"], "une machine allumée sous une autre adresse est une cause fréquente")
        self.assertIn("Wake-on-LAN", r["detail"])
        self.assertNotIn(self.m["id"], machines.WAKING, "plus de réveil en cours")
        r = self.probe_now()  # la raison reste affichée, ce n'est pas un message qui disparaît
        self.assertEqual((r["etape"], r.get("reveil_echec")), ("eteinte", True))
        self.assertIn("réveil de PC du salon non abouti", " ".join(machines.read_log()))

    def test_machine_on_without_lutin_says_it_differently(self):
        machines.waking.HOST_ON = lambda hote, mac, port: True
        self.wake_ago(power.WAKE_WAIT_S + 5)
        r = self.probe_now()
        self.assertEqual((r["etape"], r.get("reveil_echec")), ("eteinte", True))
        self.assertIn("bien allumée", r["detail"])
        self.assertIn("Démarrer Lutin à l'ouverture de ma session", r["detail"])
        self.assertNotIn("Wake-on-LAN", r["detail"], "le réveil a marché : inutile de vérifier le BIOS")

    def test_a_new_wake_clears_the_failure_and_the_machine_answer_too(self):
        self.wake_ago(power.WAKE_WAIT_S + 5)
        machines.waking.HOST_ON = lambda *a: False
        self.assertTrue(self.probe_now().get("reveil_echec"))
        machines.wake(self.m["id"], envoyer=lambda mac, hote: [(hote, 9)])
        self.assertNotIn(self.m["id"], machines.WAKE_FAILED)
        r = self.probe_now()
        self.assertEqual((r["etat"], r.get("reveil_echec")), ("reveil_envoye", None))
        # then it answers: everything is reset
        r = self.probe_now(answers())
        self.assertEqual(r["etat"], "operationnel")
        machines.ANSWERED[self.m["id"]] -= (
            machines.STABLE_ANSWER_S + 1
        )  # it has answered without interruption for long enough
        self.probe_now(answers())
        for tracked in (
            machines.WAKING,
            machines.WAKE_FAILED,
            machines.POWERED_ON,
            machines.ON_SINCE,
            machines.ANSWERED,
            machines.HAS_ANSWERED,
        ):
            self.assertNotIn(self.m["id"], tracked)

    def test_lutin_answers_after_the_failure_the_machine_is_usable_again(self):
        self.wake_ago(power.WAKE_WAIT_S + 5)
        machines.waking.HOST_ON = lambda *a: False
        self.probe_now()
        r = self.probe_now(answers())
        self.assertEqual((r["etat"], r.get("reveil_echec")), ("operationnel", None))
        self.assertNotIn(self.m["id"], machines.WAKE_FAILED)

    def test_lutin_answering_then_restarting_does_not_drop_the_machine_to_off(self):
        """The defect: at the first answer of Lutin, all the tracking of the wake was erased; if Lutin then restarted (session start,
        network not ready), the sequence disappeared and the machine, on, looked off, whereas a new click on "Wake" found it at once at step 2."""
        machines.waking.HOST_ON = lambda hote, mac, port: True
        self.wake_ago(60)
        r = self.probe_now(answers())
        self.assertIn(r["etat"], ("operationnel", "joignable"))
        self.assertIn(self.m["id"], machines.WAKING, "elle a répondu une fois : le réveil continue")
        r = self.probe_now()  # Lutin redémarre : plus de réponse
        self.assertEqual((r["etat"], r["etape"], r.get("reveil_echec")), ("reveil_envoye", "allumee", None))
        self.assertIn("Lutin y avait répondu", r["detail"])
        self.assertIn("il redémarre", r["detail"])
        r = self.probe_now(answers())  # et il revient
        self.assertEqual(r["etat"], "operationnel")

    def test_the_wake_ends_when_lutin_answers_without_interruption(self):
        self.wake_ago(60)
        self.probe_now(answers())
        machines.ANSWERED[self.m["id"]] -= machines.STABLE_ANSWER_S + 1
        self.assertEqual(self.probe_now(answers())["etat"], "operationnel")
        for tracked in (machines.WAKING, machines.ANSWERED, machines.HAS_ANSWERED, machines.POWERED_ON):
            self.assertNotIn(self.m["id"], tracked)
        r = self.probe_now()  # later, a real shutdown: "no answer", without false hope
        self.assertEqual((r["etat"], r["etape"]), ("injoignable", "eteinte"))

    def test_a_wake_survives_a_restart_of_this_lutin(self):
        machines.waking.HOST_ON = lambda hote, mac, port: False
        machines.wake(self.m["id"], envoyer=lambda mac, hote: [(hote, 9)])
        self.assertTrue((machines.folder() / "reveils.json").is_file())
        machines.WAKING.clear()  # CE Lutin redémarre : la mémoire est vide
        machines._WAKES_RESUMED["fait"] = False
        r = self.probe_now()
        self.assertEqual(
            (r["etat"], r["etape"]), ("reveil_envoye", "reveil"), "la séquence reprend là où elle en était"
        )
        # un réveil périmé n'est pas repris
        machines.WAKING.clear()
        machines.POWERED_ON.clear()
        (machines.folder() / "reveils.json").write_text(
            json.dumps({self.m["id"]: round(time.time()) - power.WAKE_WAIT_S - 30}), encoding="utf-8"
        )
        machines._WAKES_RESUMED["fait"] = False
        self.assertEqual(self.probe_now()["etape"], "eteinte")

    def test_the_sync_does_not_get_stuck(self):
        r = self.probe_now(answers())
        self.assertEqual(r["etape"], "synchro", "tout juste joignable : les listes sont en cours de relecture")
        machines.SYNC[self.m["id"]]["debut"] = time.monotonic() - machines.SYNC_TIMEOUT_S - 5
        self.assertEqual(
            self.probe_now(answers())["etape"],
            "pret",
            "une relecture qui n'aboutit pas ne bloque pas la machine en « synchronisation »",
        )
        machines.SYNC[self.m["id"]].update(modeles=True, conv=True, debut=time.monotonic())
        self.assertEqual(self.probe_now(answers())["etape"], "pret")

    def test_the_probe_is_more_patient_during_a_wake(self):
        delays = []

        def spy(req, timeout=None):
            delays.append(timeout)
            raise urllib.error.URLError(TimeoutError())

        machines.waking.HOST_ON = lambda *a: False
        self.probe_now(spy)
        self.wake_ago(10)
        self.probe_now(spy)
        self.assertEqual(delays, [machines.PROBE_TIMEOUT_S, machines.WAKE_PROBE_TIMEOUT_S])
        self.assertGreater(delays[1], delays[0])


if __name__ == "__main__":
    unittest.main()
