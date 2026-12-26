"""What a person adds to the models of llama.cpp (3.0): a file another tool downloaded, used where it is
(lutin.llamacpp_engine.local_files), the LoRA adapters of a model, the small model that guesses the next words
(lutin.llamacpp_sweep), and the choices of the conversation cache.

Hermetic: tiny GGUF files built here in a temporary folder that plays another tool's, and the fake llama-server of
tests/fixtures. The figures of the placement are the ones of a fictitious machine."""

import json
import os
import time
import unittest
from pathlib import Path
from unittest import mock

import context  # noqa: F401
import gguf_files
import test_llamacpp_tuning as S  # its fake server and its folders (imported as a module: its tests do not run here)

from lutin import api_v1, engines, fit_assistant, gguf_header, gguf_model, gguf_parts, hardware, memory_peak
from lutin import llamacpp_engine as ml
from lutin import llamacpp_sweep as sweep
from lutin import llamacpp_tuning as tuning
from lutin import model_fit, model_sources, offline, placement
from lutin.api_v1.routing import CONFIGURATOR, ApiError, Request
from lutin.llamacpp_engine import EngineError, command_line, llamacpp, local_files

HELP = (
    "--threads n --n-cpu-moe n --ubatch-size n\n-fa, --flash-attn [on|off|auto]\n-ctk, --cache-type-k type\n"
    "-ctv, --cache-type-v type\n--lora fname  path to lora adapter (use comma-separated values to load multiple adapters)\n"
    "--lora-scaled fname:scale,...\n--spec-draft-model, -md fname\n--spec-draft-ngl n\n--spec-draft-n-max n\n"
    "--draft, --draft-max n  the argument has been removed\n--spec-type none,draft-simple,draft-mtp,ngram-cache"
)
OLD_HELP = "-fa, --flash-attn  enable\n--cache-type-k --cache-type-v\n--lora fname\n--model-draft fname\n--gpu-layers-draft n\n--draft-max n"
WORDS = [f"word{number}" for number in range(300)]
WIDTH = 256


def tensors_of(layers, width=WIDTH):
    names = [f"blk.{layer}.attn_q.weight" for layer in range(layers)]
    return [(name, (width, width), 12, width // 256 * 144 * width) for name in names]


def model(path, layers=4, words=None, architecture="llama", width=WIDTH, more=None):
    metadata = {
        "general.architecture": architecture,
        f"{architecture}.block_count": layers,
        f"{architecture}.context_length": 32768,
        f"{architecture}.embedding_length": width,
        f"{architecture}.attention.head_count": 4,
        "tokenizer.ggml.model": "gpt2",
        "tokenizer.ggml.pre": "llama-bpe",
        "tokenizer.ggml.tokens": words or WORDS,
        "tokenizer.ggml.eos_token_id": 2,
        **(more or {}),
    }
    return write(path, metadata, tensors_of(layers, width))


def adapter(path, layers=4, architecture="llama", width=WIDTH, **more):
    metadata = {"general.type": "adapter", "adapter.type": "lora", "general.architecture": architecture, **more}
    tensors = []
    for layer in range(layers):
        name = f"blk.{layer}.attn_q.weight"
        tensors += [(name + ".lora_a", (width, 8), 1, width * 16), (name + ".lora_b", (8, width), 1, width * 16)]
    return write(path, metadata, tensors)


def write(path, metadata, tensors):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(gguf_files.header(metadata, tensors) + b"\0" * gguf_files.data_size(tensors))
    return path


class Bench(S.Search):
    """The engine of test_llamacpp_tuning, its models folder, and the folder of another tool beside it."""

    def setUp(self):
        super().setUp()
        self.other = self.tmp / "other tool" / "models"
        self.big = model(self.engine.models_folder() / "big.gguf", layers=12)
        for patch in (
            mock.patch.object(command_line, "server_help", lambda exe: HELP),
            mock.patch.dict(engines.ENGINES, {"llamacpp": self.engine}),
        ):
            patch.start()
            self.addCleanup(patch.stop)
        self.addCleanup(llamacpp.SERVER.update, {"mesures_refuse": frozenset(), "essai_options": None})
        self.addCleanup(llamacpp.SERVER.pop, "cache_8_refuse", None)
        self.addCleanup(llamacpp.SERVER.pop, "cache_autre", None)

    def refused(self, action, words):
        with self.assertRaises(EngineError) as caught:
            action()
        self.assertIn(words, str(caught.exception))

    def after(self, option, command=None):
        command = command or self.servers[-1]
        return command[command.index(option) + 1] if option in command else None

    @property
    def servers(self):
        """The servers started: `subprocess.Popen` is replaced for everyone, the probe of the machine included."""
        return [command for command in self.started if "--port" in command]

    def start(self, name="big"):
        self.engine.start(name, 4096)
        return self.servers[-1]


def tests_of(case):
    """`Bench` inherits the tests of the search only for its setup: they run in their own file."""
    for name in [name for name in dir(S.Search) if name.startswith("test_")]:
        setattr(case, name, None)
    return case


tests_of(Bench)


class Paths(Bench):
    def test_what_is_not_a_whole_path_of_this_machine_is_refused(self):
        for text in ("", None, 12, "relative.gguf", "a\0b", "x" * 2000, "../up.gguf"):
            with self.assertRaises(EngineError, msg=repr(text)):
                local_files.asked_path(text)

    def test_another_machine_is_never_asked(self):
        with mock.patch.object(local_files.os, "readlink", side_effect=AssertionError("the disk was asked")):
            for text in (r"\\server\share\m.gguf", "//server/share/m.gguf", r"\/server\share\m.gguf", r"\\?\C:\m.gguf"):
                self.refused(lambda text=text: local_files.gguf_path(text), "autre machine")

    def test_a_link_to_another_machine_is_refused_before_it_is_followed(self):
        link = self.other / "m.gguf"
        targets = {str(link): r"\\server\share\m.gguf"}

        def readlink(path):
            if str(path) in targets:
                return targets[str(path)]
            raise OSError("not a link")

        with (
            mock.patch.object(local_files.os, "readlink", readlink),
            mock.patch.object(Path, "is_file", side_effect=AssertionError("the link was followed")),
        ):
            self.refused(lambda: local_files.gguf_path(str(link)), "autre machine")

    def test_only_gguf_files_and_the_quotes_of_copy_as_path_are_taken_off(self):
        found = model(self.other / "m.gguf")
        self.assertEqual(local_files.gguf_path(f'"{found}"'), found)
        secret = self.other / "secret.txt"
        secret.write_text("secret", encoding="utf-8")
        self.refused(lambda: local_files.gguf_path(str(secret)), ".gguf")
        if os.name == "nt":
            self.refused(lambda: local_files.gguf_path(f"{secret}:x.gguf"), "chemin complet")
        self.refused(lambda: local_files.gguf_path(str(self.other / "none.gguf")), "n'existe pas")


class InPlace(Bench):
    def listed(self):
        return self.engine.models()["installes"]

    def test_a_file_is_described_then_used_where_it_is(self):
        path = model(self.other / "Some Model (v2)-Q4_K_M.gguf")
        (seen,) = self.engine.inspect(str(path))["files"]
        self.assertEqual((seen["precision"], seen["architecture"], seen["fichiers"]), ("Q4_K_M", "llama", 1))
        self.assertEqual((seen["taille"], seen["probleme"], seen["deja"]), (path.stat().st_size, "", ""))
        before = sorted(self.tmp.rglob("*.gguf"))
        self.assertEqual(self.engine.add_files([str(path)]), ["Some-Model-v2-Q4_K_M"])
        self.assertEqual(sorted(self.tmp.rglob("*.gguf")), before, "nothing was copied")
        self.assertIn("Some-Model-v2-Q4_K_M", self.listed())
        self.assertEqual(self.after("-m", self.start("Some-Model-v2-Q4_K_M")), str(path))
        self.refused(lambda: self.engine.add_files([str(path)]), "déjà dans la liste")
        self.refused(lambda: self.engine.add_files([str(self.big)]), "déjà dans la liste")

    def test_taking_it_off_the_list_never_deletes_the_file(self):
        path = model(self.other / "kept.gguf")
        self.engine.add_files([str(path)])
        self.engine.set_adapters("kept", [{"path": str(adapter(self.other / "style.gguf")), "strength": 1.0}])
        self.engine.start("kept", 4096)
        self.engine.delete_model("kept")
        self.assertTrue(path.is_file() and (self.other / "style.gguf").is_file())
        self.assertNotIn("kept", self.listed())
        self.assertIsNone(llamacpp.SERVER["proc"], "the server that had it is stopped")
        self.assertEqual(self.engine.adapters(), {})

    def test_a_file_that_is_away_is_not_offered_and_says_where_it_was(self):
        path = model(self.other / "away.gguf")
        self.engine.add_files([str(path)])
        path.unlink()
        self.assertNotIn("away", self.listed())
        self.refused(lambda: self.engine.start("away", 4096), "n'est plus là")
        self.engine.delete_model("away")
        self.assertEqual(self.engine.added(), {})

    def test_two_files_of_one_name_keep_both(self):
        self.engine.add_files([str(model(self.other / folder / "big.gguf")) for folder in ("a", "b")])
        self.assertEqual([n for n in self.listed() if n.startswith("big")], ["big", "big-2", "big-3"])

    def test_what_is_not_a_whole_model_says_why(self):
        cut = model(self.other / "cut.gguf")
        cut.write_bytes(cut.read_bytes()[:-50])
        (self.other / "text.gguf").write_text("not a model", encoding="utf-8")
        part = model(self.other / "set-00001-of-00002.gguf")
        cases = {
            str(cut): "coupé",
            str(self.other / "text.gguf"): "GGUF lisible",
            str(part): "manque",
            str(adapter(self.other / "lora.gguf")): "adaptateur LoRA",
            str(model(self.other / "mmproj-x.gguf")): "pièce",
        }
        for path, words in cases.items():
            self.assertIn(words, self.engine.inspect(path)["files"][0]["probleme"], path)
            self.refused(lambda path=path: self.engine.add_files([path]), words)
        self.assertEqual(self.engine.added(), {}, "nothing is kept of a request that is refused")

    def test_a_folder_gives_its_models_and_not_their_parts(self):
        for name in ("a/one-Q4_K_M.gguf", "a/mmproj-one-f16.gguf", "b/two.gguf", ".hidden/three.gguf"):
            model(self.other / name)
        for number in (1, 2):
            model(self.other / f"b/set-0000{number}-of-00002.gguf")
        (self.other / "notes.txt").write_text("x", encoding="utf-8")
        seen = self.engine.inspect(str(self.other))
        self.assertTrue(seen["folder"])
        self.assertEqual([file["nom"] for file in seen["files"]], ["one-Q4_K_M", "set", "two"])
        self.assertEqual(seen["files"][0]["projecteur"], "mmproj-one-f16.gguf")
        self.assertEqual(seen["files"][1]["fichiers"], 2)
        with mock.patch.object(local_files, "MAX_FOUND", 1):
            seen = self.engine.inspect(str(self.other))
        self.assertEqual((len(seen["files"]), seen["more"]), (1, True))

    def test_the_projector_beside_it_goes_with_it(self):
        path = model(self.other / "eyes-Q4_K_M.gguf")
        eyes = write(self.other / "mmproj-model-f16.gguf", {"general.architecture": "clip"}, [])
        model(self.other / "eyes-Q8_0.gguf")
        self.engine.add_files([str(path)])
        self.assertEqual(self.after("--mmproj", self.start("eyes-Q4_K_M")), str(eyes))
        model(self.other / "someone-else.gguf")
        self.assertIsNone(gguf_parts.projector_near(path), "two models in the folder: nobody knows whose it is")

    def test_a_copy_goes_to_the_models_folder_and_leaves_the_file(self):
        for number in (1, 2):
            model(self.other / f"set-0000{number}-of-00002.gguf")
        write(self.other / "mmproj-f16.gguf", {"general.architecture": "clip"}, [])
        paths = self.engine.check_copy([str(self.other / "set-00002-of-00002.gguf")])
        steps = []
        self.engine.copy_files(paths, lambda text, done, total: steps.append((done, total)))
        self.assertEqual(steps[-1][0], steps[-1][1])
        folder = self.engine.models_folder()
        self.assertIn("set", self.listed())
        self.assertTrue((folder / gguf_parts.projector_name("set.gguf")).is_file())
        self.engine.delete_model("set")
        self.assertEqual(len(list(self.other.glob("*.gguf"))), 3, "the copies went, not the files copied")
        self.assertEqual(list(folder.glob("*set*")), [])

    def test_a_copy_that_is_stopped_leaves_nothing_half_done(self):
        path = model(self.other / "half.gguf")

        def stop(*_):
            raise RuntimeError("stopped")

        with self.assertRaises(RuntimeError):
            self.engine.copy_files([path], stop)
        self.assertEqual(list(self.engine.models_folder().glob("half*")), [])

    def test_no_copy_without_room(self):
        path = model(self.other / "wide.gguf")
        with mock.patch.object(ml.common, "free_space", lambda folder: 1.0):
            self.refused(lambda: self.engine.check_copy([str(path)]), "Pas assez de place")

    def test_the_router_has_it_too(self):
        self.engine.add_files([str(model(self.other / "far.gguf"))])
        names, text = self.engine._preset(8192, "cpu", False, [], 0)
        self.assertIn("far", names)
        self.assertIn("model = " + str(self.other / "far.gguf").replace("\\", "/"), text)


class Adapters(Bench):
    def put(self, *given):
        self.engine.set_adapters("big", [{"path": str(path), "strength": strength} for path, strength in given])

    def test_only_a_lora_made_for_this_model_is_taken(self):
        cases = {
            "autre famille": adapter(self.other / "a.gguf", architecture="qwen3"),
            "autre taille": adapter(self.other / "b.gguf", width=512),
            "adaptateur LoRA": model(self.other / "c.gguf"),
            "pas un LoRA": adapter(self.other / "d.gguf", **{"adapter.type": "control"}),
            "ne se lit pas": adapter(self.other / "e.gguf", layers=0),
        }
        for words, path in cases.items():
            self.refused(lambda path=path: self.put((path, 1.0)), words)
        self.refused(lambda: self.put((adapter(self.other / "deep.gguf", layers=20), 1.0)), "autre taille")
        self.refused(lambda: self.put((adapter(self.other / "a,b.gguf"), 1.0)), "virgule")
        good = adapter(self.other / "good.gguf")
        for strength in (0, -1, 3):
            self.refused(lambda strength=strength: self.put((good, strength)), "0,05 à 2")
        self.refused(lambda: self.put((good, 1.0), (good, 0.5)), "déjà sur ce modèle")
        self.assertEqual(self.engine.adapters(), {})

    def test_they_are_loaded_with_the_model_and_their_strength_is_given(self):
        log = self.tmp / "lora.log"
        os.environ["LUTIN_FAUX_LORA"] = str(log)
        one, two = adapter(self.other / "one.gguf"), adapter(self.other / "two.gguf")
        self.put((one, 1.0), (two, 0.5))
        self.assertEqual(self.after("--lora", self.start()), f"{one},{two}")
        self.assertEqual(json.loads(log.read_text("utf-8")), [{"id": 0, "scale": 1.0}, {"id": 1, "scale": 0.5}])
        self.assertNotIn("--lora", self.start("dense"), "another model has none")
        with mock.patch.object(command_line, "server_help", lambda exe: OLD_HELP):
            command = self.start()
            self.assertEqual(command.count("--lora"), 2, "an older version takes one at a time")
        self.put()
        self.assertNotIn("--lora", self.start())
        self.assertTrue(one.is_file())

    def test_the_kept_conversation_is_not_the_one_of_another_adapter(self):
        self.start()
        plain = self.engine._slot_name(self.big, 4096)
        self.put((adapter(self.other / "one.gguf"), 1.0))
        self.start()
        self.assertNotEqual(self.engine._slot_name(self.big, 4096), plain)

    def test_one_that_is_away_or_refused_stops_the_start_with_its_name(self):
        path = adapter(self.other / "style.gguf")
        self.put((path, 0.8))
        os.environ["LUTIN_FAUX_SANS_LORA"] = "1"
        self.refused(self.start, "refuse un adaptateur")
        self.assertEqual(len(self.servers), 1, "not tried again without what the person asked")
        path.unlink()
        self.refused(self.start, "style.gguf")
        self.put((path, 0.4))  # its strength may still change
        self.assertEqual(self.engine.adapters("big")[0]["force"], 0.4)

    def test_the_router_gets_them_in_its_file(self):
        folder = Path(self.engine.server_ready()).parent
        near = {"fichier": Path("near.gguf"), "force": 0.5}
        self.assertEqual(command_line.preset_adapters([dict(near, force=1)], folder), [("lora", "near.gguf")])
        self.assertEqual(command_line.preset_adapters([near], folder), [("lora-scaled", "near.gguf:0.5")])
        far = {"fichier": Path("C:/x.gguf"), "force": 0.5}
        with mock.patch.object(command_line.os.path, "relpath", side_effect=ValueError("another disk")):
            self.assertIsNone(command_line.preset_adapters([far], folder))
        self.put((adapter(self.other / "one.gguf"), 1.0))
        _names, text = self.engine._preset(8192, "cpu", False, [], 0)
        section = text.partition("[big]")[2].partition("\n[")[0]
        self.assertIn("lora = ", section)
        self.assertNotIn("lora", text.replace(section, ""))


class Drafts(Bench):
    def setUp(self):
        super().setUp()
        self.small = model(self.engine.models_folder() / "small.gguf", layers=1)
        model(self.engine.models_folder() / "stranger.gguf", layers=1, words=[word + "x" for word in WORDS])
        model(self.engine.models_folder() / "embed-tiny.gguf", layers=1)
        model(self.engine.models_folder() / "similar.gguf", layers=10)
        for patch in (mock.patch.object(memory_peak.health, "video_memory", lambda: {"libre": 5}),):
            patch.start()
            self.addCleanup(patch.stop)

    def test_vocabularies_are_compared_word_by_word(self):
        def words(name, given, **more):
            return gguf_header.vocabulary(model(self.other / (name + ".gguf"), words=given, more=more))

        base = words("base", WORDS)
        self.assertEqual(base["words"], 300)
        self.assertTrue(gguf_header.same_words(base, words("same", list(WORDS))))
        self.assertTrue(gguf_header.same_words(base, words("longer", [*WORDS, "a", "b"])), "a few words more")
        self.assertTrue(gguf_header.same_words(base, words("special", ["<s>", *WORDS[1:]])), "the first ones differ")
        self.assertFalse(gguf_header.same_words(base, words("changed", [*WORDS[:100], "other", *WORDS[101:]])))
        self.assertFalse(gguf_header.same_words(base, words("far", WORDS[:100])))
        self.assertFalse(gguf_header.same_words(base, words("end", WORDS, **{"tokenizer.ggml.eos_token_id": 9})))
        self.assertFalse(gguf_header.same_words({}, {}))
        (self.other / "bad.gguf").write_bytes((self.other / "base.gguf").read_bytes()[:600])
        self.assertEqual(gguf_header.vocabulary(self.other / "bad.gguf"), {})

    def test_only_a_small_model_with_the_same_words_is_offered(self):
        self.assertEqual(sweep.drafts(self.engine, "big"), ["small"])
        for wrong in ("stranger", "similar", "big", "embed-tiny", "unknown"):
            with self.assertRaises(tuning.TuningError, msg=wrong):
                sweep.set_draft(self.engine, "big", wrong)

    def test_the_kept_one_goes_on_the_command_line(self):
        sweep.set_draft(self.engine, "big", "small", 8)
        command = self.start()
        self.assertEqual(self.after("--spec-draft-model"), str(self.small.resolve()))
        self.assertEqual((self.after("--spec-draft-n-max"), self.after("--spec-type")), ("8", "draft-simple"))
        self.assertEqual(command.count("--spec-type"), 1, "not with the guesses from the conversation")
        self.assertNotIn("--draft-max", command, "a name the help still has, as removed")
        with mock.patch.object(command_line, "server_help", lambda exe: OLD_HELP):
            self.start("dense")
            self.start()
            self.assertEqual((self.after("--model-draft") is not None, self.after("--draft-max")), (True, "8"))
        sweep.set_draft(self.engine, "big", "")
        self.assertNotIn("--spec-draft-model", self.start())
        self.assertEqual(sweep.options_kept(self.engine), {})

    def test_a_server_that_refuses_it_starts_without(self):
        sweep.set_draft(self.engine, "big", "small")
        real = self.fake

        def fake(command, **kw):
            if "--spec-draft-model" in command:
                self.started.append(command)
                return S.REAL_POPEN([S.sys.executable, "-c", "raise SystemExit(1)"], **kw)
            return real(command, **kw)

        with mock.patch.object(llamacpp.subprocess, "Popen", fake):
            self.start()
        self.assertEqual(["--spec-draft-model" in command for command in self.servers], [True, False])
        self.assertFalse(sweep.in_use(self.engine, "big"))

    def test_a_deleted_one_is_left_out(self):
        sweep.set_draft(self.engine, "big", "small")
        self.engine.delete_model("small")
        self.assertNotIn("--spec-draft-model", self.start())

    def test_why_none_can_be_used(self):
        with mock.patch.object(self.engine, "router_active", lambda: True):
            self.assertIn("routeur", sweep.no_draft(self.engine, "big"))
        with mock.patch.object(command_line, "server_help", lambda exe: "--threads"):
            self.assertIn("mets-la à jour", sweep.no_draft(self.engine, "big"))
        write(self.big.with_name("mmproj-big.gguf"), {"general.architecture": "clip"}, [])
        self.assertIn("images", sweep.no_draft(self.engine, "big"))

    def measure(self, plain, drafted):
        """The measure with and without the small model, with these (writing, reading) speeds."""
        asked = []

        def figures(engine, name, options):
            asked.append(dict(options))
            found = drafted if options.get("brouillon") else plain
            if isinstance(found, Exception):
                raise found
            return {"ecriture": found[0], "lecture": found[1], "ram_libre": 9, "vram_libre": 5}

        with mock.patch.object(sweep, "_figures", figures):
            sweep.start(self.engine, "big", lambda: False, "small")
            end = time.monotonic() + 20
            while tuning.running() and time.monotonic() < end:
                time.sleep(0.02)
        return tuning.view(), asked

    def test_measured_it_stays_only_when_it_is_faster(self):
        state, asked = self.measure((10.0, 400), (18.0, 380))
        self.assertEqual(asked, [{}, {"brouillon": "small"}])
        self.assertIn("1,8 fois plus vite : gardé", state["conseil"])
        kept = sweep.options_kept(self.engine)["big"]
        self.assertEqual(
            (kept["brouillon"], kept["avant"]["ecriture"], kept["apres"]["ecriture"]), ("small", 10.0, 18.0)
        )
        for slower in ((10.2, 400), (18.0, 200), RuntimeError("out of memory")):
            state, _asked = self.measure((10.0, 400), slower)
            self.assertIn("pas gardé", state["conseil"], slower)
            self.assertEqual(sweep.options_kept(self.engine), {}, slower)
        self.assertIsNone(llamacpp.SERVER["essai_moe"], "the engine is given back")

    def test_the_other_measured_options_stay(self):
        ml.configure("llamacpp", mesures={"big": {"ubatch": 2048, "avant": {"ecriture": 9}, "date": "2026-01-01"}})
        _state, asked = self.measure((10.0, 400), (10.0, 400))
        self.assertEqual(asked, [{"ubatch": 2048}, {"ubatch": 2048, "brouillon": "small"}])
        self.assertEqual(sweep.options_kept(self.engine)["big"]["avant"], {"ecriture": 9}, "their figures too")
        self.measure((10.0, 400), (15.0, 400))
        self.assertEqual(sweep.clean(sweep.options_kept(self.engine)["big"]), {"ubatch": 2048, "brouillon": "small"})
        self.assertIn(
            {"mtp": False, "brouillon": "small"}, sweep.check(self.engine, "big"), "« Optimise » tries it too"
        )

    def test_its_memory_counts_in_the_placement(self):
        path = self.small
        facts = fit_assistant.of_file(path)
        size = fit_assistant.draft_bytes(path, 8192)
        self.assertEqual(size, sum(facts["bytes"].values()) + gguf_model.cache_bytes(facts, 8192))
        on = fit_assistant.machine_probe.from_profile(hardware.demo_profile(), self.tmp)
        kept = {"vram": 1 << 30, "ram": 4 << 30, "disk": 0}
        whole = placement.sketch(6 << 30)
        plain = placement.plan(whole, on, kept, context=8192)
        beside = placement.plan(whole, on, kept, context=8192, draft=1 << 30)
        self.assertEqual(beside["vram"]["draft"], 1 << 30)
        self.assertNotIn("draft", plain["vram"])
        no_card = placement.plan(whole, dict(on, cards=[]), kept, context=8192, draft=1 << 30)
        self.assertEqual(no_card["ram"]["draft"], 1 << 30)

    def test_the_start_on_a_card_counts_it_and_says_where_it_goes(self):
        ml.configure("llamacpp", variante_installee="cuda")
        sweep.set_draft(self.engine, "big", "small")
        seen = []

        def plan(engine, path, ctx, size=0, places=1, draft=0):
            seen.append(draft)
            return {"vram": {"overhead": 1}, "ram": {"experts": 0, "draft": draft}, "disk": {"lazy": 0, "experts": 0},
                    "context": ctx, "whole_on_card": False, "level": "tight", "margin": 1 << 29}  # fmt: skip

        with (
            mock.patch.object(fit_assistant, "launch_plan", plan),
            mock.patch.object(command_line, "server_help", lambda exe: HELP + "\n--fit-target n --fit on"),
        ):
            self.start()
        self.assertEqual(seen, [fit_assistant.draft_bytes(self.small.resolve(), 4096)])
        self.assertEqual(self.after("--spec-draft-ngl"), "0", "it found its place in the memory")


class Cache(Bench):
    def set(self, **given):
        ml.configure_advanced("llamacpp", given)

    def test_automatic_changes_nothing(self):
        for variant in ("cuda", "vulkan", "cpu"):
            self.assertEqual(
                command_line.cache_arguments(HELP, variant), command_line.compressed_cache(HELP, variant), variant
            )

    def test_what_the_person_chose_goes_on_the_command_line_on_any_machine(self):
        self.set(type_cache="q4_0")
        self.start()
        self.assertEqual((self.after("-ctk"), self.after("-ctv"), self.after("-fa")), ("q4_0", "q4_0", "on"))
        self.assertEqual(self.engine.cache_type(), "q4_0", "and in the placement")
        self.assertEqual(fit_assistant._options(self.engine)["cache_type"], "q4_0")
        self.set(type_cache="", attention_flash="off")
        self.start()
        self.assertEqual((self.after("-ctk"), self.after("-fa")), (None, "off"))
        self.set(attention_flash="")
        self.assertNotIn("-fa", self.start())
        self.assertNotIn("cache_type", fit_assistant._options(self.engine))

    def test_an_older_server_gets_what_it_knows(self):
        self.assertEqual(command_line.cache_arguments(OLD_HELP, "cpu", "q8_0"), ["-fa", "-ctk", "q8_0", "-ctv", "q8_0"])
        self.assertEqual(command_line.cache_arguments(OLD_HELP, "cpu", "", "off"), [])
        self.assertEqual(command_line.cache_arguments("--threads", "cuda", "q8_0", "on"), [])
        self.assertEqual(
            command_line.preset_cache(["-fa", "-ctk", "q8_0"]), [("flash-attn", "on"), ("cache-type-k", "q8_0")]
        )

    def test_what_cannot_go_together_is_refused(self):
        self.refused(lambda: self.set(type_cache="q8_0", attention_flash="off"), "flash")
        self.set(attention_flash="off")
        self.refused(lambda: self.set(type_cache="q4_0"), "flash")
        self.refused(lambda: self.set(type_cache="f16; rm"), "valeurs proposées")

    def test_a_machine_that_refuses_it_starts_without_and_the_settings_say_so(self):
        os.environ["LUTIN_FAUX_SANS_FA"] = "1"
        self.set(type_cache="q8_0")
        self.assertNotIn("-ctk", self.start())
        self.assertTrue(ml.settings_view("llamacpp")["avance"]["cache_refuse"])
        self.set(type_cache="q4_0")
        self.assertFalse(ml.settings_view("llamacpp")["avance"]["cache_refuse"], "another choice is tried")

    def test_the_router_gets_it(self):
        self.set(type_cache="q4_0")
        _names, text = self.engine._preset(8192, "cpu", False, [], 0)
        self.assertIn("flash-attn = on\ncache-type-k = q4_0\ncache-type-v = q4_0", text)


class Routes(Bench):
    def setUp(self):
        super().setUp()
        for patch in (
            mock.patch.object(model_fit, "ready_profile", hardware.demo_profile),
            mock.patch.object(offline, "is_active", lambda *a, **k: False),
        ):
            patch.start()
            self.addCleanup(patch.stop)

    def ask(self, method, path, body=None, **query):
        handler, right = next(
            (route.handler, route.right)
            for route in api_v1.ROUTES
            if route.method == method and route.template == "/engines/llamacpp/" + path
        )
        return handler(Request(None, {}, query, body)), right

    def fails(self, status, *asked, **query):
        with self.assertRaises(ApiError) as caught:
            self.ask(*asked, **query)
        self.assertEqual(caught.exception.status, status)
        return caught.exception.message

    def test_what_takes_a_path_or_changes_the_engine_is_for_the_configurator(self):
        rights = {(r["method"], r["path"].rpartition("llamacpp/")[2]): r["right"] for r in api_v1.table()}
        for asked in (
            ("POST", "files/check"),
            ("POST", "files"),
            ("GET", "adapters"),
            ("PUT", "adapters"),
            ("PUT", "drafts"),
        ):
            self.assertEqual(rights[asked], CONFIGURATOR, asked)

    def test_a_file_is_checked_then_added_and_the_list_says_it_is_used_in_place(self):
        path = model(self.other / "mine-Q4_K_M.gguf")
        seen, _right = self.ask("POST", "files/check", {"path": str(path)})
        self.assertEqual((seen["folder"], seen["more"], len(seen["files"])), (False, False, 1))
        self.assertEqual(
            sorted(seen["files"][0]),
            ["architecture", "fit", "listed_as", "name", "parts", "path", "problem", "projector", "quantization", "size_bytes"],
        )  # fmt: skip
        self.assertEqual(seen["files"][0]["fit"]["level"], "comfortable")
        self.assertEqual(self.ask("POST", "files", {"paths": [str(path)]})[0]["added"], ["mine-Q4_K_M"])
        self.assertEqual(
            self.ask("POST", "files/check", {"path": str(path)})[0]["files"][0]["listed_as"], "mine-Q4_K_M"
        )
        self.ask("PUT", "adapters", {"model": "mine-Q4_K_M", "adapters": [{"path": str(adapter(self.other / "s.gguf")), "strength": 0.5}]})  # fmt: skip
        listed = {item["name"]: item for item in model_sources.LlamaCppSource(self.engine).installed()}
        self.assertEqual((listed["mine-Q4_K_M"]["in_place"], listed["big"]["in_place"]), (True, False))
        self.assertEqual(listed["mine-Q4_K_M"]["adapters"], [{"name": "s", "strength": 0.5, "missing": False}])
        self.assertNotIn(str(self.other), json.dumps(listed), "the list, open to every session, gives no path")
        path.unlink()
        listed = {item["name"]: item for item in model_sources.LlamaCppSource(self.engine).installed()}
        self.assertTrue(listed["mine-Q4_K_M"]["missing"] and listed["mine-Q4_K_M"]["removable"])

    def test_a_copy_is_a_task_of_the_engine(self):
        path = model(self.other / "copied.gguf")
        (status, answer), _right = self.ask("POST", "files", {"paths": [str(path)], "copy": True})
        self.assertEqual((status, answer), (202, {"added": [], "copying": True}))
        end = time.monotonic() + 20
        while (engines.task("llamacpp") or {}).get("statut") == "en cours" and time.monotonic() < end:
            time.sleep(0.02)
        self.assertIn("copied", self.engine.models()["installes"])
        self.assertIn("contient déjà", self.fails(400, "POST", "files", {"paths": [str(path)], "copy": True}))

    def test_bodies_that_are_not_what_is_expected(self):
        for path, body in (
            ("files/check", {}),
            ("files/check", {"path": 3}),
            ("files", {"paths": []}),
            ("files", {"paths": [1]}),
            ("files", {"paths": ["x"], "copy": "yes"}),
        ):
            self.fails(400, "POST", path, body)
        for given in ("x", [{}], [{"path": "x", "strength": True}], [{"path": "x", "strength": float("nan")}]):
            self.fails(400, "PUT", "adapters", {"model": "big", "adapters": given})
        self.fails(404, "PUT", "adapters", {"model": "nobody", "adapters": []})
        self.fails(404, "GET", "drafts", model="../x")
        for words in (0, 17, "8", True):
            self.fails(400, "PUT", "drafts", {"model": "big", "draft": "", "words": words})

    def test_nothing_changes_under_an_answer(self):
        with mock.patch.dict(api_v1.model_files._m.ACTIVE_TURNS, {"c": 1}):
            self.fails(409, "PUT", "adapters", {"model": "big", "adapters": []})
            self.fails(409, "PUT", "drafts", {"model": "big", "draft": ""})

    def test_the_draft_models_are_proposed_kept_and_measured(self):
        model(self.engine.models_folder() / "small.gguf", layers=1)
        seen, _right = self.ask("GET", "drafts", model="big")
        self.assertEqual([one["name"] for one in seen["possible"]], ["small"])
        seen, _right = self.ask("PUT", "drafts", {"model": "big", "draft": "small", "words": 4})
        self.assertEqual((seen["draft"], seen["words"], seen["in_use"]), ("small", 4, True))
        self.assertIn("ne peut pas aider", self.fails(400, "PUT", "drafts", {"model": "big", "draft": "dense"}))
        with mock.patch.object(sweep, "start") as start:
            self.ask("POST", "sweep", {"model": "big", "draft": "small", "words": 4})
        self.assertEqual(start.call_args.args[1:2] + start.call_args.args[3:], ("big", "small", 4))
        self.fails(400, "POST", "sweep", {"model": "big", "draft": ""})
        self.assertEqual(self.ask("GET", "sweep")[0]["kept"]["big"]["draft"], "small")


if __name__ == "__main__":
    unittest.main()
