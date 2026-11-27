"""Engines in Docker: the image is light, Lutin installs Ollama / llama.cpp into a volume from the page."""

import hashlib
import io
import os
import tarfile
import tempfile
import unittest
import unittest.mock
from pathlib import Path

import context  # noqa: F401
from lutin import engines, docker_engines as md

_TEMP = Path(tempfile.gettempdir())


def archive(files):
    """A tar archive (in memory): {name: bytes}."""
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w") as t:
        for name, content in files.items():
            info = tarfile.TarInfo(name)
            info.size = len(content)
            info.mode = 0o755
            t.addfile(info, io.BytesIO(content))
    return buffer.getvalue()


class Folder(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(dir=_TEMP))
        self.before = dict(engines.CONTEXT)
        engines.CONTEXT.update(donnees=lambda: self.tmp, en_docker=lambda: True, hors_ligne=lambda: False)
        patcher = unittest.mock.patch.dict(os.environ, {"LUTIN_DOCKER": "1"})
        patcher.start()
        self.addCleanup(patcher.stop)
        os.environ.pop("LUTIN_MOTEURS", None)
        os.environ.pop("OLLAMA_URL", None)

    def tearDown(self):
        engines.CONTEXT.clear()
        engines.CONTEXT.update(self.before)

    def test_outside_docker_nothing(self):
        self.assertIsNone(md.folder_engines({}))

    def test_without_mount_engines_go_to_data_volume(self):
        self.assertEqual(md.folder_engines(monte=lambda d: False), self.tmp / "engines")

    def test_folder_chosen_by_variable(self):
        with unittest.mock.patch.dict(os.environ, {"LUTIN_MOTEURS": "/autre"}):
            self.assertEqual(md.folder_engines(), Path("/autre"))

    def test_mount_point_recognised(self):
        info = self.tmp / "mountinfo"
        info.write_text(
            "36 35 98:0 / /engines rw,noatime - ext4 /dev/sda1 rw\n37 35 98:0 / /data rw - ext4 /dev/sda1 rw\n",
            encoding="utf-8",
        )
        self.assertTrue(md.is_mounted("/engines", str(info)))
        self.assertFalse(md.is_mounted("/models", str(info)))
        self.assertFalse(md.is_mounted("/engines", str(self.tmp / "absent")))


class Extraction(unittest.TestCase):
    def test_extracts_program_and_libraries(self):
        d = Path(tempfile.mkdtemp(dir=_TEMP))
        md.extract_tar(io.BytesIO(archive({"bin/ollama": b"x", "lib/ollama/libggml.so": b"y"})), d)
        self.assertEqual((d / "bin" / "ollama").read_bytes(), b"x")
        self.assertTrue((d / "lib" / "ollama" / "libggml.so").is_file())

    def test_refuses_to_leave_folder(self):
        d = Path(tempfile.mkdtemp(dir=_TEMP))
        with self.assertRaises(ValueError):
            md.extract_tar(io.BytesIO(archive({"../evade.txt": b"x"})), d / "sous")
        self.assertFalse((d / "evade.txt").exists())

    def test_refuses_link_to_outside(self):
        buffer = io.BytesIO()
        with tarfile.open(fileobj=buffer, mode="w") as t:
            info = tarfile.TarInfo("bin/lien")
            info.type = tarfile.SYMTYPE
            info.linkname = "../../../etc/passwd"
            t.addfile(info)
        d = Path(tempfile.mkdtemp(dir=_TEMP))
        with self.assertRaises(ValueError):
            md.extract_tar(io.BytesIO(buffer.getvalue()), d)


class Install(Folder):
    def release(self, content, good_digest=True):
        h = hashlib.sha256(content).hexdigest() if good_digest else "0" * 64
        return {
            "tag_name": "v9.9.9",
            "assets": [
                {
                    "name": "ollama-linux-amd64.tar.zst",
                    "size": len(content),
                    "digest": "sha256:" + h,
                    "browser_download_url": "https://exemple.invalid/ollama.tar.zst",
                },
                {
                    "name": "ollama-linux-amd64-rocm.tar.zst",
                    "size": 1,
                    "digest": "",
                    "browser_download_url": "https://exemple.invalid/rocm.tar.zst",
                },
            ],
        }

    def install_from(self, content, **kw):
        def telecharger(url, destination, progression=None, taille_min=0):
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(content)
            return destination

        steps = []
        md.install_ollama(
            lambda t, f, n: steps.append(t),
            http_json=lambda url: self.release(content, **kw),
            telecharger=telecharger,
            ouvrir_archive=lambda f: open(f, "rb"),  # noqa: SIM115  (the installer under test closes the archive)
        )
        return steps

    def test_installs_in_engines_folder_and_keeps_version(self):
        with unittest.mock.patch("platform.machine", return_value="x86_64"):
            self.install_from(archive({"bin/ollama": b"prog", "lib/ollama/a.so": b"lib"}))
        exe = md.ollama_installed_by_lutin()
        self.assertEqual(Path(exe), self.tmp / "engines" / "ollama" / "bin" / "ollama")
        self.assertEqual((self.tmp / "engines" / "ollama" / "version.txt").read_text(encoding="utf-8"), "v9.9.9")
        self.assertEqual(md.path_ollama(), exe)
        self.assertFalse(
            (self.tmp / "engines" / "ollama" / "telechargement").exists()
        )  # the 1.5 GB archive does not stay on disk

    def test_corrupt_archive_refused(self):
        with unittest.mock.patch("platform.machine", return_value="x86_64"), self.assertRaises(ValueError) as e:
            self.install_from(archive({"bin/ollama": b"prog"}), good_digest=False)
        self.assertIn("corrompu", str(e.exception))
        self.assertEqual(md.ollama_installed_by_lutin(), "")

    def test_archive_without_program(self):
        with unittest.mock.patch("platform.machine", return_value="x86_64"), self.assertRaises(ValueError):
            self.install_from(archive({"lib/ollama/a.so": b"lib"}))

    def test_rocm_adds_its_archive(self):
        r = self.release(b"x")
        self.assertEqual(len(md.files_ollama(r, "x86_64", rocm=True)), 2)
        self.assertEqual(len(md.files_ollama(r, "x86_64")), 1)
        self.assertEqual(md.files_ollama(r, "riscv"), [])

    def test_uninstall_keeps_models(self):
        with unittest.mock.patch("platform.machine", return_value="x86_64"):
            self.install_from(archive({"bin/ollama": b"prog"}))
        models = self.tmp / "modeles"
        models.mkdir()
        (models / "gros.bin").write_bytes(b"1")
        with unittest.mock.patch.object(md, "stop_ollama"):
            md.uninstall_ollama()
        self.assertEqual(md.ollama_installed_by_lutin(), "")
        self.assertTrue((models / "gros.bin").is_file())


class Actions(Folder):
    def test_not_installed_can_install(self):
        a = md.actions_ollama(installe=False, actif=False, hors_ligne=False)
        self.assertTrue(a["installer"]["possible"])
        self.assertFalse(a["desinstaller"]["possible"])
        self.assertFalse(a["demarrer"]["possible"])

    def test_offline_nothing_to_download(self):
        self.assertFalse(md.actions_ollama(False, False, True)["installer"]["possible"])

    def test_other_container_nothing_managed_here(self):
        with unittest.mock.patch.dict(os.environ, {"OLLAMA_URL": "http://ollama:11434"}):
            a = md.actions_ollama(True, True, False)
        self.assertTrue(all(not v["possible"] for v in a.values()))
        self.assertIn("docker compose", a["installer"]["raison"])

    def test_old_image_ollama_not_uninstalled_here(self):
        a = md.actions_ollama(True, False, False)  # installed (on the PATH), not by Lutin
        self.assertFalse(a["desinstaller"]["possible"])
        self.assertTrue(a["demarrer"]["possible"])

    def test_llamacpp_also_installs_in_docker(self):
        from lutin import llamacpp_engine as llamacpp

        engine = llamacpp.LlamaCppEngine()
        self.assertEqual(engine.dossier_defaut(), self.tmp / "engines" / "llamacpp")
        a = engine.actions()
        self.assertIn("installer", a)
        self.assertNotIn("indique son adresse", a["installer"]["raison"])
        self.assertEqual(engine.dossier_modeles().name, "gguf")  # next to Ollama's models, in the models volume


if __name__ == "__main__":
    unittest.main()
