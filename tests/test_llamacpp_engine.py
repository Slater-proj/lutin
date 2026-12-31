"""llama.cpp managed by Lutin: choice of program, safe install, server started on demand, GGUF models; and the external server."""

import io
import os
import socket
import subprocess
import sys
import tarfile
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

import context  # noqa: F401
from lutin import llamacpp_engine as ml
from lutin import engines

VRAI_POPEN = subprocess.Popen
FAUX = str(Path(__file__).resolve().parent / "fixtures" / "fake_llama_server.py")


def asset(nom, size=1000):
    return {"name": nom, "size": size, "browser_download_url": "https://github.com/x/" + nom}


RELEASES = [
    {
        "tag_name": "b200",
        "assets": [asset("llama-b200-bin-win-cpu-x64.zip")],
    },  # a recent version without the CUDA variant: we take the previous one that has it
    {
        "tag_name": "b199",
        "assets": [
            asset(n)
            for n in (
                "llama-b199-bin-win-cuda-12.4-x64.zip",
                "llama-b199-bin-win-cuda-13.4-x64.zip",
                "cudart-llama-bin-win-cuda-12.4-x64.zip",
                "llama-b199-bin-win-vulkan-x64.zip",
                "llama-b199-bin-win-cpu-x64.zip",
                "llama-b199-bin-ubuntu-x64.tar.gz",
                "llama-b199-bin-ubuntu-cuda-12.8-x64.tar.gz",
                "cudart-llama-b199-bin-ubuntu-cuda-12.8-x64.tar.gz",
                "llama-b199-bin-macos-arm64.tar.gz",
                "llama-b199-bin-ubuntu-arm64.tar.gz",
            )
        ],
    },
]


def port_libre():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="lutin-llamacpp-"))
        self.ancien = dict(engines.CONTEXT)
        engines.CONTEXT.update(
            donnees=lambda: self.tmp, en_docker=lambda: False, hors_ligne=lambda: False, profil=lambda: None
        )
        self.m = ml.LlamaCppEngine()
        self.addCleanup(self.fin)

    def fin(self):
        self.m.stop()
        engines.CONTEXT.update(self.ancien)


class Choix(Base):
    def test_variant_by_machine(self):
        class G:
            def __init__(self, f, v):
                self.fabricant, self.vram_go = f, v

        class P:
            def __init__(self, *g):
                self.gpus = list(g)

        self.assertEqual(ml.auto_variant(P(G("nvidia", 24)), "windows"), "cuda")
        self.assertEqual(ml.auto_variant(P(G("amd", 16)), "linux"), "vulkan")
        self.assertEqual(
            ml.auto_variant(P(G("intel", 0.5)), "windows"), "cpu", "une puce graphique intégrée ne compte pas"
        )
        self.assertEqual(ml.auto_variant(P(), "linux"), "cpu")
        self.assertEqual(ml.auto_variant(P(), "macos"), "metal")

    def test_files_to_download(self):
        etiquette, fichiers = ml.choose_files(RELEASES, "windows", "amd64", "cuda")
        self.assertEqual(
            (etiquette, [f["name"] for f in fichiers]),
            ("b199", ["llama-b199-bin-win-cuda-12.4-x64.zip", "cudart-llama-bin-win-cuda-12.4-x64.zip"]),
            "CUDA 12 et ses bibliothèques, de la version qui les a",
        )
        self.assertEqual(ml.choose_files(RELEASES, "windows", "amd64", "cpu")[0], "b200")
        self.assertEqual(
            [f["name"] for f in ml.choose_files(RELEASES, "linux", "x86_64", "cuda")[1]],
            ["llama-b199-bin-ubuntu-cuda-12.8-x64.tar.gz", "cudart-llama-b199-bin-ubuntu-cuda-12.8-x64.tar.gz"],
        )
        self.assertEqual(
            ml.choose_files(RELEASES, "macos", "arm64", "metal")[1][0]["name"], "llama-b199-bin-macos-arm64.tar.gz"
        )
        self.assertIsNone(ml.choose_files(RELEASES, "windows", "arm64", "cpu"))
        self.assertIsNone(ml.choose_files([], "windows", "amd64", "cpu"))


class Archives(Base):
    def test_archive_leaving_folder_is_refused(self):
        z = self.tmp / "mauvaise.zip"
        with zipfile.ZipFile(z, "w") as f:
            f.writestr("../dehors.txt", "x")
        with self.assertRaises(ml.EngineError):
            ml.extract(z, self.tmp / "dest")
        self.assertFalse((self.tmp / "dehors.txt").exists())
        t = self.tmp / "mauvaise.tar.gz"
        with tarfile.open(t, "w:gz") as f:
            info = tarfile.TarInfo("../../dehors2.txt")
            info.size = 1
            f.addfile(info, io.BytesIO(b"x"))
        with self.assertRaises(ml.EngineError):
            ml.extract(t, self.tmp / "dest2")

    def test_every_tar_extraction_applies_the_data_filter(self):
        """The name checks are lexical: two symbolic links chained (`a/d -> ..`, `a/d/e -> ..`) pass them and lead a file outside the folder.
        Python's `data` filter checks each member as it is written; before 3.14 it is not the default, so it must be asked for."""
        from lutin import colibri, external_programs

        t = self.tmp / "ok.tar.gz"
        with tarfile.open(t, "w:gz") as f:
            info = tarfile.TarInfo("coli")
            info.size = 1
            f.addfile(info, io.BytesIO(b"x"))
        for name, extract in (
            ("llama.cpp", ml.extract),
            ("colibri", colibri.extract),
            ("external programs", external_programs.extract_to),
        ):
            seen = []
            real = tarfile.TarFile.extractall
            with mock.patch.object(
                tarfile.TarFile,
                "extractall",
                lambda archive, *a, seen=seen, real=real, **k: seen.append(k.get("filter")) or real(archive, *a, **k),
            ):
                extract(t, self.tmp / ("dest-" + name.replace(" ", "-")))
            self.assertEqual(seen, ["data"] if hasattr(tarfile, "data_filter") else [None], name)

    def test_zip_and_tar_extracted(self):
        z = self.tmp / "a.zip"
        with zipfile.ZipFile(z, "w") as f:
            f.writestr("sous/llama-server.exe" if os.name == "nt" else "sous/llama-server", "binaire")
        ml.extract(z, self.tmp / "d1")
        self.assertIsNotNone(ml.find_server_in(self.tmp / "d1"))


class Bibliotheques(unittest.TestCase):
    def test_missing_library_names_the_package(self):
        """Real finding (S2 trial in CI): llama-server does not start in python:3.12-slim for lack of libgomp.so.1."""
        log = "/tmp/x/llama-server: error while loading shared libraries: libgomp.so.1: cannot open shared object file: No such file or directory"
        aide = ml.library_help(log)
        self.assertIn("libgomp.so.1", aide)
        self.assertIn("apt install libgomp1", aide)
        self.assertEqual(
            ml.library_help("error while loading shared libraries: libinconnue.so.9: nope"),
            " Bibliothèque manquante : libinconnue.so.9.",
        )
        self.assertEqual(ml.library_help("tout va bien"), "")

    def test_a_model_file_that_does_not_load_is_said_in_plain_words(self):
        """2.0.0rc1: the person saw only the raw log of llama-server (« srv load_model: failed to load model »)."""
        aide = ml.library_help("0.00.335.823 E srv load_model: failed to load model, '/models/gguf/x.gguf'")
        self.assertIn("n'a pas pu être chargé", aide)
        self.assertIn("Modèles", aide)


class Dossier(Base):
    """Where llama.cpp is installed: next to Ollama (same disk) if the latter was moved, otherwise in Lutin's folder; the user can choose elsewhere."""

    def test_folder_equivalent_to_ollamas(self):
        engines.CONTEXT["dossier_ollama"] = lambda: self.tmp / "IA" / "ollama" / "models"
        self.assertEqual(self.m.proposed_folder(), self.tmp / "IA" / "ollama" / "llama.cpp")
        engines.CONTEXT["dossier_ollama"] = lambda: Path.home() / ".ollama" / "models"
        self.assertIsNone(
            self.m.proposed_folder(), "Ollama est à son emplacement habituel : rien d'équivalent à proposer"
        )
        engines.CONTEXT["dossier_ollama"] = lambda: None
        self.assertIsNone(self.m.proposed_folder(), "dossier d'Ollama inconnu (Docker, Ollama absent)")

    def test_chosen_folder_replaces_lutins_and_can_be_removed(self):
        engines.CONTEXT["dossier_ollama"] = lambda: self.tmp / "IA" / "ollama" / "models"
        engines.ENGINES[self.m.id] = self.m
        self.addCleanup(engines.ENGINES.pop, self.m.id, None)
        info = self.m.folder_info()
        self.assertEqual(
            (info["actuel"], info["defaut"]),
            (str(self.tmp / "engines" / "llamacpp"), str(self.tmp / "engines" / "llamacpp")),
        )
        self.assertTrue(info["propose"].endswith("llama.cpp") and not info["personnalise"])
        ml.set_folder(self.m.id, info["propose"])
        self.assertEqual(self.m.folder(), self.tmp / "IA" / "ollama" / "llama.cpp")
        self.assertEqual(
            self.m.models_folder(), self.tmp / "IA" / "ollama" / "llama.cpp" / "modeles", "les modèles suivent"
        )
        self.assertTrue(self.m.folder_info()["personnalise"])
        ml.set_folder(self.m.id, "")
        self.assertEqual(self.m.folder(), self.tmp / "engines" / "llamacpp", "vide : retour au dossier de Lutin")

    def test_invalid_or_already_installed_folder(self):
        engines.ENGINES[self.m.id] = self.m
        self.addCleanup(engines.ENGINES.pop, self.m.id, None)
        with self.assertRaises(ml.EngineError):
            ml.set_folder(self.m.id, "dossier/relatif")
        fichier = self.tmp / "un-fichier"
        fichier.write_text("x")
        with self.assertRaises(ml.EngineError):
            ml.set_folder(self.m.id, str(fichier / "sous"))
        (self.m.default_folder() / "bin").mkdir(parents=True)
        (self.m.default_folder() / "bin" / ("llama-server.exe" if os.name == "nt" else "llama-server")).write_text("x")
        with self.assertRaises(ml.EngineError) as e:
            ml.set_folder(self.m.id, str(self.tmp / "ailleurs"))
        self.assertIn("désinstalle-le d'abord", str(e.exception), "rien n'est déplacé en douce")

    def test_page_gets_editable_folder_info_also_under_docker(self):
        engines.ENGINES[self.m.id] = self.m
        self.addCleanup(engines.ENGINES.pop, self.m.id, None)
        self.assertTrue(ml.settings_view(self.m.id)["dossier"]["modifiable"])
        engines.CONTEXT["en_docker"] = lambda: True
        v = ml.settings_view(self.m.id)["dossier"]
        self.assertIn("actuel", v)  # the folder is shown (the engines volume)...
        self.assertTrue(v["modifiable"])  # ...and is also chosen in the page (a container path)


class Reglages(Base):
    def test_address_normalised_and_key_not_exposed(self):
        self.assertEqual(ml.normalize_address("http://h:8080"), "http://h:8080/v1")
        self.assertEqual(ml.normalize_address("http://h:8080/v1/"), "http://h:8080/v1")
        self.assertEqual(ml.normalize_address(""), "")
        with self.assertRaises(ml.EngineError):
            ml.normalize_address("ftp://x")
        ml.configure("llamacpp", adresse="http://h:8080", cle="secret")
        v = ml.settings_view("llamacpp")
        self.assertEqual((v["url"], v["cle_definie"]), ("http://h:8080/v1", True))
        self.assertNotIn("secret", str(v))
        self.assertTrue(self.m.is_external())
        self.assertTrue(
            all(not a["possible"] for a in self.m.actions().values()),
            "avec un serveur externe, rien à installer ni démarrer",
        )
        ml.configure("llamacpp", adresse="")
        self.assertFalse(self.m.is_external())

    def test_under_docker_llamacpp_installs_as_elsewhere(self):
        engines.CONTEXT["en_docker"] = lambda: True
        a = self.m.actions()
        self.assertTrue(
            a["installer"]["possible"]
        )  # no more "gives its address": the image is light, the engine installs into the volume
        self.assertNotIn("Docker", a["installer"]["raison"])
        engines.CONTEXT["hors_ligne"] = lambda: True
        with self.assertRaises(ml.EngineError):
            self.m.install(lambda *x: None)  # offline: no download


class Installation(Base):
    def faux_telechargement(self, url, destination, progression=None, taille_min=0):
        destination = Path(destination)
        destination.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(destination, "w") as z:
            z.writestr("llama-server.exe" if os.name == "nt" else "llama-server", "binaire")
        return destination

    def test_install_then_uninstall_keeping_models(self):
        etapes = []
        with (
            mock.patch.object(ml.common, "_system", lambda: "windows"),
            mock.patch("platform.machine", lambda: "AMD64"),
        ):
            self.m.install(
                lambda t, f, tot: etapes.append(t), http_json=lambda url: RELEASES, download=self.faux_telechargement
            )
        self.assertTrue(self.m.status()["installe"])
        self.assertEqual(self.m.status()["version"], "b200 (cpu)")
        self.assertIn("b200", self.m.version())
        self.assertFalse(
            (self.tmp / "engines" / "llamacpp" / "telechargement").exists(), "les archives téléchargées sont nettoyées"
        )
        model = self.m.models_folder() / "perso.gguf"
        model.parent.mkdir(parents=True, exist_ok=True)
        model.write_bytes(b"GGUF")
        self.m.uninstall()
        self.assertIsNone(self.m.server_installed())
        self.assertTrue(model.is_file(), "les modèles sont gardés")
        with self.assertRaises(ml.EngineError):
            self.m.uninstall()

    def test_cuda_libraries_join_program_in_its_subfolder(self):
        """The CUDA archive puts llama-server in a subfolder, the libraries archive puts them at the root: they must end up side by side."""

        def telecharge(url, destination, progression=None, taille_min=0):
            destination = Path(destination)
            destination.parent.mkdir(parents=True, exist_ok=True)
            with zipfile.ZipFile(destination, "w") as z:
                if destination.name.startswith("cudart"):
                    z.writestr("cudart64_12.dll", "dll")
                else:
                    z.writestr("build/bin/llama-server.exe" if os.name == "nt" else "build/bin/llama-server", "binaire")
            return destination

        releases = [
            {
                "tag_name": "b1",
                "assets": [
                    asset(n) for n in ("llama-b1-bin-win-cuda-12.4-x64.zip", "cudart-llama-bin-win-cuda-12.4-x64.zip")
                ],
            }
        ]
        ml.configure("llamacpp", variante="cuda")
        with (
            mock.patch.object(ml.common, "_system", lambda: "windows"),
            mock.patch("platform.machine", lambda: "AMD64"),
        ):
            self.m.install(lambda *x: None, http_json=lambda url: releases, download=telecharge)
        exe = self.m.server_installed()
        self.assertTrue((exe.parent / "cudart64_12.dll").is_file(), "la bibliothèque CUDA est à côté du programme")

    def test_wrong_fingerprint_refused(self):
        f = self.tmp / "x.zip"
        f.write_bytes(b"contenu")
        with self.assertRaises(ml.EngineError):
            ml.LlamaCppEngine._verify_digest(f, {"digest": "sha256:" + "0" * 64})
        self.assertFalse(f.exists(), "un fichier corrompu est supprimé")

    def test_offline_and_silent_github(self):
        engines.CONTEXT["hors_ligne"] = lambda: True
        with self.assertRaises(ml.EngineError):
            self.m.install(lambda *x: None)
        engines.CONTEXT["hors_ligne"] = lambda: False

        def muet(url):
            raise OSError("pas de réseau")

        with self.assertRaises(ml.EngineError) as e:
            self.m.install(lambda *x: None, http_json=muet)
        self.assertIn("GitHub", str(e.exception))


class Modeles(Base):
    def test_list_delete_and_safe_paths(self):
        d = self.m.models_folder()
        d.mkdir(parents=True)
        (d / "a.gguf").write_bytes(b"x" * 10)
        (d / "mmproj-b.gguf").write_bytes(b"x")
        (d / "mtp-a-Q8_0.gguf").write_bytes(b"x")
        r = self.m.models()
        self.assertEqual(
            (r["installes"], r["tailles"]),
            (["a"], {"a": 10}),
            "les projecteurs d'images et les têtes de prédiction multi-jetons ne sont pas des modèles",
        )
        with self.assertRaises(ml.EngineError):
            self.m.delete_model("../../etc/passwd")
        self.m.delete_model("a")
        self.assertEqual(self.m.models()["installes"], [])

    def test_a_part_of_a_model_is_never_started(self):
        """2.0.0rc1 advised and downloaded the 2 GB head of a 35B model; the person chose it, and every message ended
        on « llama-server s'est arrêté au démarrage ». It is no longer listed, but the settings may still name it: the
        server is not started on it, and the person is told what to do."""
        d = self.m.models_folder()
        d.mkdir(parents=True)
        (d / "mtp-Qwen4-35B-A3B-Q8_0.gguf").write_bytes(b"x")
        with self.assertRaises(ml.EngineError) as e:
            self.m._model_file("mtp-Qwen4-35B-A3B-Q8_0")
        self.assertIn("pièce", str(e.exception))
        self.assertIn("Modèles", str(e.exception))

    def test_hugging_face_search_and_files(self):
        trouves = self.m.search_models(
            "qwen3",
            http_json=lambda url: [
                {"id": "unsloth/Qwen3-4B-GGUF", "downloads": 5, "likes": 2},
                {"id": "mauvais nom", "downloads": 1},
            ],
        )
        self.assertEqual([m["id"] for m in trouves], ["unsloth/Qwen3-4B-GGUF"])
        with self.assertRaises(ml.EngineError):
            self.m.search_models("   ")
        arbre = [
            {"type": "file", "path": "Q4_K_M.gguf", "lfs": {"size": 2_500_000_000}},
            {"type": "file", "path": "Q8_0.gguf", "size": 4_000_000_000},
            {"type": "file", "path": "mmproj-F16.gguf", "size": 5},
            {"type": "file", "path": "gros-00001-of-00002.gguf", "size": 9},  # its second file is missing
            {"type": "file", "path": "UD-Q6_K/m-UD-Q6_K-00002-of-00002.gguf", "size": 2_000_000_000},
            {"type": "file", "path": "UD-Q6_K/m-UD-Q6_K-00001-of-00002.gguf", "size": 1_100_000_000},
            {"type": "file", "path": "MTP/dflash-m-Q4_K_M.gguf", "size": 200_000_000},
            {"type": "file", "path": "Qwen3-4B.imatrix.gguf", "size": 4},
            # the head of multi-token prediction: 2 GB beside a 35B model, it cannot run alone (llama-server refused it in 2.0.0rc1)
            {"type": "file", "path": "mtp-Qwen3-4B-Q8_0.gguf", "size": 3_000_000_000},
            {"type": "file", "path": "README.md", "size": 1},
            {"type": "directory", "path": "x"},
        ]
        asked = []
        found = self.m.repo_files("unsloth/Qwen3-4B-GGUF", http_json=lambda url: asked.append(url) or arbre)
        self.assertEqual(
            [(f["fichier"], f["taille"]) for f in found],
            [
                ("Q4_K_M.gguf", 2_500_000_000),
                ("UD-Q6_K/m-UD-Q6_K-00001-of-00002.gguf", 3_100_000_000),
                ("Q8_0.gguf", 4_000_000_000),
            ],
            "a model in several files is one model, of the size of them all",
        )
        self.assertTrue(asked[0].endswith("/tree/main?recursive=true"), "the folders of the repository are read too")
        with self.assertRaises(ml.EngineError):
            self.m.repo_files("../x")

    def test_model_download(self):
        received = []

        def fake(url, destination, progression=None, taille_min=0):
            received.append(url)
            Path(destination).parent.mkdir(parents=True, exist_ok=True)
            Path(destination).write_bytes(b"GGUF")
            return destination

        tree = [{"type": "file", "path": "Q4_K_M.gguf", "size": 4}]
        nom = self.m.download_model(
            "unsloth/Qwen3-4B-GGUF", "Q4_K_M.gguf", lambda *a: None, download=fake, http_json=lambda url: tree
        )
        self.assertEqual(nom, "Q4_K_M")
        self.assertEqual(received, ["https://huggingface.co/unsloth/Qwen3-4B-GGUF/resolve/main/Q4_K_M.gguf"])
        self.assertEqual(self.m.models()["installes"], ["Q4_K_M"])
        for repo, fichier in (("../x/y", "a.gguf"), ("a/b", "../a.gguf"), ("a/b", "a.exe")):
            with self.assertRaises(ml.EngineError):
                self.m.download_model(repo, fichier, lambda *a: None, download=fake)

    def test_a_model_in_several_files_is_one_model(self):
        """Qwen4 and the large models are published in several files: before 3.0 none of them could be installed."""
        first, second = (f"UD-Q4/Big-UD-Q4-0000{number}-of-00002.gguf" for number in (1, 2))
        content = {first: b"GGUF1", second: b"GGUF-two", "mmproj-F32.gguf": b"twice", "mmproj-F16.gguf": b"eye"}
        tree = [{"type": "file", "path": path, "size": len(data)} for path, data in content.items()]
        received, followed, cut = [], [], [True]

        def fake(url, destination, progression=None, taille_min=0):
            path = url.partition("/resolve/main/")[2]
            received.append(path)
            if path == first and cut:
                raise RuntimeError("cut")
            Path(destination).parent.mkdir(parents=True, exist_ok=True)
            Path(destination).write_bytes(content[path])
            progression("", len(content[path]), len(content[path]))

        def download():
            return self.m.download_model(
                "a/b", first, lambda *seen: followed.append(seen[1:]), download=fake, http_json=lambda url: tree
            )

        with self.assertRaises(ml.EngineError):
            download()
        self.assertEqual(self.m.models()["installes"], [], "a download that was cut is not a model")
        cut.clear()
        self.assertEqual(download(), "Big-UD-Q4")
        self.assertEqual(received, ["mmproj-F16.gguf", second, first, first], "what is here is not taken again")
        self.assertEqual(followed[-1], (16, 16), "the progress is the one of the whole")
        state = self.m.models()
        self.assertEqual((state["installes"], state["tailles"]), (["Big-UD-Q4"], {"Big-UD-Q4": 13}))
        path = self.m._model_file("Big-UD-Q4")
        self.assertEqual(path.name, "Big-UD-Q4-00001-of-00002.gguf", "llama.cpp opens the first and finds the others")
        self.assertEqual(ml.llamacpp.projector_beside(path, None).name, "mmproj-Big-UD-Q4.gguf")
        self.m.delete_model("Big-UD-Q4")
        self.assertEqual(list(self.m.models_folder().glob("*.gguf")), [], "every file of it is deleted")

    def test_a_model_with_a_file_missing_is_not_downloaded(self):
        tree = [{"type": "file", "path": "x-00001-of-00002.gguf", "size": 4}]
        with self.assertRaises(ml.EngineError):
            self.m.download_model(
                "a/b", "x-00001-of-00002.gguf", lambda *a: None, download=self.fail, http_json=lambda url: tree
            )


class Serveur(Base):
    def lancer_faux(self, commande, **kw):
        return VRAI_POPEN([sys.executable, FAUX, *commande[1:]], **kw)

    def test_server_starts_on_demand_and_restarts_if_model_changes(self):
        d = self.m.models_folder()
        d.mkdir(parents=True)
        (d / "un.gguf").write_bytes(b"GGUF")
        (d / "deux.gguf").write_bytes(b"GGUF")
        ml.configure("llamacpp", port=port_libre(), variante_installee="cpu")
        with (
            mock.patch.object(self.m, "server_ready", lambda: Path("llama-server")),
            mock.patch.object(ml.subprocess, "Popen", self.lancer_faux),
        ):
            self.assertIsNone(self.m.in_memory("un"), "pas encore démarré")
            r = self.m.chat(
                {"model": "un", "messages": [{"role": "user", "content": "Salut"}], "options": {"num_ctx": 4096}}, 30
            )
            self.assertEqual(r["message"]["content"], "réponse de un (contexte 4096)")
            self.assertEqual(self.m.in_memory("un"), {"taille": 0, "vram": 0})
            self.assertEqual(self.m.status()["actif"], True)
            r = self.m.chat(
                {"model": "deux", "messages": [{"role": "user", "content": "Salut"}], "options": {"num_ctx": 4096}}, 30
            )
            self.assertEqual(
                r["message"]["content"],
                "réponse de deux (contexte 4096)",
                "le modèle a changé : le serveur a redémarré",
            )
            self.assertIsNone(self.m.in_memory("un"))
            self.assertFalse(self.m.stop_if_idle(1), "just asked")
            ml.SERVER["vu"] -= 61
            with mock.patch.dict(ml.SERVER, {"actifs": 1}):
                self.assertFalse(self.m.stop_if_idle(1), "it answers")
            self.assertTrue(self.m.stop_if_idle(1))
            self.assertFalse(self.m.status()["actif"], "idle: its model left the memory")
            self.assertFalse(self.m.stop_if_idle(0), "nothing left to stop")
            self.m.stop()
            self.assertFalse(self.m.status()["actif"])
            with self.assertRaises(ml.EngineError):
                self.m.start("absent", 4096, wait=1)

    def test_without_program_request_is_clear(self):
        with mock.patch.object(self.m, "server_ready", lambda: None), self.assertRaises(ml.EngineError) as e:
            self.m.start("x")
        self.assertIn("Installer", str(e.exception))


class Externe(Base):
    def test_external_server_without_address_or_offline(self):
        m = ml.ExternalEngine()
        self.assertFalse(m.status()["actif"])
        self.assertIn("adresse", m.status()["detail"])
        ml.configure("openai", adresse="http://192.168.1.50:8000")
        self.assertEqual(m.address(), "http://192.168.1.50:8000/v1")
        engines.CONTEXT["hors_ligne"] = lambda: True
        self.assertFalse(m.is_active(), "hors ligne : un serveur distant n'est pas joint")
        self.assertTrue(all(not a["possible"] for a in m.actions().values()))


if __name__ == "__main__":
    unittest.main()
