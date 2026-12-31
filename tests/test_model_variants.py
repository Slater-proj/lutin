import unittest

import context  # noqa: F401
from lutin import low_end_mode, model_variants
from lutin.hardware import Gpu, Profile


def bloc(name, tag, size):
    return (
        f'<div class="group px-4 py-3"><a href="/library/{name}:{tag}" class="md:hidden flex flex-col space-y-[6px] group"><div class="flex items-center font-medium">'
        f'<span class="group-hover:underline">{name}:{tag}</span></div><div><span><span class="font-mono"> abc123</span> &nbsp;·&nbsp; {size} &nbsp;·&nbsp; 40K context window &nbsp;·&nbsp; '
        f'Text input</span></div></a><div class="hidden md:flex"><a href="/library/{name}:{tag}" class="group-hover:underline">{name}:{tag}</a></div></div>'
    )


PAGE = "".join(
    [
        bloc("qwen3", "8b", "5.2GB"),
        bloc("qwen3", "8b-q4_K_M", "5.2GB"),
        bloc("qwen3", "8b-q8_0", "8.9GB"),
        bloc("qwen3", "8b-fp16", "16GB"),
        bloc("qwen3", "8b-instruct-2507", "5.0GB"),
        bloc("qwen3", "4b", "2.5GB"),
        bloc("qwen3", "4b-q8_0", "4.4GB"),
        bloc("qwen3", "4b-q4_K_M", "2.6GB"),
        bloc("qwen3", "0.6b-q8_0", "639MB"),
        bloc("autre", "8b-q8_0", "9GB"),
    ]
)


class Reading(unittest.TestCase):
    def test_variants_of_a_model(self):
        r = model_variants.parse(PAGE, "qwen3", "8b")
        self.assertEqual(r["defaut"], {"id": "qwen3:8b", "go": 5.2})
        self.assertEqual(
            [(v["precision"], v["go"], v["defaut"]) for v in r["variantes"]],
            [("q4_K_M", 5.2, True), ("q8_0", 8.9, False), ("fp16", 16.0, False)],
            "triées par taille ; « instruct-2507 » n'est pas une précision ; l'autre modèle est ignoré",
        )
        self.assertEqual(r["variantes"][1]["id"], "qwen3:8b-q8_0")

    def test_the_default_variant_tolerates_a_small_rounding_gap(self):
        r = model_variants.parse(PAGE, "qwen3", "4b")
        self.assertTrue(
            next(v for v in r["variantes"] if v["precision"] == "q4_K_M")["defaut"], "2,5 contre 2,6 Go : c'est la même"
        )
        self.assertFalse(next(v for v in r["variantes"] if v["precision"] == "q8_0")["defaut"])

    def test_unrecognisable_page_or_without_variants(self):
        self.assertEqual(model_variants.parse("<html>rien</html>", "qwen3", "8b"), {"defaut": None, "variantes": []})
        self.assertEqual(model_variants.parse(None, "qwen3", "8b"), {"defaut": None, "variantes": []})

    def test_megabytes(self):
        r = model_variants.parse(PAGE, "qwen3", "0.6b")
        self.assertEqual(r["variantes"][0]["go"], 0.64)

    def test_listing_uses_the_cache_and_refuses_names_without_size_or_already_precise(self):
        model_variants.CACHE.clear()
        calls = []

        def http(url):
            calls.append(url)
            return 200, {}, PAGE.encode("utf-8")

        self.assertEqual(len(model_variants.list_variants("qwen3:8b", http=http)["variantes"]), 3)
        model_variants.list_variants("qwen3:4b", http=http)
        self.assertEqual(calls, ["https://ollama.com/library/qwen3/tags"], "une seule lecture par modèle")
        for bad in ("qwen3", "qwen3:8b-q8_0", "huihui_ai/qwen3-abliterated:4b-q8_0", "", "qwen3:8b:q8", "a/b/c:8b"):
            with self.assertRaises(ValueError, msg=bad):
                model_variants.list_variants(bad, http=http)
        model_variants.CACHE.clear()
        with self.assertRaises(OSError):
            model_variants.list_variants("qwen3:8b", http=lambda u: (500, {}, b""))
        with self.assertRaises(OSError):
            model_variants.list_variants("zzz:8b", http=lambda u: (200, {}, PAGE.encode("utf-8")))
        model_variants.CACHE.clear()

    def test_the_size_of_a_model_of_experts_has_a_dash(self):
        """The first model recommended on many machines said that its precisions were not known."""
        model_variants.CACHE.clear()
        self.addCleanup(model_variants.CACHE.clear)
        page = (
            bloc("qwen4", "35b-a3b", "37GB")
            + bloc("qwen4", "35b-a3b-q4_K_M", "24GB")
            + bloc("qwen4", "35b-q8_0", "9GB")
        )
        found = model_variants.list_variants("qwen4:35b-a3b", http=lambda url: (200, {}, page.encode("utf-8")))
        self.assertEqual([v["id"] for v in found["variantes"]], ["qwen4:35b-a3b-q4_K_M"])
        for bad in ("qwen4:35b-a3b-q4_K_M", "qwen4:35b-a3b-f16", "qwen4:35b-fp32"):
            with self.assertRaises(ValueError, msg=bad):
                model_variants.list_variants(bad)

    def test_models_without_an_author_filter_also_have_their_variants(self):
        page = (
            bloc("huihui_ai/qwen3-abliterated", "4b", "2.5GB")
            + bloc("huihui_ai/qwen3-abliterated", "4b-q8_0", "4.3GB")
            + bloc("huihui_ai/qwen3-abliterated", "4b-v2-q8_0", "4.3GB")
        )
        page = page.replace('href="/library/huihui_ai', 'href="/huihui_ai')
        r = model_variants.parse(page, "huihui_ai/qwen3-abliterated", "4b")
        self.assertEqual(
            [(v["precision"], v["id"]) for v in r["variantes"]],
            [("q8_0", "huihui_ai/qwen3-abliterated:4b-q8_0")],
            "la variante « v2 » n'est pas une précision",
        )
        addresses = []
        model_variants.CACHE.clear()
        model_variants.list_variants(
            "huihui_ai/qwen3-abliterated:4b", http=lambda u: (addresses.append(u), (200, {}, page.encode("utf-8")))[1]
        )
        self.assertEqual(addresses, ["https://ollama.com/huihui_ai/qwen3-abliterated/tags"])
        model_variants.CACHE.clear()

    def test_each_precision_has_its_explanation(self):
        for p in ("q4_K_M", "q5_K_M", "q6_K", "q8_0", "fp16", "q3_K_S"):
            self.assertTrue(model_variants.describe(p).endswith("."), p)
        self.assertNotEqual(model_variants.describe("q4_K_M"), model_variants.describe("q8_0"))


CPU = Profile(systeme="linux", ram_go=32.0, ram_libre_go=13.0, gpus=[])
BIG = Profile(systeme="linux", ram_go=64.0, ram_libre_go=40.0, gpus=[Gpu("RTX", "nvidia", 24)])


class MachineAdvice(unittest.TestCase):
    def test_machine_without_graphics_card(self):
        advice = low_end_mode.advice(CPU, {"num_ctx": 24576, "reflexion": True})
        self.assertEqual({x["cle"]: x["conseille"] for x in advice}, {"num_ctx": 12288, "reflexion": False})
        self.assertEqual(
            low_end_mode.apply(CPU, {"num_ctx": 24576, "reflexion": True}), {"num_ctx": 12288, "reflexion": False}
        )

    def test_nothing_to_advise_when_settings_suit_or_the_machine_is_big(self):
        self.assertEqual(low_end_mode.advice(CPU, {"num_ctx": 8192, "reflexion": False}), [])
        self.assertEqual(low_end_mode.advice(BIG, {"num_ctx": 24576, "reflexion": True}), [])
        self.assertEqual(low_end_mode.advice(None, {"num_ctx": 24576}), [])
        self.assertEqual(low_end_mode.apply(BIG, {"num_ctx": 24576}), {})
        self.assertEqual(
            [x["cle"] for x in low_end_mode.advice(CPU, {"num_ctx": 8192, "reflexion": True})],
            ["reflexion"],
            "un seul réglage à changer",
        )


if __name__ == "__main__":
    unittest.main()
