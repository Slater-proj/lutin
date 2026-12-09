"""Deleting a produced file stays inside the allowed folders (`produced_files.remove`, `remove_selection`,
`_remove_directly`, `check`).

Fixed here: a file in the allowed folder is deleted with its card, a file outside is never touched (only its card goes), a
path that climbs out with `..` or a link that leads outside is refused, the stored bytes of an image go only when no
conversation still cites them, and a selection deletes what it may and reports what it may not.
"""

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import context  # noqa: F401

_TEMP = Path(tempfile.mkdtemp(prefix="lutin-coverage-produced-"))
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
from lutin import produced_files  # noqa: E402


class ProducedFileDeletion(unittest.TestCase):
    """A produced file is deleted only when it lies in an allowed folder."""

    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="lutin-produced-root-"))
        self.outside = Path(tempfile.mkdtemp(prefix="lutin-produced-outside-"))
        for patch in (
            mock.patch.object(produced_files, "allowed_roots", lambda: [self.root.resolve()]),
            mock.patch.object(A, "read_config", dict),
        ):
            patch.start()
            self.addCleanup(patch.stop)

    def conversation(self, *paths):
        c = A.conv_new()
        c["messages"] = [
            {
                "role": "tool",
                "tool_name": "creer_document",
                "content": "ok",
                "fichiers_joints": [produced_files.entry(p) for p in paths],
            }
        ]
        A.conv_write(c)
        return c["id"], [produced_files.entry(p)["id"] for p in paths]

    def test_a_file_inside_the_allowed_folder_is_deleted_and_its_card_removed(self):
        inside = self.root / "report.pdf"
        inside.write_bytes(b"x")
        ident, (file_id,) = self.conversation(inside)
        self.assertEqual(produced_files.remove(ident, file_id), {"ok": True, "fichier_supprime": True})
        self.assertFalse(inside.exists())
        self.assertNotIn("fichiers_joints", A.conv_read(ident)["messages"][0])

    def test_a_file_outside_the_allowed_folders_is_not_touched_only_its_card_goes(self):
        outside = self.outside / "secret.pdf"
        outside.write_bytes(b"keep")
        ident, (file_id,) = self.conversation(outside)
        self.assertEqual(produced_files.remove(ident, file_id), {"ok": True, "fichier_supprime": False})
        self.assertEqual(outside.read_bytes(), b"keep")
        self.assertNotIn("fichiers_joints", A.conv_read(ident)["messages"][0])

    def test_a_path_that_climbs_out_of_the_folder_is_refused(self):
        outside = self.outside / "secret.pdf"
        outside.write_bytes(b"keep")
        climbing = self.root / ".." / self.outside.name / "secret.pdf"
        with self.assertRaises(ValueError):
            produced_files.check({"chemin": str(climbing)})
        ident, (file_id,) = self.conversation(climbing)
        self.assertFalse(produced_files.remove(ident, file_id)["fichier_supprime"])
        self.assertTrue(outside.is_file())

    def test_a_link_inside_the_folder_to_a_file_outside_is_refused(self):
        outside = self.outside / "secret.pdf"
        outside.write_bytes(b"keep")
        link = self.root / "link.pdf"
        try:
            os.symlink(outside, link)
        except (OSError, NotImplementedError) as error:
            self.skipTest("symbolic links are not available here: %r" % (error,))
        with self.assertRaises(ValueError):
            produced_files.check({"chemin": str(link)})
        ident, (file_id,) = self.conversation(link)
        self.assertFalse(produced_files.remove(ident, file_id)["fichier_supprime"])
        self.assertTrue(outside.is_file())

    def test_a_missing_file_says_so(self):
        with self.assertRaises(ValueError):
            produced_files.check({"chemin": str(self.root / "gone.pdf")})
        with self.assertRaises(ValueError):
            produced_files.check({})

    def test_removing_directly_a_file_outside_is_refused_before_anything_is_deleted(self):
        outside = self.outside / "pic.png"
        outside.write_bytes(b"keep")
        entry = produced_files.image_entry("img1", outside)
        with self.assertRaises(ValueError):
            produced_files._remove_directly(entry)
        self.assertTrue(outside.is_file())

    def test_removing_directly_an_image_deletes_it_and_its_bytes_when_no_conversation_cites_them(self):
        picture = self.root / "pic.png"
        picture.write_bytes(b"png")
        stored = self.outside / "stored.png"
        stored.write_bytes(b"png")
        entry = produced_files.image_entry("img1", picture)
        with (
            mock.patch("lutin.images.referenced", lambda: set()),
            mock.patch("lutin.images.path_of", lambda image_id: stored),
        ):
            produced_files._remove_directly(entry)
        self.assertFalse(picture.exists())
        self.assertFalse(stored.exists(), "the stored copy of the image goes when nothing cites it")

    def test_an_image_still_cited_by_a_conversation_keeps_its_stored_bytes(self):
        picture = self.root / "pic.png"
        picture.write_bytes(b"png")
        stored = self.outside / "stored.png"
        stored.write_bytes(b"png")
        entry = produced_files.image_entry("img1", picture)
        with (
            mock.patch("lutin.images.referenced", lambda: {"img1"}),
            mock.patch("lutin.images.path_of", lambda image_id: stored),
        ):
            produced_files._remove_directly(entry)
        self.assertFalse(picture.exists())
        self.assertTrue(stored.exists())

    def test_an_unusable_stored_image_does_not_stop_the_deletion(self):
        picture = self.root / "pic.png"
        picture.write_bytes(b"png")
        entry = produced_files.image_entry("img1", picture)
        with (
            mock.patch("lutin.images.referenced", lambda: set()),
            mock.patch("lutin.images.path_of", side_effect=ValueError("bad id")),
        ):
            produced_files._remove_directly(entry)
        self.assertFalse(picture.exists())

    def test_a_selection_deletes_what_is_allowed_and_reports_what_is_not(self):
        inside = self.root / "a.pdf"
        inside.write_bytes(b"12345")
        outside = self.outside / "b.pdf"
        outside.write_bytes(b"keep")
        entries = [produced_files.entry(inside), produced_files.entry(outside)]
        with mock.patch.object(A, "DATA", Path(tempfile.mkdtemp(prefix="lutin-registry-"))):
            produced_files.save(entries, "")
            result = produced_files.remove_selection([e["id"] for e in entries])
        self.assertFalse(inside.exists())
        self.assertEqual(outside.read_bytes(), b"keep")
        self.assertEqual(result["supprimes"], 1)
        self.assertEqual(result["libere"], 5)
        self.assertEqual(len(result["ignores"]), 1)
        self.assertEqual(result["ignores"][0]["nom"], "b.pdf")


if __name__ == "__main__":
    unittest.main()
