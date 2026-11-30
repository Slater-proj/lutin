"""Remote machines, second batch of tests: MAC address received from the node, wake verified, automatic start without administrator rights, models of the other machine in the choice list, model that announces without acting."""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock
from typing import ClassVar

import context  # noqa: F401

_TEMP = Path(tempfile.mkdtemp(prefix="lutin-distantes-"))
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
from lutin import false_claims, power, machines  # noqa: E402


class FakeRegistry:
    def __init__(self, refuse=False):
        self.valeurs, self.refuse = {}, refuse

    def lire(self, nom):
        return self.valeurs.get(nom, "")

    def ecrire(self, nom, value):
        if self.refuse:
            raise PermissionError(5, "Accès refusé")
        self.valeurs[nom] = value

    def supprimer(self, nom):
        self.valeurs.pop(nom, None)


class MacAddress(unittest.TestCase):
    def test_normalised(self):
        self.assertEqual(power.normalize_mac("00-1a-2b-3c-4d-5e"), "00:1A:2B:3C:4D:5E")
        self.assertEqual(power.normalize_mac("001a2b3c4d5e"), "00:1A:2B:3C:4D:5E")
        for bad in ("", "00:00:00:00:00:00", "01:00:5e:00:00:01", "zz:1a:2b:3c:4d:5e", "00:1a:2b"):
            self.assertEqual(power.normalize_mac(bad), "", bad)

    def test_windows_cards_read_from_json(self):
        text = json.dumps(
            [
                {
                    "nom": "Ethernet",
                    "description": "Intel I225-V",
                    "mac": "00-1A-2B-3C-4D-5E",
                    "etat": "Up",
                    "ip": "192.168.1.20",
                    "reveil": True,
                },
                {
                    "nom": "Wi-Fi",
                    "description": "Intel Wi-Fi 6",
                    "mac": "AA-BB-CC-DD-EE-02",
                    "etat": "Up",
                    "ip": "192.168.1.21",
                    "reveil": None,
                },
                {
                    "nom": "Ancienne",
                    "description": "x",
                    "mac": "00-1A-2B-3C-4D-5F",
                    "etat": "Disconnected",
                    "ip": "",
                    "reveil": False,
                },
            ]
        )
        cartes = power.parse_windows_adapters(text)
        self.assertEqual([c["nom"] for c in cartes], ["Ethernet", "Wi-Fi"], "une carte débranchée n'est pas retenue")
        self.assertTrue(cartes[0]["filaire"])
        self.assertFalse(cartes[1]["filaire"])
        self.assertEqual(power.parse_windows_adapters("pas du json"), [])

    def test_the_card_kept_is_the_one_of_the_address_used(self):
        cartes = [
            {"nom": "wifi", "mac": "AA:BB:CC:DD:EE:02", "ip": "192.168.1.21", "filaire": False, "reveil": None},
            {"nom": "eth", "mac": "00:1A:2B:3C:4D:5E", "ip": "192.168.1.20", "filaire": True, "reveil": True},
        ]
        self.assertEqual(power.choose_adapter(cartes, "192.168.1.21")["nom"], "wifi")
        self.assertEqual(power.choose_adapter(cartes, "10.0.0.1")["nom"], "eth", "sinon une carte filaire")
        self.assertIsNone(power.choose_adapter([], ""))

    def test_linux_cards_read_from_sys(self):
        racine = Path(tempfile.mkdtemp(prefix="lutin-sys-"))
        for nom, mac, materiel, etat in (
            ("enp3s0", "00:1a:2b:3c:4d:5e", True, "up"),
            ("lo", "00:00:00:00:00:00", False, "unknown"),
            ("docker0", "02:42:ac:11:00:01", False, "up"),
            ("enp4s0", "00:1a:2b:3c:4d:5f", True, "down"),
        ):
            d = racine / nom
            d.mkdir()
            (d / "address").write_text(mac + "\n")
            (d / "operstate").write_text(etat + "\n")
            if materiel:
                (d / "device").mkdir()

        class Output:
            stdout = b"Settings for enp3s0:\n\tWake-on: g\n"

        cartes = power.network_adapters(
            lanceur=lambda cmd, **kw: Output(),
            systeme_actuel="linux",
            racine_sys=str(racine),
            sortie_ip="2: enp3s0    inet 192.168.1.20/24 brd 192.168.1.255 scope global enp3s0\n",
        )
        self.assertEqual(
            [(c["nom"], c["mac"], c["ip"], c["reveil"]) for c in cartes],
            [("enp3s0", "00:1A:2B:3C:4D:5E", "192.168.1.20", True)],
        )


class WakeVerified(unittest.TestCase):
    CARTE: ClassVar = {"nom": "Ethernet", "mac": "00:1A:2B:3C:4D:5E", "ip": "192.168.1.20", "filaire": True}

    def etat(self, **kw):
        return power.wake_state(
            "192.168.1.20", cartes=[dict(self.CARTE, **kw)], systeme_actuel="windows", demarrage_rapide=False
        )

    def test_everything_is_in_order(self):
        e = self.etat(reveil=True)
        self.assertEqual((e["pret"], e["mac"], e["avertissements"]), (True, "00:1A:2B:3C:4D:5E", []))

    def test_wake_disabled_we_warn_with_the_steps_to_take(self):
        e = self.etat(reveil=False)
        self.assertFalse(e["pret"])
        self.assertIn("Wake-on-LAN", e["avertissements"][0])
        self.assertIn("BIOS", e["avertissements"][0])

    def test_impossible_to_check_is_said(self):
        e = self.etat(reveil=None)
        self.assertIsNone(e["pret"])
        self.assertIn("Impossible de vérifier", e["avertissements"][0])

    def test_wifi_and_fast_startup(self):
        e = power.wake_state(
            "", cartes=[dict(self.CARTE, filaire=False, reveil=True)], systeme_actuel="windows", demarrage_rapide=True
        )
        self.assertFalse(e["pret"])
        text = " ".join(e["avertissements"])
        self.assertIn("Wi-Fi", text)
        self.assertIn("démarrage rapide", text)

    def test_docker_and_machine_without_card(self):
        d = power.wake_state("", en_docker=True)
        self.assertIsNone(d["pret"])
        self.assertIn("conteneur", d["avertissements"][0])
        self.assertIn("à la main", power.wake_state("", cartes=[], systeme_actuel="linux")["avertissements"][0])


class AutoStart(unittest.TestCase):
    def test_windows_without_administrator_rights_through_the_run_key(self):
        reg = FakeRegistry()

        def lanceur(cmd, **kw):
            raise AssertionError(
                f"aucune tâche planifiée ne doit être créée (elle demande les droits d'administrateur) : {cmd}"
            )

        old = power.subprocess.list2cmdline
        self.assertEqual(old(["python", "-m", "lutin"]), "python -m lutin")
        e = power.install_startup(
            lanceur=lambda cmd, **kw: type("R", (), {"returncode": 1})(),
            systeme_actuel="windows",
            commande=["C:/Python/python.exe", "-m", "lutin", "serve", "--sans-navigateur"],
            registre=reg,
        )
        self.assertTrue(e["installe"])
        self.assertIn("lutin serve --sans-navigateur", reg.valeurs["Lutin"])
        self.assertEqual(lanceur.__name__, "lanceur")

    def test_removing_erases_the_key_and_the_old_task(self):
        reg = FakeRegistry()
        reg.valeurs["Lutin"] = "x"
        calls = []
        e = power.remove_startup(
            lanceur=lambda cmd, **kw: calls.append(cmd) or type("R", (), {"returncode": 1})(),
            systeme_actuel="windows",
            registre=reg,
        )
        self.assertFalse(e["installe"])
        self.assertNotIn("Lutin", reg.valeurs)
        self.assertTrue(
            any("/Delete" in c for c in calls), "l'ancienne tâche planifiée d'une version précédente est retirée aussi"
        )

    def test_an_old_scheduled_task_counts_as_installed(self):
        reg = FakeRegistry()
        e = power.startup_state(
            lanceur=lambda cmd, **kw: type("R", (), {"returncode": 0})(), systeme_actuel="windows", registre=reg
        )
        self.assertTrue(e["installe"])

    def test_windows_refusal_is_said_clearly(self):
        with self.assertRaises(ValueError) as e:
            power.install_startup(systeme_actuel="windows", commande=["python"], registre=FakeRegistry(refuse=True))
        self.assertIn("refusé", str(e.exception))


class MachinesInfo(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="lutin-mi-"))
        machines.state.FOLDER = self.tmp
        machines.REGISTRY.update(t=0.0)
        machines.PROBES.clear()
        machines.REMOTES.update(t=0.0, v=[], en_cours=False)
        self.addCleanup(setattr, machines, "DOSSIER", None)
        self.m = {
            "id": "a" * 32,
            "nom": "Gros PC",
            "adresse": "http://192.168.1.20:8777",
            "jeton": "t",
            "mac": "",
            "ajoutee": "x",
        }
        machines._write_registry([self.m])

    def test_the_received_mac_address_completes_the_missing_one_without_overwriting_the_input(self):
        machines.keep_info(
            dict(self.m),
            {
                "mac": "00-1a-2b-3c-4d-5e",
                "reveil": {"pret": True, "avertissements": []},
                "demarrage": {"installe": True, "possible": True},
            },
        )
        m = machines.find(self.m["id"])
        self.assertEqual((m["mac"], m["mac_auto"]), ("00:1A:2B:3C:4D:5E", True))
        machines.set_mac(self.m["id"], "AA:BB:CC:DD:EE:01")
        machines.keep_info(dict(m), {"mac": "00:1A:2B:3C:4D:5E"})
        self.assertEqual(
            machines.find(self.m["id"])["mac"], "AA:BB:CC:DD:EE:01", "la saisie à la main n'est jamais écrasée"
        )

    def test_wake_and_startup_warnings(self):
        without = dict(self.m)
        self.assertIn("Adresse MAC inconnue", " ".join(machines.wake_warnings(without)))
        not_ready = dict(
            self.m,
            mac="00:1A:2B:3C:4D:5E",
            reveil={"pret": False, "avertissements": ["Le Wake-on-LAN est désactivé."]},
            demarrage={"installe": False, "possible": True},
        )
        text = " ".join(machines.wake_warnings(not_ready))
        self.assertIn("Wake-on-LAN est désactivé", text)
        self.assertIn("ne démarre pas tout seul", text)
        docker = dict(self.m, mac="00:1A:2B:3C:4D:5E", demarrage={"docker": True, "installe": False, "possible": False})
        self.assertIn("restart: unless-stopped", " ".join(machines.wake_warnings(docker)))
        ready = dict(
            self.m,
            mac="00:1A:2B:3C:4D:5E",
            reveil={"pret": True, "avertissements": []},
            demarrage={"installe": True, "possible": True},
        )
        self.assertEqual(machines.wake_warnings(ready), [])

    def test_the_wake_says_what_may_prevent_it(self):
        machines._write_registry(
            [
                dict(
                    self.m,
                    mac="00:1A:2B:3C:4D:5E",
                    reveil={"pret": False, "avertissements": ["Wake-on-LAN désactivé."]},
                )
            ]
        )
        rep = machines.wake(self.m["id"], envoyer=lambda mac, host: [(host, 9)])
        self.assertTrue(rep["ok"])
        self.assertIn("Wake-on-LAN désactivé.", rep["avertissements"])

    def test_node_state_gives_mac_wake_startup(self):
        class Engine:
            id, name = "ollama", "Ollama"

        with (
            mock.patch.object(
                power,
                "wake_state",
                lambda ip, **kw: {"mac": "00:1A:2B:3C:4D:5E", "carte": "eth", "pret": True, "avertissements": []},
            ),
            mock.patch.object(power, "startup_state", lambda: {"installe": True, "possible": True}),
            mock.patch.object(power, "network_adapters", lambda **kw: []),
        ):
            machines.NODE_INFO.clear()
            machines.CARDS.update(t=-999.0, v=None)
            e = machines.node_state(Engine(), {"actif": True, "installes": ["gros:70b"]}, "192.168.1.20")
        self.assertEqual(
            (e["mac"], e["reveil"]["pret"], e["demarrage"]["installe"], e["modeles"]),
            ("00:1A:2B:3C:4D:5E", True, True, ["gros:70b"]),
        )

    def test_remote_models_and_choice_of_a_model_that_exists_only_there(self):
        machines.LAST_STATE[self.m["id"]] = "operationnel"  # the machine answers: its lists are offered
        machines.PROBES[self.m["id"]] = (machines.time.monotonic(), {}, "")  # ... and has just answered
        replies = {"etat": "operationnel", "detail": "", "modeles": ["gros:70b", "autre:32b"]}
        with mock.patch.object(machines.probing, "probe", lambda m, modele="", *a, **kw: replies):
            listing = machines.remote_models(attente=True)
        self.assertEqual([(d["nom"], d["modeles"]) for d in listing], [("Gros PC", ["gros:70b", "autre:32b"])])
        reg = {"machine": self.m["id"], "modele": "gros:70b"}
        self.assertIsNotNone(machines.remote_model(reg, ["petit:8b"]))
        self.assertIsNone(machines.remote_model(reg, ["gros:70b"]), "présent ici aussi : pas un modèle distant")
        self.assertIsNone(machines.remote_model({"machine": "", "modele": "gros:70b"}, []))
        # the machine shuts down: its last list stays visible (greyed out in the choice)
        with mock.patch.object(
            machines.probing,
            "probe",
            lambda m, modele="", *a, **kw: {"etat": "injoignable", "detail": "", "modeles": []},
        ):
            machines.REMOTES["t"] = 0.0
            hors = machines.remote_models(attente=True)
        self.assertEqual((hors[0]["etat"], hors[0]["modeles"]), ("injoignable", ["gros:70b", "autre:32b"]))

    def test_model_of_the_other_machine_unreachable_clear_error_instead_of_model_not_found(self):
        machines.REMOTES.update(
            t=machines.time.monotonic(),
            v=[{"id": self.m["id"], "nom": "Gros PC", "etat": "operationnel", "modeles": ["gros:70b"]}],
        )

        class Local:
            id, name = "ollama", "Ollama"

            def models(self):
                return {"actif": True, "installes": ["petit:8b"]}

            def chat(self, body, timeout=60):
                raise AssertionError("le moteur local n'a pas ce modèle : il ne doit pas répondre")

        r = machines.Routing(Local(), self.m)
        with (
            mock.patch.object(
                machines.probing,
                "probe",
                lambda m, modele="", *a, **kw: {"etat": "injoignable", "detail": "", "modeles": []},
            ),
            self.assertRaises(ValueError) as e,
        ):
            r.chat({"model": "gros:70b", "messages": []})
        self.assertIn("n'existe que sur la machine « Gros PC »", str(e.exception))

    def test_the_remote_model_capabilities_come_from_the_machine(self):
        class Local:
            id, name = "ollama", "Ollama"

            def models(self):
                return {"actif": True, "installes": ["petit:8b"]}

            def model_capabilities(self, model):
                return {"tools"}

        r = machines.Routing(Local(), self.m)
        machines.REMOTE_CAPABILITIES.clear()
        with mock.patch.object(
            machines.client, "_json", lambda m, path, corps=None, **kw: {"capacites": ["tools", "thinking"]}
        ):
            self.assertEqual(r.model_capabilities("gros:70b"), {"tools", "thinking"})
        self.assertEqual(r.model_capabilities("petit:8b"), {"tools"}, "un modèle d'ici garde les capacités d'ici")


class InfosEnArrierePlan(unittest.TestCase):
    """The pairing never waits for PowerShell: it returns empty information if reading the cards is slow; the other machine receives it at its next probe."""

    def test_a_slow_read_does_not_block_pairing_then_the_info_arrives(self):
        import threading
        import time

        machines.NODE_INFO.clear()
        machines.INFO_RUNNING.clear()
        libere = threading.Event()

        def lent(ip, **kw):
            libere.wait(5)
            return {"mac": "00:1A:2B:3C:4D:5E", "carte": "eth", "pret": True, "avertissements": []}

        with (
            mock.patch.object(power, "wake_state", lent),
            mock.patch.object(power, "startup_state", lambda: {"installe": True, "possible": True}),
            mock.patch.object(power, "network_adapters", lambda **kw: []),
        ):
            machines.CARDS.update(t=-999.0, v=None)
            start = time.monotonic()
            infos = machines.node_info("10.0.0.1", attente=0.2)
            self.assertLess(time.monotonic() - start, 1.5)
            self.assertEqual(infos["mac"], "", "pas encore prêt : informations vides, pas d'erreur")
            libere.set()
            for _ in range(50):
                if "10.0.0.1" in machines.NODE_INFO:
                    break
                time.sleep(0.05)
            self.assertEqual(machines.node_info("10.0.0.1", attente=0.2)["mac"], "00:1A:2B:3C:4D:5E")

    def test_a_probe_gets_its_answer_before_giving_up(self):
        """The probing machine gives up after DELAI_SONDE_S: the node must answer before, even when PowerShell is slow (otherwise the
        first probe after a start says "unreachable" for a machine that is on)."""
        import threading
        import time

        machines.NODE_INFO.clear()
        machines.INFO_RUNNING.clear()
        libere = threading.Event()
        self.addCleanup(libere.set)

        def lent(ip, **kw):
            libere.wait(5)
            return {"mac": "", "carte": "", "pret": None, "avertissements": []}

        class Engine:
            id, name = "faux", "Faux"

        with (
            mock.patch.object(power, "wake_state", lent),
            mock.patch.object(power, "startup_state", lambda: {"installe": False, "possible": True}),
            mock.patch.object(power, "network_adapters", lambda **kw: []),
        ):
            machines.CARDS.update(t=-999.0, v=None)
            start = time.monotonic()
            etat = machines.node_state(Engine(), {"actif": True, "installes": ["m"]}, "10.0.0.2")
            duree = time.monotonic() - start
        self.assertLess(duree, machines.PROBE_TIMEOUT_S / 2, "une marge pour le réseau et le reste de la réponse")
        self.assertEqual(
            (etat["mac"], etat["modeles"]), ("", ["m"]), "les informations lentes viendront à la sonde suivante"
        )


class AnnounceNoAction(unittest.TestCase):
    OUTILS: ClassVar = {"voix_liste", "voix_parler"}

    def test_a_simple_announcement_is_relaunched(self):
        for text in (
            "Je vais vérifier si le profil Arnold 2 est disponible dans VoiceStudio.",
            "Un instant, je regarde.",
            "Laisse-moi chercher cela.",
        ):
            self.assertTrue(false_claims.announces_without_acting(text, [], self.OUTILS), text)

    def test_a_real_answer_is_not_touched(self):
        self.assertEqual(
            false_claims.announces_without_acting(
                "Oui, le profil Arnold 2 est disponible : je le vois dans la liste de VoiceStudio, avec la voix clonée le 3 mars et deux échantillons enregistrés.",
                [],
                self.OUTILS,
            ),
            "",
        )
        self.assertEqual(false_claims.announces_without_acting("Voici la liste : a, b, c.", [], self.OUTILS), "")

    def test_nothing_when_it_already_acts_or_without_tools(self):
        self.assertEqual(
            false_claims.announces_without_acting(
                "Je vais vérifier.", [{"function": {"name": "voix_liste"}}], self.OUTILS
            ),
            "",
        )
        self.assertEqual(false_claims.announces_without_acting("Je vais vérifier.", [], set()), "")
        self.assertEqual(
            false_claims.announces_without_acting("Je vais " + "vérifier " * 60, [], self.OUTILS),
            "",
            "une longue réponse n'est pas une annonce",
        )


if __name__ == "__main__":
    unittest.main()
