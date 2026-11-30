"""Ollama's models read as they are by llama.cpp: same names, same bytes, no copy, no deletion."""

import json
import shutil
import tempfile
import unittest
from pathlib import Path

import context  # noqa: F401
from lutin import core as _m  # noqa: E402,F401  (before dialogue: otherwise a circular import)
from lutin import agent  # noqa: E402  (registers the engines and their context: the tests replace it afterwards)
from lutin import llamacpp_engine as ml  # noqa: E402
from lutin import engines, ollama_shared_models  # noqa: E402


def fingerprint(c):
    return c * 64


def store(folder, host, path, layers):
    """A model in an Ollama "models" folder: the manifest, and a file for each declared piece that is present."""
    manif = Path(folder) / "manifests" / host / path
    manif.parent.mkdir(parents=True, exist_ok=True)
    listing = []
    for type_, c, present in layers:
        listing.append(
            {"mediaType": "application/vnd.ollama.image." + type_, "digest": "sha256:" + fingerprint(c), "size": 5}
        )
        if present:
            (Path(folder) / "blobs").mkdir(parents=True, exist_ok=True)
            (Path(folder) / "blobs" / ("sha256-" + fingerprint(c))).write_bytes(b"GGUF-" + c.encode())
    manif.write_text(json.dumps({"layers": listing}), encoding="utf-8")


class Reading(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp(prefix="lutin-partage-"))
        self.addCleanup(shutil.rmtree, self.d, True)

    def test_the_names_are_those_of_ollama(self):
        store(self.d, "registry.ollama.ai", "library/qwen3/8b", [("model", "a", True), ("template", "b", True)])
        store(self.d, "registry.ollama.ai", "huihui_ai/qwen3-abliterated/4b", [("model", "c", True)])
        lus = ollama_shared_models.read_shared(self.d)
        self.assertEqual(sorted(lus), ["huihui_ai/qwen3-abliterated:4b", "qwen3:8b"], "le modèle « sans filtre » aussi")
        self.assertEqual(lus["qwen3:8b"]["fichier"].read_bytes(), b"GGUF-a", "le morceau « modèle », pas le gabarit")
        self.assertEqual(lus["qwen3:8b"]["taille"], 6)

    def test_what_is_not_usable_is_ignored(self):
        store(self.d, "registry.ollama.ai", "library/sans-fichier/1b", [("model", "d", False)])  # the piece is missing
        store(
            self.d, "exemple.org", "library/autre/1b", [("model", "e", True)]
        )  # hosted somewhere else than on the official registry
        store(self.d, "registry.ollama.ai", "library/gabarit-seul/1b", [("template", "f", True)])  # no "model" piece
        casse = Path(self.d) / "manifests" / "registry.ollama.ai" / "library" / "casse" / "1b"
        casse.parent.mkdir(parents=True)
        casse.write_text("{pas du json", encoding="utf-8")
        self.assertEqual(ollama_shared_models.read_shared(self.d), {})
        self.assertEqual(ollama_shared_models.read_shared(self.d / "inexistant"), {})
        self.assertEqual(ollama_shared_models.read_shared(None), {})

    def test_trapped_fingerprint_refused(self):
        manif = Path(self.d) / "manifests" / "registry.ollama.ai" / "library" / "piege" / "1b"
        manif.parent.mkdir(parents=True)
        manif.write_text(
            json.dumps(
                {"layers": [{"mediaType": ollama_shared_models.MODEL_TYPE, "digest": "sha256:../../secret", "size": 1}]}
            ),
            encoding="utf-8",
        )
        self.assertEqual(
            ollama_shared_models.read_shared(self.d),
            {},
            "un chemin glissé dans l'empreinte ne sort jamais du dossier des morceaux",
        )

    def test_projector_of_a_model_that_sees(self):
        store(self.d, "registry.ollama.ai", "library/gemma3/4b", [("model", "1", True), ("projector", "2", True)])
        lu = ollama_shared_models.read_shared(self.d)["gemma3:4b"]
        self.assertEqual(lu["projecteur"].read_bytes(), b"GGUF-2")


class InLlamaCpp(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="lutin-llamacpp-partage-"))
        self.ollama = self.tmp / "ollama-models"
        store(self.ollama, "registry.ollama.ai", "library/qwen3/8b", [("model", "a", True)])
        self.ancien = dict(engines.CONTEXT)
        engines.CONTEXT.update(
            donnees=lambda: self.tmp,
            en_docker=lambda: False,
            hors_ligne=lambda: False,
            profil=lambda: None,
            profil_attendu=None,
            dossier_ollama=lambda: self.ollama,
        )
        ml.SHARED_CACHE.clear()
        self.m = ml.LlamaCppEngine()
        self.addCleanup(self.fin)

    def fin(self):
        engines.CONTEXT.update(self.ancien)
        ml.SHARED_CACHE.clear()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_the_list_contains_those_of_ollama_without_a_copy(self):
        (self.m.dossier_modeles()).mkdir(parents=True)
        (self.m.dossier_modeles() / "perso.gguf").write_bytes(b"x")
        r = self.m.modeles()
        self.assertEqual(sorted(r["installes"]), ["perso", "qwen3:8b"])
        self.assertEqual(r["partages"], ["qwen3:8b"])
        self.assertEqual(self.m._model_file("qwen3:8b").read_bytes(), b"GGUF-a", "le fichier d'Ollama lui-même")
        self.assertEqual(self.m._model_file("perso").name, "perso.gguf")
        self.assertFalse(list(self.m.dossier_modeles().glob("*qwen3*")), "aucune copie")

    def test_llama_cpp_never_deletes_an_ollama_model(self):
        with self.assertRaises(ml.EngineError) as e:
            self.m.supprimer_modele("qwen3:8b")
        self.assertIn("appartient à Ollama", str(e.exception))
        self.assertTrue((self.ollama / "blobs" / ("sha256-" + fingerprint("a"))).is_file())

    def test_under_docker_or_share_cut_or_external_server_nothing_is_shared(self):
        engines.CONTEXT["en_docker"] = lambda: True
        ml.SHARED_CACHE.clear()
        self.assertEqual(self.m.partages(), {})
        engines.CONTEXT["en_docker"] = lambda: False
        ml.SHARED_CACHE.clear()
        ml.configure("llamacpp", partager_ollama=False)
        self.assertEqual(self.m.partages(), {}, "coupé par l'utilisateur")

    def test_the_projector_is_given_to_the_server(self):
        store(self.ollama, "registry.ollama.ai", "library/gemma3/4b", [("model", "1", True), ("projector", "2", True)])
        ml.SHARED_CACHE.clear()
        launched = []
        exe = self.m.dossier() / "bin" / ("llama-server.exe" if __import__("os").name == "nt" else "llama-server")
        exe.parent.mkdir(parents=True)
        exe.write_text("x")
        import subprocess

        class Fake:
            def poll(self):
                return None

            def terminate(self):
                pass

            def wait(self, *a, **k):
                return 0

            def kill(self):
                pass

        real = subprocess.Popen
        subprocess.Popen = lambda cmd, **kw: launched.append(cmd) or Fake()
        self.addCleanup(setattr, subprocess, "Popen", real)
        self.m._is_ready = lambda: True
        real_help = ml.command_line.server_help
        ml.command_line.server_help = lambda exe: ""  # no real llama-server here: no option suited to the machine
        self.addCleanup(setattr, ml.command_line, "server_help", real_help)
        self.m.demarrer("gemma3:4b")
        self.assertIn("--mmproj", launched[0])
        self.assertTrue(launched[0][launched[0].index("--mmproj") + 1].endswith("sha256-" + fingerprint("2")))
        self.assertEqual(launched[0][launched[0].index("-m") + 1].split("sha256-")[-1], fingerprint("1"))


class CommonFolders(unittest.TestCase):
    """The same folder lines on each engine's card: installation and models."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="lutin-dossiers-"))
        self.ancien = dict(engines.CONTEXT)
        engines.CONTEXT.update(
            donnees=lambda: self.tmp,
            en_docker=lambda: False,
            hors_ligne=lambda: False,
            profil=lambda: None,
            dossier_ollama=lambda: self.tmp / "ollama-models",
        )
        self.addCleanup(lambda: (engines.CONTEXT.update(self.ancien), shutil.rmtree(self.tmp, ignore_errors=True)))

    def test_llama_cpp_models_folder_adjustable(self):
        mo = ml.LlamaCppEngine()
        engines.ENGINES[mo.id] = mo
        self.addCleanup(engines.ENGINES.pop, mo.id, None)
        info = mo.info_dossier()
        self.assertEqual(info["modeles"]["actuel"], str(self.tmp / "engines" / "llamacpp" / "modeles"))
        ailleurs = self.tmp / "gros-disque" / "modeles"
        ml.set_models_folder(mo.id, str(ailleurs))
        self.assertEqual(mo.dossier_modeles(), ailleurs)
        self.assertTrue(mo.info_dossier()["modeles"]["personnalise"])
        ml.set_models_folder(mo.id, "")
        self.assertEqual(
            mo.dossier_modeles(), self.tmp / "engines" / "llamacpp" / "modeles", "vide : retour au dossier par défaut"
        )
        with self.assertRaises(ml.EngineError):
            ml.set_models_folder(mo.id, "relatif/dossier")

    def test_ollama_shows_the_same_lines(self):
        mo = agent.OllamaEngine()
        info = mo.info_dossier()
        self.assertEqual(
            set(info) & {"actuel", "defaut", "libre_go", "installe", "modeles"},
            {"actuel", "defaut", "libre_go", "installe", "modeles"},
        )
        self.assertFalse(
            info["modeles"]["modifiable"],
            "les modèles d'Ollama se règlent dans l'onglet Modèles (qui sait copier ceux déjà téléchargés)",
        )

    def test_the_ollama_installer_receives_the_chosen_folder(self):
        from lutin import ollama_client

        class Rep:
            def __init__(self, c):
                self.c, self.status, self.headers = c, 200, {"Content-Length": str(len(c))}

            def read(self, n=-1):
                c, self.c = self.c, b""
                return c

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        launched = []
        with tempfile.TemporaryDirectory() as t:
            try:
                ollama_client.install_windows(
                    t,
                    ouvrir=lambda r, timeout: Rep(b"x" * 100),
                    lanceur_sortie=lambda c, d=0: "Valid|CN=Ollama Inc, O=Ollama",
                    executer=lambda cmd, **k: launched.append(cmd) or type("R", (), {"returncode": 0})(),
                    taille_min=10,
                    dossier="E:/IA/Ollama",
                )
            except ollama_client.OllamaError:
                pass  # "not found" after installation: unimportant here, only the command started counts
        self.assertTrue(launched and "/DIR=E:/IA/Ollama" in launched[0] and "/SILENT" in launched[0], launched)


class FoundModels(unittest.TestCase):
    """An update or a restart of Ollama must never give the impression that the models are lost."""

    def setUp(self):
        from unittest import mock

        self.tmp = Path(tempfile.mkdtemp(prefix="lutin-retrouves-"))
        self.models = self.tmp / "gros-disque" / "ollama-models"
        store(self.models, "registry.ollama.ai", "library/qwen3/8b", [("model", "a", True)])
        self.avant = (_m.DATA, dict(engines.CONTEXT))
        _m.DATA = self.tmp / "donnees"
        _m.DATA.mkdir()
        self.addCleanup(self.fin)
        self.mock = mock

    def fin(self):
        _m.DATA = self.avant[0]
        engines.CONTEXT.update(self.avant[1])
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_ollama_restarted_by_lutin_finds_the_usual_folder(self):
        from lutin import locations

        locations.remember_seen_folder(str(self.models))
        launched = []
        with (
            self.mock.patch.dict("os.environ", {}, clear=False),
            self.mock.patch.object(_m, "ollama_path", lambda: "ollama"),
            self.mock.patch.object(_m, "ollama_state", lambda: {"actif": bool(launched)}),
            self.mock.patch.object(locations, "read_models_config", lambda: ""),
            self.mock.patch("subprocess.Popen", lambda cmd, **kw: launched.append(kw["env"]) or None),
            self.mock.patch("time.sleep", lambda s: None),
        ):
            __import__("os").environ.pop("OLLAMA_MODELS", None)
            _m.start_ollama()
        self.assertEqual(launched[0].get("OLLAMA_MODELS"), str(self.models), "pas le dossier par défaut, vide")

    def test_the_ollama_update_keeps_the_models_folder(self):
        from lutin import locations, ollama_client

        mo = agent.OllamaEngine()
        calls = []
        candidates = {k: {"possible": True, "raison": "ok"} for k in engines.ACTIONS}
        with (
            self.mock.patch.object(mo, "actions", lambda: candidates),
            self.mock.patch.object(_m, "stop_ollama", lambda: calls.append("arreter")),
            self.mock.patch.object(_m, "start_ollama", lambda: calls.append("demarrer")),
            self.mock.patch.object(ollama_client, "uninstall_windows", lambda: calls.append("desinstaller")),
            self.mock.patch.object(ollama_client, "install_windows", lambda c, p, **k: calls.append("installer")),
            self.mock.patch.object(locations, "models_folder", lambda: self.models),
            self.mock.patch.object(locations, "set_models_folder", lambda d: calls.append("dossier:" + str(d))),
        ):
            mo.faire("mettre_a_jour", lambda *x: None)
        self.assertEqual(
            calls,
            ["arreter", "installer", "dossier:" + str(self.models), "demarrer"],
            "par-dessus, sans désinstaller, et le dossier des modèles est rétabli avant le redémarrage",
        )
        self.assertEqual(locations.seen_folder(), str(self.models))


class MachineSettings(unittest.TestCase):
    """llama.cpp is set according to the machine, with only the options that this program knows."""

    def profile(self, vram, coeurs=8, ram=32):
        from lutin.hardware import Gpu, Profile

        return Profile(
            systeme="windows",
            cpu="x",
            coeurs=coeurs,
            ram_go=ram,
            ram_libre_go=20,
            gpus=[Gpu("NVIDIA GeForce RTX", "nvidia", vram)],
        )

    def test_calculation_threads_and_split_by_machine(self):
        aide = "--threads n  --fit [on|off]"
        args, ajuste = ml.machine_settings(aide, "cuda", 2.5, self.profile(24))
        self.assertEqual((args, ajuste), (["--threads", "8"], False), "petit modèle, grosse carte : tout sur la carte")
        args, ajuste = ml.machine_settings(aide, "cuda", 40.0, self.profile(8))
        self.assertTrue(
            ajuste and args[-2:] == ["--fit", "on"], "modèle trop gros pour la carte : llama.cpp répartit les couches"
        )
        args, ajuste = ml.machine_settings(aide, "cpu", 40.0, self.profile(8))
        self.assertEqual((args, ajuste), (["--threads", "8"], False), "sans carte utilisée, pas de répartition")

    def test_an_unknown_option_is_never_passed(self):
        self.assertEqual(ml.machine_settings("rien de connu", "cuda", 40.0, self.profile(8)), ([], False))
        self.assertEqual(
            ml.machine_settings("--threads --fit", "cuda", 40.0, None), ([], False), "machine inconnue : rien d'inventé"
        )

    def test_the_in_memory_conversation_cache_is_bounded(self):
        """Maintainer's finding: llama.cpp "loaded twice", in RAM AND on the card. Recent versions of llama-server keep up to 8 GB of cache in RAM by default."""
        self.assertEqual(
            [ml.ram_cache_mb(self.profile(24, ram=ram)) for ram in (8, 16, 32, 64, 128)], [0, 819, 1638, 2048, 2048]
        )
        args, _ = ml.machine_settings("--threads n --cache-ram n --fit [on|off]", "cuda", 2.5, self.profile(24, ram=32))
        self.assertEqual(args[args.index("--cache-ram") + 1], "1638")
        self.assertNotIn(
            "--cache-ram",
            ml.machine_settings("--threads n", "cuda", 2.5, self.profile(24, ram=32))[0],
            "une version qui ne connaît pas l'option ne la reçoit pas",
        )
        self.assertIn(
            "cache-ram = 0",
            ml.preset_text([("un", "/m/un.gguf", None)], 8192, {"cache_ram": 0}),
            "0 coupe le cache : il doit être écrit, pas oublié",
        )
        self.assertNotIn("cache-ram", ml.preset_text([("un", "/m/un.gguf", None)], 8192, {"fils": 8}))


if __name__ == "__main__":
    unittest.main()
