"""`tools.backups.purge_backups` deletes old backup folders: only the old ones, only inside `donnees/sauvegardes`, and never
what a link points to.

Fixed here: a folder older than the delay goes, a recent one stays, a plain file stays, a missing folder is not an error,
a junction (or a symbolic link, where the system allows one) placed in the backups folder never gets its target emptied,
and the size cap of `purge_data` never removes the five most recent backups.
"""

import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import context  # noqa: F401

_TEMP = Path(tempfile.mkdtemp(prefix="lutin-coverage-backups-"))
for key, value in {
    "LUTIN_RACINE": str(_TEMP / "projet"),
    "LUTIN_DONNEES": str(_TEMP / "donnees"),
    "LUTIN_MEMOIRE": str(_TEMP / "memoire"),
    "LUTIN_SANS_DEMARRAGE": "1",
    "LUTIN_SANS_GARDE": "1",
}.items():
    os.environ.setdefault(key, value)
for d in ("projet", "donnees", "memoire"):
    (_TEMP / d).mkdir(exist_ok=True)

from lutin import core as A  # noqa: E402
from lutin.tools import backups  # noqa: E402

DAY = 86400


def age(path, days):
    """Make a folder look `days` days old."""
    moment = time.time() - days * DAY
    os.utime(path, (moment, moment))


class PurgeBackups(unittest.TestCase):
    def setUp(self):
        self.data = Path(tempfile.mkdtemp(prefix="lutin-purge-data-"))
        self.outside = Path(tempfile.mkdtemp(prefix="lutin-purge-outside-"))
        patch = mock.patch.object(A, "DATA", self.data)
        patch.start()
        self.addCleanup(patch.stop)
        events = mock.patch.object(A, "log_event", lambda text: self.events.append(text))
        self.events = []
        events.start()
        self.addCleanup(events.stop)
        self.folder = self.data / "sauvegardes"
        self.folder.mkdir()

    def make(self, name, days, parent=None):
        folder = (parent or self.folder) / name
        (folder / "sub").mkdir(parents=True)
        (folder / "sub" / "file.txt").write_text(name, encoding="utf-8")
        age(folder, days)
        return folder

    def test_old_folders_go_and_recent_ones_stay(self):
        old = self.make("20200101-000000", backups.BACKUP_DAYS + 5)
        older = self.make("19990101-000000", 4000)
        recent = self.make("20991231-000000", 1)
        edge = self.make("edge", backups.BACKUP_DAYS - 1)
        self.assertEqual(backups.purge_backups(), 2)
        self.assertFalse(old.exists())
        self.assertFalse(older.exists())
        self.assertTrue((recent / "sub" / "file.txt").is_file())
        self.assertTrue(edge.is_dir(), "a day short of the delay is kept")
        self.assertEqual(len(self.events), 1)
        self.assertIn("2", self.events[0])

    def test_nothing_old_means_nothing_deleted_and_nothing_logged(self):
        self.make("recent", 2)
        self.assertEqual(backups.purge_backups(), 0)
        self.assertEqual(self.events, [])

    def test_a_missing_backups_folder_is_not_an_error(self):
        self.folder.rmdir()
        self.assertEqual(backups.purge_backups(), 0)

    def test_a_loose_file_in_the_backups_folder_is_never_removed(self):
        stray = self.folder / "notes.txt"
        stray.write_text("keep", encoding="utf-8")
        age(stray, 4000)
        self.assertEqual(backups.purge_backups(), 0)
        self.assertEqual(stray.read_text(encoding="utf-8"), "keep")

    def test_the_folders_around_the_backups_are_never_touched(self):
        # an old sibling of `sauvegardes` and old content elsewhere in the data folder
        sibling = self.make("conversations", 4000, parent=self.data)
        other = self.make("autre", 4000, parent=self.outside)
        self.make("20200101-000000", 4000)
        backups.purge_backups()
        self.assertTrue((sibling / "sub" / "file.txt").is_file())
        self.assertTrue((other / "sub" / "file.txt").is_file())
        self.assertTrue(self.folder.is_dir(), "the backups folder itself stays")

    def test_the_content_of_a_removed_backup_folder_goes_with_it(self):
        old = self.make("20200101-000000", 4000)
        (old / "_tour.json").write_text("{}", encoding="utf-8")
        age(old, 4000)  # writing in it made it recent again
        backups.purge_backups()
        self.assertFalse(old.exists())

    def test_a_symbolic_link_to_an_old_folder_outside_never_empties_its_target(self):
        target = self.make("precious", 4000, parent=self.outside)
        link = self.folder / "link"
        try:
            os.symlink(target, link, target_is_directory=True)
        except (OSError, NotImplementedError) as error:
            self.skipTest("symbolic links are not available here: %r" % (error,))
        backups.purge_backups()
        self.assertTrue((target / "sub" / "file.txt").is_file(), "the target of the link is intact")
        self.assertEqual((target / "sub" / "file.txt").read_text(encoding="utf-8"), "precious")

    @unittest.skipUnless(sys.platform == "win32", "junctions exist on Windows only")
    def test_a_junction_to_an_old_folder_outside_never_empties_its_target(self):
        target = self.make("precious", 4000, parent=self.outside)
        junction = self.folder / "junction"
        made = subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(junction), str(target)], capture_output=True, check=False
        )
        if made.returncode != 0:
            self.skipTest("a junction cannot be made here")
        backups.purge_backups()
        self.assertTrue((target / "sub" / "file.txt").is_file(), "the target of the junction is intact")
        self.assertEqual((target / "sub" / "file.txt").read_text(encoding="utf-8"), "precious")


class PurgeData(unittest.TestCase):
    """The size cap: the oldest backups go, the five most recent stay."""

    def test_the_five_most_recent_backups_are_never_removed_by_the_cap(self):
        data = Path(tempfile.mkdtemp(prefix="lutin-cap-data-"))
        folder = data / "sauvegardes"
        names = []
        for number in range(8):
            name = "b%d" % number
            made = folder / name
            made.mkdir(parents=True)
            (made / "big.bin").write_bytes(b"x" * 4096)
            age(made, 100 - number)  # b0 oldest ... b7 newest
            names.append(name)
        with (
            mock.patch.object(A, "DATA", data),
            mock.patch.object(A, "settings", lambda: {"plafond_donnees_go": 0.0}),
            mock.patch.object(A, "log_event", lambda text: None),
            mock.patch.object(A, "folder_size", lambda *a, **k: 100),
            mock.patch.object(backups, "folder_bytes", lambda d: 1),
            mock.patch("lutin.store.every", list),
            mock.patch.object(backups, "clean_orphans", lambda: True),
            mock.patch("lutin.images.clean", lambda: None),
            mock.patch("lutin.attachments.clean", lambda: None),
        ):
            deleted = backups.purge_data()
        # the cap asks for more than the three old ones can free: the five recent ones still stay
        self.assertEqual(deleted, 3)
        self.assertEqual(sorted(p.name for p in folder.iterdir()), ["b3", "b4", "b5", "b6", "b7"])


if __name__ == "__main__":
    unittest.main()
