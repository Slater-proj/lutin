"""What was measured here corrects what is predicted (lutin.measured_speed, 3.0 E.5): the prediction kept beside a measure,
the correction of the other models of the engine, the measured figure shown for a measured model, and the router that
leaves alone a model measured too slow.

Hermetic: the fictitious machine of tests/test_fit_assistant.py and an engine that is a stand-in."""

import os
import unittest
from unittest import mock

import test_fit_assistant as F  # the fictitious machine and the server (imported as a module: its tests do not run here)

from lutin import engine_metrics, fit_assistant, measured_speed  # noqa: E402
from lutin.agent import engine as agent_engine  # noqa: E402

V, A, OLLAMA, LLAMACPP = F.V, F.A, F.OLLAMA, F.LLAMACPP
DENSE, LARGE = "qwen3:8b", "qwen3:32b"
THEN = {"card": "NVIDIA GeForce RTX 4070", "driver": "566.03"}  # the machine of the first measure


def setUpModule():
    F.setUpModule()


class Known(F.Known):
    def setUp(self):
        super().setUp()
        self.forget()
        self.addCleanup(self.forget)

    def forget(self):
        (A.DATA / engine_metrics.FILE).unlink(missing_ok=True)

    def measured(self, model, speed, predicted=None, engine=OLLAMA, **more):
        engine_metrics.record(
            A.DATA, engine, model, {"ok": True, "tok_s": speed, "premier_jeton_s": 0.4, "prevu": predicted, **more}
        )


class Correction(Known):
    def speeds(self, size=5e9, **more):
        return fit_assistant.verdict(OLLAMA, size, **more)["placement"]["speed"]

    def test_nothing_measured_nothing_corrected(self):
        self.assertEqual(measured_speed.correction("ollama"), {"calibration": 1.0, "calibration_spread": 1.0})
        self.assertIsNone(measured_speed.of_model("ollama", DENSE))

    def test_the_other_models_of_the_engine_follow_the_measure(self):
        before = self.speeds()
        self.measured(DENSE, 30.0, {"tok_s": 60.0, "on_card": True})
        after = self.speeds()
        self.assertAlmostEqual(after[1], before[1] / 2, delta=0.1)
        self.assertAlmostEqual(after[0], before[0] / 2, delta=0.1)
        self.assertEqual(measured_speed.correction("llamacpp")["calibration"], 1.0, "another engine has its own pace")

    def test_a_spread_model_is_corrected_apart(self):
        self.measured(DENSE, 30.0, {"tok_s": 60.0, "on_card": True})
        self.measured(LARGE, 6.0, {"tok_s": 4.0, "on_card": False})
        self.assertEqual(measured_speed.correction("ollama"), {"calibration": 0.5, "calibration_spread": 1.5})

    def test_the_last_measure_of_a_model_counts_and_a_wild_one_is_held(self):
        self.measured(DENSE, 10.0, {"tok_s": 50.0, "on_card": True})
        self.measured(DENSE, 45.0, {"tok_s": 50.0, "on_card": True})
        self.assertAlmostEqual(measured_speed.correction("ollama")["calibration"], 0.9)
        self.measured(DENSE, 0.5, {"tok_s": 50.0, "on_card": True})
        self.assertEqual(measured_speed.correction("ollama")["calibration"], measured_speed.LEAST)

    def test_the_ordinary_answers_correct_it_too_until_a_real_measure(self):
        (A.DATA / measured_speed.SEEN).unlink(missing_ok=True)
        self.addCleanup((A.DATA / measured_speed.SEEN).unlink, True)
        with mock.patch.object(measured_speed, "predict", return_value={"tok_s": 40.0, "on_card": False}):
            measured_speed.saw(OLLAMA, LARGE, 90.0, measured_speed.SEEN_LEAST - 1, 8192)
            self.assertIsNone(measured_speed.of_model("ollama", LARGE), "too short to say anything")
            for speed in (16.0, 14.0, 80.0):
                measured_speed.saw(OLLAMA, LARGE, speed, 400, 8192)
        self.assertEqual(
            measured_speed.of_model("ollama", LARGE)["speed"], 16.0, "the middle one: a wild one is nothing"
        )
        self.assertEqual(measured_speed.correction("ollama"), {"calibration": 1.0, "calibration_spread": 0.4})
        self.assertEqual(measured_speed.correction("llamacpp")["calibration_spread"], 1.0)
        self.measured(LARGE, 20.0, {"tok_s": 40.0, "on_card": False})
        self.assertEqual(measured_speed.correction("ollama")["calibration_spread"], 0.5, "the measure asked for wins")

    def test_a_damaged_file_of_ordinary_answers_stops_nothing(self):
        file = A.DATA / measured_speed.SEEN
        self.addCleanup(file.unlink, True)
        for text in ("[]", "{", '{"ollama|x": 3, "ollama|y": {"last": ["a", null]}}'):
            file.write_text(text, encoding="utf-8")
            self.assertIsNone(measured_speed.of_model("ollama", "x"), text)
            measured_speed.saw(OLLAMA, "x", 12.0, 400, 8192)
            self.assertEqual(measured_speed.of_model("ollama", "x")["speed"], 12.0)

    def test_a_measure_written_in_the_same_clock_tick_as_the_one_before_counts(self):
        file = A.DATA / engine_metrics.FILE
        with mock.patch.object(engine_metrics, "MAX", 1):  # the two files have the same size
            self.measured(DENSE, 10.0, {"tok_s": 50.0, "on_card": True})
            before = file.stat()
            self.assertEqual(measured_speed.of_model("ollama", DENSE)["speed"], 10.0)
            self.measured(DENSE, 45.0, {"tok_s": 50.0, "on_card": True})
            os.utime(file, ns=(before.st_atime_ns, before.st_mtime_ns))
        self.assertEqual((file.stat().st_size, file.stat().st_mtime_ns), (before.st_size, before.st_mtime_ns))
        self.assertEqual(measured_speed.of_model("ollama", DENSE)["speed"], 45.0)

    def test_a_failed_measure_and_one_of_before_correct_nothing(self):
        self.measured(DENSE, None, {"tok_s": 50.0, "on_card": True}, ok=False)
        self.measured(LARGE, 12.0)  # kept before the prediction was
        self.assertEqual(measured_speed.correction("ollama")["calibration"], 1.0)
        self.assertEqual(measured_speed.of_model("ollama", LARGE)["speed"], 12.0)

    def test_a_damaged_file_says_nothing(self):
        (A.DATA / engine_metrics.FILE).write_text('[3, {"moteur": "ollama", "ok": true, "tok_s": "x"}]', "utf-8")
        self.assertEqual(measured_speed.correction("ollama")["calibration"], 1.0)
        self.assertEqual(measured_speed.too_slow("ollama"), set())


class Shown(Known):
    def test_a_measured_model_shows_its_own_figure(self):
        self.measured(DENSE, 41.0)
        here = fit_assistant.verdict(OLLAMA, 5e9, name=DENSE, download=False)
        self.assertEqual(here["placement"]["measured"], 41.0)
        self.assertIn("41", here["texte"])
        self.assertIn("mesurés ici", here["texte"])
        self.assertIsNone(fit_assistant.verdict(OLLAMA, 5e9, name=LARGE, download=False)["placement"]["measured"])

    def test_the_plan_of_an_installed_model_says_it(self):
        self.measured(DENSE, 41.0)
        plan = fit_assistant.full_plan(OLLAMA, DENSE, size=5e9, installed=True)["plan"]
        self.assertEqual((plan["measured"]["speed"], plan["measured"]["first_token_s"]), (41.0, 0.4))
        self.assertIsNone(fit_assistant.full_plan(OLLAMA, DENSE, size=5e9)["plan"]["measured"])


class Predicted(Known):
    def test_the_prediction_is_the_one_without_correction(self):
        first = measured_speed.predict(OLLAMA, DENSE, 4096)
        self.assertTrue(first["on_card"])
        self.assertGreater(first["tok_s"], 1)
        self.measured(DENSE, first["tok_s"] / 2, first)
        self.assertEqual(
            measured_speed.predict(OLLAMA, DENSE, 4096), first, "else each measure would correct the one before"
        )

    def test_a_model_no_one_knows_has_no_prediction(self):
        self.assertIsNone(measured_speed.predict(OLLAMA, "unknown:model", 4096))

    def test_a_measure_keeps_what_was_predicted(self):
        engine = mock.Mock(id="ollama")
        engine.name = "Ollama"
        engine.status.return_value = {"actif": True, "version": "1"}
        engine.models.return_value = {"installes": [DENSE]}
        result = {"ok": True, "tok_s": 20.0, "erreurs": []}
        for prediction, kept in (
            (lambda context: {"tok_s": 40.0, "on_card": context == 4096}, {"tok_s": 40.0, "on_card": True}),
            (mock.Mock(side_effect=OSError), None),
        ):
            with mock.patch.object(engine_metrics.engine_bench, "measure", return_value=dict(result)):
                engine_metrics.launch(A.DATA, engine, DENSE, prevision=prediction, synchrone=True)
            self.assertEqual(engine_metrics.load(A.DATA)[-1]["prevu"], kept)


class Router(Known):
    def test_a_model_measured_too_slow_is_not_picked(self):
        self.measured(LARGE, 1.4)
        self.measured(DENSE, 40.0)
        with (
            mock.patch.object(agent_engine.agent, "engine_state", return_value={"installes": [DENSE, LARGE]}),
            mock.patch.object(A, "video_memory", return_value={"total": 200 << 30}),
        ):
            _installed, avoided, _remote = agent_engine.routing_context()
            self.assertEqual(avoided, {LARGE})


class Watched(Known):
    """The driver, the card or the engine changed since a measure: it is to be redone, and a bad update is named."""

    def now(self, **more):
        patch = mock.patch.object(measured_speed, "today", lambda: {**THEN, **more})
        patch.start()
        self.addCleanup(patch.stop)

    def engine(self, version):
        return mock.Mock(id="ollama", status=lambda: {"version": version})

    def test_nothing_changed_nothing_said(self):
        self.now()
        self.measured(DENSE, 40.0, machine=THEN, version="0.12.0")
        self.assertEqual(measured_speed.to_redo(self.engine("0.12.0"), DENSE), "")
        self.assertEqual(measured_speed.to_redo(self.engine(""), DENSE), "", "a stopped engine has no version")
        self.assertEqual(measured_speed.to_redo(self.engine("0.12.0"), LARGE), "", "never measured")

    def test_another_driver_or_version_calls_for_a_measure(self):
        self.now(driver="581.29")
        self.measured(DENSE, 40.0, machine=THEN, version="0.12.0")
        said = measured_speed.to_redo(self.engine("0.13.1"), DENSE)
        for figure in ("566.03", "581.29", "0.12.0", "0.13.1"):
            self.assertIn(figure, said)

    def test_a_measure_of_before_says_nothing_of_the_machine(self):
        self.now(driver="581.29")
        self.measured(DENSE, 40.0)
        self.measured(LARGE, 40.0, machine="?")
        self.assertEqual(measured_speed.to_redo(self.engine("0.13.1"), DENSE), "")
        self.assertEqual(measured_speed.to_redo(self.engine("0.13.1"), LARGE), "")

    def test_an_update_that_slows_a_model_down_is_named(self):
        self.measured(DENSE, 40.0, machine=THEN, version="b7001")
        self.measured(DENSE, 8.0, machine=THEN, version="b7100")
        self.measured(DENSE, 8.2, machine=THEN, version="b7100")
        said = measured_speed.slower("ollama", DENSE)
        self.assertIn("b7001", said)
        self.assertIn("40,0", said)
        self.measured(DENSE, 39.0, machine=THEN, version="b7200")
        self.assertEqual(measured_speed.slower("ollama", DENSE), "", "the next version repaired it")

    def test_a_smaller_card_is_not_a_bad_update(self):
        self.measured(DENSE, 40.0, machine=THEN, version="b7001")
        self.measured(DENSE, 8.0, machine={"card": "NVIDIA GeForce GTX 1650", "driver": "581.29"}, version="b7100")
        self.assertEqual(measured_speed.slower("ollama", DENSE), "")

    def test_the_measures_of_another_card_correct_nothing(self):
        self.measured(DENSE, 30.0, {"tok_s": 60.0, "on_card": True}, machine=THEN)
        self.assertEqual(measured_speed.correction("ollama", THEN["card"])["calibration"], 0.5)
        self.assertEqual(measured_speed.correction("ollama", "NVIDIA GeForce RTX 5090")["calibration"], 1.0)

    def test_the_plan_of_an_installed_model_says_it(self):
        self.now(driver="581.29")
        self.measured(DENSE, 40.0, machine=THEN)
        measured = fit_assistant.full_plan(OLLAMA, DENSE, size=5e9, installed=True)["plan"]["measured"]
        self.assertIn("581.29", measured["redo"])
        self.assertEqual(measured["slower"], "")


if __name__ == "__main__":
    unittest.main()
