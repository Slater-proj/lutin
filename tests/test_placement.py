"""The placement planner (lutin.placement, 3.0 E.3, ADR 0056) on a table of machines and models: nothing is lost, no
memory goes past its room, more memory never makes a model slower, each blocker comes with its figures and only when it
is due. And its sentences, in both languages."""

import unittest
from unittest import mock

import context  # noqa: F401
from lutin import disk_room, i18n, machine_probe, placement, placement_texts

GIB, MIB = 1 << 30, 1 << 20


def machine(card=0, memory=32, disk="nvme", *, free=2000, speed=None, card_free=None, memory_free=None, **more):
    cards = []
    if card:
        cards = [
            {
                "name": "Card",
                "vendor": "nvidia",
                "integrated": False,
                "vram_total": round(card * GIB),
                "vram_free": None if card_free is None else round(card_free * GIB),
                "link_speed": None,
                "memory_speed": round(500e9),
            }
        ]
    facts = {
        "system": "windows",
        "cards": cards,
        "memory": {
            "total": memory * GIB,
            "free": None if memory_free is None else round(memory_free * GIB),
            "commit_limit": None,
            "commit_free": None,
            "speed": round(60e9),
        },
        "disk": {"path": "models", "kind": disk, "total": 2000 * GIB, "free": round(free * GIB), "read_speed": speed},
        "unified": False,
        "silent_overflow": True,
    }
    return dict(facts, **more)


def model(dense=2.0, experts=0.0, lazy=0.0, *, table=0.3, longest=131072, layers=40, cache=600, used=8, **more):
    """A model of these sizes in GB; `cache` values per token and layer (keys and values each)."""
    return dict(
        {
            "kind": "model",
            "layers": layers,
            "context": longest,
            "experts": 256 if experts else 0,
            "experts_used": used if experts else 0,
            "bytes": {
                "dense": round(dense * GIB),
                "experts": round(experts * GIB),
                "lazy": round(lazy * GIB),
                "vision": 0,
                "draft": 0,
            },
            "input_bytes": round(table * GIB),
            "tied_output": False,
            "cache": [[cache, cache, 0]] * layers,
            "missing_parts": 0,
            "missing_bytes": 0,
        },
        **more,
    )


PARTS = ("dense", "conversation", "experts", "vision", "overhead")
MACHINES = {
    "large": machine(24, 64),
    "usual": machine(12, 32),
    "modest": machine(4, 32),
    "no card": machine(0, 16),
    "small, hard disk": machine(0, 8, "hdd"),
}
MODELS = {
    "dense 8B": model(4.7),
    "dense 32B": model(19.0),
    "experts 20B": model(1.5, 9.5),
    "experts 35B": model(2.4, 18.1),
    "with a table": model(3.0, 8.0, 11.5),
    "experts 120B": model(4.0, 60.0),
    "experts 400B": model(12.0, 200.0),
}


def planned(facts, on, use="office", **options):
    return placement.plan(facts, on, machine_probe.reserve(on, use), **options)


def codes(plan, blocking=None):
    return [note["code"] for note in plan["notes"] if blocking is None or note["blocks"] == blocking]


class Everywhere(unittest.TestCase):
    """What holds for every model on every machine."""

    def each(self):
        for machine_name, on in MACHINES.items():
            for model_name, facts in MODELS.items():
                with self.subTest(machine=machine_name, model=model_name):
                    yield facts, on, planned(facts, on)

    def test_nothing_is_lost(self):
        for facts, _on, plan in self.each():
            self.assertAlmostEqual(
                plan["vram"]["experts"] + plan["ram"]["experts"] + plan["disk"]["experts"],
                facts["bytes"]["experts"],
                delta=4,
            )
            self.assertAlmostEqual(plan["vram"]["dense"] + plan["ram"]["dense"], facts["bytes"]["dense"], delta=4)
            self.assertEqual(plan["ram"]["lazy"] + plan["disk"]["lazy"], facts["bytes"]["lazy"])

    def test_no_memory_goes_past_its_room(self):
        for _facts, on, plan in self.each():
            for name, total in (("vram", on["cards"][0]["vram_total"] if on["cards"] else 0), ("ram", None)):
                own = plan[name]
                used = sum(
                    own.get(part, 0) for part in ("dense", "conversation", "experts", "vision", "overhead", "lazy")
                )
                if name == "vram" or "memory" not in codes(plan, True):
                    self.assertLessEqual(used, (own["total"] if total is None else total) - own["reserve"] + 4, name)

    def test_more_memory_is_never_slower(self):
        for facts in MODELS.values():
            best = 0.0
            for card in (0, 4, 8, 12, 16, 24, 48, 96, 256):
                plan = planned(facts, machine(card, 64))
                if plan["speed"] and not codes(plan, True):
                    # a longer conversation is read at each token: compared at its best, where it is short
                    self.assertGreaterEqual(plan["speed"][1], best * 0.98, card)
                    best = max(best, plan["speed"][1])
            self.assertGreater(best, 0)

    def test_every_note_has_its_sentence_in_both_languages(self):
        for language in i18n.LANGUAGES:
            with mock.patch.dict("os.environ", {"LUTIN_LANGUE": language}):
                for _facts, _on, plan in self.each():
                    self.assertTrue(placement_texts.summary(plan))
                    for note in placement_texts.told(plan):
                        self.assertNotIn("{}", note["text"])


class Places(unittest.TestCase):
    def test_a_small_model_is_whole_on_a_large_card(self):
        plan = planned(MODELS["dense 8B"], MACHINES["large"])
        self.assertEqual(
            (plan["level"], plan["whole_on_card"], plan["context"], codes(plan)), ("great", True, 32768, [])
        )
        self.assertEqual(plan["ram"]["dense"], round(0.3 * GIB), "the table of the words stays in the memory")

    def test_the_experts_that_do_not_fit_wait_in_the_memory(self):
        plan = planned(MODELS["experts 35B"], MACHINES["usual"])
        self.assertEqual((plan["level"], codes(plan)), ("good", []))
        self.assertEqual(plan["context"], 32768, "the conversation is not cut for experts that can wait elsewhere")
        self.assertGreater(plan["vram"]["experts"], 0)
        self.assertGreater(plan["ram"]["experts"], 0)
        self.assertEqual(plan["disk"]["experts"], 0)

    def test_the_conversation_is_shortened_before_the_card_is_given_up(self):
        facts = model(9.0, cache=2500)
        plan = planned(facts, MACHINES["usual"])
        self.assertTrue(plan["whole_on_card"])
        self.assertLess(plan["context"], 32768)
        self.assertGreaterEqual(plan["context"], placement.FLOOR_CONTEXT)
        self.assertIn("context", codes(plan, False))
        self.assertEqual(plan["wanted_context"], 32768)

    def test_a_few_experts_on_the_disk_do_not_shorten_the_conversation(self):
        """A mixture of experts larger than the memory got the shortest window, to spare megabytes out of gigabytes."""
        for on in (machine(12, 32), machine(0, 32)):
            plan = planned(model(3.0, 60.0), on, context=24576, insist=True)
            self.assertGreater(plan["disk"]["experts"], 0)
            self.assertEqual(plan["context"], 24576)
        heavy = model(3.0, 30.0, cache=6000)  # there, the conversation takes the place of many experts
        self.assertLess(planned(heavy, machine(0, 32), insist=True)["context"], 32768)

    def test_a_comfortable_length_is_tried_before_a_short_one(self):
        self.assertEqual(placement._contexts({"context": 131072}, 24576), [24576, 16384, 8192])
        self.assertEqual(placement._contexts({"context": 131072}, 32768), [32768, 16384, 8192])
        self.assertEqual(placement._contexts({"context": 4096}, 24576), [4096])

    def test_a_dense_model_larger_than_the_card_is_shared_with_the_processor(self):
        plan = planned(MODELS["dense 32B"], machine(16, 64))
        self.assertEqual(plan["level"], "tight")
        self.assertIn("layers", codes(plan, False))
        self.assertGreater(plan["ram"]["dense"], 0)

    def test_the_table_read_on_demand_goes_to_the_ssd(self):
        plan = planned(MODELS["with a table"], MACHINES["usual"])
        self.assertEqual(plan["disk"]["lazy"], round(11.5 * GIB))
        self.assertEqual((plan["disk"]["experts"], codes(plan)), (0, []), "it costs nothing: no warning")
        small = planned(model(3.0, 0, 1.6), MACHINES["usual"])
        self.assertEqual((small["disk"]["lazy"], small["ram"]["lazy"]), (0, round(1.6 * GIB)))
        self.assertIn("lazy_disk", codes(planned(MODELS["with a table"], machine(12, 32, "hdd")), False))

    def test_the_image_encoder_goes_where_there_is_room(self):
        beside = planned(MODELS["dense 8B"], MACHINES["large"], projector=GIB)
        self.assertEqual((beside["vram"]["vision"], beside["ram"]["vision"]), (GIB, 0))
        full = planned(model(9.3, cache=100), MACHINES["usual"], projector=2 * GIB)
        self.assertEqual((full["vram"]["vision"], full["ram"]["vision"]), (0, 2 * GIB))

    def test_a_table_of_words_used_twice_is_on_the_card_too(self):
        facts = model(4.0, table=0.5, tied_output=True)
        plan = planned(facts, MACHINES["large"])
        self.assertEqual((plan["vram"]["dense"], plan["ram"]["dense"]), (4 * GIB, GIB // 2))

    def test_two_cards_are_one_room(self):
        pair = machine(12, 32)
        pair["cards"] = pair["cards"] * 2
        self.assertEqual(planned(MODELS["dense 32B"], pair)["level"], "good")

    def test_a_card_too_small_or_inside_the_processor_is_left_alone(self):
        for card in ({"vram_total": 2 * GIB}, {"integrated": True, "vendor": "intel"}):
            on = machine(8, 32)
            on["cards"][0].update(card)
            plan = planned(MODELS["dense 8B"], on)
            self.assertEqual((plan["vram"]["total"], plan["vram"]["dense"]), (0, 0))

    def test_the_shared_memory_of_a_mac_is_counted_once(self):
        mac = machine(32, 32, unified=True, silent_overflow=False)
        mac["cards"][0].update(vendor="apple", memory_speed=None)
        plan = planned(MODELS["experts 20B"], mac)
        self.assertEqual((plan["whole_on_card"], codes(plan)), (True, []))
        self.assertIn("memory", codes(planned(MODELS["experts 400B"], mac), True))

    def test_the_limit_set_by_the_person_is_a_ceiling(self):
        plan = planned(MODELS["experts 35B"], MACHINES["large"], limit=8 * GIB)
        self.assertLessEqual(
            sum(plan["vram"][part] for part in ("dense", "conversation", "experts", "overhead")), 8 * GIB
        )
        self.assertEqual(plan["ram"]["experts"], 0)

    def test_the_use_of_the_pc_changes_the_plan(self):
        quiet, games = (planned(MODELS["experts 35B"], MACHINES["large"], use) for use in ("nothing", "games"))
        self.assertGreater(quiet["vram"]["experts"], games["vram"]["experts"])


class Blockers(unittest.TestCase):
    def test_the_disk(self):
        facts = MODELS["dense 8B"]
        size = round(4.7 * GIB)
        plan = planned(facts, machine(24, 64, free=5), download=size)
        note = plan["notes"][0]
        self.assertEqual((note["code"], note["blocks"], note["free"]), ("disk", False, 5 * GIB))
        self.assertEqual((note["size"], note["needed"]), (size, size + disk_room.KEPT), "what the download checks")
        # Room is made in a minute: the model is judged as if there were some, and the card says what it takes.
        roomy = planned(facts, machine(24, 64, free=800), download=size)
        self.assertEqual((plan["level"], plan["speed"]), (roomy["level"], roomy["speed"]))
        self.assertEqual(
            codes(planned(facts, machine(24, 64, free=8))), [], "already downloaded: nothing more to write"
        )
        self.assertEqual(codes(planned(facts, machine(24, 64, free=12), download=size)), ["disk_reserve"])

    def test_the_memory(self):
        plan = planned(MODELS["experts 400B"], MACHINES["usual"])
        self.assertEqual(codes(plan, True), ["memory"])
        self.assertGreater(plan["notes"][0]["short"], 0)
        dense = planned(MODELS["dense 32B"], MACHINES["no card"])
        self.assertEqual(codes(dense, True), ["memory"])

    def test_experts_read_from_the_disk(self):
        facts = model(3.0, 35.0)
        for kind, speed, code, blocks in (
            ("nvme", None, "from_disk", False),
            ("nvme", 1.0e9, "slow_disk", False),
            ("ssd", None, "slow_disk", False),
            ("hdd", None, "slow_disk", True),
            ("network", None, "slow_disk", True),
        ):
            plan = planned(facts, machine(12, 32, kind, speed=speed), insist=True)
            note = next(note for note in plan["notes"] if note["code"] in ("from_disk", "slow_disk"))
            self.assertEqual((note["code"], note["blocks"]), (code, blocks), (kind, speed))
        self.assertIn("memory", codes(planned(facts, machine(12, 32), from_disk=False), True))

    def test_an_engine_that_keeps_nothing_in_the_memory(self):
        plan = planned(MODELS["experts 35B"], MACHINES["usual"], experts_in_ram=False)
        self.assertEqual(codes(plan, True), ["engine"])

    def test_too_slow_is_blocked_until_the_person_insists(self):
        facts, on = model(2.0, 60.0, used=64), machine(12, 32)
        on["memory"]["total"] = 48 * GIB
        plan = planned(facts, on)
        self.assertEqual((plan["level"], codes(plan, True)), ("blocked", ["speed"]))
        self.assertIsNotNone(plan["speed"], "the speed is what blocks: it is shown")
        self.assertIn("insist", placement_texts.told(plan)[0]["ways"])
        insisted = planned(facts, on, insist=True)
        self.assertEqual((insisted["level"], codes(insisted, True)), ("tight", []))
        self.assertNotIn("insist", placement_texts.told(insisted)[0]["ways"])

    def test_a_file_that_cannot_answer(self):
        self.assertEqual(codes(planned(model(1.0, kind="projector"), MACHINES["large"]), True), ["part"])
        self.assertEqual(codes(planned(model(4.0, missing_bytes=GIB), MACHINES["large"]), True), ["incomplete"])

    def test_what_is_busy_now_warns_and_does_not_block(self):
        plan = planned(MODELS["dense 8B"], machine(24, 64, card_free=3, memory_free=0.5))
        self.assertEqual((codes(plan), codes(plan, True), plan["level"]), (["card_busy", "memory_busy"], [], "great"))
        on = machine(24, 64)
        on["memory"]["commit_free"] = GIB
        self.assertEqual(codes(planned(MODELS["dense 8B"], on)), ["commit"])


class OpenPrograms(unittest.TestCase):
    def test_experts_make_way_for_the_programs_that_are_open(self):
        """A mixture filled the card to its last free byte, then the screen warned that the card was too busy for the
        very model it advised: a few experts in the memory instead cost little and need no warning."""
        mixture, reserve = model(2.5, 17.5), {"vram": GIB, "ram": 8 * GIB, "disk": 0}
        calm = placement.plan(mixture, machine(12, 32), reserve)
        busy = placement.plan(mixture, machine(12, 32, card_free=10.2, memory_free=30), reserve)
        self.assertNotIn("card_busy", [note["code"] for note in busy["notes"]])
        self.assertLessEqual(sum(busy["vram"][part] for part in PARTS), round(10.2 * GIB))
        self.assertEqual(
            busy["vram"]["experts"] + busy["ram"]["experts"], calm["vram"]["experts"] + calm["ram"]["experts"]
        )

    def test_a_dense_model_still_asks_to_close_programs(self):
        plan = placement.plan(model(9), machine(12, 32, card_free=6), {"vram": GIB, "ram": 8 * GIB, "disk": 0})
        self.assertIn("card_busy", [note["code"] for note in plan["notes"]])


class Speed(unittest.TestCase):
    def test_the_formula(self):
        """A dense model whole on the card: the bytes read at each token over what the card gives."""
        facts = model(4.0, table=0, layers=32, cache=0)
        slow, fast = planned(facts, MACHINES["large"])["speed"]
        self.assertAlmostEqual(fast, 1 / (4 * GIB / (500e9 * 0.75) + 32 * 0.05e-3), places=3)
        self.assertAlmostEqual(slow, 1 / (4 * GIB / (500e9 * 0.75) + 32 * 0.2e-3), places=3)

    def test_a_measure_of_the_machine_corrects_it(self):
        plain, corrected = (planned(MODELS["dense 8B"], MACHINES["large"], calibration=c)["speed"] for c in (1.0, 0.5))
        self.assertAlmostEqual(corrected[0], plain[0] / 2)

    def test_the_cache_of_experts_only_raises_the_best(self):
        without, with_it = (
            planned(MODELS["experts 35B"], MACHINES["usual"], expert_cache=cache)["speed"] for cache in (False, True)
        )
        self.assertEqual(without[0], with_it[0])
        self.assertGreater(with_it[1], without[1])

    def test_a_missing_expert_waits_for_the_link_to_the_card(self):
        """A model over two memories was promised twice its pace: an expert sent to the card goes at the pace of the link."""
        on = machine(24, 64)
        fast, slow = (dict(on, cards=[dict(on["cards"][0], link_speed=link)]) for link in (60e9, 6e9))
        facts = model(2.0, 40.0)
        self.assertGreater(planned(facts, fast)["speed"][0], planned(facts, slow)["speed"][0])
        self.assertGreater(planned(facts, fast)["speed"][1], planned(facts, slow)["speed"][1])
        computed_there = [planned(facts, link, expert_cache=False)["speed"] for link in (fast, slow)]
        self.assertEqual(
            *computed_there, "without the cache the processor computes them: nothing goes through the link"
        )

    def test_a_careful_default_is_said(self):
        self.assertFalse(planned(MODELS["dense 8B"], MACHINES["large"])["estimated"])
        on = machine(24, 64)
        on["cards"][0]["memory_speed"] = None
        self.assertTrue(planned(MODELS["dense 8B"], on)["estimated"])
        self.assertTrue(planned(placement.sketch(5 * GIB), MACHINES["large"])["estimated"])


class Measured(unittest.TestCase):
    """Four models timed on a small card that three of them overflow, in conversations of 8192 tokens."""

    TIMED = (
        ("qwen3:1.7b", 33.9, model(1.260, table=0.163, layers=28, cache=1024)),
        ("qwen3:4b", 11.5, model(2.320, table=0.297, layers=36, cache=1024, tied_output=True)),
        ("qwen3:8b", 5.8, model(4.861, table=0.326, layers=36, cache=1024)),
        ("granite4:tiny-h", 26.5, model(0.531, 3.406, table=0.118, layers=40, cache=51, used=6, tied_output=True)),
    )

    def test_each_speed_is_in_the_range_announced(self):
        on = machine(4, 32)
        on["cards"][0]["memory_speed"], on["memory"]["speed"] = 80e9, 42.6e9
        reserve = {"vram": round(0.6 * GIB), "ram": 4 * GIB, "disk": 0}
        for name, real, facts in self.TIMED:
            if facts["experts"]:
                facts = dict(facts, experts=64)
            slow, fast = placement.plan(
                facts, on, reserve, context=8192, cache_type="f16", left_free=placement.LEFT_BY_FIT
            )["speed"]
            with self.subTest(name):
                self.assertLess(slow, real)
                self.assertGreater(fast, real)

    def test_what_the_engine_leaves_free_is_not_used(self):
        facts, on = MODELS["dense 8B"], MACHINES["modest"]
        plain, left = (planned(facts, on, left_free=free) for free in (0, placement.LEFT_BY_FIT))
        self.assertLess(left["layers_on_card"], plain["layers_on_card"])
        self.assertLess(left["speed"][1], plain["speed"][1])


class UnknownCard(unittest.TestCase):
    def test_a_small_card_is_not_taken_for_a_fast_one(self):
        """Its speed is not known yet: a card of 4 GB is judged near what such cards do (80 to 128 GB/s), a big one as before."""
        speeds = {}
        for size in (4, 8, 24):
            on = machine(card=size)
            on["cards"][0]["memory_speed"] = None
            speeds[size] = placement._card(on)[2]
        self.assertEqual(speeds, {4: 100e9, 8: 200e9, 24: placement.CARD_SPEED["nvidia"]})


class OtherFacts(unittest.TestCase):
    def test_a_sketch_from_the_size(self):
        self.assertEqual(placement.sketch(5 * GIB)["bytes"]["experts"], 0)
        experts = placement.sketch(20 * GIB, active_share=0.1)
        self.assertEqual(experts["bytes"]["experts"], 18 * GIB)
        self.assertEqual(sum(experts["bytes"].values()), 20 * GIB)
        self.assertEqual(planned(experts, MACHINES["usual"])["level"], "good")

    def test_a_sketch_with_what_the_catalogue_knows(self):
        """Qwen4 35B at 36.2 GB: 3.3 read for every token, a table of 11.5 on the disk, the experts for the rest."""
        facts = placement.sketch(
            round(36.2e9), active_share=0.1, lazy=round(11.5e9), core=round(3.3e9), experts=(256, 8)
        )
        self.assertEqual(facts["bytes"]["lazy"], round(11.5e9))
        self.assertEqual(facts["bytes"]["experts"], round(36.2e9) - round(11.5e9) - round(3.3e9))
        self.assertEqual((facts["experts"], facts["experts_used"]), (256, 8))
        plan = placement.plan(facts, machine(12, 32), {"vram": GIB, "ram": 8 * GIB, "disk": 0})
        self.assertEqual(plan["disk"]["lazy"], round(11.5e9))
        self.assertEqual(plan["level"], "good", plan["notes"])

    def test_another_quantisation_of_the_same_model(self):
        other = placement.scaled(MODELS["experts 35B"], 41 * GIB)
        self.assertAlmostEqual(sum(other["bytes"].values()), 41 * GIB, delta=4)
        self.assertAlmostEqual(other["bytes"]["experts"] / other["bytes"]["dense"], 18.1 / 2.4, places=3)
        self.assertEqual(other["cache"], MODELS["experts 35B"]["cache"])


class Sentences(unittest.TestCase):
    def test_the_figures_are_written_as_the_language_wants(self):
        plan = planned(MODELS["dense 8B"], machine(24, 64, free=2), download=round(4.7 * GIB))
        with mock.patch.dict("os.environ", {"LUTIN_LANGUE": "fr"}):
            self.assertEqual(
                placement_texts.told(plan)[0]["text"],
                "Attention\u00a0: il prend 5,0\u00a0Go et il reste 2,1\u00a0Go sur le disque. "
                "Libère de l'espace avant de le télécharger.",
            )
        with mock.patch.dict("os.environ", {"LUTIN_LANGUE": "en"}):
            self.assertEqual(
                placement_texts.told(plan)[0]["text"],
                "Careful: it takes 5.0 GB and 2.1 GB are left on the disk. Free some space before downloading it.",
            )

    def test_where_the_model_goes(self):
        with mock.patch.dict("os.environ", {"LUTIN_LANGUE": "en"}):
            for facts, on, start in (
                ("dense 8B", "large", "Fits entirely on the graphics card: "),
                ("experts 35B", "usual", "Spread over the graphics card and the RAM: "),
                ("dense 8B", "no card", "Runs on the processor, in RAM: "),
            ):
                self.assertTrue(placement_texts.summary(planned(MODELS[facts], MACHINES[on])).startswith(start), start)

    def test_every_code_has_its_ways(self):
        figures = dict.fromkeys(("size", "needed", "free", "left", "reserve", "short", "room", "bytes", "parts"), GIB)
        figures.update(share=0.5, context=8192, wanted=32768, silent=False, speed=1.5, kind="hdd")
        for code in placement_texts.WAYS:
            for blocks in (True, False):
                self.assertTrue(placement_texts.sentence({"code": code, "blocks": blocks, **figures}), code)


if __name__ == "__main__":
    unittest.main()
