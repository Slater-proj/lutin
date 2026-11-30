"""uv and Node.js installed (and removed) by Lutin in one click: checked sum, safe archive, old program kept if the new install fails, venv fallback by uv. No network: made-up archives."""

import hashlib
import io
import os
import sys
import tarfile
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

import context  # noqa: F401
from lutin import external_programs as O  # noqa: E402


def zip_uv():
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr("uv.exe", b"MZ" + b"x" * 100)
        z.writestr("uvx.exe", b"MZ" + b"y" * 100)
    return b.getvalue()


def tar_node(lien_sortant=False):
    b = io.BytesIO()
    with tarfile.open(fileobj=b, mode="w:xz") as t:
        for nom, contenu in (
            ("node-v1-linux-x64/bin/node", b"#!node"),
            ("node-v1-linux-x64/lib/node_modules/npm/bin/npx-cli.js", b"//npx"),
        ):
            i = tarfile.TarInfo(nom)
            i.size = len(contenu)
            t.addfile(i, io.BytesIO(contenu))
        lien = tarfile.TarInfo("node-v1-linux-x64/bin/npx")
        lien.type = tarfile.SYMTYPE
        lien.linkname = "../../../../../etc/passwd" if lien_sortant else "../lib/node_modules/npm/bin/npx-cli.js"
        t.addfile(lien)
    return b.getvalue()


class Fake:
    """A « network »: the published sums and the file to download."""

    def __init__(self, archive, somme=None, sommes_ok=True):
        self.archive = archive
        self.somme = somme or hashlib.sha256(archive).hexdigest()
        self.sommes_ok = sommes_ok

    def http(self, url, entetes=None):
        if not self.sommes_ok:
            return 404, {}, b""
        if url.endswith(".sha256"):
            return 200, {}, (self.somme + "  fichier").encode()
        return (
            200,
            {},
            "".join(
                f"{self.somme}  {n}\n" for n in (O.node_archive("linux", "x86_64"), O.node_archive("windows", "amd64"))
            ).encode(),
        )

    def telecharger(self, url, destination, progression=None, taille_min=0):
        Path(destination).write_bytes(self.archive)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="lutin-outils-"))
        self.dossiers = {"donnees": self.tmp}
        self.sans_systeme = lambda nom: None  # nothing installed on « the machine »

    def installer(self, name, fake, systeme="windows", arch="amd64"):
        return O.install(name, self.dossiers, lambda t: None, fake.http, fake.telecharger, systeme, arch)


class Installation(Base):
    def test_archive_names_by_system(self):
        self.assertEqual(O.uv_archive("windows", "AMD64"), "uv-x86_64-pc-windows-msvc.zip")
        self.assertEqual(O.uv_archive("linux", "aarch64"), "uv-aarch64-unknown-linux-gnu.tar.gz")
        self.assertEqual(O.uv_archive("darwin", "arm64"), "uv-aarch64-apple-darwin.tar.gz")
        self.assertEqual(O.node_archive("windows", "x86_64"), f"node-v{O.NODE_VERSION}-win-x64.zip")
        self.assertEqual(O.node_archive("linux", "x86_64"), f"node-v{O.NODE_VERSION}-linux-x64.tar.xz")
        with self.assertRaises(ValueError):
            O.uv_archive("freebsd", "x86_64")

    def test_uv_installs_and_is_found(self):
        exe = self.installer("uv", Fake(zip_uv()))
        self.assertTrue(Path(exe).is_file())
        self.assertEqual(O.path_of("uv", self.dossiers, self.sans_systeme), exe)
        self.assertTrue(O.by_lutin("uv", self.dossiers))

    def test_wrong_sum_installs_nothing(self):
        with self.assertRaises(ValueError) as e:
            self.installer("uv", Fake(zip_uv(), somme="0" * 64))
        self.assertIn("corrompu", str(e.exception))
        self.assertFalse(O.by_lutin("uv", self.dossiers))
        self.assertFalse((O.folder(dossiers=self.dossiers) / "uv.partiel").exists(), "pas de reste")

    def test_without_published_sum_nothing_is_installed(self):
        with self.assertRaises(ValueError) as e:
            self.installer("uv", Fake(zip_uv(), sommes_ok=False))
        self.assertIn("somme", str(e.exception))
        self.assertFalse(O.by_lutin("uv", self.dossiers))

    @unittest.skipIf(os.name == "nt", "les liens symboliques d'une archive Linux : testés sous Linux")
    def test_node_keeps_internal_links_and_npx_is_found(self):
        exe = self.installer("node", Fake(tar_node()), "linux", "x86_64")
        self.assertTrue(exe.endswith("node"))
        npx = O.path_of("npx", self.dossiers, self.sans_systeme)
        self.assertTrue(npx.endswith("npx"), npx)
        self.assertEqual(O.folders_for_path("node", self.dossiers), [str(Path(exe).parent)])

    def test_link_leaving_folder_is_refused(self):
        archive = self.tmp / "piege.tar.xz"
        archive.write_bytes(tar_node(lien_sortant=True))
        with self.assertRaises(ValueError):
            O.extract_to(archive, self.tmp / "sortie")

    def test_zip_file_leaving_folder_is_refused(self):
        b = io.BytesIO()
        with zipfile.ZipFile(b, "w") as z:
            z.writestr("../dehors.txt", b"x")
        archive = self.tmp / "piege.zip"
        archive.write_bytes(b.getvalue())
        with self.assertRaises(ValueError):
            O.extract_to(archive, self.tmp / "sortie2")
        self.assertFalse((self.tmp / "dehors.txt").exists())

    def test_archive_without_program_refused(self):
        b = io.BytesIO()
        with zipfile.ZipFile(b, "w") as z:
            z.writestr("lisez-moi.txt", b"rien")
        with self.assertRaises(ValueError) as e:
            self.installer("uv", Fake(b.getvalue()))
        self.assertIn("introuvable", str(e.exception))

    def test_failed_new_install_keeps_old_one(self):
        exe = self.installer("uv", Fake(zip_uv()))
        with self.assertRaises(ValueError):
            self.installer("uv", Fake(zip_uv(), somme="1" * 64))
        self.assertTrue(Path(exe).is_file(), "l'ancienne version est intacte")


class Retrait(Base):
    def test_remove_only_what_lutin_installed(self):
        self.installer("uv", Fake(zip_uv()))
        O.uninstall("uv", self.dossiers)
        self.assertFalse(O.by_lutin("uv", self.dossiers))
        with self.assertRaises(ValueError) as e:  # a program of the machine is not removed from here
            O.uninstall("uv", self.dossiers)
        self.assertIn("pas installé", str(e.exception))
        with self.assertRaises(ValueError):
            O.uninstall("inconnu", self.dossiers)

    def test_state_tells_lutin_installed_from_machine_installed(self):
        empty = {e["nom"]: e for e in O.state(self.dossiers, lancer=mock.Mock(), chercher=self.sans_systeme)}
        self.assertFalse(empty["uv"]["installe"])
        machine = {
            e["nom"]: e
            for e in O.state(
                self.dossiers,
                lancer=mock.Mock(return_value=mock.Mock(stdout="uv 9.9.9")),
                chercher=lambda n: "/usr/bin/" + n,
            )
        }
        self.assertTrue(machine["uv"]["installe"])
        self.assertFalse(machine["uv"]["par_lutin"])
        self.assertEqual(machine["uv"]["version"], "9.9.9")


class EnvironnementPython(Base):
    def test_venv_module_is_enough_when_present(self):
        calls = []

        def executer(cmd, **kw):
            calls.append(cmd)
            return mock.Mock(returncode=0, stdout="", stderr="")

        O.create_venv(
            self.tmp / "venv",
            self.dossiers,
            lambda t: None,
            executer,
            installer_uv=lambda *a: self.fail("pas besoin de uv"),
        )
        self.assertEqual(calls, [[sys.executable, "-m", "venv", str(self.tmp / "venv")]])

    def test_without_venv_module_uv_installed_then_env_created(self):
        """The Python shipped with the Windows installer has no « venv »: it was the error « No module named venv »."""
        calls, installe = [], []

        def executer(cmd, **kw):
            calls.append(cmd)
            if "venv" in cmd[:3] and cmd[0] == sys.executable:
                return mock.Mock(returncode=1, stdout="", stderr="No module named venv")
            return mock.Mock(returncode=0, stdout="", stderr="")

        def faux_installer(nom, dossiers, dire):
            installe.append(nom)
            return "/outils/uv"

        with mock.patch.object(O, "path_of", return_value=""):
            O.create_venv(self.tmp / "venv", self.dossiers, lambda t: None, executer, faux_installer)
        self.assertEqual(installe, ["uv"])
        self.assertEqual(calls[-1], ["/outils/uv", "venv", "--seed", "--python", "3.12", str(self.tmp / "venv")])

    def test_existing_uv_not_reinstalled(self):
        def executer(cmd, **kw):
            return mock.Mock(returncode=1 if cmd[0] == sys.executable else 0, stdout="", stderr="")

        with mock.patch.object(O, "path_of", return_value="/usr/bin/uv"):
            O.create_venv(
                self.tmp / "venv", self.dossiers, lambda t: None, executer, lambda *a: self.fail("uv est déjà là")
            )

    def test_final_failure_says_why(self):
        def executer(cmd, **kw):
            return mock.Mock(returncode=1, stdout="", stderr="pas de réseau")

        with mock.patch.object(O, "path_of", return_value="/usr/bin/uv"), self.assertRaises(ValueError) as e:
            O.create_venv(self.tmp / "venv", self.dossiers, lambda t: None, executer)
        self.assertIn("pas de réseau", str(e.exception))


if __name__ == "__main__":
    unittest.main()
