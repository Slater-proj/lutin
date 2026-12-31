"""« Optimiser (5 min) » (lutin.llamacpp_sweep) and the tightest moment of the memory (lutin.memory_peak), 3.0 E.4 and E.5: one
change at a time over the best so far, a change kept only when it pays, nothing applied without the person, and options the
server refuses later left out by themselves. Against the fake llama-server of tests/test_llamacpp_tuning.py."""

import time
import unittest
from unittest import mock

import test_llamacpp_tuning as S  # its fake server and its folders (imported as a module: its tests do not run here)

from lutin import api_v1, engines, gguf_header, llamacpp_sweep as sweep, measured_speed, memory_peak
from lutin import llamacpp_engine as ml
from lutin import llamacpp_tuning as tuning
from lutin.api_v1.routing import ApiError, Request
from lutin.llamacpp_engine import command_line, llamacpp

HELP = "--n-cpu-moe N --fit on\n--ubatch-size N\n--spec-type none,draft-mtp,ngram-cache"
AHEAD = {"general.architecture": "glm4moe", "glm4moe.block_count": 47, "glm4moe.nextn_predict_layers": 1}


class Options(unittest.TestCase):
    def test_the_measured_options_take_the_place_of_the_usual_ones(self):
        usual = ["llama-server", "--spec-type", "ngram-cache", "--ubatch-size", "512", "-c", "8192"]
        self.assertEqual(
            command_line.with_measured(usual, {"ubatch": 2048, "mtp": True}, HELP),
            ["llama-server", "-c", "8192", "--ubatch-size", "2048", "--spec-type", "draft-mtp"],
        )
        self.assertEqual(command_line.with_measured(usual, {}, HELP), usual)
        self.assertEqual(
            command_line.with_measured(usual, {"ubatch": 2048, "mtp": True}, "--spec-type none,ngram-cache"),
            usual,
            "an older server keeps what it knows",
        )

    def test_only_known_values_are_kept(self):
        self.assertEqual(sweep.clean({"ubatch": 2048, "mtp": True, "x": 1}), {"ubatch": 2048, "mtp": True})
        self.assertEqual(sweep.clean({"partage": 0.5}), {"partage": 0.5})
        for wrong in (
            {"partage": 0.7},
            {"partage": "0.5 --host"},
            None,
            [],
            {"ubatch": "2048; rm"},
            {"ubatch": 7},
            {"mtp": "yes"},
        ):
            self.assertEqual(sweep.clean(wrong), {}, wrong)

    def test_the_share_of_the_experts_is_asked_only_of_a_server_that_knows_it(self):
        usual = ["llama-server", "--moe-cache-fit", "-c", "8192"]
        known = command_line.with_measured(usual, {"partage": 0.95}, HELP + "\n--moe-cache-cpu-share F")
        self.assertEqual(known, [*usual, "--moe-cache-cpu-share", "0.95"])
        self.assertEqual(command_line.with_measured(usual, {"partage": 0.95}, HELP), usual)

    def test_a_change_must_gain_on_what_it_is_for_and_lose_nothing_elsewhere(self):
        before = {"ecriture": 20.0, "lecture": 400}
        batch, ahead = {"ubatch": 2048}, {"mtp": True}
        self.assertTrue(sweep.better(batch, {"ecriture": 19.8, "lecture": 900}, before))
        self.assertFalse(sweep.better(batch, {"ecriture": 15.0, "lecture": 900}, before), "the card overflowed")
        self.assertFalse(sweep.better(batch, {"ecriture": 30.0, "lecture": 400}, before))
        self.assertFalse(sweep.better(batch, {"ecriture": 20.0, "lecture": None}, before), "nothing says it is faster")
        self.assertTrue(sweep.better(ahead, {"ecriture": 31.0, "lecture": 400}, before))
        self.assertFalse(sweep.better(ahead, {"ecriture": 20.5, "lecture": 400}, before))

    def test_a_file_says_whether_its_model_guesses_ahead(self):
        folder = S.Path(S.tempfile.mkdtemp(prefix="lutin-ahead-"))
        gguf_header.write(folder / "a.gguf", AHEAD)
        gguf_header.write(folder / "b.gguf", S.MOE)
        self.assertTrue(gguf_header.guesses_ahead(folder / "a.gguf"))
        self.assertFalse(gguf_header.guesses_ahead(folder / "b.gguf"))
        self.assertNotIn("ahead", gguf_header.layers_and_experts(folder / "a.gguf"))


class Sweep(S.Search):
    def setUp(self):
        super().setUp()
        gguf_header.write(self.engine.models_folder() / "ahead.gguf", AHEAD)
        for patch in (
            mock.patch.object(command_line, "server_help", lambda exe: HELP),
            mock.patch.dict(engines.ENGINES, {"llamacpp": self.engine}),
            mock.patch.object(memory_peak.health, "video_memory", lambda: {"libre": 5}),
        ):
            patch.start()
            self.addCleanup(patch.stop)
        self.addCleanup(llamacpp.SERVER.update, {"mesures_refuse": frozenset(), "essai_options": None})

    def run_with(self, figures, model="ahead"):
        """The search with the figures of each set of options; an exception in the place of figures: it did not start."""
        asked = []

        def measure(engine, name, options):
            asked.append(dict(options))
            found = figures[tuple(sorted(options))[-1] + str(options.get("ubatch", "")) if options else ""]
            if isinstance(found, Exception):
                raise found
            return {"ecriture": found[0], "lecture": found[1], "ram_libre": 9, "vram_libre": 5}

        with mock.patch.object(sweep, "_figures", measure):
            sweep.start(self.engine, model, lambda: False)
            end = time.monotonic() + 20
            while tuning.running() and time.monotonic() < end:
                time.sleep(0.02)
        return tuning.view(), asked

    def test_each_change_is_tried_over_the_best_so_far(self):
        state, asked = self.run_with(
            {"": (20.0, 400), "ubatch1024": (20.0, 700), "ubatch2048": (12.0, 900)}, model="dense"
        )
        self.assertEqual(asked, [{}, {"ubatch": 1024}, {"ubatch": 2048}], "a dense model without such layers")
        self.assertEqual(state["meilleur"]["options"], {"ubatch": 1024}, "2,048 slowed the writing down")
        self.assertIn("lu 1,8 fois plus vite", state["conseil"])
        self.assertIsNone(llamacpp.SERVER["essai_moe"], "the engine is given back")
        self.assertEqual(sweep.options_kept(self.engine), {}, "nothing is applied by itself")

    def test_a_mixture_of_experts_over_two_memories_has_its_share_measured(self):
        with (
            mock.patch.object(command_line, "server_help", lambda exe: HELP + "\n--moe-cache-cpu-share F"),
            mock.patch.object(sweep, "experts_cached", lambda engine, path: True),
            mock.patch.object(
                sweep,
                "_figures",
                lambda engine, name, options: {
                    "ecriture": {0.5: 21.0, 0.95: 12.0}.get(options.get("partage"), 15.0),
                    "lecture": 500,
                    "ram_libre": 9,
                    "vram_libre": 5,
                },
            ),
        ):
            sweep.start(self.engine, "dense", lambda: False)
            end = time.monotonic() + 20
            while tuning.running() and time.monotonic() < end:
                time.sleep(0.02)
        state = tuning.view()
        self.assertEqual([t["options"] for t in state["essais"]], [{}, {"partage": 0.5}, {"partage": 0.95}])
        self.assertEqual(state["meilleur"]["options"], {"partage": 0.5})

    def test_a_model_that_guesses_ahead_tries_it_too(self):
        state, asked = self.run_with(
            {"": (20.0, 400), "ubatch1024": S.tuning.TuningError("no"), "ubatch2048": (20.0, 410), "mtp": (33.0, 400)}
        )
        self.assertEqual(asked[-1], {"mtp": True})
        self.assertEqual(state["meilleur"]["options"], {"mtp": True})
        self.assertEqual([bool(t["erreur"]) for t in state["essais"]], [False, True, False, False])

    def test_nothing_better_changes_nothing_and_a_model_that_does_not_start_ends_at_once(self):
        state, _asked = self.run_with(
            {"": (20.0, 400), "ubatch1024": (20.0, 405), "ubatch2048": (20.0, 390)}, model="dense"
        )
        self.assertIsNone(state["meilleur"])
        self.assertIn("déjà les meilleurs", state["conseil"])
        ml.configure("llamacpp", mesures={"dense": {"ubatch": 2048}})
        self.addCleanup(ml.configure, "llamacpp", mesures={})
        state, _asked = self.run_with(
            {"": (20.0, 400), "ubatch1024": (20.0, 405), "ubatch2048": (20.0, 390)}, model="dense"
        )
        self.assertIn("reviens à eux", state["conseil"], "what was applied before is worth nothing any more")
        state, asked = self.run_with({"": RuntimeError("out of memory")}, model="dense")
        self.assertEqual(asked, [{}])
        self.assertIn("out of memory", state["conseil"])

    def test_no_trial_begins_past_the_budget(self):
        with mock.patch.object(sweep, "BUDGET_S", 0):
            _state, asked = self.run_with({"": (20.0, 400)}, model="dense")
        self.assertEqual(asked, [{}])

    def test_what_the_person_applies_goes_to_that_model_and_can_be_forgotten(self):
        self.run_with({"": (20.0, 400), "ubatch1024": (20.0, 700), "ubatch2048": (20.0, 1200)}, model="dense")
        sweep.apply(self.engine)
        self.assertEqual(sweep.options_kept(self.engine)["dense"]["ubatch"], 2048)
        self.engine.start("dense", 4096)
        self.assertEqual(self.started[-1][self.started[-1].index("--ubatch-size") + 1], "2048")
        self.engine.start("moe", 4096)
        self.assertNotIn("--ubatch-size", self.started[-1], "another model keeps its own")
        sweep.forget(self.engine, "dense")
        self.engine.start("dense", 4096)
        self.assertNotIn("--ubatch-size", self.started[-1])

    def test_options_refused_later_are_left_out_by_themselves(self):
        ml.configure("llamacpp", mesures={"ahead": {"mtp": True}}, speculation_ngram=False)
        with mock.patch.dict(S.os.environ, {"LUTIN_FAUX_SANS_SPEC": "1"}):
            self.engine.start("ahead", 4096)
        servers = [command for command in self.started if "-m" in command]
        self.assertEqual(len(servers), 2)
        self.assertNotIn("--spec-type", self.started[-1])
        self.assertFalse(sweep.in_use(self.engine, "ahead"), "the page says that they are not in use")
        self.assertTrue(sweep.in_use(self.engine, "dense"), "another model keeps its own")
        found = sweep._figures(self.engine, "ahead", {"ubatch": 1024})
        self.assertGreater(found["ecriture"], 0, "a search asks again what was refused before")
        self.assertTrue(sweep.in_use(self.engine, "ahead"))

    def test_the_figures_come_from_the_server_lutin_starts(self):
        found = sweep._figures(self.engine, "dense", {"ubatch": 1024})
        self.assertIn("--ubatch-size", self.started[-1])
        self.assertGreater(found["ecriture"], 0)
        self.assertIn("ram_libre", found)

    def test_the_route_says_the_search_and_refuses_what_makes_no_sense(self):
        ask = lambda body: api_v1.llamacpp_sweep_start(Request(None, params={}, query={}, body=body))  # noqa: E731
        for wrong in ({}, {"model": ""}, {"apply": False}, {"model": "a", "stop": True}, {"forget": 3}):
            with self.assertRaises(ApiError) as caught:
                ask(wrong)
            self.assertEqual(caught.exception.status, 400, wrong)
        with self.assertRaises(ApiError):
            ask({"apply": True})
        self.run_with({"": (20.0, 400), "ubatch1024": (20.0, 700), "ubatch2048": (20.0, 710)}, model="dense")
        view = api_v1.llamacpp_sweep_state(None)
        self.assertEqual((view["state"], view["model"], len(view["trials"])), ("done", "dense", 3))
        self.assertEqual(view["best"]["batch"], 1024)
        self.assertEqual(view["best"]["before"], {"writing": 20.0, "reading": 400})
        self.assertEqual(api_v1.llamacpp_tuning_state(None)["state"], "idle", "the search of the experts did not run")
        self.assertEqual(ask({"apply": True})["kept"]["dense"]["batch"], 1024)
        self.assertEqual(ask({"forget": "dense"})["kept"], {})


# The tests of the parent class are run by its own file.
for _name in [name for name in dir(S.Search) if name.startswith("test_")]:
    setattr(Sweep, _name, None)


class Peak(unittest.TestCase):
    def test_the_least_free_memory_is_kept(self):
        ram, card = iter([{"libre": 9}, {"libre": 4}, {"libre": 7}]), iter([None, OSError(), {"libre": 3}])

        def read(source):
            value = next(source, None)
            if isinstance(value, Exception):
                raise value
            return value

        with memory_peak.Watch(lambda: read(ram), lambda: read(card), every=0.01) as seen:
            time.sleep(0.2)
        self.assertEqual(seen.result(), {"ram_libre": 4, "vram_libre": 3})

    def test_a_measure_of_before_has_none(self):
        self.assertIsNone(measured_speed.tightest({}))
        self.assertIsNone(measured_speed.tightest({"serre": {"ram_libre": None, "vram_libre": None}}))
        self.assertEqual(measured_speed.tightest({"serre": {"ram_libre": 5}}), {"ram": 5, "vram": None})


if __name__ == "__main__":
    unittest.main()
