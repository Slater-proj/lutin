"""`lutin colibri`: verified install (SHA-256 sum mandatory), extraction that never leaves the folder, start and stop through the Colibri commands, local address only. No network, no real Colibri: a made-up archive and a fake process."""

import hashlib
import io
import tarfile
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

import context  # noqa: F401

from lutin import colibri as C  # noqa: E402

GROUPED = True  # runs with other files in one process: group_runner.py (ADR 0014, stage 5)


def zip_colibri(extra=None):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as z:
        z.writestr("coli", "# script\n")
        z.writestr("openai_server.py", "# serveur\n")
        for name, content in (extra or {}).items():
            z.writestr(name, content)
    return buffer.getvalue()


class Stream:
    def __init__(self, data):
        self.donnees, self.pos = data, 0

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self, n=-1):
        chunk = self.donnees[self.pos : self.pos + n]
        self.pos += len(chunk)
        return chunk


class FakeGitHub:
    """A fake GitHub: the API of the latest release, the SHA256SUMS.txt and the archive."""

    def __init__(self, archive, checksum=None, name="colibri-v2.1.0-windows-x86_64.zip", with_sums=True):
        self.archive, self.name, self.avec_sommes = archive, name, with_sums
        self.somme = checksum or hashlib.sha256(archive).hexdigest()
        self.demandes = []

    def http(self, url, headers=None, timeout=10):
        self.demandes.append(url)
        if url.endswith("/releases/latest"):
            return 200, {}, b'{"tag_name": "v2.1.0"}'
        if url.endswith("SHA256SUMS.txt"):
            return (200, {}, f"{self.somme}  {self.name}\n".encode()) if self.avec_sommes else (404, {}, b"")
        raise AssertionError(url)

    def ouvrir(self, request, timeout=0):
        self.demandes.append(request.full_url)
        return Stream(self.archive)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="lutin-colibri-"))
        self.dossiers = {"donnees": self.tmp / "donnees"}


class Install(Base):
    def install_from(self, github, **kw):
        return C.install(
            None,
            self.dossiers,
            http=github.http,
            opener=github.ouvrir,
            systeme="win32",
            architecture="AMD64",
            dire=lambda t: None,
            **kw,
        )

    def test_verified_install(self):
        github = FakeGitHub(zip_colibri())
        version, root = self.install_from(github)
        self.assertEqual(version, "2.1.0")
        self.assertTrue((root / "coli").is_file())
        self.assertIn(
            "https://github.com/JustVugg/colibri/releases/download/v2.1.0/colibri-v2.1.0-windows-x86_64.zip",
            github.demandes,
        )
        self.assertEqual(C.installed(self.dossiers)[0], "2.1.0")
        self.assertEqual(
            list((self.dossiers["donnees"] / "engines" / "colibri").glob("*.partiel")),
            [],
            "pas de dossier provisoire oublié",
        )

    def test_wrong_checksum_installs_nothing(self):
        with self.assertRaises(ValueError):
            self.install_from(FakeGitHub(zip_colibri(), checksum="0" * 64))
        self.assertIsNone(C.installed(self.dossiers))

    def test_no_published_sums_refused_for_third_party(self):
        with self.assertRaises(ValueError):
            self.install_from(FakeGitHub(zip_colibri(), with_sums=False))
        self.assertIsNone(C.installed(self.dossiers))

    def test_archive_escaping_folder_refused(self):
        archive = zip_colibri({"../evade.txt": "x"})
        with self.assertRaises(ValueError) as e:
            self.install_from(FakeGitHub(archive))
        self.assertIn("sortirait", str(e.exception))
        self.assertFalse((self.dossiers["donnees"] / "engines" / "evade.txt").exists())
        self.assertFalse((self.tmp / "evade.txt").exists())
        self.assertIsNone(C.installed(self.dossiers))

    def test_archive_without_coli_script_refused(self):
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as z:
            z.writestr("autre.txt", "x")
        with self.assertRaises(ValueError):
            self.install_from(FakeGitHub(buffer.getvalue()))
        self.assertIsNone(C.installed(self.dossiers))

    def test_second_install_does_not_download_again(self):
        github = FakeGitHub(zip_colibri())
        self.install_from(github)
        before = len(github.demandes)
        self.install_from(github)
        self.assertEqual(
            [u for u in github.demandes[before:] if u.endswith(".zip")],
            [],
            "déjà installé : l'archive n'est pas retéléchargée",
        )

    def test_valid_version_and_system(self):
        with self.assertRaises(ValueError):
            C.install("2.1.0; rm", self.dossiers, systeme="win32", architecture="AMD64", dire=lambda t: None)
        with self.assertRaises(ValueError):
            C.archive_name("2.1.0", "freebsd", "x86_64")
        self.assertEqual(C.archive_name("2.1.0", "linux", "x86_64"), "colibri-v2.1.0-linux-x86_64.tar.gz")
        self.assertEqual(C.archive_name("2.1.0", "darwin", "arm64"), "colibri-v2.1.0-macos-arm64.tar.gz")
        with self.assertRaises(ValueError):
            C.archive_name("2.1.0", "darwin", "x86_64")  # no Intel archive for macOS

    def test_tar_with_link_refused(self):
        archive = self.tmp / "a.tar.gz"
        with tarfile.open(archive, "w:gz") as tf:
            info = tarfile.TarInfo("coli")
            info.size = 0
            tf.addfile(info, io.BytesIO(b""))
            link = tarfile.TarInfo("lien")
            link.type = tarfile.SYMTYPE
            link.linkname = "/etc/passwd"
            tf.addfile(link)
        with self.assertRaises(ValueError):
            C.extract(archive, self.tmp / "sortie")


class Startup(Base):
    def prepare(self):
        github = FakeGitHub(zip_colibri())
        C.install(
            "2.1.0",
            self.dossiers,
            http=github.http,
            opener=github.ouvrir,
            systeme="win32",
            architecture="AMD64",
            dire=lambda t: None,
        )
        model = self.tmp / "modele"
        model.mkdir()
        return model

    def test_command_is_local_and_carries_model(self):
        cmd = C.command_server("/x", "/m", 8123, python="py")
        self.assertEqual(
            cmd, ["py", str(Path("/x") / "coli"), "serve", "--host", "127.0.0.1", "--port", "8123", "--model", "/m"]
        )
        self.assertNotIn("0.0.0.0", cmd)

    def test_start_without_install_or_model(self):
        with self.assertRaises(ValueError):
            C.start(str(self.tmp), folders=self.dossiers)
        model = self.prepare()
        with self.assertRaises(ValueError):
            C.start(str(self.tmp / "absent"), folders=self.dossiers)
        self.assertTrue(model.is_dir())

    def test_successful_start_waits_for_answer(self):
        model = self.prepare()
        launched = []
        proc = mock.Mock()
        proc.poll.return_value = None
        replies = iter([False, False, True])
        port = C.start(
            str(model),
            8001,
            self.dossiers,
            spawn=lambda cmd, **kw: (launched.append((cmd, kw)), proc)[1],
            repond_=lambda p: next(replies),
            sleeper=lambda s: None,
        )
        self.assertEqual(port, 8001)
        cmd, _kw = launched[0]
        self.assertIn("--port", cmd)
        self.assertEqual(cmd[cmd.index("--host") + 1], "127.0.0.1")

    def test_failed_start_shows_end_of_log(self):
        model = self.prepare()
        proc = mock.Mock()

        def lancer(cmd, **kw):
            kw["stdout"].write(b"erreur : modele illisible")
            kw["stdout"].flush()
            proc.poll.return_value = 1
            return proc

        with self.assertRaises(ValueError) as e:
            C.start(str(model), 8001, self.dossiers, spawn=lancer, repond_=lambda p: False, sleeper=lambda s: None)
        self.assertIn("modele illisible", str(e.exception))

    def test_stop_calls_coli_stop(self):
        self.prepare()
        appels = []
        ok = C.stop(8000, self.dossiers, spawn=lambda cmd, **kw: (appels.append(cmd), mock.Mock(returncode=0))[1])
        self.assertTrue(ok)
        self.assertEqual(appels[0][2:], ["stop", "--port", "8000"])


LIST_OUTPUT = """colibri setup

   qwen3-coder-30b               19 GB  needs-disk needs 22 GB free for the download; 4 GB free there
   qwen36-35b                    23 GB  ready      fits this machine
   glm-5.2                      429 GB  needs-ram  needs 16 GB of RAM (dense part 9.9 GB plus the expert cache); this machine has 8.6 GB
   kimi-k3                     1561 GB  needs-ram  needs 32 GB of RAM
"""


class ModelsCatalog(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="lutin-coli-modeles-"))
        self.dossiers = {"donnees": self.tmp}
        root = self.tmp / "racine"
        root.mkdir()
        self.p = mock.patch.object(C, "installed", lambda folders=None: ("2.1.0", root))
        self.p.start()
        self.addCleanup(self.p.stop)

    def listing(self, output=LIST_OUTPUT):
        return lambda cmd, **kw: mock.Mock(stdout=output, stderr="", returncode=0)

    def test_catalogue_read_as_colibri_judges_it(self):
        models = {m["id"]: m for m in C.catalogue(self.dossiers, spawn=self.listing())}
        self.assertEqual(sorted(models), ["glm-5.2", "kimi-k3", "qwen3-coder-30b", "qwen36-35b"])
        self.assertTrue(models["qwen36-35b"]["ok"])
        self.assertFalse(models["glm-5.2"]["ok"])
        self.assertEqual(models["kimi-k3"]["go"], 1561.0)
        self.assertIn("16 GB of RAM", models["glm-5.2"]["raison"])

    def test_unreadable_output_is_a_clear_error(self):
        with self.assertRaises(ValueError):
            C.catalogue(self.dossiers, spawn=self.listing("rien d'utile ici"))

    def test_prepare_launches_only_a_model_that_fits(self):
        launched = []
        with mock.patch.object(
            C,
            "catalogue",
            lambda folders=None, spawn=None: [
                {"id": "qwen36-35b", "go": 23.0, "ok": True, "statut": "ready", "raison": ""},
                {"id": "glm-5.2", "go": 429.0, "ok": False, "statut": "needs-ram", "raison": "16 GB"},
            ],
        ):
            with self.assertRaises(ValueError):
                C.prepare("--model-dir=/etc", folders=self.dossiers, spawn=lambda *a, **k: launched.append(a))
            with self.assertRaises(ValueError):
                C.prepare("glm-5.2", folders=self.dossiers, spawn=lambda *a, **k: launched.append(a))
        self.assertEqual(launched, [], "rien n'est lancé pour un modèle inconnu ou qui ne tient pas")

    def test_prepare_passes_colibri_lines_and_reports_failure(self):
        class FakeProcess:
            def __init__(self, lines, code):
                self.stdout, self.code = iter(lines), code

            def wait(self):
                return self.code

            def poll(self):
                return self.code

            def terminate(self):
                pass

            def kill(self):
                pass

        seen, cmds = [], []
        catalogue = [{"id": "qwen36-35b", "go": 23.0, "ok": True, "statut": "ready", "raison": ""}]
        with mock.patch.object(C, "catalogue", lambda folders=None, spawn=None: catalogue):
            C.prepare(
                "qwen36-35b",
                8123,
                self.dossiers,
                dire=seen.append,
                spawn=lambda cmd, **kw: (cmds.append(cmd), FakeProcess(["download 10%\n", "\n", "download 20%\n"], 0))[
                    1
                ],
            )
            self.assertEqual(seen, ["download 10%", "download 20%"])
            self.assertEqual(
                cmds[0][2:9], ["setup", "--model", "qwen36-35b", "--yes", "--no-browser", "--background", "--host"]
            )
            self.assertIn("127.0.0.1", cmds[0])
            with self.assertRaises(ValueError) as e:
                C.prepare("qwen36-35b", 8123, self.dossiers, spawn=lambda cmd, **kw: FakeProcess(["boom\n"], 3))
            self.assertIn("boom", str(e.exception))


if __name__ == "__main__":
    unittest.main()
