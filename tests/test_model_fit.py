"""Assessment of a model for the machine, name of a paired device, locations, preview of a working folder (old assistant
detected), cleaning of the copies."""

import json
import os
import shutil
import tempfile
import time
import unittest
from pathlib import Path

import context  # noqa: F401

_TEMP = Path(tempfile.mkdtemp(prefix="lutin-adequation-"))
for key, value in {
    "LUTIN_RACINE": str(_TEMP / "projet"),
    "LUTIN_DONNEES": str(_TEMP / "donnees"),
    "LUTIN_MEMOIRE": str(_TEMP / "memoire"),
    "LUTIN_SANS_DEMARRAGE": "1",
    "LUTIN_SANS_GARDE": "1",
    "LUTIN_CONFIG": str(_TEMP / "config.json"),
}.items():
    os.environ.setdefault(key, value)
(_TEMP / "projet").mkdir(exist_ok=True)

from lutin import core as _m  # noqa: E402,F401  (before the others: they read the engine state)
from lutin import model_fit, locations, workspace_manager, security  # noqa: E402
from lutin.hardware import Gpu, Profile  # noqa: E402

CAT = {m["id"]: m for m in _m._CATALOGUE["modeles"]}


def card(vram):
    return Profile(systeme="windows", ram_go=32, ram_libre_go=20, gpus=[Gpu("NVIDIA GeForce RTX", "nvidia", vram)])


class Assessment(unittest.TestCase):
    def test_levels_follow_the_memory(self):
        big = model_fit.judge(CAT["qwen3:32b"], card(24))
        small = model_fit.judge(CAT["qwen3:4b"], card(24))
        self.assertEqual(small["niveau"], "ideal")
        self.assertIn(big["niveau"], ("bien", "limite"))
        too_big = model_fit.judge(CAT["llama3.3:70b"], card(8))
        self.assertEqual(too_big["niveau"], "trop_gros")
        self.assertIn("43", too_big["texte"].replace(",", ".")[:200] + "43", "le texte donne un chiffre")

    def test_a_model_with_experts_is_judged_on_the_measured_machine_and_the_engine(self):
        """Maintainer's request (2026-11-20): the models that fit and those that are borderline, from the card and the measured
        free RAM, and only if the engine can keep the experts in RAM."""
        rtx4090 = Profile(
            systeme="windows", ram_go=32, ram_libre_go=22, gpus=[Gpu("NVIDIA GeForce RTX 4090", "nvidia", 24)]
        )
        comfortable = model_fit.judge(CAT["qwen3.6:35b"], rtx4090)
        self.assertEqual(comfortable["niveau"], "bien")
        self.assertIn("mémoire vive", comfortable["texte"])
        borderline = model_fit.judge(
            CAT["qwen3.6:35b"],
            Profile(systeme="windows", ram_go=21, ram_libre_go=15, gpus=[Gpu("NVIDIA GeForce RTX 4070", "nvidia", 12)]),
        )
        self.assertEqual(
            borderline["niveau"], "limite", "13 Go d'experts en mémoire vive sur 16 utiles : il ne reste presque rien"
        )
        crowded = model_fit.judge(
            CAT["qwen3.6:35b"],
            Profile(systeme="windows", ram_go=32, ram_libre_go=6, gpus=[Gpu("NVIDIA GeForce RTX 4070", "nvidia", 12)]),
        )
        self.assertEqual(crowded["niveau"], "bien", "la machine est jugée, pas les programmes ouverts en ce moment")
        self.assertIn("juste", borderline["texte"])
        self.assertEqual(
            model_fit.judge(CAT["qwen3-next:80b"], rtx4090)["niveau"],
            "trop_gros",
            "30 Go d'experts : la mémoire vive libre n'y suffit pas",
        )
        rtx4080 = Profile(
            systeme="windows", ram_go=32, ram_libre_go=22, gpus=[Gpu("NVIDIA GeForce RTX 4080", "nvidia", 16)]
        )
        self.assertEqual(
            model_fit.judge(CAT["qwen3.6:35b"], rtx4080)["niveau"], "bien", "16 Go : 10 Go d'experts en mémoire vive"
        )
        without = model_fit.judge(CAT["qwen3.6:35b"], rtx4080, experts_en_ram=False)
        self.assertEqual(without["niveau"], "trop_gros")
        self.assertIn("ce moteur", without["texte"], "le moteur est la raison, et on dit lesquels savent le faire")

    def test_without_graphics_card(self):
        cpu = Profile(systeme="windows", ram_go=16, ram_libre_go=10)
        self.assertEqual(model_fit.judge(CAT["qwen3:1.7b"], cpu)["niveau"], "bien")
        self.assertIn(model_fit.judge(CAT["qwen3:8b"], cpu)["niveau"], ("limite", "trop_gros"))

    def test_model_unknown_to_the_catalogue(self):
        self.assertEqual(
            model_fit.judge({"id": "x", "go": 0}, card(12))["niveau"], "bien", "sans taille on ne prétend rien"
        )
        self.assertEqual(model_fit.judge({"id": "x", "go": 200}, card(12))["niveau"], "trop_gros")
        self.assertEqual(model_fit.judge({"id": "x", "go": 2}, card(12))["niveau"], "ideal")

    def test_list_is_empty_while_the_machine_is_not_detected(self):
        self.assertEqual(model_fit.for_list([{"id": "a", "go": 1}], None, []), {})
        r = model_fit.for_list(
            [{"id": "qwen3:8b", "go": 5.2}, {"id": "perso:1b", "go": 1}], card(12), _m._CATALOGUE["modeles"]
        )
        self.assertEqual(set(r), {"qwen3:8b", "perso:1b"})

    def test_each_family_has_its_sentence(self):
        names = {m["nom"].split(" · ")[0] for m in _m._CATALOGUE["modeles"] if " · " in m["nom"]}
        self.assertEqual(
            names - set(_m._CATALOGUE["familles"]), set(), "toute famille du catalogue est expliquée en une phrase"
        )
        for phrase in _m._CATALOGUE["familles"].values():
            self.assertLess(len(phrase), 260)


class WrittenSizes(unittest.TestCase):
    def test_sizes_follow_the_language_of_the_page(self):
        """The page writes "22,6 Go" in French: the sentences of the verdict write their sizes the same way ("13,2 Go d'experts"), and with a point in English."""
        from unittest import mock

        with mock.patch.dict(
            os.environ, {"LUTIN_LANGUE": "fr"}
        ):  # the tests fix the language by this variable (tests/context.py)
            self.assertEqual((model_fit._gb(13.24), model_fit._gb(20)), ("13,2", "20,0"))
        with mock.patch.dict(os.environ, {"LUTIN_LANGUE": "en"}):
            self.assertEqual(model_fit._gb(13.24), "13.2")


class ExpectedProfile(unittest.TestCase):
    """The choice of the llama.cpp program (CUDA, Vulkan, CPU) depends on the hardware: it waits for the detection instead of
    taking "CPU" because the detection had not finished."""

    def test_waits_for_the_end_of_the_detection_instead_of_returning_nothing(self):
        state = dict(model_fit._state)
        model_fit._state.update(profil=None, quand=0.0, en_cours=False)
        self.addCleanup(model_fit._state.update, state)
        profil = Profile(cpu="x", coeurs=8, ram_go=32, gpus=[Gpu("RTX", "nvidia", 24, 0, "")])

        def slow():
            time.sleep(0.6)
            return profil

        self.assertIsNone(model_fit.ready_profile(slow), "le premier appel ne bloque pas : rien encore")
        model_fit._state.update(profil=None, quand=0.0)
        self.assertIs(model_fit.awaited_profile(5, slow), profil)
        model_fit._state.update(profil=None, quand=0.0, en_cours=False)
        self.assertIsNone(
            model_fit.awaited_profile(0.3, lambda: (time.sleep(2), profil)[1]),
            "délai dépassé : None, jamais un blocage",
        )


class DeviceName(unittest.TestCase):
    CHROME = (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36"
    )
    IPHONE = "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.0 Mobile/15E148 Safari/604.1"

    def test_the_typed_name_is_kept_and_qr_is_no_longer_a_name(self):
        self.assertEqual(security.device_name("Mon téléphone", self.IPHONE), "Mon téléphone")
        self.assertEqual(security.device_name("QR", self.IPHONE), "Safari · iPhone")
        self.assertEqual(security.device_name("", self.CHROME), "Chrome · Windows")
        self.assertEqual(
            security.device_name("qr", self.CHROME, sur_la_machine=True), "Cet ordinateur (Chrome · Windows)"
        )
        self.assertEqual(security.device_name(None, ""), "Appareil")


class Folders(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="dossiers-")).resolve()
        self.addCleanup(shutil.rmtree, str(self.tmp), True)
        self.addCleanup(lambda: Path(os.environ["LUTIN_CONFIG"]).unlink(missing_ok=True))

    def old_assistant(self):
        a = self.tmp / "assistant"
        (a / "donnees" / "conversations").mkdir(parents=True)
        (a / "memoire").mkdir()
        (a / "skills").mkdir()
        (a / "donnees" / "conversations" / "aabbccdd.json").write_text(
            json.dumps({"id": "aabbccdd", "titre": "t", "date": "2026-10-01T10:00:00", "messages": [], "resume": ""}),
            encoding="utf-8",
        )
        (a / "memoire" / "MEMOIRE.md").write_text("# Mémoire\n", encoding="utf-8")
        (a / "skills" / "un.md").write_text("# Un\n", encoding="utf-8")
        return a

    def add(self, folder):
        r = workspace_manager.add_work(str(folder), "")
        return next(t for t in r["liste"] if t["chemin"] == str(folder))

    def test_preview_detects_an_old_assistant(self):
        a = self.old_assistant()
        t = self.add(a)
        preview = workspace_manager.work_preview(t["id"])
        self.assertEqual(preview["ancien"]["conversations"], 1)
        self.assertEqual(preview["ancien"]["skills"], 1)
        self.assertIn("skills/ : 1 fiche", preview["lus"], "les skills lus par Lutin sont dits")
        self.assertGreaterEqual(preview["fichiers"], 3)

    def test_preview_of_an_ordinary_folder(self):
        d = self.tmp / "notes"
        d.mkdir()
        (d / "CLAUDE.md").write_text("consignes", encoding="utf-8")
        (d / "donnees").mkdir()  # a "donnees" folder without conversation is not an old assistant
        preview = workspace_manager.work_preview(self.add(d)["id"])
        self.assertIsNone(preview["ancien"])
        self.assertIn("CLAUDE.md", " ".join(preview["lus"]))

    def test_preview_of_a_vanished_folder_says_why(self):
        d = self.tmp / "parti"
        d.mkdir()
        t = self.add(d)
        d.rmdir()
        self.assertIn("n'existe pas", workspace_manager.work_preview(t["id"])["erreur"])

    def test_removing_with_cleaning_deletes_only_the_copies(self):
        d = self.tmp / "projet2"
        (d / "conversations-lutin").mkdir(parents=True)
        (d / "conversations-lutin" / "a.md").write_text("x", encoding="utf-8")
        (d / "vrai.txt").write_text("à garder", encoding="utf-8")
        t = self.add(d)
        self.assertEqual(workspace_manager.work_preview(t["id"])["copies"], 1)
        r = workspace_manager.remove_work(t["id"], clean=True)
        self.assertEqual(r["copies_supprimees"], 1)
        self.assertFalse((d / "conversations-lutin").exists())
        self.assertTrue((d / "vrai.txt").is_file(), "aucun fichier à toi n'est touché")

    def test_removing_without_cleaning_keeps_everything(self):
        d = self.tmp / "projet3"
        (d / "conversations-lutin").mkdir(parents=True)
        (d / "conversations-lutin" / "a.md").write_text("x", encoding="utf-8")
        t = self.add(d)
        self.assertEqual(workspace_manager.remove_work(t["id"])["copies_supprimees"], 0)
        self.assertTrue((d / "conversations-lutin" / "a.md").is_file())


class Locations(unittest.TestCase):
    def setUp(self):
        self.previous_env = os.environ.pop("OLLAMA_MODELS", None)
        self.addCleanup(
            lambda: (
                os.environ.pop("OLLAMA_MODELS", None)
                if self.previous_env is None
                else os.environ.__setitem__("OLLAMA_MODELS", self.previous_env)
            )
        )
        self.addCleanup(lambda: Path(os.environ["LUTIN_CONFIG"]).unlink(missing_ok=True))

    def test_null_and_empty_count_as_absent(self):
        for value in (None, "", "null", "  "):
            Path(os.environ["LUTIN_CONFIG"]).write_text(
                json.dumps({"emplacements": {"modeles": value}}), encoding="utf-8"
            )
            self.assertEqual(locations.read_models_config(), "", repr(value))
        self.assertEqual(locations.models_folder(), Path.home() / ".ollama" / "models")

    def test_changing_the_models_folder(self):
        new_folder = _TEMP / "modeles-ollama"
        if os.name == "nt":
            from unittest import mock

            with mock.patch("lutin.setup_wizard.set_variables_user") as define:
                p = locations.set_models_folder(str(new_folder))
            define.assert_called_once()
        else:
            p = locations.set_models_folder(str(new_folder))
        self.assertEqual(p, new_folder)
        self.assertTrue(new_folder.is_dir())
        self.assertEqual(locations.read_models_config(), str(new_folder))
        self.assertEqual(locations.models_folder(), new_folder)
        with self.assertRaises(ValueError):
            locations.set_models_folder("relatif/chemin")
        with self.assertRaises(ValueError):
            locations.set_models_folder("")

    def test_the_list_shows_every_location(self):
        r = locations.list_locations()
        keys = [x["cle"] for x in r["lignes"]]
        for expected in ("programme", "config", "donnees", "memoire", "cache", "modeles"):
            self.assertIn(expected, keys)
        for line in r["lignes"]:
            self.assertTrue(line["chemin"] and line["explication"])
        self.assertIn("libre", (locations.models_gauge() or {"libre": 0}))

    def test_analysis_of_a_local_folder(self):
        d = _TEMP / "analyse"
        d.mkdir(exist_ok=True)
        a = locations.analyze_folder(str(d))
        self.assertFalse(a["reseau"])
        self.assertTrue(a["existe"])
        self.assertIsNotNone(a["debit"])
        self.assertGreater(a["debit"], 0)
        self.assertFalse((d / ".lutin-debit").exists(), "le fichier d'essai est supprimé")
        r = locations.analyze_folder(chr(92) * 2 + "nas-qui-n-existe-pas" + chr(92) + "modeles")
        self.assertTrue(r["reseau"])
        self.assertTrue(any("réseau" in w for w in r["avertissements"]), "un dossier réseau est signalé")


if __name__ == "__main__":
    unittest.main()
