"""Working folders: checks (precise messages, time limit), change of path, move (same drive, another drive, failure, leftovers)
and the folder browser."""

import os
import shutil
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import context  # noqa: F401

_TEMP = Path(tempfile.mkdtemp(prefix="lutin-espaces-"))
for cle, valeur in {
    "LUTIN_RACINE": str(_TEMP / "projet"),
    "LUTIN_DONNEES": str(_TEMP / "donnees"),
    "LUTIN_MEMOIRE": str(_TEMP / "memoire"),
    "LUTIN_SANS_DEMARRAGE": "1",
    "LUTIN_SANS_GARDE": "1",
}.items():
    os.environ.setdefault(cle, valeur)

from lutin import core  # noqa: E402,F401  (toujours avant espaces : ses modules lisent l'état de moteur)
from lutin import workspace_manager, workspaces  # noqa: E402


def config_with(*dossiers):
    """A configuration: the first is the main folder, the following ones are the folders added."""
    items = [{"id": f"d{i}", "nom": Path(d).name, "chemin": str(d)} for i, d in enumerate(dossiers[1:], 1)]
    return {"emplacements": {"travail": str(dossiers[0]), "travaux": items, "travail_actif": ""}}


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="espaces-")).resolve()
        self.addCleanup(shutil.rmtree, str(self.tmp), True)

    def folder(self, name, files=("a.txt",)):
        d = self.tmp / name
        d.mkdir(parents=True, exist_ok=True)
        for f in files:
            (d / f).parent.mkdir(parents=True, exist_ok=True)
            (d / f).write_text("contenu " + f, encoding="utf-8")
        return d


class Diagnostic(Base):
    def test_a_normal_folder_is_usable(self):
        self.assertIsNone(workspaces.diagnostic(self.folder("ok")))

    def test_nonexistent(self):
        self.assertIn("n'existe pas", workspaces.diagnostic(self.tmp / "absent"))

    def test_a_file_is_not_a_folder(self):
        f = self.tmp / "f.txt"
        f.write_text("x")
        self.assertIn("fichier", workspaces.diagnostic(f))

    def test_an_unfound_network_share_says_what_to_check(self):
        reseau = Path(chr(92) * 2 + "nas" + chr(92) + "partage")
        with mock.patch.object(workspaces, "with_timeout", return_value=(True, (False, False, False))):
            message = workspaces.diagnostic(reseau)
        self.assertIn("réseau", message)
        self.assertIn("compte Windows", message, "la piste : le partage est ouvert avec un autre compte")

    def test_access_refused(self):
        with mock.patch.object(workspaces, "with_timeout", return_value=(False, PermissionError("non"))):
            self.assertIn("Accès refusé", workspaces.diagnostic(self.tmp))

    def test_a_folder_that_does_not_answer_gives_control_back(self):
        debut = time.time()
        fini, _ = workspaces.with_timeout(lambda: time.sleep(3), timeout=0.2)
        self.assertIsNone(fini)
        self.assertLess(time.time() - debut, 1.5, "on n'attend pas la minute que Windows donnerait à un partage éteint")

    def test_check_path_reads_both_writings_of_a_network_path_and_the_quotes(self):
        d = self.folder("avec espace")
        for texte in (str(d), f'"{d}"', str(d) + os.sep):
            self.assertEqual(workspaces.check_path(texte), d)

    def test_the_root_of_a_drive_is_refused(self):
        with self.assertRaisesRegex(workspaces.WorkError, "disque entier"):
            workspaces.check_path(self.tmp.anchor)

    def test_lutin_folders_are_refused(self):
        lutin = self.folder("lutin-donnees")
        (lutin / "sous").mkdir()
        with self.assertRaisesRegex(workspaces.WorkError, "dossiers de Lutin"):
            workspaces.check_path(lutin / "sous", [lutin])


class ChangePath(Base):
    def test_a_folder_moved_by_hand_finds_its_path_again(self):
        old, nouveau = self.folder("avant"), self.folder("apres")
        cfg = config_with(self.folder("principal"), old)
        t = workspaces.change_path(cfg, "d1", str(nouveau))
        self.assertEqual(t["chemin"], str(nouveau))
        self.assertEqual(cfg["emplacements"]["travaux"][0]["chemin"], str(nouveau))

    def test_the_main_one_too(self):
        principal, nouveau = self.folder("principal"), self.folder("nouveau")
        cfg = config_with(principal)
        workspaces.change_path(cfg, workspaces.MAIN, str(nouveau))
        self.assertEqual(cfg["emplacements"]["travail"], str(nouveau))

    def test_refused_unknown_nonexistent_and_duplicate(self):
        a, b = self.folder("a"), self.folder("b")
        cfg = config_with(self.folder("p"), a, b)
        with self.assertRaisesRegex(workspaces.WorkError, "inconnu"):
            workspaces.change_path(cfg, "zzz", str(a))
        with self.assertRaisesRegex(workspaces.WorkError, "n'existe pas"):
            workspaces.change_path(cfg, "d1", str(self.tmp / "absent"))
        with self.assertRaisesRegex(workspaces.WorkError, "déjà dans la liste"):
            workspaces.change_path(cfg, "d1", str(b))


class Move(Base):
    def test_same_drive_files_follow(self):
        source, parent = self.folder("projet", ("a.txt", "sous/b.txt")), self.folder("ailleurs", ())
        cfg = config_with(self.folder("principal"), source)
        t, leftovers = workspaces.move(cfg, "d1", str(parent))
        self.assertEqual((t["chemin"], leftovers), (str(parent / "projet"), []))
        self.assertFalse(source.exists())
        self.assertEqual((parent / "projet" / "sous" / "b.txt").read_text(encoding="utf-8"), "contenu sous/b.txt")

    def test_the_main_one_moves_and_is_renamed(self):
        principal, parent = self.folder("principal"), self.folder("ailleurs", ())
        cfg = config_with(principal)
        workspaces.move(cfg, workspaces.MAIN, str(parent), "Mon projet")
        self.assertEqual(cfg["emplacements"]["travail"], str(parent / "Mon projet"))

    def test_a_name_with_forbidden_characters_is_cleaned(self):
        source, parent = self.folder("projet"), self.folder("ailleurs", ())
        cfg = config_with(self.folder("principal"), source)
        t, _ = workspaces.move(cfg, "d1", str(parent), 'a/b:c?"')
        self.assertEqual(Path(t["chemin"]).parent, parent)
        self.assertNotIn("/", Path(t["chemin"]).name)

    def test_another_drive_copies_then_removes_the_old_one(self):
        source, parent = self.folder("projet", ("a.txt", "sous/b.txt")), self.folder("ailleurs", ())
        cfg = config_with(self.folder("principal"), source)
        with mock.patch.object(workspaces.os, "rename", side_effect=OSError("autre disque")):
            t, leftovers = workspaces.move(cfg, "d1", str(parent))
        self.assertEqual(leftovers, [])
        self.assertTrue((Path(t["chemin"]) / "sous" / "b.txt").is_file())
        self.assertFalse(source.exists())

    def test_a_failing_copy_changes_nothing_and_leaves_nothing(self):
        source, parent = self.folder("projet"), self.folder("ailleurs", ())
        cfg = config_with(self.folder("principal"), source)
        with (
            mock.patch.object(workspaces.os, "rename", side_effect=OSError("autre disque")),
            mock.patch.object(workspaces.shutil, "copytree", side_effect=OSError("disque plein")),
            self.assertRaisesRegex(workspaces.WorkError, "rien n'a changé.*disque plein"),
        ):
            workspaces.move(cfg, "d1", str(parent))
        self.assertTrue((source / "a.txt").is_file(), "l'original n'a pas bougé")
        self.assertFalse((parent / "projet").exists(), "pas de copie à moitié faite")
        self.assertEqual(cfg["emplacements"]["travaux"][0]["chemin"], str(source), "la liste n'a pas bougé")

    def test_what_could_not_be_removed_is_listed(self):
        source, parent = self.folder("projet"), self.folder("ailleurs", ())
        cfg = config_with(self.folder("principal"), source)

        def rmtree_that_blocks(chemin, onerror=None, **kw):
            onerror(os.remove, str(Path(chemin) / "a.txt"), None)

        with (
            mock.patch.object(workspaces.os, "rename", side_effect=OSError("autre disque")),
            mock.patch.object(workspaces.shutil, "rmtree", side_effect=rmtree_that_blocks),
        ):
            t, leftovers = workspaces.move(cfg, "d1", str(parent))
        self.assertEqual(leftovers, [str(source / "a.txt")], "dit où est resté ce qu'on n'a pas pu enlever")
        self.assertEqual(t["chemin"], str(parent / "projet"), "la copie est complète : on travaille dessus")

    def test_refusals(self):
        source, parent = self.folder("projet"), self.folder("ailleurs", ())
        existing = self.folder("ailleurs/projet")
        cfg = config_with(self.folder("principal"), source)
        with self.assertRaisesRegex(workspaces.WorkError, "existe déjà"):
            workspaces.move(cfg, "d1", str(parent))
        self.assertTrue(existing.is_dir())
        with self.assertRaisesRegex(workspaces.WorkError, "dans lui-même"):
            workspaces.move(cfg, "d1", str(source), "sous")
        with self.assertRaisesRegex(workspaces.WorkError, "déjà là"):
            workspaces.move(cfg, "d1", str(source.parent))
        with self.assertRaisesRegex(workspaces.WorkError, "inconnu"):
            workspaces.move(cfg, "zzz", str(parent))
        lutin = self.folder("lutin")
        with self.assertRaisesRegex(workspaces.WorkError, "dossiers de Lutin"):
            workspaces.move(cfg, "d1", str(lutin), "x", [lutin])
        self.assertTrue(source.is_dir(), "après tous ces refus, rien n'a bougé")


class Browser(Base):
    def test_lists_only_the_sub_folders_sorted(self):
        self.folder("b", ("f.txt",))
        self.folder("A", ())
        (self.tmp / "fichier.txt").write_text("x")
        r = workspace_manager.list_folders(str(self.tmp))
        self.assertEqual(
            [d["nom"] for d in r["dossiers"]], ["A", "b"], "pas de fichiers ; ordre sans tenir compte des majuscules"
        )
        self.assertEqual(r["chemin"], str(self.tmp))
        self.assertEqual(r["parent"], str(self.tmp.parent))
        self.assertTrue(all(os.path.isabs(d["chemin"]) for d in r["dossiers"]))

    def test_without_path_the_starting_points(self):
        r = workspace_manager.list_folders("")
        self.assertEqual((r["chemin"], r["parent"]), ("", None))
        paths = [d["chemin"] for d in r["dossiers"]]
        self.assertIn(str(Path.home()), paths)
        if os.name == "nt":
            self.assertTrue(any(c.endswith(chr(92)) and c[1:2] == ":" for c in paths), "les disques")

    def test_the_root_of_a_drive_goes_up_to_the_starting_points(self):
        r = workspace_manager.list_folders(self.tmp.anchor)
        self.assertEqual(r["parent"], "")

    def test_precise_errors(self):
        with self.assertRaisesRegex(ValueError, "n'existe pas"):
            workspace_manager.list_folders(str(self.tmp / "absent"))

    def test_many_folders_are_truncated(self):
        for i in range(5):
            self.folder(f"d{i}", ())
        with mock.patch.object(workspace_manager, "MAX_FOLDERS", 3):
            r = workspace_manager.list_folders(str(self.tmp))
        self.assertEqual((len(r["dossiers"]), r["tronque"]), (3, True))


if __name__ == "__main__":
    unittest.main()
