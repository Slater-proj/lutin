"""« Trouver le meilleur réglage » for a mixture-of-experts model on llama.cpp (lutin.llamacpp_tuning, 2.1), and the GGUF
header it reads (lutin.gguf_header).

Against the fake llama-server (tests/fixtures/fake_llama_server.py), whose speed per `--n-cpu-moe` setting is given by
the test: the settings are tried in the written order with the server Lutin would really start, going down stops at the
first that does not start or is slower, the fastest is proposed only when it beats the current setting, nothing is
applied, answers are refused during the search and the server is stopped at its end. A model that is not a mixture of experts,
an external server, the router mode and an old llama-server are refused with the reason, before anything starts."""

import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

import context  # noqa: F401
from lutin import engines, gguf_header, llamacpp_tuning as tuning
from lutin import llamacpp_engine as ml
from lutin.llamacpp_engine import command_line, llamacpp

REAL_POPEN = subprocess.Popen
FAKE = str(Path(__file__).resolve().parent / "fixtures" / "fake_llama_server.py")
MOE = {"general.architecture": "qwen3moe", "qwen3moe.block_count": 40, "qwen3moe.expert_count": 128}


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Header(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp(prefix="lutin-gguf-"))

    def test_the_figures_are_read_past_the_arrays(self):
        path = self.folder / "m.gguf"
        gguf_header.write(
            path,
            {
                "general.architecture": "qwen3moe",
                "tokenizer.ggml.tokens": ["a", "bb", "ccc"] * 1000,
                "qwen3moe.expert_count": 128,
                "qwen3moe.block_count": 48,
            },
        )
        self.assertEqual(
            gguf_header.layers_and_experts(path), {"architecture": "qwen3moe", "layers": 48, "experts": 128}
        )

    def test_a_dense_model_has_no_experts(self):
        path = self.folder / "d.gguf"
        gguf_header.write(path, {"general.architecture": "llama", "llama.block_count": 32})
        self.assertEqual(gguf_header.layers_and_experts(path), {"architecture": "llama", "layers": 32})

    def test_what_is_not_a_readable_gguf_gives_nothing(self):
        good = self.folder / "g.gguf"
        gguf_header.write(good, MOE)
        whole = good.read_bytes()
        for name, data in (
            ("short", b"GGUF"),
            ("other", b"PK\x03\x04" + b"0" * 64),
            ("cut", whole[: len(whole) - 3]),
            ("version", b"GGUF" + (9).to_bytes(4, "little") + whole[8:]),
        ):
            path = self.folder / name
            path.write_bytes(data)
            self.assertEqual(gguf_header.layers_and_experts(path), {}, name)
        self.assertEqual(gguf_header.layers_and_experts(self.folder / "missing.gguf"), {})

    def test_a_huge_length_is_refused_without_reading_it(self):
        path = self.folder / "huge.gguf"
        path.write_bytes(
            b"GGUF"
            + (3).to_bytes(4, "little")
            + (0).to_bytes(8, "little")
            + (1).to_bytes(8, "little")
            + (1 << 40).to_bytes(8, "little")
        )
        self.assertEqual(gguf_header.layers_and_experts(path), {})

    def test_a_layer_or_expert_count_the_setting_would_refuse_is_not_believed(self):
        for name, entries in (
            ("huge", {"llama.block_count": 4294967295}),
            ("above", {"llama.block_count": gguf_header.MAX_LAYERS + 1}),
            ("zero", {"llama.block_count": 0}),
            ("experts", {"llama.block_count": 40, "llama.expert_count": gguf_header.MAX_EXPERTS + 1}),
        ):
            path = self.folder / (name + ".gguf")
            gguf_header.write(path, dict({"general.architecture": "llama"}, **entries))
            found = gguf_header.layers_and_experts(path)
            self.assertNotIn("layers" if name != "experts" else "experts", found, name)
        edge = self.folder / "edge.gguf"
        gguf_header.write(edge, {"general.architecture": "llama", "llama.block_count": gguf_header.MAX_LAYERS})
        self.assertEqual(gguf_header.layers_and_experts(edge)["layers"], 512)

    def test_the_layer_bound_is_the_one_of_the_setting(self):
        from lutin.llamacpp_engine import settings

        self.assertEqual(gguf_header.MAX_LAYERS, settings.MAX_CPU_MOE_LAYERS)

    def test_a_header_that_makes_the_reader_walk_too_many_strings_gives_nothing_at_once(self):
        path = self.folder / "walk.gguf"
        gguf_header.write(
            path,
            {
                "general.architecture": "llama",
                "tokenizer.ggml.tokens": ["a"] * 1000,
                "llama.block_count": 32,
            },
        )
        self.assertEqual(gguf_header.layers_and_experts(path)["layers"], 32)
        with mock.patch.object(gguf_header, "MAX_STRINGS", 999):
            self.assertEqual(gguf_header.layers_and_experts(path), {})
        with mock.patch.object(gguf_header, "MAX_STRINGS", 600):  # two arrays of 500 together exceed it
            gguf_header.write(
                path, {"general.architecture": "llama", "a": ["x"] * 500, "b": ["y"] * 500, "llama.block_count": 32}
            )
            self.assertEqual(gguf_header.layers_and_experts(path), {})
        self.assertLessEqual(gguf_header.MAX_STRINGS, 2_000_000, "bounded by a few seconds of walking at worst")


class Plan(unittest.TestCase):
    def test_the_default_then_the_current_then_fewer_and_fewer(self):
        self.assertEqual(tuning.plan(40, 0), [0, 40, 30, 20, 10])
        self.assertEqual(tuning.plan(40, 12), [0, 12, 40, 30, 20, 10])
        self.assertEqual(tuning.plan(40, 30), [0, 30, 40, 20, 10])
        self.assertEqual(tuning.plan(2, 0), [0, 2, 1], "a setting is tried once")


class Search(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="lutin-tuning-"))
        old = dict(engines.CONTEXT)
        engines.CONTEXT.update(
            donnees=lambda: self.tmp, en_docker=lambda: False, hors_ligne=lambda: False, profil=lambda: None
        )
        self.addCleanup(engines.CONTEXT.update, old)
        self.engine = ml.LlamaCppEngine()
        self.addCleanup(self.engine.stop)
        folder = self.engine.models_folder()
        folder.mkdir(parents=True)
        gguf_header.write(folder / "moe.gguf", MOE)
        gguf_header.write(folder / "dense.gguf", {"general.architecture": "llama", "llama.block_count": 32})
        ml.configure("llamacpp", port=free_port(), variante_installee="cpu", n_cpu_moe=0)
        self.started = []
        for patch in (
            mock.patch.object(self.engine, "server_ready", lambda: Path("llama-server")),
            mock.patch.object(llamacpp.subprocess, "Popen", self.fake),
            mock.patch.object(command_line, "server_help", lambda exe: "--n-cpu-moe N --fit on"),
            mock.patch.dict(os.environ, {}),
        ):
            patch.start()
            self.addCleanup(patch.stop)
        tuning.STATE.update(tuning._blank())

    def fake(self, command, **kw):
        self.started.append(command)
        return REAL_POPEN([sys.executable, FAKE, *command[1:]], **kw)

    def speeds(self, **speeds):
        os.environ["LUTIN_FAUX_MOE_SPEEDS"] = json.dumps({str(k).lstrip("n"): v for k, v in speeds.items()})

    def search(self, current=0):
        layers, now = tuning.check(self.engine, "moe")
        tuning.STATE.update(tuning._blank(), etat="en cours")  # as start() leaves it
        tuning._run(self.engine, "moe", tuning.plan(layers, now), now)
        return tuning.view()

    def tried(self, state):
        return [(t["n_cpu_moe"], t["vitesse"], bool(t["erreur"])) for t in state["essais"]]

    def test_going_down_stops_at_the_first_setting_that_does_not_start_and_the_fastest_is_proposed(self):
        self.speeds(auto=10, n40=10, n30=12.5, n20=15, n10=0)
        state = self.search()
        self.assertEqual(
            self.tried(state),
            [(0, 10.0, False), (40, 10.0, False), (30, 12.5, False), (20, 15.0, False), (10, None, True)],
        )
        self.assertEqual((state["etat"], state["meilleur"]), ("fini", 20))
        self.assertIn("20 couches", state["conseil"])
        self.assertEqual(ml.read_config()["llamacpp"]["n_cpu_moe"], 0, "nothing is applied")
        self.assertIsNone(llamacpp.SERVER["essai_moe"])
        self.assertIsNone(
            llamacpp.SERVER["proc"], "the server is stopped at the end: the next message starts it with the setting"
        )
        commands = [c[c.index("--n-cpu-moe") + 1] if "--n-cpu-moe" in c else "auto" for c in self.started]
        self.assertEqual(commands, ["auto", "40", "30", "20", "10"], "the server Lutin would start, with each setting")

    def test_going_down_stops_once_slower(self):
        self.speeds(auto=8, n40=10, n30=14, n20=12, n10=30)
        state = self.search()
        self.assertEqual([t["n_cpu_moe"] for t in state["essais"]], [0, 40, 30, 20], "10 is never tried")
        self.assertEqual(state["meilleur"], 30)

    def test_the_current_setting_kept_when_nothing_is_clearly_faster(self):
        ml.configure("llamacpp", n_cpu_moe=30)
        self.speeds(auto=9, n30=12, n40=10, n20=12.4, n10=0)
        state = self.search()
        self.assertEqual(state["actuel"], 30)
        self.assertIsNone(state["meilleur"], "12.4 is not 5 % faster than 12")
        self.assertIn("déjà le meilleur", state["conseil"])

    def test_the_default_placement_can_win(self):
        ml.configure("llamacpp", n_cpu_moe=40)
        self.speeds(auto=20, n40=10, n30=9, n20=0, n10=0)
        state = self.search()
        self.assertEqual(state["meilleur"], 0)
        self.assertIn("remets le réglage à 0", state["conseil"])

    def test_nothing_starts(self):
        self.speeds(auto=0, n40=0, n30=0, n20=0, n10=0)
        state = self.search()
        self.assertIsNone(state["meilleur"])
        self.assertIn("Aucun réglage n'a démarré", state["conseil"])

    def test_answers_wait_during_the_search(self):
        self.speeds(auto=10)
        llamacpp.SERVER["essai_moe"] = 0
        self.addCleanup(llamacpp.SERVER.update, {"essai_moe": None})
        with self.assertRaises(ml.EngineError) as refused:
            self.engine.chat({"model": "moe", "messages": [{"role": "user", "content": "x"}], "options": {}}, 10)
        self.assertIn("meilleur réglage", str(refused.exception))
        self.assertEqual(self.started, [], "no server was started for the answer")

    def test_the_search_runs_in_the_background_and_can_be_stopped(self):
        self.speeds(auto=10, n40=10, n30=12, n20=14, n10=16)
        tuning.start(self.engine, "moe", lambda: False)
        tuning.stop()
        deadline = time.time() + 60
        while tuning.view()["etat"] == "en cours" and time.time() < deadline:
            time.sleep(0.1)
        state = tuning.view()
        self.assertEqual(state["etat"], "arrete")
        self.assertLess(len(state["essais"]), 5, "stopped after the setting being measured")
        self.assertIsNone(llamacpp.SERVER["essai_moe"])

    def test_a_search_stopped_early_proposes_nothing(self):
        # Stopped during the first trial: the current setting was never measured, nothing is proposed.
        ml.configure("llamacpp", n_cpu_moe=30)
        self.speeds(auto=40, n30=10, n40=10, n20=10, n10=10)
        real = tuning._speed

        def then_stop(engine, model, count):
            tuning.STATE["arret"] = True
            return real(engine, model, count)

        with mock.patch.object(tuning, "_speed", then_stop):
            state = self.search()
        self.assertEqual((state["etat"], [t["n_cpu_moe"] for t in state["essais"]]), ("arrete", [0]))
        self.assertIsNone(state["meilleur"], "one trial is not a comparison")
        self.assertIn("arrêtée avant la fin", state["conseil"])

    def test_the_engine_stopped_by_something_else_ends_the_search_without_advice(self):
        # An unload, an update or a settings change stops the server during a trial: the figures are not trusted.
        self.speeds(auto=10, n40=10, n30=12, n20=14, n10=16)
        real = tuning._speed

        def stopped_elsewhere(engine, model, count):
            speed = real(engine, model, count)
            if count == 40:
                other = threading.Thread(target=self.engine.stop)
                other.start()
                other.join()
            return speed

        with mock.patch.object(tuning, "_speed", stopped_elsewhere):
            state = self.search()
        self.assertEqual(state["etat"], "arrete")
        self.assertIsNone(state["meilleur"])
        self.assertIn("interrompue", state["conseil"])
        self.assertEqual([t["n_cpu_moe"] for t in state["essais"]], [0, 40], "no setting tried after it")

    def test_the_search_claims_the_engine_before_its_thread_runs(self):
        # Between the check and the thread, an answer could start a server the first trial then kills.
        with mock.patch.object(tuning.threading, "Thread") as thread:
            tuning.start(self.engine, "moe", lambda: False)
        self.addCleanup(tuning.STATE.update, tuning._blank())
        self.addCleanup(llamacpp.SERVER.update, {"essai_moe": None})
        self.assertTrue(thread.return_value.start.called)
        self.assertIsNotNone(llamacpp.SERVER["essai_moe"], "answers are refused from the start")
        tuning.STATE.update(tuning._blank())
        llamacpp.SERVER["essai_moe"] = None
        llamacpp.SERVER["actifs"] = 1
        self.addCleanup(llamacpp.SERVER.update, {"actifs": 0})
        with self.assertRaises(tuning.TuningError):
            tuning.start(self.engine, "moe", lambda: False)
        self.assertIsNone(llamacpp.SERVER["essai_moe"], "an answer under way: nothing claimed")

    def test_the_state_never_stays_running(self):
        self.speeds(auto=10, n40=10, n30=12, n20=14, n10=16)
        with mock.patch.object(tuning, "_summary", side_effect=RuntimeError("boom")):
            state = self.search()
        self.assertNotEqual(state["etat"], "en cours")
        self.assertIsNone(state["meilleur"])
        with (
            mock.patch.object(tuning.threading, "Thread", side_effect=RuntimeError("no thread")),
            self.assertRaises(RuntimeError),
        ):
            tuning.start(self.engine, "moe", lambda: False)
        self.assertEqual(tuning.view()["etat"], "", "a search that never started does not block the next one")
        self.assertIsNone(llamacpp.SERVER["essai_moe"])

    def test_only_the_models_with_experts_are_offered(self):
        # 2.1.0rc3 (maintainer, Docker): a dense Qwen3 4B could be picked, then the search said it had nothing to do.
        (self.engine.models_folder() / "broken.gguf").write_bytes(b"not a GGUF")
        gguf_header.write(self.engine.models_folder() / "proj-mmproj.gguf", MOE)  # a part of a model, never offered
        offered = tuning.candidates(self.engine)
        self.assertEqual(offered, [("broken", False), ("dense", False), ("moe", True)])
        with mock.patch.object(self.engine, "is_external", lambda: True):
            self.assertEqual(
                tuning.candidates(self.engine), [], "an external server: Lutin does not choose its settings"
            )

    def test_a_model_with_an_impossible_layer_count_is_not_tunable(self):
        gguf_header.write(
            self.engine.models_folder() / "odd.gguf",
            {"general.architecture": "qwen3moe", "qwen3moe.block_count": 4294967295, "qwen3moe.expert_count": 128},
        )
        with self.assertRaises(tuning.TuningError) as refused:
            tuning.check(self.engine, "odd")
        self.assertIn("pas un modèle à experts", str(refused.exception))

    def test_refused_with_the_reason_before_anything_starts(self):
        busy = mock.Mock(return_value=True)
        with self.assertRaises(tuning.TuningError) as refused:
            tuning.start(self.engine, "moe", busy)
        self.assertIn("en cours", str(refused.exception))
        with self.assertRaises(tuning.TuningError) as refused:
            tuning.check(self.engine, "dense")
        self.assertIn("pas un modèle à experts", str(refused.exception))
        with (
            mock.patch.object(command_line, "server_help", lambda exe: "--fit on"),
            self.assertRaises(tuning.TuningError) as refused,
        ):
            tuning.check(self.engine, "moe")
        self.assertIn("mets-la à jour", str(refused.exception))
        with mock.patch.object(self.engine, "router_active", lambda: True):
            self.assertRaises(tuning.TuningError, tuning.check, self.engine, "moe")
        with mock.patch.object(self.engine, "is_external", lambda: True):
            self.assertRaises(tuning.TuningError, tuning.check, self.engine, "moe")
        with mock.patch.object(self.engine, "server_ready", lambda: None):
            self.assertRaises(tuning.TuningError, tuning.check, self.engine, "moe")
        self.assertEqual(self.started, [])
        self.assertEqual(tuning.view()["etat"], "")


if __name__ == "__main__":
    unittest.main()
