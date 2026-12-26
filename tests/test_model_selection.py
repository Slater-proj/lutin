import copy
import json
import tempfile
import unittest
from pathlib import Path

import context  # noqa: F401
from lutin import model_catalog, model_selection
from lutin.hardware import Gpu, Profile

CAT = model_catalog.load()


def make_profile(vram=None, ram=32.0, vendor="nvidia"):
    return Profile(
        systeme="windows",
        ram_go=ram,
        ram_libre_go=ram * 0.6,
        gpus=[Gpu("Carte", vendor, vram)] if vram is not None else [],
    )


class Catalogue(unittest.TestCase):
    def test_the_shipped_catalogue_is_valid(self):
        model_catalog.validate(CAT)

    def test_each_role_has_at_least_one_model_and_a_sentence(self):
        for role in model_catalog.ROLES:
            self.assertTrue(
                [
                    m
                    for m in CAT["modeles"]
                    if m["notes"].get(role, 0) >= model_selection.SCORE_THRESHOLD and "outils" in m["capacites"]
                ],
                role,
            )
        for m in CAT["modeles"]:
            self.assertTrue(m["phrase"].endswith("."), m["id"])

    def test_defects_detected(self):
        bad = []
        c = copy.deepcopy(CAT)
        c["modeles"][0].pop("go")
        bad.append(c)
        c = copy.deepcopy(CAT)
        c["modeles"][1]["id"] = c["modeles"][0]["id"]
        bad.append(c)
        c = copy.deepcopy(CAT)
        c["modeles"][0]["capacites"] = ["telepathie"]
        bad.append(c)
        c = copy.deepcopy(CAT)
        c["modeles"][0]["phrase"] = "x" * 200
        bad.append(c)
        c = copy.deepcopy(CAT)
        c["modeles"][0]["notes"] = {"rapide": 11}
        bad.append(c)
        c = copy.deepcopy(CAT)
        c["modeles"][0]["notes"] = {"vision": 7}
        c["modeles"][0]["capacites"] = ["outils"]
        bad.append(c)
        c = copy.deepcopy(CAT)
        next(m for m in c["modeles"] if m.get("avance")).pop("avertissement")
        bad.append(c)
        bad += [{}, {"version": 1, "modeles": []}, {"modeles": [{}]}]
        for c in bad:
            with self.assertRaises(model_catalog.CatalogError):
                model_catalog.validate(c)

    def test_newer_cache_wins_broken_cache_ignored(self):
        with tempfile.TemporaryDirectory() as t:
            cache = Path(t) / "c.json"
            newer = copy.deepcopy(CAT)
            newer["version"] += 1
            cache.write_text(json.dumps(newer), encoding="utf-8")
            self.assertEqual(model_catalog.load(cache)["version"], CAT["version"] + 1)
            cache.write_text("{pas du json", encoding="utf-8")
            self.assertEqual(model_catalog.load(cache)["version"], CAT["version"])
            older = copy.deepcopy(CAT)
            older["version"] = 0
            cache.write_text(json.dumps(older), encoding="utf-8")
            self.assertEqual(model_catalog.load(cache)["version"], CAT["version"])


class Selection(unittest.TestCase):
    def test_property_every_choice_fits_the_budget(self):
        """For any video memory from 0 to 96 GB, no choice exceeds what the machine can carry."""
        for vram in [None] + [v / 2 for v in range(2, 193)]:
            p = make_profile(vram, ram=32)
            for role, c in model_selection.choose(p, CAT).items():
                if c is None:
                    continue
                # A "partial" expert model: the full card, the rest of the experts in the RAM of the machine once quiet, minus the
                # system reserve, and everything that is not an expert (plus the conversation) on the card.
                limit = p.budget_go() + (
                    max(0.0, model_selection.ram_when_quiet(p) - model_selection.RAM_RESERVE_GB)
                    if c.tient == "partiel"
                    else 0
                )
                self.assertLessEqual(c.memoire_go, limit + 0.1, f"{vram} Go / {role} : {c.id} dépasse")
                if c.tient == "partiel":
                    base = model_selection.required_memory_gb(c.modele, c.num_ctx) - c.modele[
                        "go"
                    ] * model_selection.expert_share(c.modele)
                    self.assertLessEqual(
                        base,
                        p.budget_go() + 1e-6,
                        f"{vram} Go / {role} : {c.id} ne garde pas l'essentiel sur la carte",
                    )
                self.assertIn("outils", c.modele["capacites"])
                self.assertGreaterEqual(c.modele["notes"][role], model_selection.SCORE_THRESHOLD)
                self.assertGreaterEqual(c.num_ctx, 1024)

    def test_property_more_memory_never_a_worse_rated_model(self):
        for role in ("polyvalent", "code", "creatif"):
            previous = 0
            for vram in range(4, 97, 2):
                c = model_selection.choose(make_profile(vram), CAT)[role]
                note = c.modele["notes"][role] if c else 0
                self.assertGreaterEqual(
                    note, previous - 1, f"{vram} Go {role}"
                )  # tolerance 1: a partial model can give way
                previous = max(previous, note)

    def test_polyvalent_exists_from_8_gb(self):
        for vram in (8, 12, 16, 24, 48):
            self.assertIsNotNone(model_selection.choose(make_profile(vram), CAT)["polyvalent"], vram)

    def test_modest_machine_without_gpu_has_an_honest_choice(self):
        c = model_selection.choose(make_profile(None, ram=16), CAT)
        self.assertEqual(c["polyvalent"].tient, "cpu")
        self.assertLessEqual(c["polyvalent"].modele["go"], 9.6)
        tiny = model_selection.choose(make_profile(None, ram=4), CAT)
        self.assertTrue(all(x is None or x.modele["go"] < 2.5 for x in tiny.values()))

    def test_24_gb_card_takes_a_big_model_and_a_fast_light_one(self):
        c = model_selection.choose(make_profile(24), CAT)
        self.assertGreaterEqual(c["polyvalent"].modele["go"], 13)
        self.assertGreaterEqual(c["code"].modele["notes"]["code"], 8)
        self.assertLessEqual(c["rapide"].memoire_go, 20.4)
        self.assertIn("vision", c["vision"].modele["capacites"])

    def test_a_model_without_filter_is_never_chosen_automatically(self):
        for vram in (8, 24, 48, 96):
            for c in model_selection.choose(make_profile(vram), CAT).values():
                self.assertFalse(c and c.modele.get("avance"))

    def test_list_hides_advanced_unless_option(self):
        without = [x["modele"]["id"] for x in model_selection.list_models(make_profile(24), CAT)]
        with_adv = [x["modele"]["id"] for x in model_selection.list_models(make_profile(24), CAT, avance=True)]
        self.assertFalse([i for i in without if "abliterated" in i])
        self.assertTrue([i for i in with_adv if "abliterated" in i])

    def test_list_marks_what_does_not_fit(self):
        by_id = {x["modele"]["id"]: x for x in model_selection.list_models(make_profile(8), CAT)}
        self.assertIsNone(by_id["llama3.3:70b"]["tient"])
        self.assertEqual(by_id["qwen3:4b"]["tient"], "gpu")

    def test_moe_spills_into_ram_and_says_so(self):
        c = model_selection.best_context(
            next(m for m in CAT["modeles"] if m["id"] == "qwen3:30b"), budget_go=14, ram_libre_go=30
        )
        self.assertEqual(c[2], "partiel")
        self.assertIsNone(
            model_selection.best_context(
                next(m for m in CAT["modeles"] if m["id"] == "qwen3:32b"), budget_go=14, ram_libre_go=60
            ),
            "un modèle dense ne déborde pas",
        )

    def test_a_moe_fits_if_the_card_keeps_the_essentials_and_measured_ram_the_rest(self):
        """Maintainer's request (2026-11-20): consistent with the measured machine. RTX 4090 (24 GB) and 32 GB of RAM, 22 free."""
        by_id = {m["id"]: m for m in CAT["modeles"]}
        budget = 24 * 0.85
        ctx, need, fits = model_selection.best_context(by_id["qwen3.6:35b"], budget, 22)
        self.assertEqual(
            (fits, ctx), ("partiel", 32768), "22,6 Go : un peu d'experts en mémoire vive, et toute la conversation"
        )
        self.assertLessEqual(need - budget, 22 - model_selection.RAM_RESERVE_GB)
        self.assertIsNone(
            model_selection.best_context(by_id["qwen3-next:80b"], budget, 22),
            "50 Go : 30 en mémoire vive, il n'y en a que 20 de disponibles",
        )
        self.assertIsNone(model_selection.best_context(by_id["gpt-oss:120b"], budget, 22))
        self.assertEqual(
            model_selection.best_context(by_id["qwen3-next:80b"], budget, 52)[2],
            "partiel",
            "avec 64 Go (52 libres), il tient",
        )

    def test_a_moe_spills_only_if_the_engine_can(self):
        m = next(m for m in CAT["modeles"] if m["id"] == "qwen3.6:35b")
        self.assertEqual(model_selection.best_context(m, 20.4, 22)[2], "partiel")
        self.assertIsNone(model_selection.best_context(m, 20.4, 22, experts_en_ram=False))
        roles = model_selection.choose(make_profile(24, ram=32), CAT, experts_en_ram=False)
        self.assertFalse(
            [c for c in roles.values() if c is not None and c.tient == "partiel"],
            "aucun choix ne compte sur des experts en mémoire vive",
        )

    def test_what_is_not_an_expert_stays_on_the_card(self):
        m = next(m for m in CAT["modeles"] if m["id"] == "qwen3-next:80b")
        self.assertIsNone(
            model_selection.best_context(m, 2.0, 500),
            "même avec beaucoup de mémoire vive, l'attention et la conversation doivent tenir sur la carte",
        )
        self.assertEqual(
            model_selection.expert_share({"params_b": 32, "actifs_b": 32}), 0.0, "un modèle dense n'a pas d'experts"
        )
        self.assertAlmostEqual(model_selection.expert_share(m), 1 - 3.9 / 79.7)

    def test_the_longest_conversation_that_still_fits(self):
        m = next(
            m for m in CAT["modeles"] if m["id"] == "glm-4.7-flash:latest"
        )  # 105 MB per thousand tokens: the conversation weighs
        wide = model_selection.best_context(m, 10.2, 40)
        tight = model_selection.best_context(m, 10.2, 12.5)
        self.assertEqual((wide[2], tight[2]), ("partiel", "partiel"))
        self.assertGreater(wide[0], tight[0], "moins de mémoire vive : une conversation plus courte plutôt que rien")

    def test_a_moe_prefers_a_few_experts_in_ram_to_a_short_conversation(self):
        m = next(
            m for m in CAT["modeles"] if m["id"] == "gemma4:26b"
        )  # 19 GB and a heavy conversation: on 20.4 GB, the card alone leaves 8,192 tokens
        self.assertEqual(model_selection.best_context(m, 20.4, 22, experts_en_ram=False)[::2], (8192, "gpu"))
        ctx, _, fits = model_selection.best_context(m, 20.4, 22)
        self.assertEqual(fits, "partiel")
        self.assertGreaterEqual(ctx, model_selection.COMFORT_CTX)
        self.assertEqual(
            model_selection.best_context(m, 20.4, 2)[::2],
            (8192, "gpu"),
            "sans mémoire vive libre, la carte seule reste le choix",
        )

    def test_default_and_total_to_download(self):
        c = model_selection.choose(make_profile(24), CAT)
        ticked = model_selection.default_choice(c)
        self.assertEqual(ticked[0], "polyvalent")
        listing, total = model_selection.to_download(c, ["polyvalent", "rapide", "code"])
        self.assertEqual(len({x.id for x in listing}), len(listing), "pas de doublon")
        self.assertAlmostEqual(total, sum(x.modele["go"] for x in listing), places=1)
        _, nothing = model_selection.to_download(c, ["polyvalent"], deja_installes=[c["polyvalent"].id])
        self.assertEqual(nothing, 0)


if __name__ == "__main__":
    unittest.main()
