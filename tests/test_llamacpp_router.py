"""llama.cpp in router mode (several models without restarting the server), generated access key, expert layers, pinned version, embeddings by the engine."""

import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock
from typing import ClassVar

import context  # noqa: F401

_TEMP = Path(tempfile.mkdtemp(prefix="lutin-routeur-env-"))
for cle, value in {
    "LUTIN_RACINE": str(_TEMP / "projet"),
    "LUTIN_DONNEES": str(_TEMP / "donnees"),
    "LUTIN_MEMOIRE": str(_TEMP / "memoire"),
    "LUTIN_SANS_DEMARRAGE": "1",
    "LUTIN_SANS_GARDE": "1",
}.items():
    os.environ.setdefault(cle, value)
(_TEMP / "projet").mkdir(exist_ok=True)

from lutin import core as _m  # noqa: E402,F401  (imported first: otherwise import cycle; it registers the engines)
from lutin import llamacpp_engine as ml  # noqa: E402
from lutin import engines, engine_updates  # noqa: E402  (after the environment set-up above)

VRAI_POPEN = subprocess.Popen
FAUX = str(Path(__file__).resolve().parent / "fixtures" / "fake_llama_server.py")
AIDE_COMPLETE = "--models-preset --models-max --api-key --n-cpu-moe --threads --fit --mmproj"
MESSAGE = [{"role": "user", "content": "Salut"}]


def port_libre():
    import socket

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="lutin-routeur-"))
        self.ancien = dict(engines.CONTEXT)
        engines.CONTEXT.update(
            donnees=lambda: self.tmp, en_docker=lambda: False, hors_ligne=lambda: False, profil=lambda: None
        )
        self.m = engines.ENGINES["llamacpp"]  # the registered instance: it is the one regler_avance finds
        self.args = self.tmp / "args.jsonl"
        os.environ["LUTIN_FAUX_ARGS"] = str(self.args)
        self.addCleanup(self.fin)
        d = self.m.models_folder()
        d.mkdir(parents=True)
        for nom in ("un", "deux", "nomic-embed-text"):
            (d / (nom + ".gguf")).write_bytes(b"GGUF")
        ml.configure("llamacpp", port=port_libre(), variante_installee="cpu")
        self.aide = AIDE_COMPLETE
        patchs = [
            mock.patch.object(self.m, "server_ready", lambda: Path("llama-server")),
            mock.patch.object(ml.command_line, "server_help", lambda exe: self.aide),
            mock.patch.object(ml.subprocess, "Popen", self.lancer_faux),
        ]
        for p in patchs:
            p.start()
            self.addCleanup(p.stop)

    def lancer_faux(self, commande, **kw):
        self.environnements = [*getattr(self, "environnements", []), kw.get("env")]
        return VRAI_POPEN([sys.executable, FAUX, *commande[1:]], **kw)

    def lancements(self):
        return (
            [json.loads(line) for line in self.args.read_text(encoding="utf-8").splitlines()]
            if self.args.exists()
            else []
        )

    def fin(self):
        self.m.stop()
        os.environ.pop("LUTIN_FAUX_ARGS", None)
        engines.CONTEXT.update(self.ancien)


class Routeur(Base):
    def test_preset_describes_each_model_and_refuses_dangerous_names(self):
        t = ml.preset_text(
            [
                ("un", Path("C:/m/un.gguf"), None),
                ("vision", "/m/v.gguf", "/m/mm.gguf"),
                ("nomic-embed-text", "/m/e.gguf", None),
                ("mal]\nmodel = /etc/passwd", "/x.gguf", None),
            ],
            8192,
            {"fils": 8, "n_cpu_moe": 20, "ngl": 99},
        )
        self.assertIn("[un]\nmodel = C:/m/un.gguf", t)
        self.assertIn("mmproj = /m/mm.gguf", t)
        self.assertIn("[nomic-embed-text]\nmodel = /m/e.gguf\nembeddings = true", t)
        self.assertIn("c = 8192", t)
        self.assertIn("threads = 8", t)
        self.assertIn("n-cpu-moe = 20", t)
        self.assertNotIn("passwd", t, "un nom qui tente d'ajouter une ligne est écarté")
        self.assertEqual(t.count("[*]"), 1)

    def test_file_not_kept_in_ram_on_top_of_card(self):
        """A 22 GB model in VRAM was ALSO kept whole in RAM (mmap): the PC saturated. `no-mmap` as soon as a graphics card serves, including with `--fit`."""
        for ajuste in (False, True):
            self.assertIn(
                "no-mmap = true",
                ml.preset_text(
                    [("un", "/m/un.gguf", None)], 8192, {"fils": 8, "ngl": 99 if not ajuste else 0, "sans_mmap": True}
                ),
            )
        self.assertNotIn("no-mmap", ml.preset_text([("un", "/m/un.gguf", None)], 8192, {"fils": 8, "sans_mmap": False}))

    def test_two_models_follow_each_other_without_restarting_server(self):
        """Criterion: two models (two roles) served one after the other by the same server."""
        ml.configure_advanced("llamacpp", {"routeur": True})
        self.assertTrue(self.m.router_active())
        r1 = self.m.chat({"model": "un", "messages": MESSAGE, "options": {"num_ctx": 4096}}, 30)
        self.assertEqual(r1["message"]["content"].split(" (")[0], "réponse de un")
        proc = ml.SERVER["proc"]
        r2 = self.m.chat({"model": "deux", "messages": MESSAGE, "options": {"num_ctx": 4096}}, 30)
        self.assertEqual(r2["message"]["content"].split(" (")[0], "réponse de deux")
        r3 = self.m.chat({"model": "un", "messages": MESSAGE, "options": {"num_ctx": 4096}}, 30)
        self.assertEqual(r3["message"]["content"].split(" (")[0], "réponse de un")
        self.assertIs(ml.SERVER["proc"], proc, "le même processus a servi les trois réponses")
        self.assertEqual(len(self.lancements()), 1, "un seul lancement du serveur")
        commande = self.lancements()[0]
        self.assertIn("--models-preset", commande)
        self.assertNotIn("-m", commande)
        self.assertEqual(commande[commande.index("--models-max") + 1], "2")
        self.assertEqual(self.m.in_memory("un"), {"taille": 0, "vram": 0})
        self.assertEqual(self.m.in_memory("deux"), {"taille": 0, "vram": 0})
        self.assertIsNone(self.m.in_memory("absent"))
        self.assertIs(ml.SERVER["pret"], True, "the server answered: its model is in memory")
        ml.SERVER["pret"] = False  # as between the launch and its first answer
        try:
            self.assertIsNone(
                self.m.in_memory("un"),
                "a server still reading its model is not « in memory » (the pill says « loading »)",
            )
        finally:
            ml.SERVER["pret"] = True
        self.assertIn("Routeur démarré", self.m.status()["detail"])
        preset = (self.m.folder() / "modeles.ini").read_text(encoding="utf-8")
        for nom in ("un", "deux", "nomic-embed-text"):
            self.assertIn(f"[{nom}]", preset)

    def test_model_downloaded_later_restarts_router_once(self):
        ml.configure_advanced("llamacpp", {"routeur": True})
        self.m.chat({"model": "un", "messages": MESSAGE}, 30)
        (self.m.models_folder() / "trois.gguf").write_bytes(b"GGUF")
        self.m.chat({"model": "trois", "messages": MESSAGE}, 30)
        self.m.chat({"model": "un", "messages": MESSAGE}, 30)
        self.assertEqual(len(self.lancements()), 2)

    def test_without_router_mode_server_restarts_as_before(self):
        self.m.chat({"model": "un", "messages": MESSAGE}, 30)
        self.m.chat({"model": "deux", "messages": MESSAGE}, 30)
        self.assertEqual(len(self.lancements()), 2)
        self.assertIn("-m", self.lancements()[0])

    def test_router_refused_if_program_does_not_know_it(self):
        self.aide = "--api-key --threads"
        with self.assertRaises(ml.EngineError):
            ml.configure_advanced("llamacpp", {"routeur": True})
        self.assertFalse(self.m.router_active())

    def test_embeddings_through_router_and_refusal_without_router(self):
        with self.assertRaises(ml.EngineError) as e:
            self.m.embeddings("nomic-embed-text", ["a"])
        self.assertIn("routeur", str(e.exception))
        ml.configure_advanced("llamacpp", {"routeur": True})
        v = self.m.embeddings("nomic-embed-text", ["a", "bbb"])
        self.assertEqual([x[0] for x in v], [1.0, 3.0])
        proc = ml.SERVER["proc"]
        self.m.chat({"model": "un", "messages": MESSAGE}, 30)
        self.assertIs(
            ml.SERVER["proc"], proc, "le modèle de recherche et celui de conversation vivent dans le même serveur"
        )


class ClesEtReglages(Base):
    def test_settings_held_briefly_neither_read_empty_nor_overwritten(self):
        """On Windows, moteurs.json is badly read for a moment when another program holds it (antivirus, another write replacing it).
        lire_config then returned {}, and the caller rewrote the file with its single change: external engines and keys lost. It is
        read again a bit later; and a write that hits a held file retries instead of failing."""
        ml.write_config(
            {
                "externes": [{"id": "lmstudio", "url": "http://127.0.0.1:1234/v1"}],
                "llamacpp": {"cle_serveur": "secrete"},
            }
        )
        vrai_lire, vrai_remplacer, refus = Path.read_text, os.replace, []

        def tenu(path, *a, **k):
            if path.name == "moteurs.json" and len(refus) < 2:
                refus.append(path)
                raise PermissionError(13, "Access is denied", str(path))
            return vrai_lire(path, *a, **k)

        with mock.patch.object(Path, "read_text", tenu):
            config = ml.read_config()
        self.assertEqual(config["llamacpp"]["cle_serveur"], "secrete", "relu un instant plus tard, pas lu vide")
        remplacements = []

        def remplacer(source, cible):
            remplacements.append(cible)
            if len(remplacements) < 3:
                raise PermissionError(13, "Access is denied", str(cible))
            return vrai_remplacer(source, cible)

        with mock.patch.object(ml.os, "replace", remplacer):
            ml.write_config(dict(config, nouveau=True))
        self.assertTrue(ml.read_config()["nouveau"], "écrit au troisième essai")
        self.assertEqual(
            [f.name for f in Path(self.tmp).iterdir() if f.name.endswith(".tmp")],
            [],
            "pas de fichier temporaire laissé",
        )

    def test_managed_server_has_generated_stable_key(self):
        k = self.m.api_key()
        self.assertGreaterEqual(len(k), 24)
        self.assertEqual(self.m.api_key(), k)
        self.m.chat({"model": "un", "messages": MESSAGE}, 30)
        commande = self.lancements()[0]
        self.assertEqual(commande[commande.index("--api-key") + 1], k)
        self.assertEqual(ml.read_config()["llamacpp"]["cle_serveur"], k)

    def test_key_no_longer_on_command_line_when_server_reads_variable(self):
        """On the command line, the key could be read in the machine's process list."""
        self.aide = AIDE_COMPLETE + " (env: llama_api_key)"
        k = self.m.api_key()
        self.m.chat({"model": "un", "messages": MESSAGE}, 30)
        self.assertNotIn("--api-key", self.lancements()[0])
        self.assertNotIn(k, self.lancements()[0])
        self.assertEqual(self.environnements[-1]["LLAMA_API_KEY"], k)

    def test_external_server_keeps_its_own_key(self):
        ml.configure("llamacpp", adresse="http://192.168.1.50:8080", cle="secret")
        self.assertEqual(self.m.api_key(), "secret")

    def test_expert_layers_passed_only_if_program_knows_them(self):
        ml.configure_advanced("llamacpp", {"n_cpu_moe": 12})
        self.m.chat({"model": "un", "messages": MESSAGE}, 30)
        c = self.lancements()[0]
        self.assertEqual(c[c.index("--n-cpu-moe") + 1], "12")
        self.m.stop()
        self.aide = "--api-key"
        self.m.chat({"model": "un", "messages": MESSAGE}, 30)
        self.assertNotIn("--n-cpu-moe", self.lancements()[1])

    def test_llama_cpp_1_0_loads_without_mapping_file_in_memory(self):
        """llama.cpp 1.0 removed `--no-mmap` (replaced by `--load-mode none`): without it, a model on the card stayed ALSO whole in RAM."""
        ml.configure("llamacpp", variante_installee="cuda")
        self.aide = AIDE_COMPLETE + " -lm, --load-mode MODE"
        self.m.chat({"model": "un", "messages": MESSAGE}, 30)
        c = self.lancements()[0]
        self.assertEqual(c[c.index("--load-mode") + 1], "none")
        self.assertNotIn("--no-mmap", c)
        self.m.stop()
        self.aide = AIDE_COMPLETE + " --no-mmap --load-mode"
        self.m.chat({"model": "un", "messages": MESSAGE}, 30)
        self.assertIn("--no-mmap", self.lancements()[1], "un serveur qui connaît encore --no-mmap le garde")
        self.assertNotIn("--load-mode", self.lancements()[1])
        self.assertIn(
            "load-mode = none",
            ml.preset_text([("un", "/m/un.gguf", None)], 8192, {"fils": 8, "ngl": 99, "chargement_direct": True}),
        )

    def test_conversation_cache_is_8_bit_as_with_ollama(self):
        """Maintainer (2026-11-22): « the same model as Ollama, and ExLlamaV3 or llama.cpp says not enough memory ». Ollama and TabbyAPI got a cache in 8 bits from Lutin,
        llama.cpp kept 16: twice the memory for the same window (9.4 GB instead of 4.7 for a 32B at 36,864 tokens)."""
        ml.configure("llamacpp", variante_installee="cuda")
        self.aide = (
            AIDE_COMPLETE + " -fa,   --flash-attn [on|off|auto] -ctk,  --cache-type-k type -ctv,  --cache-type-v type"
        )
        self.m.chat({"model": "un", "messages": MESSAGE}, 30)
        c = self.lancements()[0]
        self.assertEqual(
            (c[c.index("-fa") + 1], c[c.index("-ctk") + 1], c[c.index("-ctv") + 1]),
            ("on", "q8_0", "q8_0"),
            "the values' cache in 8 bits needs flash attention",
        )
        self.m.stop()
        self.aide = AIDE_COMPLETE + " -fa, --flash-attn -ctk, --cache-type-k -ctv, --cache-type-v"
        self.m.chat({"model": "un", "messages": MESSAGE}, 30)
        self.assertEqual(
            self.lancements()[1][self.lancements()[1].index("-fa") + 1], "-ctk", "an older server takes -fa alone"
        )
        self.m.stop()
        ml.configure("llamacpp", variante_installee="vulkan")
        self.m.chat({"model": "un", "messages": MESSAGE}, 30)
        self.assertNotIn(
            "-ctk",
            self.lancements()[2],
            "flash attention is not sure everywhere: left as it was outside CUDA and Metal",
        )
        self.m.stop()
        ml.configure("llamacpp", variante_installee="cuda")
        self.aide = AIDE_COMPLETE
        self.m.chat({"model": "un", "messages": MESSAGE}, 30)
        self.assertNotIn("-ctk", self.lancements()[3], "a server that does not know the options")
        preset = ml.preset_text([("un", "/m/un.gguf", None)], 8192, {"fils": 8, "ngl": 99, "cache_8_bits": True})
        self.assertIn("cache-type-v = q8_0", preset)
        self.assertIn("flash-attn = on", preset)
        self.assertNotIn("cache-type", ml.preset_text([("un", "/m/un.gguf", None)], 8192, {"fils": 8, "ngl": 99}))

    def test_server_refusing_8_bit_cache_restarts_as_before(self):
        """Some models or cards refuse flash attention: llama-server stops at once. A model that does not start at all would be worse than the memory it saves."""
        ml.configure("llamacpp", variante_installee="cuda")
        self.aide = (
            AIDE_COMPLETE + " -fa,   --flash-attn [on|off|auto] -ctk,  --cache-type-k type -ctv,  --cache-type-v type"
        )
        self.addCleanup(ml.SERVER.pop, "cache_8_refuse", None)
        with mock.patch.dict(os.environ, {"LUTIN_FAUX_SANS_FA": "1"}):
            r = self.m.chat({"model": "un", "messages": MESSAGE}, 30)
        self.assertTrue(r["message"]["content"].startswith("réponse de un"))
        self.assertEqual(
            [("-ctk" in c) for c in self.lancements()], [True, False], "tried in 8 bits, then started as before"
        )
        self.m.stop()
        self.m.chat({"model": "un", "messages": MESSAGE}, 30)
        self.assertNotIn("-ctk", self.lancements()[2], "not tried again in the same session")

    def test_ngram_speculation_is_on_where_the_server_lists_it(self):
        """Measured on the maintainer's machine (2026-12-09): ngram-cache wrote 1.68 times faster on an answer that
        takes up what it read, 1.1 times on an ordinary one, the same text. On by default, a setting turns it off."""
        listed = " --spec-type [none|ngram-cache|ngram-simple|ngram-mod]  type of speculative decoding"
        self.assertEqual(ml.ngram_speculation(AIDE_COMPLETE + listed), ["--spec-type", "ngram-cache"])
        self.assertEqual(ml.ngram_speculation(AIDE_COMPLETE + " --spec-type [none|ngram-simple]"), [], "not measured")
        self.assertEqual(ml.ngram_speculation(AIDE_COMPLETE), [], "an older llama-server")
        self.aide = AIDE_COMPLETE + listed
        self.m.chat({"model": "un", "messages": MESSAGE}, 30)
        c = self.lancements()[0]
        self.assertEqual(c[c.index("--spec-type") + 1], "ngram-cache")
        self.assertTrue(ml.settings_view("llamacpp")["avance"]["speculation_ngram_possible"])
        ml.configure_advanced("llamacpp", {"speculation_ngram": False})
        self.m.chat({"model": "un", "messages": MESSAGE}, 30)
        self.assertNotIn("--spec-type", self.lancements()[1], "turned off in the settings")
        self.assertFalse(ml.settings_view("llamacpp")["avance"]["speculation_ngram"])
        ml.configure_advanced("llamacpp", {"speculation_ngram": True})
        self.assertNotIn("speculation_ngram", ml.read_config()["llamacpp"], "on is the default: nothing stored")
        self.aide = AIDE_COMPLETE
        self.m.chat({"model": "deux", "messages": MESSAGE}, 30)
        self.assertNotIn("--spec-type", self.lancements()[2], "a server that does not list it")
        self.assertFalse(ml.settings_view("llamacpp")["avance"]["speculation_ngram_possible"])

    def test_ngram_speculation_is_left_out_with_a_model_that_sees_images(self):
        self.aide = AIDE_COMPLETE + " --spec-type [none|ngram-cache]"
        blob, projector = self.tmp / "blob-vision", self.tmp / "blob-projector"
        blob.write_bytes(b"GGUF")
        projector.write_bytes(b"GGUF")
        shared = {"vision": {"fichier": blob, "projecteur": projector, "taille": 4}}
        with mock.patch.object(self.m, "shared", lambda: shared):
            self.m.chat({"model": "vision", "messages": MESSAGE}, 30)
        c = self.lancements()[0]
        self.assertIn("--mmproj", c)
        self.assertNotIn("--spec-type", c, "not measured with images")

    def test_server_refusing_ngram_speculation_restarts_without_it(self):
        self.aide = AIDE_COMPLETE + " --spec-type [none|ngram-cache]"
        self.addCleanup(ml.SERVER.pop, "ngram_refuse", None)
        with mock.patch.dict(os.environ, {"LUTIN_FAUX_SANS_SPEC": "1"}):
            r = self.m.chat({"model": "un", "messages": MESSAGE}, 30)
        self.assertTrue(r["message"]["content"].startswith("réponse de un"))
        self.assertEqual([("--spec-type" in c) for c in self.lancements()], [True, False], "tried, then without")
        self.m.stop()
        self.m.chat({"model": "un", "messages": MESSAGE}, 30)
        self.assertNotIn("--spec-type", self.lancements()[2], "not tried again in the same session")

    def test_conversation_cache_is_kept_when_leaving_a_model_and_given_back(self):
        """Measured on the maintainer's machine (2026-12-09): a long conversation was read again in 243 ms instead of
        1 032 after a restart once its slot was saved and restored. Lutin saves the slot before it leaves a model (for
        another one, or an unload asked by the person) and gives it back when the model returns: one file per model
        file, context and cache type, at the server's root with its key."""
        self.aide = AIDE_COMPLETE + " --slot-save-path PATH  path to save slot kv cache"
        slots = self.tmp / "slots.jsonl"
        self.addCleanup(os.environ.pop, "LUTIN_FAUX_SLOTS", None)
        os.environ["LUTIN_FAUX_SLOTS"] = str(slots)

        def requests():
            lines = slots.read_text(encoding="utf-8").splitlines() if slots.exists() else []
            return [json.loads(line) for line in lines]

        self.m.chat({"model": "un", "messages": MESSAGE}, 30)
        c = self.lancements()[0]
        folder = c[c.index("--slot-save-path") + 1]
        self.assertEqual(folder, str(self.m.folder() / "slots") + os.sep, "a folder: llama-server adds the name to it")
        self.assertEqual(requests(), [], "nothing kept yet: nothing given back")
        self.m.chat({"model": "deux", "messages": MESSAGE}, 30)
        self.m.chat({"model": "un", "messages": MESSAGE}, 30)
        r = requests()
        self.assertEqual([x["action"] for x in r], ["save", "save", "restore"])
        first, second = r[0]["filename"], r[1]["filename"]
        self.assertNotEqual(first, second, "one file per model")
        self.assertEqual(r[2]["filename"], first, "the model that returns gets its own back")
        self.assertTrue(all(x["key"] for x in r), "with the server key")
        self.assertTrue((self.m.folder() / "slots" / first).is_file())
        self.m.stop()
        self.assertEqual(len(requests()), 3, "a stop for an update or a setting keeps nothing")
        self.m.chat({"model": "un", "messages": MESSAGE}, 30)
        self._unload()
        self.assertEqual([x["action"] for x in requests()][-2:], ["restore", "save"], "the unload asked keeps it")
        self.assertIsNone(ml.SERVER["proc"])

    def _unload(self):
        from lutin import loaded_resources

        loaded_resources.unload("llamacpp")

    def test_conversation_cache_needs_a_server_that_can_keep_it(self):
        slots = self.tmp / "slots.jsonl"
        self.addCleanup(os.environ.pop, "LUTIN_FAUX_SLOTS", None)
        os.environ["LUTIN_FAUX_SLOTS"] = str(slots)
        self.m.chat({"model": "un", "messages": MESSAGE}, 30)
        self.m.chat({"model": "deux", "messages": MESSAGE}, 30)
        self.m.stop(save=True)
        self.assertNotIn("--slot-save-path", self.lancements()[0], "an older llama-server")
        self.assertFalse(slots.exists(), "no request either")

    def test_conversation_cache_that_fails_never_blocks_a_chat(self):
        self.aide = AIDE_COMPLETE + " --slot-save-path PATH"
        notes = []
        engines.CONTEXT["journal"] = notes.append
        self.addCleanup(os.environ.pop, "LUTIN_FAUX_SLOT_FAIL", None)
        os.environ["LUTIN_FAUX_SLOT_FAIL"] = "1"
        self.m.chat({"model": "un", "messages": MESSAGE}, 30)
        r = self.m.chat({"model": "deux", "messages": MESSAGE}, 30)
        self.assertTrue(r["message"]["content"].startswith("réponse de deux"))
        self.assertTrue(any("cache de la conversation" in n for n in notes), notes)
        self.assertEqual(list((self.m.folder() / "slots").glob("*.bin")), [], "nothing pruned or written")
        (self.m.folder() / "slots" / ml.SERVER["slot"]).write_bytes(b"slot")  # as if kept on another day
        self.m.stop()
        r = self.m.chat({"model": "deux", "messages": MESSAGE}, 30)
        self.assertTrue(r["message"]["content"].startswith("réponse de deux"))
        self.assertTrue(any("cache gardé" in n for n in notes), notes)

    def test_conversation_cache_file_names_one_model_and_setting(self):
        model = self.m.models_folder() / "un.gguf"
        self.addCleanup(ml.SERVER.pop, "cache_8", None)
        ml.SERVER["cache_8"] = False
        name = self.m._slot_name(model, 4096)
        self.assertRegex(name, r"^lutin-[0-9a-f]{24}\.bin$")
        self.assertEqual(self.m._slot_name(model, 4096), name, "the same model and setting: the same file")
        self.assertNotEqual(self.m._slot_name(model, 8192), name, "another context")
        self.assertNotEqual(self.m._slot_name(self.m.models_folder() / "deux.gguf", 4096), name, "another model")
        ml.SERVER["cache_8"] = True
        self.assertNotEqual(self.m._slot_name(model, 4096), name, "another cache type")
        ml.SERVER["cache_8"] = False
        model.write_bytes(b"GGUF, downloaded again")
        self.assertNotEqual(self.m._slot_name(model, 4096), name, "the file changed")
        self.assertEqual(self.m._slot_name(self.tmp / "missing.gguf", 4096), "")

    def test_conversation_caches_kept_are_few_and_the_oldest_go(self):
        folder = self.m.folder() / "slots"
        folder.mkdir(parents=True)
        for rank in range(10):
            path = folder / ("lutin-%024d.bin" % rank)
            path.write_bytes(b"x" * 10)
            os.utime(path, (1000 + rank, 1000 + rank))
        (folder / "other.bin").write_bytes(b"not ours")
        self.m._prune_slots()
        left = sorted(p.name for p in folder.glob("lutin-*.bin"))
        self.assertEqual(left, ["lutin-%024d.bin" % rank for rank in range(2, 10)], "the 8 most recent")
        with mock.patch.object(ml.llamacpp, "SLOTS_MAX_BYTES", 35):
            self.m._prune_slots()
        self.assertEqual(sorted(p.name for p in folder.glob("lutin-*.bin")), ["lutin-%024d.bin" % r for r in (7, 8, 9)])
        self.assertTrue((folder / "other.bin").exists(), "a file Lutin did not write stays")

    def test_conversation_cache_is_not_kept_during_the_search_for_the_best_setting(self):
        self.aide = AIDE_COMPLETE + " --slot-save-path PATH"
        slots = self.tmp / "slots.jsonl"
        self.addCleanup(os.environ.pop, "LUTIN_FAUX_SLOTS", None)
        os.environ["LUTIN_FAUX_SLOTS"] = str(slots)
        self.m.chat({"model": "un", "messages": MESSAGE}, 30)
        import threading

        self.addCleanup(ml.SERVER.pop, "essai_fil", None)
        self.addCleanup(ml.SERVER.pop, "essai_moe", None)
        ml.SERVER.update(essai_moe=2, essai_fil=threading.get_ident())
        self.m.save_slot()
        self.assertFalse(slots.exists(), "its figures would mix with a restored cache")

    def test_conversation_cache_is_not_kept_after_a_secret(self):
        """ADR 0037: the cache holds the tokens of the last prompt; once a turn has seen a secret, the server that read
        it keeps nothing on disk. A server started after it saves as before."""
        from lutin import secret_detector

        self.aide = AIDE_COMPLETE + " --slot-save-path PATH"
        slots = self.tmp / "slots.jsonl"
        self.addCleanup(os.environ.pop, "LUTIN_FAUX_SLOTS", None)
        os.environ["LUTIN_FAUX_SLOTS"] = str(slots)

        def actions():
            lines = slots.read_text(encoding="utf-8").splitlines() if slots.exists() else []
            return [json.loads(line)["action"] for line in lines]

        self.m.chat({"model": "un", "messages": MESSAGE}, 30)
        self.addCleanup(secret_detector.release, "slot-test")
        secret_detector.hold("slot-test", "API_KEY=" + "Zq" + "8vT3kLmN4pR7" + "sX2wY9")
        self.m.chat({"model": "deux", "messages": MESSAGE}, 30)
        self.assertEqual(actions(), [], "leaving « un », which saw the secret: nothing kept")
        self.m.chat({"model": "un", "messages": MESSAGE}, 30)
        self.assertEqual(actions(), ["save"], "« deux » started after it: its cache is kept")

    def test_forced_experts_do_not_let_fit_give_up(self):
        """`--fit` gives up when tensor placements are already given (that is what --n-cpu-moe does): with the experts forced, all layers go
        on the card (-ngl 99) and --fit is not requested."""
        ml.configure("llamacpp", variante_installee="cuda")
        ml.configure_advanced("llamacpp", {"n_cpu_moe": 20})
        with mock.patch.object(
            ml.command_line, "machine_settings", lambda *a: (["--threads", "8", "--fit", "on"], True)
        ):
            self.m.chat({"model": "un", "messages": MESSAGE}, 30)
        c = self.lancements()[0]
        self.assertNotIn("--fit", c)
        self.assertEqual(
            (c[c.index("--n-cpu-moe") + 1], c[c.index("-ngl") + 1], c[c.index("--threads") + 1]), ("20", "99", "8")
        )
        self.m.stop()
        ml.configure_advanced("llamacpp", {"n_cpu_moe": 0})
        with mock.patch.object(
            ml.command_line, "machine_settings", lambda *a: (["--threads", "8", "--fit", "on"], True)
        ):
            self.m.chat({"model": "un", "messages": MESSAGE}, 30)
        c = self.lancements()[1]
        self.assertEqual(
            c[c.index("--fit") + 1], "on", "sans experts imposés, --fit place lui-même les experts en mémoire vive"
        )
        self.assertNotIn("-ngl", c)

    # -- the launch follows the plan (ADR 0056)
    HELP_FIT = AIDE_COMPLETE + " --fit-target --fit-ctx --lazy-mode --load-mode --moe-cache-fit"

    @staticmethod
    def plan(whole=False, level="good", experts_ram=0, experts_disk=0, lazy=0, cache=False):
        return {
            "whole_on_card": whole,
            "level": level,
            "context": 16384,
            "vram": {"overhead": 600 << 20},
            "ram": {"experts": experts_ram},
            "disk": {"experts": experts_disk, "lazy": lazy},
            "expert_cache": cache,
            "margin": 900 << 20,
        }

    def test_the_options_of_a_plan(self):
        def options(**plan):
            return ml.command_line.planned(self.HELP_FIT, self.plan(**plan), 900 << 20)

        fit = [("--fit", "on"), ("--fit-target", "900"), ("--fit-ctx", "16384")]
        self.assertEqual(options(), [*fit, ("--load-mode", "none")], "nothing on the disk: the file is not mapped")
        self.assertEqual(options(experts_ram=5), [*fit, ("--load-mode", "none")])
        self.assertEqual(options(experts_ram=5, cache=True), [*fit, ("--moe-cache-fit", None)])
        self.assertEqual(options(experts_ram=5, experts_disk=5), fit, "read from the file: it stays mapped")
        self.assertEqual(options(lazy=5), [*fit, ("--lazy-mode", "on")])
        self.assertEqual(options(whole=True, level="great"), [], "at ease on the card: the usual start")
        self.assertEqual(
            ml.command_line.planned(AIDE_COMPLETE, self.plan(), 0), [], "a llama-server without the option"
        )
        self.assertEqual(ml.command_line.planned(self.HELP_FIT, None, 0), [], "no plan")

    def test_the_cached_experts_of_a_file_kept_on_the_disk_may_still_be_locked_in_memory(self):
        """Asked for « mmap », llama.cpp leaves the experts in a memory the card reads slowly; its own choice does not."""
        listed = self.HELP_FIT.replace("--load-mode", "--load-mode mode loading mode (default: auto)\n - auto: mmap,")
        plan = dict(self.plan(experts_ram=5, experts_disk=5, cache=True), mapped=True)
        self.assertIn(("--load-mode", "auto"), ml.command_line.planned(listed, plan, 0))
        self.assertIn(("--load-mode", "mmap"), ml.command_line.planned(self.HELP_FIT, plan, 0), "an older build")
        careful = ml.command_line.planned(listed, plan, 0, ml.command_line.CAREFUL)
        self.assertNotIn(("--moe-cache-fit", None), careful)

    def test_two_processors_stay_free_beside_the_cache_of_experts(self):
        spare = ml.command_line.spare_threads
        self.assertEqual(spare(["--threads", "16", "--fit", "on"], 16), ["--threads", "14", "--fit", "on"])
        self.assertEqual(spare(["--threads", "8"], 16), ["--threads", "8"], "already free")
        self.assertEqual(spare(["--fit", "on"], 16), ["--fit", "on"])
        self.assertEqual(spare(["--threads", "2"], 2), ["--threads", "2"])

    def test_the_experts_of_a_qwen_4_are_looked_for_the_sure_way_on_windows(self):
        careful, cached = ml.command_line.careful_cache, [("--fit", "on"), ("--moe-cache-fit", None)]
        sure = {ml.command_line.SEARCH_ON_CARD: "0"}
        self.assertEqual(careful(cached, "qwen4exp", True, {}), sure)
        self.assertEqual(careful(cached, "qwen4exp", False, {}), {}, "seen on Windows only")
        self.assertEqual(careful(cached, "gpt-oss", True, {}), {})
        self.assertEqual(careful([("--fit", "on")], "qwen4exp", True, {}), {}, "no cache of experts")
        self.assertEqual(careful(cached, "qwen4exp", True, {ml.command_line.SEARCH_ON_CARD: "1"}), {}, "chosen by hand")
        self.assertEqual(careful(cached, "qwen4exp", True, {}, "fast"), {}, "chosen in the settings")

    def test_the_way_to_look_for_the_experts_is_a_choice_that_is_read_back(self):
        read = lambda: ml.settings_view("llamacpp")["avance"]["recherche_experts"]  # noqa: E731
        self.assertEqual(read(), "safe")
        ml.configure_advanced("llamacpp", {"recherche_experts": "fast"})
        self.assertEqual(read(), "fast")
        ml.configure_advanced("llamacpp", {"recherche_experts": "safe"})
        self.assertNotIn("recherche_experts", ml.read_config()["llamacpp"], "safe is the default: nothing stored")
        with self.assertRaises(ValueError):
            ml.configure_advanced("llamacpp", {"recherche_experts": "quick"})

    def planned_launch(self, plan):
        from lutin import fit_assistant

        self.aide = self.HELP_FIT
        ml.configure("llamacpp", variante_installee="cuda")
        patch = mock.patch.object(fit_assistant, "launch_plan", return_value=plan)
        patch.start()
        self.addCleanup(patch.stop)
        self.addCleanup(ml.SERVER.pop, "plan_refuse", None)

    def test_a_model_starts_where_the_plan_said(self):
        self.planned_launch(self.plan(experts_ram=5))
        self.m.chat({"model": "un", "messages": MESSAGE}, 30)
        c = self.lancements()[0]
        self.assertEqual((c[c.index("--fit") + 1], c[c.index("--fit-target") + 1]), ("on", "900"))
        self.assertNotIn("-ngl", c, "--fit gives up when the layers are already placed")
        self.assertEqual(c.count("--fit"), 1)
        self.assertEqual(c.count("--load-mode"), 1)

    def test_the_plan_can_be_turned_off_and_gives_way_to_forced_experts(self):
        self.planned_launch(self.plan(experts_ram=5))
        ml.configure_advanced("llamacpp", {"placement_planifie": False})
        self.assertFalse(ml.settings_view("llamacpp")["avance"]["placement_planifie"])
        self.m.chat({"model": "un", "messages": MESSAGE}, 30)
        self.assertNotIn("--fit-target", self.lancements()[0])
        self.assertIn("-ngl", self.lancements()[0])
        ml.configure_advanced("llamacpp", {"placement_planifie": True, "n_cpu_moe": 20})
        self.assertNotIn("placement_planifie", ml.read_config()["llamacpp"], "on is the default: nothing stored")
        self.m.chat({"model": "un", "messages": MESSAGE}, 30)
        self.assertNotIn("--fit-target", self.lancements()[1])
        with self.assertRaises(ValueError):
            ml.configure_advanced("llamacpp", {"placement_planifie": "oui"})

    def test_a_plan_that_cannot_be_made_never_prevents_a_start(self):
        from lutin import fit_assistant

        self.planned_launch(None)
        with mock.patch.object(fit_assistant, "launch_plan", side_effect=RuntimeError("no figures")):
            self.m.chat({"model": "un", "messages": MESSAGE}, 30)
        self.assertNotIn("--fit-target", self.lancements()[0])

    def test_options_the_server_refuses_are_left_out_at_the_second_try(self):
        self.planned_launch(self.plan(experts_ram=5))
        launch, refused = self.lancer_faux, []

        def picky(command, **kw):
            if "--fit-target" in command:
                refused.append(command)
                return VRAI_POPEN([sys.executable, "-c", "raise SystemExit(1)"], **kw)
            return launch(command, **kw)

        with mock.patch.object(ml.subprocess, "Popen", picky):
            self.m.chat({"model": "un", "messages": MESSAGE}, 30)
        self.assertEqual((len(refused), len(self.lancements())), (1, 1))
        self.assertIn("-ngl", self.lancements()[0], "the usual start")

    def test_each_model_of_the_router_has_its_own_placement(self):
        from lutin import fit_assistant

        self.planned_launch(None)
        plans = {"un.gguf": self.plan(experts_ram=5, cache=True)}
        with mock.patch.object(fit_assistant, "launch_plan", lambda engine, path, *a: plans.get(Path(path).name)):
            _names, text = self.m._preset(8192, "cuda", False, [], 0)
        parts = {part.split("]")[0]: part for part in text.split("[")[1:]}
        self.assertIn("fit-target = 900", parts["un"])
        self.assertIn("moe-cache-fit = true", parts["un"])
        self.assertNotIn("n-gpu-layers", parts["un"] + parts["*"])
        self.assertIn("n-gpu-layers = 99", parts["deux"], "without a plan: the usual options, in its own section")
        self.assertIn("load-mode = none", parts["deux"])

    def test_values_are_checked(self):
        for donnees in (
            {"modeles_max": -1},
            {"modeles_max": 99},
            {"modeles_max": "x"},
            {"n_cpu_moe": -1},
            {"n_cpu_moe": 9999},
            {"n_cpu_moe": "x"},
            {"version_epinglee": "latest"},
            {"version_epinglee": "b12; rm"},
            {"speculation_ngram": "yes"},
            {"speculation_ngram": 1},
        ):
            with self.assertRaises(ml.EngineError, msg=str(donnees)):
                ml.configure_advanced("llamacpp", donnees)
        ml.configure_advanced("llamacpp", {"modeles_max": 3, "n_cpu_moe": 5, "version_epinglee": "B6500"})
        v = ml.settings_view("llamacpp")["avance"]
        self.assertEqual(
            (v["modeles_max"], v["n_cpu_moe"], v["version_epinglee"], v["routeur_possible"]), (3, 5, "b6500", True)
        )
        ml.configure_advanced("llamacpp", {"n_cpu_moe": 0, "version_epinglee": ""})
        v = ml.settings_view("llamacpp")["avance"]
        self.assertEqual((v["n_cpu_moe"], v["version_epinglee"]), (0, ""))
        self.assertFalse(
            ml.configure_advanced("openai", {"routeur": True}), "ces réglages ne concernent que llama.cpp géré"
        )


class VersionEpinglee(Base):
    RELEASES: ClassVar = [
        {
            "tag_name": "b200",
            "assets": [{"name": "llama-b200-bin-win-cpu-x64.zip", "browser_download_url": "https://x/b200.zip"}],
        },
        {
            "tag_name": "b199",
            "assets": [{"name": "llama-b199-bin-win-cpu-x64.zip", "browser_download_url": "https://x/b199.zip"}],
        },
    ]

    def test_pinned_version_is_the_only_one_chosen(self):
        self.assertEqual(ml.choose_files(self.RELEASES, "windows", "amd64", "cpu")[0], "b200")
        self.assertEqual(ml.choose_files(self.RELEASES, "windows", "amd64", "cpu", "b199")[0], "b199")
        self.assertIsNone(ml.choose_files(self.RELEASES, "windows", "amd64", "cpu", "b1"))

    def test_install_asks_pinned_version_and_never_an_update(self):
        ml.configure_advanced("llamacpp", {"version_epinglee": "b199"})
        seen = []

        def faux_json(url):
            seen.append(url)
            return self.RELEASES[1]

        # the download itself is not simulated here: only the search for the version counts
        with (
            mock.patch.object(ml.common, "_system", lambda: "windows"),
            mock.patch("platform.machine", lambda: "AMD64"),
            self.assertRaises(ml.EngineError),
        ):
            self.m.install(
                lambda *a: None,
                http_json=faux_json,
                download=lambda *a, **k: (_ for _ in ()).throw(RuntimeError("stop")),
            )
        self.assertEqual(seen, [ml.API_VERSION + "b199"])
        self.assertIsNone(
            engine_updates._latest_llamacpp(self.m, lambda url: self.RELEASES),
            "version épinglée : aucune mise à jour proposée",
        )


class SansCouperUneReponse(Base):
    """The server is NEVER restarted under a running answer (the update of the tracking sheet, with another context, cut the conversation)."""

    def corps(self, ctx):
        return {"model": "un", "messages": MESSAGE, "options": {"num_ctx": ctx}}

    def test_smaller_context_does_not_restart(self):
        self.m._ensure_server(self.corps(8192))
        self.m._answer_finished()
        self.m._ensure_server(self.corps(2048))
        self.m._answer_finished()
        self.assertEqual(
            len(self.lancements()), 1, "un contexte plus petit que celui du serveur convient : pas de redémarrage"
        )

    def test_larger_context_waits_for_end_of_current_answer(self):
        self.m._ensure_server(self.corps(4096))  # an answer is in progress (never finished here)
        fini = []

        def autre():
            self.m._ensure_server(self.corps(16384))
            fini.append(time.time())
            self.m._answer_finished()

        t = threading.Thread(target=autre, daemon=True)
        t.start()
        time.sleep(1.5)
        self.assertEqual(len(self.lancements()), 1, "le serveur n'est pas redémarré sous la réponse en cours")
        self.assertFalse(fini)
        self.m._answer_finished()  # the first answer ends
        t.join(30)
        self.assertEqual(len(self.lancements()), 2, "puis il redémarre avec le grand contexte")


class SeveralConversations(Base):
    """A team of agents (`team_room`): one copy of the weights, several conversations at the same time."""

    def setUp(self):
        super().setUp()
        self.addCleanup(self.m.hold, 1)
        self.aide = AIDE_COMPLETE.replace("--models-preset", "--no-preset")  # one model at a time: no router

    def ask(self, model="un", ctx=4096):
        self.m._ensure_server({"model": model, "messages": MESSAGE, "options": {"num_ctx": ctx}})
        self.m._answer_finished()

    def option(self, name):
        last = self.lancements()[-1]
        return last[last.index(name) + 1] if name in last else None

    def test_options_follow_what_the_program_knows(self):
        self.assertEqual(ml.command_line.places("--parallel", 3, 8192), ["--parallel", "3"])
        self.assertEqual(
            ml.command_line.places("--kv-unified  --parallel", 3, 8192), ["--parallel", "4", "--kv-unified"]
        )
        self.assertEqual(
            ml.command_line.places("--kv-unified --kv-unified-per-slot N", 2, 8192),
            ["--parallel", "3", "--kv-unified", "--kv-unified-per-slot", "8192"],
        )

    def test_held_conversations_restart_the_server_once_and_fewer_never_do(self):
        self.ask()
        self.assertIsNone(self.option("--parallel"), "a person alone: the engine keeps its own setting")
        length = int(self.option("-c"))
        self.m.hold(3)
        self.ask()
        self.ask()
        self.assertEqual(len(self.lancements()), 2)
        self.assertEqual(self.option("--parallel"), "3")
        self.assertEqual(int(self.option("-c")), 3 * length, "each conversation keeps its length")
        self.m.hold(1)
        self.ask()
        self.assertEqual(len(self.lancements()), 2, "a server that holds more is kept: a restart costs a load")

    def test_two_requests_that_need_a_restart_do_not_wait_for_each_other(self):
        self.ask()
        self.m.hold(2)
        threads = [threading.Thread(target=self.ask, daemon=True) for _ in range(2)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(20)
        self.assertFalse(any(t.is_alive() for t in threads), "each waited for the end of the other")
        self.assertEqual(len(self.lancements()), 2)

    def test_the_second_request_waits_for_the_model_to_be_loaded(self):
        ready = threading.Event()
        with mock.patch.object(self.m, "_is_ready", ready.is_set):
            threads = [threading.Thread(target=self.ask, daemon=True) for _ in range(2)]
            for t in threads:
                t.start()
            limit = time.monotonic() + 30
            while not self.lancements() and time.monotonic() < limit:
                time.sleep(0.05)  # the server says it was started once its own process runs: late on a busy machine
            time.sleep(1.5)
            self.assertTrue(all(t.is_alive() for t in threads), "a request went on before the model was in memory")
            ready.set()
            for t in threads:
                t.join(20)
        self.assertFalse(any(t.is_alive() for t in threads))
        self.assertEqual(len(self.lancements()), 1)


if __name__ == "__main__":
    unittest.main()
