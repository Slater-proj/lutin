"""A model spread over the card, the memory and the disk starts, or the person is told why it cannot (llama.cpp).

The engine is a stand-in that refuses what a real one refuses, with the words of llama.cpp b13714: a file asked whole in a
memory that cannot hold it, options it does not know, a file it cannot read.
"""

import importlib
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

import context  # noqa: F401

import test_llamacpp_router as router  # the stand-in engine, its settings and its commands

from lutin import engines, failures, fit_assistant, gguf_parts, health, machine_probe, placement  # noqa: E402
from lutin import core as _m  # noqa: E402
from lutin import llamacpp_engine as ml  # noqa: E402
from lutin.api_v1 import events  # noqa: E402
from lutin.llamacpp_engine import command_line, start_failure  # noqa: E402

turn = importlib.import_module("lutin.agent.turn")  # `lutin.agent.turn` is also the name of a function
GIB = 1 << 30
HELP = router.AIDE_COMPLETE + " --fit-target --fit-ctx --lazy-mode --load-mode --moe-cache-fit --device --cache-ram"
LOAD = "0.05.000.201 E srv    load_model: failed to load model, 'E:\\models\\big.gguf'\n0.05.001.651 E srv  exiting due to model loading\n"
LOGS = {
    "host": "llama_model_load: error loading model: unable to allocate CUDA_Host buffer\n" + LOAD,
    "card": "ggml_backend_cuda_buffer_type_alloc_buffer: allocating 20480.00 MiB on device 0: cudaMalloc failed: out of memory\n"
    "llama_model_load: error loading model: unable to allocate CUDA0 buffer\n" + LOAD,
    "architecture": "llama_model_load: error loading model: unknown model architecture: 'mistral9'\n" + LOAD,
    "cut": "llama_model_load: error loading model: tensor 'blk.30.ffn_down_exps.weight' data is not within the file bounds,"
    " model is corrupted or incomplete\n" + LOAD,
    "option": "error: invalid argument: --moe-cache-fit\n",
    "odd": "llama_model_load: error loading model: something new\n" + LOAD,
}


class Causes(unittest.TestCase):
    def test_the_cause_is_found_before_the_last_lines(self):
        expected = {
            "host": start_failure.MEMORY,
            "card": start_failure.MEMORY,
            "architecture": start_failure.ARCHITECTURE,
            "cut": start_failure.INCOMPLETE,
            "option": start_failure.OPTION,
            "odd": start_failure.UNKNOWN,
        }
        for name, code in expected.items():
            with self.subTest(name):
                self.assertEqual(start_failure.read("0.00.1 I loading\n" + LOGS[name]).code, code)
        self.assertEqual(start_failure.read(LOGS["architecture"]).what, "mistral9")
        self.assertIn("something new", start_failure.read(LOGS["odd"]).line)
        self.assertEqual(start_failure.read("").code, start_failure.UNKNOWN)

    def test_each_cause_says_what_to_do_and_never_shows_a_raw_log(self):
        for name in ("host", "architecture", "cut"):
            error = start_failure.error(start_failure.read(LOGS[name]), "Big", "raw tail")
            with self.subTest(name):
                self.assertTrue(error.actions)
                self.assertNotIn("srv", str(error))
                self.assertNotIn("raw tail", str(error))
                self.assertEqual(failures.classify(error), failures.DEPENDENCY)
        self.assertIn("fichier d'échange", str(start_failure.error(start_failure.read(LOGS["host"]), "Big", "", True)))


class Spread(router.Base):
    """A mixture of experts of 40 GiB on a card of 24, 32 of memory, and a Windows that can promise only 22 more."""

    COMMIT = 22

    def setUp(self):
        super().setUp()
        self.aide = HELP
        ml.configure("llamacpp", variante_installee="cuda")
        self.commands, self.refuses = [], self.short_of_memory
        self.memory = {
            "total": 32 * GIB,
            "free": 20 * GIB,
            "commit_limit": 36 * GIB,
            "commit_free": self.COMMIT * GIB,
            "speed": None,
        }
        machine = {
            "system": "windows",
            "cards": [
                {
                    "name": "card",
                    "vendor": "nvidia",
                    "integrated": False,
                    "vram_total": 24 * GIB,
                    "vram_free": 22 * GIB,
                    "link_speed": None,
                    "memory_speed": None,
                }
            ],
            "memory": self.memory,
            "disk": {"path": "E:", "kind": "nvme", "total": 999 * GIB, "free": 200 * GIB, "read_speed": 3e9},
            "unified": False,
            "silent_overflow": True,
        }
        self.facts = placement.sketch(40 * GIB, 36, 0.05, 40_000, 262144, core=int(2.5 * GIB), experts=(128, 4))
        patches = (
            mock.patch.object(fit_assistant, "machine", lambda *a: machine),
            mock.patch.object(fit_assistant.model_fit, "ready_profile", lambda: mock.Mock(budget_impose=None)),
            mock.patch.object(fit_assistant, "of_file", lambda path: self.facts),
            mock.patch.object(type(self.m), "expert_cache_possible", lambda engine: True, create=True),
            mock.patch.object(
                ml.llamacpp.gguf_header, "layers_and_experts", lambda path: {"layers": 36, "experts": 128}
            ),
        )
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)
        self.addCleanup(ml.SERVER.update, {"prudence": {}})

    def lancer_faux(self, commande, **kw):
        self.commands.append(commande)
        log = self.refuses(commande)
        if log is None:
            return super().lancer_faux(commande, **kw)
        program = "import sys; sys.stdout.write(sys.argv[1]); raise SystemExit(1)"
        return router.VRAI_POPEN([sys.executable, "-c", program, log], **kw)

    def short_of_memory(self, command):
        """What Windows would answer: a weight that is not mapped and a weight on the card both count in what it promises."""
        said = {word: command[place + 1] for place, word in enumerate(command[:-1])}
        whole = said.get("--load-mode") == "none" or "--no-mmap" in command
        if "--n-cpu-moe" in command or said.get("-ngl") == "0":
            card = 4
        else:
            card = 24 - int(said.get("--fit-target", 1024)) / 1024
        return LOGS["host"] if card + (40 - card if whole else 0) > self.COMMIT else None

    def ask(self):
        return self.m.chat({"model": "un", "messages": router.MESSAGE, "options": {"num_ctx": 32768}}, 30)

    def test_a_spread_model_starts_at_once_when_windows_can_promise_little(self):
        self.ask()
        self.assertEqual(len(self.commands), 1, "the first start is the right one")
        command = self.commands[0]
        self.assertNotIn("none", command, "the file stays on the disk")
        self.assertEqual(command[command.index("--load-mode") + 1], "mmap")
        self.assertGreaterEqual(int(command[command.index("--fit-target") + 1]), 4 * 1024, "24 - (22 - 2) GiB left")
        self.assertEqual(self.m.careful_start("un"), "")

    def test_with_enough_memory_the_plan_is_the_usual_one(self):
        self.memory.update(free=60 * GIB, commit_free=80 * GIB, total=64 * GIB, commit_limit=96 * GIB)
        self.refuses = lambda command: None
        self.ask()
        self.assertIn("--moe-cache-fit", self.commands[0])
        self.assertNotIn("--load-mode", self.commands[0], "llama.cpp chooses how it reads the file")

    def test_the_memory_refused_twice_is_asked_less_each_time(self):
        self.refuses = lambda command: None if "--n-cpu-moe" in command else LOGS["card"]
        self.ask()
        self.assertEqual(len(self.commands), 3)
        last = self.commands[-1]
        self.assertEqual((last[last.index("-ngl") + 1], last[last.index("--n-cpu-moe") + 1]), ("99", "36"))
        for command in self.commands:
            self.assertNotIn("none", command[command.index("--load-mode") :] if "--load-mode" in command else [])
        self.assertIn("plus grande partie sur le disque", self.m.careful_start("un"))
        # the same model again: what worked is used at once
        self.m.stop()
        self.ask()
        self.assertEqual(len(self.commands), 4)
        self.assertIn("--n-cpu-moe", self.commands[-1])
        # the memory came back: as planned again
        self.m.stop()
        self.memory.update(free=30 * GIB, commit_free=60 * GIB)
        self.refuses = lambda command: None
        self.ask()
        self.assertIn("--fit-target", self.commands[-1])
        self.assertEqual(self.m.careful_start("un"), "")

    def test_the_processor_alone_is_the_last_resort(self):
        self.refuses = lambda command: None if "--device" in command else LOGS["card"]
        self.ask()
        self.assertEqual(len(self.commands), 4)
        self.assertIn("processeur", self.m.careful_start("un"))

    def test_memory_that_comes_and_goes_does_not_start_it_again_for_ever(self):
        def refuses(_command):
            self.memory["commit_free"] += 10 * GIB
            self.memory["free"] += 10 * GIB
            return LOGS["card"]

        self.refuses = refuses
        with self.assertRaises(start_failure.StartError) as raised:
            self.ask()
        self.assertEqual(raised.exception.reason, start_failure.MEMORY)
        self.assertEqual(len(self.commands), 4)
        self.assertEqual(ml.SERVER["prudence"], {}, "the next request starts from the beginning")

    def test_a_file_that_cannot_be_read_is_said_at_once(self):
        for name in ("architecture", "cut"):
            self.commands, self.refuses = [], lambda command, name=name: LOGS[name]
            with self.subTest(name), self.assertRaises(engines.StartFailed) as raised:
                self.ask()
            self.assertEqual(len(self.commands), 1, "starting again would change nothing")
            self.assertTrue(raised.exception.actions)
        self.assertTrue((self.m.folder() / "serveur-echec.log").is_file())

    def test_the_machine_is_not_asked_about_its_memory_for_another_cause(self):
        ml.configure("llamacpp", variante_installee="cpu")
        for name, asked in (("odd", 0), ("host", 1)):
            self.refuses = lambda command, name=name: LOGS[name]
            with (
                self.subTest(name),
                mock.patch.object(fit_assistant, "short_commit", return_value=False) as short,
                self.assertRaises(start_failure.StartError),
            ):
                self.ask()
            self.assertEqual(short.call_count, asked)
        with (
            mock.patch.object(fit_assistant, "short_commit") as short,
            mock.patch.dict(ml.SERVER, {"essai_moe": 10}),
            self.assertRaises(start_failure.StartError),
        ):
            self.m.start("un", 4096)
        self.assertEqual(short.call_count, 0, "a trial of the search for the best setting: nobody reads the advice")

    def test_options_this_build_refuses_leave_the_old_ones(self):
        self.refuses = lambda command: LOGS["option"] if "--fit-target" in command else None
        self.ask()
        self.assertEqual(len(self.commands), 2)
        self.assertNotIn("--moe-cache-fit", self.commands[1])
        self.assertNotIn("none", self.commands[1], "the memory cannot hold the file: it stays on the disk")
        self.assertIn("réglages plus simples", self.m.careful_start("un"))

    def test_the_router_starts_without_the_plan_an_older_build_refuses(self):
        self.addCleanup(ml.SERVER.pop, "plan_refuse", None)
        self.aide = HELP + " --models-preset --models-max"
        ml.configure_advanced("llamacpp", {"routeur": True})
        self.refuses = lambda command: LOGS["option"] if len(self.commands) == 1 else None
        self.ask()
        self.assertEqual(len(self.commands), 2)
        self.assertNotIn("fit-target", (self.m.folder() / "modeles.ini").read_text(encoding="utf-8"))

    def test_a_model_in_several_files_counts_whole(self):
        """The first file of a model of 120 GB is often a header of a few megabytes."""
        folder = self.m.models_folder()
        folder.mkdir(parents=True, exist_ok=True)
        first, second = (folder / f"Huge-Q4_K_M-0000{n}-of-00002.gguf" for n in (1, 2))
        first.write_bytes(b"GGUF")
        second.write_bytes(b"x")
        real = Path.stat

        def stat(path, **options):
            found = real(path, **options)
            if path.name == second.name:
                return os.stat_result((*found[:6], 120 * 10**9, *found[7:]))
            return found

        with mock.patch.object(Path, "stat", stat):
            self.assertEqual(gguf_parts.weight(first), 4 + 120 * 10**9)
            self.assertGreaterEqual(self.m._patience(first, 180), 1500)
            self.assertTrue(self.m._stays_on_disk(first), "120 GB do not fit in this memory")
        self.assertEqual(self.m._patience(first, 180), 180)

    def test_another_model_keeps_its_own_placement(self):
        self.refuses = lambda command: None if "--n-cpu-moe" in command else LOGS["card"]
        self.ask()
        self.refuses = lambda command: None
        self.m.chat({"model": "deux", "messages": router.MESSAGE}, 30)
        self.assertIn("--fit-target", self.commands[-1])

    def test_a_large_file_is_given_the_time_to_be_read(self):
        path = self.tmp / "large.gguf"
        path.write_bytes(b"GGUF")
        self.assertEqual(self.m._patience(path, 180), 180)
        with mock.patch.object(ml.llamacpp, "SLOWEST_DISK", 0.01):
            self.assertEqual(self.m._patience(path, 180), 400)


class PageFile(unittest.TestCase):
    def test_what_windows_can_still_add_depends_on_the_room_of_its_disk(self):
        room = machine_probe.page_file_room
        self.assertEqual(room(32 * GIB, 36 * GIB, 460 * GIB, 7 * GIB), 2 * GIB, "a full disk: nearly nothing")
        self.assertEqual(room(32 * GIB, 36 * GIB, 460 * GIB, 4 * GIB), 0)
        self.assertEqual(room(32 * GIB, 36 * GIB, 960 * GIB, 300 * GIB), 92 * GIB, "three times the memory at most")
        self.assertEqual(room(32 * GIB, 200 * GIB, 960 * GIB, 300 * GIB), 0, "it is as large as it gets")


class Dense(unittest.TestCase):
    def test_a_careful_start_of_a_model_without_experts(self):
        plan = {"layers_on_card": 0.5}
        options = dict(command_line.cautious(HELP, command_line.LIGHT, 40, False, plan))
        self.assertEqual(options, {"--fit": "off", "-ngl": "12"})
        self.assertEqual(dict(command_line.cautious("", command_line.NO_CARD)), {"-ngl": "0"})


class Said(unittest.TestCase):
    """What the person reads."""

    def test_a_known_cause_is_not_an_unexpected_error(self):
        said = []
        state = mock.Mock(conv={"id": "c"}, r={}, emit=said.append)
        error = start_failure.error(start_failure.read(LOGS["architecture"]), "Big")
        with mock.patch.object(turn, "history_room", side_effect=error):
            turn._run_agent_loop(state)
        self.assertNotIn("inattendue", said[0]["texte"])
        self.assertIn("Ta demande est gardée", said[0]["texte"])
        sent = events.event(said[0])["error"]
        self.assertEqual(sent["code"], "engine_start_failed")
        self.assertEqual(sent["details"], {"reason": "architecture", "actions": ["update_engine"]})

    def test_a_model_wider_than_the_card_is_said_calmly_and_a_full_disk_stays_out_of_the_conversation(self):
        measures = {
            "ram": {"total": 64 * GIB, "libre": 40 * GIB, "engagement_libre": 60 * GIB},
            "vram": {"nom": "card", "total": 24 * GIB, "utilise": GIB, "libre": 23 * GIB},
            "comfy": {},
            "disques": {"Données de l'assistant": {"libre": 7 * GIB, "total": 460 * GIB, "racine": "C:\\"}},
            "donnees_octets": 0,
        }
        said = []
        with (
            mock.patch.object(_m, "system_measures", lambda: measures),
            mock.patch.object(_m, "model_ps", lambda name: None),
            mock.patch.object(health, "model_size", lambda *a: 40 * GIB),
        ):
            settings = {**_m.settings(), "moteur": "llamacpp", "modele": "spread-model", "seuil_disque_go": 10}
            self.assertEqual(health._blockers(settings, said.append, "spread-1"), [])
            self.assertEqual(health._blockers(settings, said.append, "spread-2"), [])
        self.assertEqual(len(said), 1, "once, not at each conversation")
        self.assertIn("C'est prévu", said[0]["texte"])
        for word in ("⚠", "manque", "Disque", "ci-dessous"):
            self.assertNotIn(word, said[0]["texte"])


if __name__ == "__main__":
    unittest.main()
