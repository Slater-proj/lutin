"""Safe update and rollback: a backup before changing version, never blocking; reinstallation of a published version, with a
strictly checked number."""

import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import context  # noqa: F401

from lutin import cli, updates  # noqa: E402


class FakeRun:
    """A `subprocess.run` that notes the commands and answers whatever we want."""

    def __init__(self, pip=0, version_after="0.21.0"):
        self.commands = []
        self.pip = pip
        self.version_after = version_after

    def __call__(self, commande, **kw):
        self.commands.append(list(commande))
        if "pip" in commande:
            return mock.Mock(returncode=self.pip, stdout="")
        return mock.Mock(returncode=0, stdout="Lutin " + self.version_after + "\n")


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="lutin-retour-"))
        for d in ("config", "donnees", "memoire", "cache"):
            (self.tmp / d).mkdir()
        (self.tmp / "config" / "config.json").write_text("{}", encoding="utf-8")
        (self.tmp / "donnees" / "reglages.json").write_text('{"moteur": "ollama"}', encoding="utf-8")
        self.folders = {d: self.tmp / d for d in ("config", "donnees", "memoire", "cache")}
        self.outputs, self.errors = [], []
        patches = [
            mock.patch.object(cli.update.config, "folders", lambda *a, **k: self.folders),
            mock.patch.object(cli.update, "__version__", "0.22.0"),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def download(self, url, dossier, **_):
        """No test touches the network: the "wheel" is a small local file, declared verified."""
        self.downloaded.append(url)
        path = Path(dossier) / url.rsplit("/", 1)[-1]
        path.write_bytes(b"roue")
        return path, True

    def run_update(self, source="github:Slater-proj/lutin", fake=None, **kw):
        fake = fake or FakeRun()
        self.downloaded = []
        with (
            mock.patch.object(cli.update.config, "read_source", lambda: source),
            mock.patch.object(cli.update.subprocess, "run", fake),
            mock.patch.object(cli.update.updates, "download_verified_wheel", self.download),
        ):
            res = cli.detailed_update(dire=self.outputs.append, erreur=self.errors.append, **kw)
        return res, fake


class BackupBefore(Base):
    def test_a_backup_is_made_before_pip(self):
        with mock.patch.object(
            cli.update.updates, "latest_release", lambda depot: ("0.23.0", "https://exemple/lutin.whl")
        ):
            (code, _avant, after), _faux = self.run_update(fake=FakeRun(version_after="0.23.0"))
        self.assertEqual((code, after), (0, "0.23.0"))
        zips = list((self.folders["cache"] / "avant-mise-a-jour").glob("lutin-*.zip"))
        self.assertEqual(len(zips), 1)
        self.assertTrue(zips[0].name.startswith("lutin-0.22.0-"), "le nom dit de quelle version on part")

    def test_only_the_last_three_are_kept(self):
        d = self.folders["cache"] / "avant-mise-a-jour"
        d.mkdir()
        for i in range(5):
            f = d / f"lutin-0.1.{i}-20200101-00000{i}.zip"
            f.write_bytes(b"x")
            os.utime(f, (1000 + i, 1000 + i))
        cli.backup_before_update(self.outputs.append)
        leftovers = sorted(p.name for p in d.glob("lutin-*.zip"))
        self.assertEqual(len(leftovers), 3)
        self.assertNotIn("lutin-0.1.0-20200101-000000.zip", leftovers, "les plus anciennes partent")

    def test_an_impossible_backup_does_not_block_the_update(self):
        with (
            mock.patch.object(cli.update.backup, "export", side_effect=OSError("disque plein")),
            mock.patch.object(
                cli.update.updates, "latest_release", lambda depot: ("0.23.0", "https://exemple/lutin.whl")
            ),
        ):
            (code, _avant, _apres), fake = self.run_update(fake=FakeRun(version_after="0.23.0"))
        self.assertEqual(code, 0)
        self.assertTrue(any("disque plein" in s for s in self.outputs), "l'utilisateur est prévenu")
        self.assertTrue(any("pip" in c for c in fake.commands[0]))

    def test_a_damaged_database_does_not_block_the_update(self):
        """The new version may be the one that repairs it; the part of a backup already written is not kept as one."""

        def damaged(_folders, destination):
            Path(destination).write_bytes(b"part of a zip")
            raise sqlite3.DatabaseError("database disk image is malformed")

        with mock.patch.object(cli.update.backup, "export", damaged):
            self.assertIsNone(cli.backup_before_update(self.outputs.append))
        self.assertTrue(any("malformed" in s for s in self.outputs), "l'utilisateur est prévenu")
        self.assertEqual(list((self.folders["cache"] / "avant-mise-a-jour").iterdir()), [])

    def test_nothing_is_saved_when_already_up_to_date(self):
        with mock.patch.object(
            cli.update.updates, "latest_release", lambda depot: ("0.22.0", "https://exemple/lutin.whl")
        ):
            (code, _avant, after), fake = self.run_update()
        self.assertEqual((code, after, fake.commands), (0, None, []))
        self.assertFalse((self.folders["cache"] / "avant-mise-a-jour").exists())

    def test_pip_failure_keeps_the_current_version(self):
        with mock.patch.object(
            cli.update.updates, "latest_release", lambda depot: ("0.23.0", "https://exemple/lutin.whl")
        ):
            (code, _avant, after), _faux = self.run_update(fake=FakeRun(pip=1))
        self.assertEqual((code, after), (1, None))
        self.assertTrue(any("reste en place" in e for e in self.errors))


class Rollback(Base):
    def test_reinstalls_the_requested_version_from_the_published_wheel(self):
        (code, before, after), fake = self.run_update(revenir_a="0.21.0", fake=FakeRun(version_after="0.21.0"))
        self.assertEqual((code, before, after), (0, "0.22.0", "0.21.0"))
        pip = fake.commands[0]
        self.assertEqual(
            self.downloaded,
            ["https://github.com/Slater-proj/lutin/releases/download/v0.21.0/lutin-0.21.0-py3-none-any.whl"],
        )
        self.assertTrue(
            pip[-1].endswith("lutin-0.21.0-py3-none-any.whl") and not pip[-1].startswith("https://"),
            "pip installe le fichier vérifié, pas l'adresse",
        )
        self.assertTrue(
            list((self.folders["cache"] / "avant-mise-a-jour").glob("*.zip")),
            "les données sont sauvegardées avant le retour arrière",
        )

    def test_invalid_number_refused_without_touching_anything(self):
        for bad in ("0.21", "abc", "0.21.0; rm -rf /", "../../0.1.0", "0.21.0 --index-url http://x", ""):
            if not bad:
                continue
            with self.subTest(bad=bad):
                (code, _, after), fake = self.run_update(revenir_a=bad)
                self.assertEqual((code, after, fake.commands), (1, None, []))

    def test_already_in_this_version(self):
        (code, _, after), fake = self.run_update(revenir_a="0.22.0")
        self.assertEqual((code, after, fake.commands), (0, None, []))

    def test_source_hors_github_refusee(self):
        (code, _, after), fake = self.run_update(source="/chemin/vers/lutin.whl", revenir_a="0.21.0")
        self.assertEqual((code, after, fake.commands), (1, None, []))
        self.assertTrue(self.errors)

    def test_a_normal_update_never_goes_back(self):
        self.assertFalse(updates.newer("0.21.0", "0.22.0"))


if __name__ == "__main__":
    unittest.main()
