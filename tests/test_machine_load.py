"""Do not overload the PC: integrated graphics are ignored when choosing models, the cores used and the keep-alive duration
can be set, and every request gets the same options."""

import os
import tempfile
import unittest
from pathlib import Path

import context  # noqa: F401

_TEMP = Path(tempfile.mkdtemp(prefix="lutin-charge-"))
for key, value in {
    "LUTIN_RACINE": str(_TEMP / "projet"),
    "LUTIN_DONNEES": str(_TEMP / "donnees"),
    "LUTIN_MEMOIRE": str(_TEMP / "memoire"),
    "LUTIN_SANS_DEMARRAGE": "1",
    "LUTIN_SANS_GARDE": "1",
    "OLLAMA_URL": "http://127.0.0.1:9",
}.items():
    os.environ.setdefault(key, value)
os.environ["LUTIN_CONFIG"] = str(_TEMP / "config" / "config.json")
for d in ("projet", "donnees", "memoire", "config"):
    (_TEMP / d).mkdir(exist_ok=True)

from lutin import model_catalog, model_selection  # noqa: E402
from lutin import core as A  # noqa: E402
from lutin.hardware import Gpu, Profile, integrated_is  # noqa: E402


class IntegratedGpus(unittest.TestCase):
    def test_recognised_by_name(self):
        for name, vendor in (
            ("Intel(R) UHD Graphics 770", "intel"),
            ("AMD Radeon(TM) Graphics", "amd"),
            ("AMD Radeon 780M Graphics", "amd"),
            ("Intel(R) Arc(TM) Graphics", "intel"),
            ("Intel(R) Iris(R) Xe Graphics", "intel"),
            ("Intel(R) HD Graphics 630", "intel"),
            ("AMD Radeon(TM) Vega 8 Graphics", "amd"),
        ):
            self.assertTrue(integrated_is(Gpu(name, vendor, 4.0)), name)

    def test_real_cards_are_not_touched(self):
        for name, vendor in (
            ("NVIDIA GeForce RTX 4060", "nvidia"),
            ("AMD Radeon RX 7800 XT", "amd"),
            ("Intel(R) Arc(TM) A770 Graphics", "intel"),
            ("AMD Radeon RX 6800M", "amd"),
        ):
            self.assertFalse(integrated_is(Gpu(name, vendor, 8.0)), name)

    def test_a_card_declared_by_hand_is_always_believed(self):
        self.assertFalse(integrated_is(Gpu("AMD Radeon 780M Graphics", "amd", 8.0, 0.0, "déclarée (LUTIN_GPU)")))

    def test_pc_with_integrated_card_and_32_gb_is_chosen_like_a_pc_without_card(self):
        p = Profile(
            systeme="windows",
            cpu="Ryzen 7 7840U",
            coeurs=8,
            ram_go=32.0,
            ram_libre_go=24.0,
            gpus=[Gpu("AMD Radeon(TM) Graphics", "amd", 4.0, 0.0, "registre")],
        )
        self.assertTrue(p.sans_gpu())
        self.assertIsNone(p.gpu_principal())
        self.assertEqual(p.budget_go(), 19.2, "60 % de la RAM, pas 85 % des 4 Go de la carte intégrée")
        self.assertEqual(p.classe(), "sans_gpu")
        self.assertIn("non utilisée", p.resume())
        choice = model_selection.choose(p, model_catalog.load())
        picked = choice["polyvalent"]
        self.assertIsNotNone(picked)
        self.assertGreater(picked.modele["go"], 4, "un modèle bien plus gros que la mémoire de la carte intégrée")

    def test_a_real_card_beside_an_integrated_one_wins(self):
        p = Profile(
            ram_go=32.0,
            gpus=[
                Gpu("Intel(R) UHD Graphics 770", "intel", 0.5),
                Gpu("NVIDIA GeForce RTX 4060", "nvidia", 8.0, 7.0, "nvidia-smi"),
            ],
        )
        self.assertEqual(p.gpu_principal().nom, "NVIDIA GeForce RTX 4060")
        self.assertFalse(p.sans_gpu())


class LoadSettings(unittest.TestCase):
    def setUp(self):
        Path(_TEMP / "donnees" / "reglages.json").unlink(missing_ok=True)

    def test_by_default_everything_is_automatic(self):
        r = A.settings()
        self.assertIsNone(r["num_thread"])
        self.assertIsNone(r["garde_min"])
        self.assertNotIn("num_thread", A.model_options(r, 0.5))
        self.assertEqual(
            A.model_options(r, 0.5, num_predict=9), {"num_ctx": r["num_ctx"], "temperature": 0.5, "num_predict": 9}
        )

    def test_values_are_bounded_and_absurd_ones_become_automatic(self):
        for raw, expected in (
            (4, 4),
            ("6", 6),
            (0, 1),
            (9999, 256),
            ("", None),
            (None, None),
            ("beaucoup", None),
            (3.7, 3),
        ):
            r = A.save_settings({"num_thread": raw})
            self.assertEqual(r["num_thread"], expected, repr(raw))
        for raw, expected in ((0, 0), (2, 2), (-5, 0), (100000, 240), ("", None)):
            self.assertEqual(A.save_settings({"garde_min": raw})["garde_min"], expected, repr(raw))

    def test_cores_go_into_every_model_request(self):
        A.save_settings({"num_thread": 3})
        r = A.settings()
        for temperature in (0, 0.2, 0.3, 0.4, r["temperature"]):
            self.assertEqual(A.model_options(r, temperature)["num_thread"], 3)
        source = (Path(__file__).resolve().parent.parent / "src" / "lutin" / "settings_bounds.py").read_text(
            encoding="utf-8"
        )
        self.assertEqual(
            source.count('{"num_ctx": r["num_ctx"]'),
            1,
            "toute requête passe par options_modele (la seule construction du dictionnaire) : un jeu d'options différent ferait recharger le modèle",
        )

    def test_keep_alive_duration(self):
        self.assertEqual(A.keep_alive_duration(), "30m", "automatique : comme avant")
        A.save_settings({"liberer_si_comfy": False})
        self.assertIsNone(A.keep_alive_duration(), "automatique, sans ComfyUI : le délai d'Ollama")
        self.assertEqual(A.with_keep_alive({"model": "x"}), {"model": "x"})
        A.save_settings({"garde_min": 2})
        self.assertEqual(A.keep_alive_duration(), "2m")
        self.assertEqual(A.with_keep_alive({"model": "x"})["keep_alive"], "2m")
        A.save_settings({"garde_min": 0})
        self.assertEqual(A.with_keep_alive({"model": "x"})["keep_alive"], "0m", "0 : libéré dès la fin de la réponse")


if __name__ == "__main__":
    unittest.main()
