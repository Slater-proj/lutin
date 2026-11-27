"""La version affichée est celle du code installé, même quand une mise à jour a laissé les métadonnées d'une ancienne version à côté des nouvelles."""

import sys
import tempfile
import unittest
from pathlib import Path

import context  # noqa: F401
import lutin


def fake_package_folder(versions):
    tmp = tempfile.mkdtemp(prefix="lutin-version-")
    for v in versions:
        d = Path(tmp) / f"lutin-{v}.dist-info"
        d.mkdir()
        (d / "METADATA").write_text(f"Metadata-Version: 2.1\nName: lutin\nVersion: {v}\n", encoding="utf-8")
    return tmp


class InstalledVersion(unittest.TestCase):
    def with_versions(self, versions):
        tmp = fake_package_folder(versions)
        sys.path.insert(0, tmp)
        self.addCleanup(sys.path.remove, tmp)

    def test_the_highest_wins_whatever_the_folder_order(self):
        self.with_versions(["98.4.1", "98.5.1", "98.5.0"])
        self.assertEqual(
            lutin.installed_version(),
            "98.5.1",
            "l'ancienne 98.4.1 vient en premier dans l'ordre alphabétique : ce n'est pas elle qu'on affiche",
        )

    def test_numbers_are_compared_as_numbers(self):
        self.with_versions(["98.9.0", "98.10.0"])
        self.assertEqual(lutin.installed_version(), "98.10.0", "10 est plus grand que 9")

    def test_numbers(self):
        self.assertEqual(lutin._numbers("0.5.2"), (0, 5, 2))
        self.assertEqual(lutin._numbers("0.5.2rc3+ma.branche"), (0, 5, 2))
        self.assertEqual(lutin._numbers("illisible"), (0, 0, 0))

    def test_the_package_version_is_the_source_or_installed_one(self):
        self.assertTrue(lutin.__version__)


if __name__ == "__main__":
    unittest.main()
