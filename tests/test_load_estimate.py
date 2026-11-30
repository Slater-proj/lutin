"""Estimate before loading: where the model will go, when it saturates, preset of expert models, cautious mode, gap with the bench measures."""

import unittest

import context  # noqa: F401
from lutin import memory_estimate


class Profil:
    def __init__(self, budget, ram, ram_libre=None, gpu=True):
        self._budget, self.ram_go, self.ram_libre_go, self._gpu = (
            budget,
            ram,
            ram_libre if ram_libre is not None else ram * 0.6,
            gpu,
        )

    def budget_go(self):
        return self._budget

    def sans_gpu(self):
        return not self._gpu


DENSE = {"id": "d:8b", "go": 5.0, "kv_mo_1k": 128, "ctx_max": 32768, "params_b": 8, "actifs_b": 8}
EXPERTS = {"id": "e:30b", "go": 18.0, "kv_mo_1k": 48, "ctx_max": 32768, "params_b": 30, "actifs_b": 3}


class Niveaux(unittest.TestCase):
    def test_fits_on_card(self):
        e = memory_estimate.estimate(DENSE, 8192, Profil(budget=20, ram=32))
        self.assertEqual(e["niveau"], "tient")
        self.assertEqual(e["sur_ram_go"], 0.0)

    def test_overflows_into_ram(self):
        e = memory_estimate.estimate(DENSE, 8192, Profil(budget=4, ram=32))
        self.assertEqual(e["niveau"], "partiel")
        self.assertGreater(e["sur_ram_go"], 0.5)

    def test_too_big_is_said_before_loading(self):
        e = memory_estimate.estimate(EXPERTS, 8192, Profil(budget=6, ram=10, ram_libre=5))
        self.assertEqual(e["niveau"], "trop_gros")
        self.assertIn("Ne tient pas", e["texte"])

    def test_saturates_when_almost_nothing_left(self):
        e = memory_estimate.estimate(DENSE, 8192, Profil(budget=0.1, ram=12, ram_libre=7.5))
        self.assertEqual(e["niveau"], "sature")

    def test_without_card_everything_is_in_ram(self):
        e = memory_estimate.estimate(DENSE, 8192, Profil(budget=12, ram=32, gpu=False))
        self.assertEqual(e["sur_carte_go"], 0.0)
        self.assertGreater(e["sur_ram_go"], 5.0)

    def test_unknown_machine(self):
        self.assertEqual(memory_estimate.estimate(DENSE, 8192, None)["niveau"], "inconnu")

    def test_lighter_cache_weighs_less(self):
        a = memory_estimate.estimate(DENSE, 16384, Profil(budget=20, ram=32), cache="f16")
        b = memory_estimate.estimate(DENSE, 16384, Profil(budget=20, ram=32), cache="q4_0")
        self.assertGreater(a["kv_go"], b["kv_go"] * 3)


class Experts(unittest.TestCase):
    def test_24_gb_card_and_32_gb_ram(self):
        """The roadmap case: 24 GB card + 32 GB RAM, 30-billion expert model (18 GB) with a long conversation."""
        profil = Profil(budget=24 * 0.85, ram=32, ram_libre=24)
        gros = dict(EXPERTS, go=40.0)
        p = memory_estimate.experts_preset(gros, profil)
        self.assertIsNotNone(p)
        self.assertTrue(0 < p["part"] < 1)
        self.assertTrue(1 <= p["n_cpu_moe"] <= p["couches"])
        self.assertIn("--n-cpu-moe", p["texte"])

    def test_useless_if_it_fits(self):
        self.assertIsNone(memory_estimate.experts_preset(EXPERTS, Profil(budget=40, ram=64)))

    def test_useless_for_dense_model_or_without_card(self):
        self.assertIsNone(memory_estimate.experts_preset(DENSE, Profil(budget=2, ram=32)))
        self.assertIsNone(memory_estimate.experts_preset(EXPERTS, Profil(budget=2, ram=32, gpu=False)))

    def test_impossible_even_with_all_experts_out(self):
        self.assertIsNone(
            memory_estimate.experts_preset(dict(EXPERTS, go=200.0), Profil(budget=8, ram=32, ram_libre=10))
        )

    def test_advice_quotes_the_preset(self):
        profil = Profil(budget=24 * 0.85, ram=32, ram_libre=24)
        e = memory_estimate.estimate(dict(EXPERTS, go=40.0), 8192, profil, experts_cpu=0.0)
        self.assertTrue(any("--n-cpu-moe" in c for c in e["conseils"]), e)


class Prudent(unittest.TestCase):
    def test_modest_machine(self):
        r = memory_estimate.cautious_mode(Profil(budget=4, ram=8, gpu=False))
        self.assertTrue(r["actif"])
        self.assertEqual(r["reglages"]["num_ctx"], memory_estimate.CAUTIOUS_CTX)

    def test_big_machine(self):
        self.assertFalse(memory_estimate.cautious_mode(Profil(budget=24, ram=64))["actif"])

    def test_unknown(self):
        self.assertFalse(memory_estimate.cautious_mode(None)["actif"])


class Ecart(unittest.TestCase):
    def test_gap_in_percent_of_measure(self):
        self.assertEqual(memory_estimate.gap(11.0, 10.0), 10.0)
        self.assertEqual(memory_estimate.gap(9.0, 10.0), -10.0)
        self.assertIsNone(memory_estimate.gap(None, 10.0))
        self.assertIsNone(memory_estimate.gap(10.0, 0))


class AvecLeBanc(unittest.TestCase):
    def test_estimate_compared_to_measure(self):
        import os
        import tempfile
        from pathlib import Path

        tmp = Path(tempfile.mkdtemp(prefix="lutin-est-"))
        for cle, valeur in {
            "LUTIN_RACINE": str(tmp / "p"),
            "LUTIN_DONNEES": str(tmp / "d"),
            "LUTIN_MEMOIRE": str(tmp / "m"),
            "LUTIN_SANS_DEMARRAGE": "1",
            "LUTIN_SANS_GARDE": "1",
        }.items():
            os.environ.setdefault(cle, valeur)
        (tmp / "p").mkdir(exist_ok=True)
        from lutin import core as _m  # noqa: F401
        from lutin import engine_bench as bm

        class Flux:
            def __enter__(self):
                return iter(
                    [
                        {
                            "message": {"content": "bonjour"},
                            "done": True,
                            "eval_count": 100,
                            "eval_duration": 2_000_000_000,
                        }
                    ]
                )

            def __exit__(self, *a):
                return False

        class Moteur:
            id, name = "ollama", "Ollama"

            def status(self):
                return {"version": "1"}

            def chat_stream(self, body, timeout=60):
                return Flux()

        r = bm.measure(
            Moteur(), "m", "rapide", 4096, memoire=lambda: {"ram": 2 * 1024**3, "vram": 4 * 1024**3}, estime_go=6.6
        )
        self.assertEqual(r["estimation"]["mesure_go"], 6.0)
        self.assertEqual(r["estimation"]["ecart_pct"], 10.0)


class Avertissement(unittest.TestCase):
    def test_too_big_is_said_before_loading_once(self):
        import os
        import tempfile
        from pathlib import Path
        from unittest import mock

        tmp = Path(tempfile.mkdtemp(prefix="lutin-est2-"))
        for cle, valeur in {
            "LUTIN_RACINE": str(tmp / "p"),
            "LUTIN_DONNEES": str(tmp / "d"),
            "LUTIN_MEMOIRE": str(tmp / "m"),
            "LUTIN_SANS_DEMARRAGE": "1",
            "LUTIN_SANS_GARDE": "1",
        }.items():
            os.environ.setdefault(cle, valeur)
        (tmp / "p").mkdir(exist_ok=True)
        from lutin import core as _m
        from lutin import model_fit, agent

        gros = dict(EXPERTS, id="gros:1b", go=90.0, capacites=["outils"], notes={})
        faux_moteur = mock.Mock(in_memory=lambda m: None)
        evenements = []
        with (
            mock.patch.object(_m, "_CATALOGUE", {"modeles": [gros]}),
            mock.patch.object(model_fit, "ready_profile", lambda: Profil(budget=6, ram=16, ram_libre=8)),
            mock.patch.object(agent, "current_engine", lambda *a, **k: faux_moteur),
        ):
            agent.CARD_WARNED.clear()
            r = {"modele": "gros:1b", "num_ctx": 8192}
            agent._estimate_before_load(r, evenements.append)
            agent._estimate_before_load(r, evenements.append)
        self.assertEqual(len(evenements), 1, "dit une fois, pas à chaque message")
        self.assertIn("Ne tient pas", evenements[0]["texte"])


if __name__ == "__main__":
    unittest.main()
