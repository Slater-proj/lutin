"""The model-fit assistant (lutin.fit_assistant, 3.0 E.3): the planner at work on the profile of the machine, the settings
of the person and a model known by its file, by the header of a remote file or by its size alone; and its routes.

Hermetic: a fictitious machine (`hardware.demo_profile`: a card of 12 GB, 32 GB of memory), files built here, and a site
that is a dictionary."""

import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import gguf_files
import test_api_v1 as V  # its temporary folders, its server and its callers (imported as a module: its tests do not run here)

from lutin import engines, fit_assistant, hardware, machine_probe, model_fit, offline, placement  # noqa: E402

A = V.A
GIB = 1 << 30
OLLAMA, LLAMACPP = engines.ENGINES["ollama"], engines.ENGINES["llamacpp"]


def setUpModule():
    V.setUpModule()
    patch = mock.patch.object(A, "engine_state", return_value={"actif": False, "installes": [], "tailles": {}})
    patch.start()
    unittest.addModuleCleanup(patch.stop)


def known_machine(profile=None):
    return mock.patch.dict(
        model_fit._state, {"profil": profile or hardware.demo_profile(), "quand": time.time(), "en_cours": False}
    )


def settings(**values):
    """Set these settings for the test; gives what puts the others back."""
    path = A.DATA / "reglages.json"
    before = A.read_json(path, {})
    path.write_text(json.dumps(dict(before, **values)), encoding="utf-8")
    return lambda: path.write_text(json.dumps(before), encoding="utf-8")


def small_model():
    """The header and the size of a dense model, 24 layers and about 90 MB."""
    metadata = {
        "general.architecture": "llama",
        "general.name": "Small",
        "llama.block_count": 24,
        "llama.context_length": 65536,
        "llama.embedding_length": 2048,
        "llama.attention.head_count": 16,
        "llama.attention.head_count_kv": 4,
    }
    # Q8_0: 34 bytes for 32 values.
    tensors = [("token_embd.weight", (2048, 32000), 8, 2048 * 32000 // 32 * 34)]
    tensors += [(f"blk.{layer}.ffn_up.weight", (2048, 450), 8, 2048 * 450 // 32 * 34) for layer in range(24)]
    head = gguf_files.header(metadata, tensors)
    return head, len(head) + gguf_files.data_size(tensors)


class Known(unittest.TestCase):
    def setUp(self):
        machine = known_machine()
        machine.start()
        self.addCleanup(machine.stop)
        self.addCleanup(settings(num_ctx=32768, budget_go=0, usage_pc="", reserve_vram_go=None, reserve_ram_go=None))
        fit_assistant._files.clear()
        fit_assistant._remote.clear()
        online = mock.patch.object(offline, "is_active", lambda *a: False)
        online.start()
        self.addCleanup(online.stop)


class Verdicts(Known):
    def test_a_verdict_says_the_level_and_where_the_model_goes(self):
        verdict = fit_assistant.verdict(OLLAMA, 2.6e9)
        self.assertEqual(verdict["niveau"], "ideal", verdict["texte"])
        self.assertTrue(verdict["placement"]["whole"])
        self.assertEqual(verdict["placement"]["disk"], 0)
        self.assertEqual(verdict["placement"]["ram"], placement.MEMORY_OVERHEAD, "the program alone")
        self.assertGreater(verdict["placement"]["vram"], 2.6e9, "with its conversation")
        blocked = fit_assistant.verdict(OLLAMA, 400e9)
        self.assertEqual(blocked["niveau"], "trop_gros")
        self.assertIsNone(blocked["placement"]["speed"])
        self.assertFalse(blocked["placement"]["insist"], "nobody can insist against the memory")

    def test_nothing_is_said_without_a_size_or_a_machine(self):
        self.assertIsNone(fit_assistant.verdict(OLLAMA, 0))
        with mock.patch.object(model_fit, "ready_profile", lambda: None):
            self.assertIsNone(fit_assistant.verdict(OLLAMA, 5e9))
            self.assertIsNone(fit_assistant.full_plan(OLLAMA, "x:1b", size=5))
            self.assertIsNone(fit_assistant.launch_plan(LLAMACPP, "x.gguf", 8192))

    def test_a_full_disk_is_a_warning_on_the_card_and_hides_nothing(self):
        profile = hardware.demo_profile()
        profile.disques = [hardware.Disk("C:\\", 3.0, 931.0)]
        with known_machine(profile):
            missing, here = fit_assistant.verdict(OLLAMA, 5e9), fit_assistant.verdict(OLLAMA, 5e9, download=False)
            self.assertEqual(missing["niveau"], here["niveau"], "judged on what the machine can run")
            self.assertEqual(missing["placement"]["speed"], here["placement"]["speed"])
            self.assertGreater(missing["placement"]["disk_short"]["size"], 4e9)
            self.assertIsNone(here["placement"]["disk_short"], "already here: nothing more to write")

    def test_a_mixture_is_recognised_by_the_catalogue_or_by_its_name(self):
        named = fit_assistant.from_catalogue(20 * GIB, name="Qwen3.6-35B-A3B-UD-Q4_K_M.gguf")
        self.assertGreater(named["bytes"]["experts"], 15 * GIB)
        listed = fit_assistant.from_catalogue(20 * GIB, {"params_b": 35, "actifs_b": 3}, "whatever")
        self.assertEqual(listed["bytes"], named["bytes"])
        dense = fit_assistant.from_catalogue(20 * GIB, name="Gemma-27B-Q4_K_M.gguf")
        self.assertEqual(dense["bytes"]["experts"], 0)

    def test_a_model_keeps_the_verdict_it_was_advised_with_once_it_is_here(self):
        """Maintainer's report (2026-12-31): Qwen 4 advised, downloaded, then « does not fit here ». Named after its file, it was no longer found in
        the catalogue, and its table of words, which stays on the disk, counted as memory."""
        from lutin.llamacpp_engine.model_files import installed_name

        without_card = hardware.demo_profile()
        without_card.gpus = []
        judged = 0
        for profile in (hardware.demo_profile(), without_card):
            with known_machine(profile):
                for model in A._CATALOGUE["modeles"]:
                    for one in model.get("precisions") or ():
                        size, name = one["go"] * 1e9, installed_name(one["fichier"])
                        advised = fit_assistant.verdict(LLAMACPP, size, model)
                        here = fit_assistant.verdict(LLAMACPP, size, name=name, download=False)
                        self.assertEqual(
                            (here["niveau"], here["placement"]["speed"]),
                            (advised["niveau"], advised["placement"]["speed"]),
                            name,
                        )
                        judged += 1
        self.assertGreater(judged, 20)

    def test_a_model_that_is_here_is_judged_on_its_file(self):
        head, size = small_model()
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "small.gguf"
            path.write_bytes(head + bytes(size - len(head)))
            with mock.patch.object(fit_assistant, "file_of", lambda engine, name: path):
                self.assertEqual(
                    fit_assistant.verdict(LLAMACPP, 400e9, name="small", download=False)["niveau"], "ideal"
                )
                self.assertEqual(
                    fit_assistant.verdict(LLAMACPP, 400e9, name="small")["niveau"], "trop_gros", "to download"
                )

    def test_what_the_person_keeps_for_the_pc_moves_the_verdict(self):
        free = fit_assistant.verdict(OLLAMA, 8.5e9)["placement"]
        self.addCleanup(settings(usage_pc="games"))
        games = fit_assistant.verdict(OLLAMA, 8.5e9)["placement"]
        self.assertTrue(free["whole"])
        self.assertFalse(games["whole"], "a game keeps a part of the card")
        self.addCleanup(settings(reserve_vram_go=0))
        self.assertEqual(fit_assistant.chosen_reserve(), {"vram": 0})
        self.assertEqual(fit_assistant.verdict(OLLAMA, 8.5e9)["placement"]["whole"], True, "the slider wins")

    def test_the_ceiling_set_by_the_person_still_counts(self):
        self.addCleanup(settings(budget_go=4.0))
        self.assertEqual(fit_assistant.verdict(OLLAMA, 8.5e9)["niveau"], "trop_gros")


def shown(level, whole=False, speed=(20.0, 40.0)):
    return {"level": level, "whole": whole, "speed": None if level == "blocked" else speed}


class LeftFree(unittest.TestCase):
    def test_only_an_engine_that_places_the_layers_itself_leaves_some(self):
        self.assertEqual(fit_assistant._options(OLLAMA)["left_free"], placement.LEFT_BY_FIT)
        self.assertEqual(fit_assistant._options(LLAMACPP)["left_free"], 0)


class Quantisations(unittest.TestCase):
    def test_the_most_faithful_that_is_whole_on_the_card(self):
        plans = [shown("great", True, (40, 80)), shown("good", True, (36, 70)), shown("good", False, (12, 20))]
        self.assertEqual(fit_assistant.recommend(plans, [4, 5, 9]), (1, "whole"))

    def test_not_at_the_price_of_a_quarter_of_the_speed(self):
        plans = [shown("great", True, (40, 80)), shown("good", True, (20, 40))]
        self.assertEqual(fit_assistant.recommend(plans, [4, 8]), (0, "whole"))

    def test_a_tiny_file_does_not_rule_out_those_that_are_fast_enough(self):
        plans = [shown("great", True, speed) for speed in ((60, 110), (45, 83), (33, 60), (25, 46), (19, 35))]
        self.assertEqual(fit_assistant.recommend(plans, [2.8, 3.8, 5, 6.8, 8.8]), (3, "whole"))

    def test_a_shortened_conversation_comes_after_the_others(self):
        plans = [shown("good", True, (40, 80)), shown("tight", True, (36, 70))]
        self.assertEqual(fit_assistant.recommend(plans, [8, 10]), (0, "whole"))
        self.assertEqual(fit_assistant.recommend(plans[1:], [10]), (0, "whole"))

    def test_the_order_of_the_list_does_not_matter(self):
        plans = [shown("good", False), shown("blocked"), shown("good", False)]
        self.assertEqual(fit_assistant.recommend(plans, [9, 40, 6]), (0, "spread"))

    def test_spread_over_the_memories_it_must_still_be_fast(self):
        """36 GB at 28 tokens per second against 26 GB at 36: the second reads almost the same and answers faster."""
        plans = [shown("good", speed=speed) for speed in ((40, 50), (33, 40), (26, 30))]
        self.assertEqual(fit_assistant.recommend(plans, [22, 26, 36]), (1, "spread"))

    def test_two_bits_whole_on_the_card_give_way_to_four_bits_that_are_still_fast(self):
        """A model with experts: spread, it keeps most of its speed; in two bits it would lose what makes it good."""
        plans = [shown("great", True, (60, 90)), shown("good", speed=(37, 49)), shown("good", speed=(20, 26))]
        names = ["UD-IQ2_M", "UD-Q4_K_XL", "UD-Q6_K_XL"]
        self.assertEqual(fit_assistant.recommend(plans, [26, 36, 52], names), (1, "faithful"))
        plans[1] = shown("good", speed=(9, 14))
        self.assertEqual(fit_assistant.recommend(plans, [26, 36, 52], names), (0, "whole"), "not when it is slow")
        self.assertEqual(fit_assistant.recommend(plans, [26, 36, 52]), (0, "whole"), "nor when the names say nothing")

    def test_the_bits_a_precision_says(self):
        said = {
            "UD-Q4_K_XL": 4,
            "UD-IQ2_M": 2,
            "q8_0": 8,
            "4.5bpw": 4.5,
            "fp16": 16,
            "Model-7B-Q5_K_M.gguf": 5,
            "latest": None,
        }
        self.assertEqual({name: fit_assistant.bits_of(name) for name in said}, said)

    def test_when_every_size_is_tight_the_lightest(self):
        self.assertEqual(fit_assistant.recommend([shown("tight"), shown("tight")], [9, 6]), (1, "lightest"))

    def test_when_nothing_fits_nothing_is_proposed(self):
        self.assertEqual(fit_assistant.recommend([shown("blocked")] * 2, [9, 6]), (None, "none"))
        self.assertEqual(fit_assistant.recommend([], []), (None, "none"))

    def test_the_list_says_which_one_and_leaves_the_unknown_alone(self):
        entries = [
            {"size_gb": 4, "fit": {"placement": shown("great", True)}},
            {"size_gb": None, "fit": None},
            {"size_gb": 40, "fit": {"placement": shown("blocked")}},
        ]
        fit_assistant.advise(entries)
        self.assertEqual([one.get("advised") for one in entries], ["whole", None, ""])


class Files(Known):
    def setUp(self):
        super().setUp()
        self.head, self.size = small_model()
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name, "small.gguf")
        with open(self.path, "wb") as file:
            file.write(self.head)
            file.truncate(self.size)  # a hole: the size is the one of the model, nothing is written

    def test_the_header_is_read_once_until_the_file_changes(self):
        with mock.patch.object(fit_assistant.gguf_model, "read", wraps=fit_assistant.gguf_model.read) as read:
            facts = fit_assistant.of_file(self.path)
            self.assertEqual((facts["layers"], facts["architecture"]), (24, "llama"))
            fit_assistant.of_file(self.path)
            self.assertEqual(read.call_count, 1)
            os.utime(self.path, (1, 1))
            fit_assistant.of_file(self.path)
            self.assertEqual(read.call_count, 2)
        self.assertEqual(fit_assistant.of_file(self.path.with_name("gone.gguf")), {})

    def test_the_plan_of_a_file_that_is_here(self):
        with (
            mock.patch.object(fit_assistant, "file_of", lambda engine, name: self.path),
            mock.patch.object(fit_assistant, "engine_loaded", lambda engine: False),
        ):
            found = fit_assistant.full_plan(LLAMACPP, "small", installed=True)
        self.assertTrue(found["model"]["read"])
        self.assertEqual((found["model"]["layers"], found["model"]["types"]), (24, ["Q8_0"]))
        self.assertTrue(found["plan"]["whole_on_card"])
        self.assertTrue(found["plan"]["summary"])

    def test_the_plan_of_the_launch_follows_the_file_and_never_refuses(self):
        plan = fit_assistant.launch_plan(LLAMACPP, self.path, 32768)
        self.assertEqual((plan["context"], plan["whole_on_card"]), (32768, True))
        self.assertIsNone(fit_assistant.launch_plan(LLAMACPP, self.path.with_name("gone.gguf"), 32768))

    def test_the_room_left_on_the_card_counts_what_is_open(self):
        """12 GB with 10.6 free: of the 4 GB kept for a game, 1.4 are already taken by the desktop."""
        self.addCleanup(settings(reserve_vram_go=4))
        margin = fit_assistant.launch_plan(LLAMACPP, self.path, 8192)["margin"]
        self.assertAlmostEqual(margin / GIB, 4 - 1.4, places=2)
        self.addCleanup(settings(reserve_vram_go=1))
        self.assertEqual(fit_assistant.launch_plan(LLAMACPP, self.path, 8192)["margin"], fit_assistant.MARGIN_FLOOR)
        self.addCleanup(settings(reserve_vram_go=0))
        self.assertEqual(fit_assistant.launch_plan(LLAMACPP, self.path, 8192)["margin"], fit_assistant.MARGIN_LEAST)

    def test_a_larger_window_only_where_the_model_keeps_its_place(self):
        def plans(**by_window):
            def plan(_engine, _name, context):
                whole, speed = by_window.get(f"c{context}", (True, 40))
                return {"context": context, "whole_on_card": whole, "level": "great", "speed": (speed, speed * 1.2)}

            return mock.patch.object(fit_assistant, "plan_of_installed", plan)

        for given, expected in (
            ({}, 65536),
            ({"c65536": (False, 40)}, 49152),
            ({"c65536": (True, 30)}, 49152),
            ({"c65536": (False, 9), "c49152": (False, 9), "c32768": (False, 9)}, 24576),
        ):
            with plans(**given):
                self.assertEqual(fit_assistant.roomier_window(LLAMACPP, "m", 24576), expected, given)
        with plans():
            self.assertEqual(fit_assistant.roomier_window(LLAMACPP, "m", 131072), 131072)
        with mock.patch.object(fit_assistant, "plan_of_installed", lambda *_a: None):
            self.assertEqual(fit_assistant.roomier_window(LLAMACPP, "m", 24576), 24576)

    def test_on_windows_the_card_hides_what_the_other_programs_hold(self):
        """llama.cpp is told « 8 GB are taken » by nobody there: the room to leave says it, less what Windows holds back."""
        self.addCleanup(settings(reserve_vram_go=0))
        cuda = SimpleNamespace(id="llamacpp", config=lambda: {"variante_installee": "cuda"})
        usual = fit_assistant.launch_plan(LLAMACPP, self.path, 8192)["margin"]
        for overflow, taken, expected in (
            (True, 8 * GIB, usual + 7 * GIB),
            (True, GIB // 2, usual),
            (False, 8 * GIB, usual),
        ):
            facts = dict(fit_assistant.machine(), silent_overflow=overflow)
            with (
                mock.patch.object(fit_assistant, "machine", lambda *_a, facts=facts: facts),
                mock.patch.object(fit_assistant, "taken_now", lambda _cards, _known, taken=taken: taken),
                mock.patch.object(fit_assistant, "_options", lambda _e: {"expert_cache": False}),
                mock.patch.object(
                    fit_assistant, "_plan", lambda *_a, real=fit_assistant._plan, **k: real(LLAMACPP, *_a[1:], **k)
                ),
            ):
                self.assertEqual(
                    fit_assistant.launch_plan(cuda, self.path, 8192)["margin"], expected, (overflow, taken)
                )

    def site(self, answers):
        def get(address, headers, timeout, taille_max):
            self.asked.append((address, headers["Range"]))
            return answers(int(headers["Range"].rsplit("-", 1)[1]) + 1)

        self.asked = []
        return get

    def test_only_the_start_of_a_remote_file_is_downloaded(self):
        def whole(length):
            return 206, {"content-range": f"bytes 0-{length - 1}/{self.size}"}, self.head[:length]

        site = self.site(whole)
        facts = fit_assistant.of_remote(LLAMACPP, "owner/repo", "UD/small file.gguf", site)
        self.assertEqual(facts, fit_assistant.of_file(self.path), "the same facts as the file itself")
        self.assertEqual(
            self.asked, [("https://huggingface.co/owner/repo/resolve/main/UD/small%20file.gguf", "bytes=0-2097151")]
        )
        fit_assistant.of_remote(LLAMACPP, "owner/repo", "UD/small file.gguf", site)
        self.assertEqual(len(self.asked), 1, "kept for an hour")

    def test_a_longer_header_is_asked_again_and_a_bad_site_is_left_alone(self):
        def late(length):
            body = self.head if length > 2 << 20 else self.head[: len(self.head) // 2]
            return 206, {"content-range": f"bytes 0-{length - 1}/{self.size}"}, body

        self.assertTrue(fit_assistant.of_remote(LLAMACPP, "owner/repo", "a.gguf", self.site(late)))
        self.assertEqual([length for _address, length in self.asked], ["bytes=0-2097151", "bytes=0-16777215"])
        everything = self.site(lambda length: (200, {}, self.head))
        self.assertEqual(fit_assistant.of_remote(LLAMACPP, "owner/repo", "b.gguf", everything), {})
        self.assertEqual(len(self.asked), 1, "a site that ignores the range is not asked for more")

        def silent(length):
            raise OSError("no answer")

        self.assertEqual(fit_assistant.of_remote(LLAMACPP, "owner/repo", "c.gguf", self.site(silent)), {})
        self.assertEqual(fit_assistant.of_remote(LLAMACPP, "owner/repo", "4.0bpw", self.site(silent)), {})
        self.assertEqual(self.asked, self.asked[:1], "another format than GGUF is not asked")

    def test_a_remote_model_in_several_files_is_read_whole(self):
        """The second file carries the table of the model and does not say which model it is of."""
        table = [("per_layer_token_embd.weight", (1024, 4096), 8, 1024 * 4096 // 32 * 34)]
        later = gguf_files.header({"split.no": 1, "split.count": 2}, table)
        files = {"1": (self.head, self.size), "2": (later, len(later) + gguf_files.data_size(table))}

        def get(address, headers, timeout, taille_max):
            body, size = files[address[-len("1-of-00002.gguf")]]
            return 206, {"content-range": f"bytes 0-9/{size}"}, body

        facts = fit_assistant.of_remote(LLAMACPP, "owner/repo", "big-00001-of-00002.gguf", get)
        self.assertEqual(facts["bytes"]["lazy"], table[0][3])
        self.assertEqual(facts["bytes"]["dense"], fit_assistant.of_file(self.path)["bytes"]["dense"])

    def test_offline_nothing_is_asked(self):
        with (
            mock.patch.object(offline, "is_active", lambda *a: True),
            self.assertRaises(offline.OfflineError),
        ):
            fit_assistant.of_remote(LLAMACPP, "owner/repo", "a.gguf", self.site(None))
        self.assertEqual(self.asked, [])


class Routes(Known):
    def test_the_plan_of_a_model_before_its_download(self):
        size = round(5.2e9)
        status, answer = V.call("GET", f"/api/v1/engines/ollama/models/plan?ref=qwen3:8b&size={size}", V.OWNER)
        self.assertEqual(status, 200, answer)
        self.assertTrue(answer["detected"])
        self.assertEqual((answer["model"]["ref"], answer["model"]["size"]), ("qwen3:8b", size))
        self.assertFalse(answer["model"]["read"], "worked out from its size")
        self.assertEqual(set(answer["plan"]) & {"vram", "ram", "disk", "level"}, {"vram", "ram", "disk", "level"})
        self.assertNotIn("path", answer["machine"]["disk"])

    def test_a_precision_of_a_mixture_is_a_mixture_too(self):
        """« qwen3.6:35b-q6_K » is not in the catalogue, « qwen3.6:35b » is: planned as a dense model, it was 20 times too slow."""
        path = "/api/v1/engines/ollama/models/plan?size=26000000000&ref=qwen3.6:35b"
        whole, precision = (V.call("GET", path + end, V.OWNER)[1] for end in ("", "-q6_K"))
        self.assertTrue(precision["model"]["mixture"])
        self.assertEqual(precision["plan"], whole["plan"])

    def test_a_plan_follows_the_length_of_the_conversation(self):
        def held(context):
            path = f"/api/v1/engines/ollama/models/plan?ref=qwen3:8b&size=5200000000&context={context}"
            return V.call("GET", path, V.OWNER)[1]["plan"]

        self.assertLess(held(8192)["vram"]["conversation"], held(32768)["vram"]["conversation"])

    def test_what_a_plan_refuses(self):
        for query in ("", "?ref=a:1b&size=-3", "?ref=a:1b&size=abc", "?ref=a:1b&context=99999999999", "?ref=a:1b"):
            status, answer = V.call("GET", "/api/v1/engines/ollama/models/plan" + query, V.OWNER)
            self.assertEqual((status, answer["error"]["code"]), (400, "invalid_request"), query)

    def test_without_the_machine_the_answer_says_to_wait(self):
        with mock.patch.dict(model_fit._state, {"profil": None, "quand": 0.0, "en_cours": True}):
            answer = V.call("GET", "/api/v1/engines/ollama/models/plan?ref=a:1b&size=5", V.OWNER)
        self.assertEqual(answer, (200, {"detected": False}))

    def test_the_machine_says_what_it_keeps_for_the_pc(self):
        facts = V.call("GET", "/api/v1/machine", V.OWNER)[1]["placement"]
        self.assertEqual((facts["vram"], facts["ram"]), (12 * GIB, 32 * GIB))
        self.assertEqual((facts["use"], facts["uses"], facts["chosen"]), ("", list(machine_probe.USES), []))
        self.assertGreater(facts["reserve"]["ram"], 0)
        self.addCleanup(settings())
        status, _answer = V.call("PATCH", "/api/v1/settings", V.OWNER, {"pc_use": "games", "reserve_ram_gb": 6})
        self.assertEqual(status, 200)
        facts = V.call("GET", "/api/v1/machine", V.OWNER)[1]["placement"]
        self.assertEqual((facts["use"], facts["reserve"]["ram"], facts["chosen"]), ("games", 6 * GIB, ["ram"]))

    def test_the_folder_of_the_models_is_not_sent(self):
        for who in (V.OWNER, V.DEVICE):
            self.assertNotIn("path", V.call("GET", "/api/v1/machine", who)[1]["placement"]["disk"])

    def test_the_disk_is_measured_on_demand_by_the_one_who_sets_lutin_up(self):
        with mock.patch.object(machine_probe, "measure_disk", return_value=2_000_000_000) as measured:
            self.assertEqual(V.call("POST", "/api/v1/machine/disk-speed", V.DEVICE, {})[0], 403)
            measured.assert_not_called()
            answer = V.call("POST", "/api/v1/machine/disk-speed", V.OWNER, {})
        self.assertEqual(answer, (200, {"read_speed": 2_000_000_000}))


class Probe(Known):
    def test_the_first_answer_comes_from_the_profile_and_the_probe_follows(self):
        seen = []

        def probe(folder, profile):
            seen.append(folder)
            return dict(machine_probe.from_profile(profile, folder), system="probed")

        kept = dict(fit_assistant._state)
        self.addCleanup(fit_assistant._state.update, kept)
        fit_assistant._state.update(facts=None, when=0.0, running=False)
        without = {key: value for key, value in os.environ.items() if key != "LUTIN_TESTS"}
        with (
            mock.patch.dict(os.environ, without, clear=True),
            mock.patch.object(machine_probe, "probe", probe),
        ):
            first = fit_assistant.machine(folder=Path("models"))
            self.assertEqual(first["system"], "windows")
            limit = time.time() + 5
            while fit_assistant._state["running"] and time.time() < limit:
                time.sleep(0.01)
            self.assertEqual(fit_assistant.machine(folder=Path("models"))["system"], "probed")
        self.assertEqual(seen, [Path("models")], "asked once, then kept")

    def test_the_lists_judge_the_machine_and_not_the_moment(self):
        busy = machine_probe.from_profile(hardware.demo_profile())
        busy["cards"][0]["vram_free"] = busy["memory"]["free"] = GIB
        settled = fit_assistant._settled(busy)
        self.assertIsNone(settled["cards"][0]["vram_free"])
        self.assertEqual(busy["cards"][0]["vram_free"], GIB, "the facts of the machine are not changed")
        plan = placement.plan(fit_assistant.from_catalogue(5 * GIB), settled, fit_assistant.reserve(settled))
        self.assertNotIn("card_busy", [note["code"] for note in plan["notes"]])


class TheWindowFollowsTheModel(unittest.TestCase):
    """The window worked out for the first model stayed for every other one, and Lutin took it for the person's own."""

    SMALL, BIG = "small", "big"

    def setUp(self):
        before = A.read_json(A.DATA / "reglages.json", {})
        self.addCleanup(lambda: (A.DATA / "reglages.json").write_text(json.dumps(before), encoding="utf-8"))
        (A.DATA / "reglages.json").write_text(json.dumps({"moteur": "llamacpp"}), encoding="utf-8")
        windows = {self.SMALL: 8192, self.BIG: 24576}
        for patch in (
            known_machine(),
            mock.patch.object(
                fit_assistant,
                "plan_of_installed",
                lambda engine, name, context, *_a: (
                    {"context": min(context, windows[name])} if name in windows else None
                ),
            ),
        ):
            patch.start()
            self.addCleanup(patch.stop)

    def kept(self):
        now = A.settings()
        return now["num_ctx"], now["fenetre_auto"]

    def test_each_model_gets_its_own(self):
        A.save_settings({"modele": self.SMALL, "fenetre_auto": True})  # what the first launch keeps
        self.assertEqual(self.kept(), (8192, True))
        A.save_settings({"modele": self.BIG})
        self.assertEqual(self.kept(), (24576, True), "a bigger one is not held back by the first")
        A.save_settings({"modele": self.SMALL})
        self.assertEqual(self.kept(), (8192, True))
        A.save_settings({"modele": "unknown"})
        self.assertEqual(self.kept(), (24576, True), "nothing is known of it: the usual window")

    def test_a_window_that_was_typed_is_kept_for_every_model(self):
        A.save_settings({"modele": self.BIG})
        A.save_settings({"num_ctx": 16384})
        self.assertEqual(self.kept(), (16384, False))
        A.save_settings({"modele": self.SMALL})
        self.assertEqual(self.kept(), (16384, False))
        A.save_settings({"fenetre_auto": True})
        self.assertEqual(self.kept(), (8192, True), "given back to Lutin")

    def test_a_size_accepted_for_one_model_leaves_the_others_alone(self):
        from lutin import lutin_guide
        from lutin.agent import room

        A.save_settings({"modele": self.BIG})
        [smaller] = lutin_guide.lighter(A.settings(), "again")  # it lacked memory
        self.assertEqual((smaller["scope"], smaller["before"]), ("model", 24576))
        A.save_settings({"num_ctx": 12288, "fenetre_auto": True})
        self.assertEqual(self.kept(), (12288, True))
        made = {"messages": [{"role": "user", "content": "Make a pinball game."}]}
        self.assertFalse(room.give(made, A.settings()), "no longer window for a model that lacked memory")
        A.save_settings({"modele": "unknown"})
        self.assertEqual(self.kept(), (24576, True))
        A.save_settings({"modele": self.BIG, "fenetre_auto": True})
        self.assertEqual(self.kept(), (12288, True), "still the size accepted for it")
        A.save_settings({"fenetre_auto": False})
        self.assertEqual(lutin_guide.lighter(A.settings(), "")[0]["scope"], "everywhere")
        A.save_settings({"fenetre_auto": True})
        self.assertEqual(self.kept(), (24576, True), "given back to Lutin")

    def test_a_turn_fits_the_model_it_uses(self):
        from lutin import agent
        from lutin.agent import room

        A.save_settings({"modele": self.SMALL})
        r = dict(A.settings(), modele=self.BIG)  # the automatic choice, or a project
        agent.context.fit_window(r, lambda event: None, "c")
        self.assertEqual(r["num_ctx"], 24576)
        self.assertEqual(self.kept()[0], 8192, "the setting stays the one of the model chosen there")
        self.assertEqual(room.suited(dict(r, fenetre_auto=False, num_ctx=12288), 12288), 12288)
        self.assertEqual(room.suited(dict(r, machine="other"), 12288), 12288)

    def test_a_machine_known_too_late_is_caught_up_by_the_first_turn(self):
        from lutin import agent

        with (
            mock.patch.dict(model_fit._state, {"profil": None, "quand": 0.0, "en_cours": False}),
            mock.patch.object(
                hardware, "detect", side_effect=AssertionError("a setting that is kept reads no hardware")
            ),
        ):
            A.save_settings({"modele": self.SMALL})
            self.assertFalse(model_fit._state["en_cours"], "no detection was started")
        self.assertEqual(self.kept()[0], 24576)
        r = A.settings()
        agent.context.fit_window(r, lambda event: None, "c")
        self.assertEqual((r["num_ctx"], self.kept()[0]), (8192, 8192))

    def test_a_window_kept_by_an_older_version_is_offered_not_taken(self):
        from lutin import low_end_mode

        for window, offered in ((8192, True), (9216, False)):
            (A.DATA / "reglages.json").write_text(
                json.dumps({"moteur": "llamacpp", "modele": self.BIG, "num_ctx": window}), encoding="utf-8"
            )
            A.save_settings({"web": True})
            self.assertEqual(self.kept(), (window, None), "nobody knows who chose it")
            changes = low_end_mode.apply(hardware.demo_profile(), A.settings())
            self.assertEqual(changes == {"fenetre_auto": True}, offered)
        A.save_settings({"fenetre_auto": True})
        self.assertEqual(self.kept(), (24576, True))

    def test_the_advice_for_a_model_does_not_depend_on_another_one(self):
        A.save_settings({"modele": self.SMALL})
        self.assertEqual(self.kept()[0], 8192)
        profile = hardware.demo_profile()
        self.assertEqual(fit_assistant.wanted_window(profile), 24576)
        profile.gpus = []
        self.assertEqual(fit_assistant.wanted_window(profile), 12288, "a processor reads a long conversation slowly")


if __name__ == "__main__":
    unittest.main()
