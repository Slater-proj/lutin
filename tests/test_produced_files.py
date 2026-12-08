"""The files produced during a conversation: card with Open (application chosen by the system), Download and Delete, never leaving the allowed folders."""

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import context  # noqa: F401

_TEMP = Path(tempfile.mkdtemp(prefix="lutin-fichiers-"))
for key, value in {
    "LUTIN_RACINE": str(_TEMP / "projet"),
    "LUTIN_DONNEES": str(_TEMP / "donnees"),
    "LUTIN_MEMOIRE": str(_TEMP / "memoire"),
    "LUTIN_SANS_DEMARRAGE": "1",
    "LUTIN_SANS_GARDE": "1",
}.items():
    os.environ.setdefault(key, value)
(_TEMP / "projet").mkdir(exist_ok=True)

from lutin import core as _m  # noqa: E402
from lutin import produced_files, change_review  # noqa: E402


class Files(unittest.TestCase):
    def setUp(self):
        self.ouvertures = []
        self.vrai_config = _m.read_config
        _m.read_config = dict

    def tearDown(self):
        _m.read_config = self.vrai_config

    def conversation(self, *paths):
        c = _m.conv_new()
        c["messages"] = [
            {
                "role": "tool",
                "tool_name": "creer_document",
                "content": "ok",
                "fichiers_joints": [produced_files.entry(p) for p in paths],
            }
        ]
        _m.conv_write(c)
        return c["id"], [produced_files.entry(p)["id"] for p in paths]

    def test_a_conversation_folders_open_without_ever_leaving_the_allowed_folders(self):
        f = _m.ROOT / "rapports" / "bilan.pdf"
        f.parent.mkdir(exist_ok=True)
        f.write_bytes(b"x")
        dehors = _TEMP / "ailleurs" / "secret.pdf"
        dehors.parent.mkdir(exist_ok=True)
        dehors.write_bytes(b"x")
        ident, _ = self.conversation(f, dehors)
        produced_files.save([produced_files.entry(f), produced_files.entry(dehors)], ident)
        folders = produced_files.folders_conversation(ident)
        self.assertEqual(
            [d["chemin"] for d in folders],
            [str(f.parent.resolve())],
            "le dossier où elle a créé des fichiers ; pas celui hors des dossiers de travail",
        )
        with (
            mock.patch.object(produced_files, "_launch", lambda p: self.ouvertures.append(str(p))),
            mock.patch.object(produced_files, "opening_possible", lambda: True),
        ):
            produced_files.open_folder_conversation(ident, str(f.parent.resolve()))
            with self.assertRaises(ValueError):
                produced_files.open_folder_conversation(ident, str(dehors.parent))
        self.assertEqual(self.ouvertures, [str(f.parent.resolve())])
        with (
            mock.patch.object(produced_files, "opening_possible", lambda: False),
            self.assertRaises(ValueError) as e,
        ):
            produced_files.open_folder_conversation(ident, str(f.parent.resolve()))
        self.assertIn("Docker", str(e.exception), "sous Docker : explication, pas d'échec muet")

    def test_download_of_a_registered_file(self):
        f = _m.ROOT / "docs" / "bilan.pdf"
        f.parent.mkdir(exist_ok=True)
        f.write_bytes(b"%PDF-1.4 contenu")
        ident, (fid,) = self.conversation(f)
        octets, mime, nom = produced_files.read(ident, fid)
        self.assertEqual((octets, mime, nom), (b"%PDF-1.4 contenu", "application/pdf", "bilan.pdf"))

    def test_an_unregistered_file_or_outside_the_allowed_folders_is_refused(self):
        dehors = _TEMP / "secret.pdf"
        dehors.write_bytes(b"x")
        ident, (fid,) = self.conversation(dehors)
        with self.assertRaises(ValueError):
            produced_files.read(ident, fid)  # registered, but outside the work folders
        with self.assertRaises(ValueError):
            produced_files.read(ident, "0123456789ab")  # never registered
        with self.assertRaises(ValueError):
            produced_files.open_item(ident, fid)

    def test_open_asks_the_system_and_refuses_programs(self):
        document = _m.ROOT / "docs" / "note.docx"
        programme = _m.ROOT / "docs" / "outil.exe"
        document.parent.mkdir(exist_ok=True)
        document.write_bytes(b"PK")
        programme.write_bytes(b"MZ")
        ident, (d_id, p_id) = self.conversation(document, programme)
        with (
            mock.patch.object(produced_files.sys, "platform", "linux"),
            mock.patch.object(produced_files.subprocess, "Popen", lambda cmd: self.ouvertures.append(cmd)),
        ):
            self.assertTrue(produced_files.open_item(ident, d_id)["ok"])
            with self.assertRaises(ValueError):
                produced_files.open_item(ident, p_id)
        self.assertEqual(self.ouvertures, [["xdg-open", str(document.resolve())]])

    def test_delete_erases_the_file_and_the_card(self):
        f = _m.ROOT / "docs" / "a_effacer.md"
        f.parent.mkdir(exist_ok=True)
        f.write_text("# x", encoding="utf-8")
        ident, (fid,) = self.conversation(f)
        self.assertTrue(produced_files.remove(ident, fid)["fichier_supprime"])
        self.assertFalse(f.exists())
        self.assertNotIn("fichiers_joints", _m.conv_read(ident)["messages"][0])
        with self.assertRaises(ValueError):
            produced_files.remove(ident, fid)

    def test_delete_never_touches_a_file_outside_the_allowed_folders(self):
        dehors = _TEMP / "precieux.pdf"
        dehors.write_bytes(b"x")
        ident, (fid,) = self.conversation(dehors)
        self.assertFalse(produced_files.remove(ident, fid)["fichier_supprime"])
        self.assertTrue(dehors.exists())

    def test_the_same_file_sent_twice_at_once_is_kept_once_without_error(self):
        """An image or an attachment is stored under the fingerprint of its content. Two sends of the same file at once (two tabs, a double
        click) wrote the same temporary file: the second replacement no longer found it and the send failed. Each has its own now."""
        import threading
        from lutin import attachments, images

        png = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64 + b"deux-envois"
        for nom, envoyer in (
            ("image", lambda: images.save(png)),
            ("pièce jointe", lambda: attachments.save(b"# Deux envois\nidentiques", "notes.md")),
        ):
            with self.subTest(nom):
                meeting, real, errors, ids = threading.Barrier(2, timeout=5), Path.write_bytes, [], []
                real_replace, un_a_la_fois = Path.replace, threading.Lock()

                def replace_file(source, cible, un_a_la_fois=un_a_la_fois, real_replace=real_replace):
                    with un_a_la_fois:  # the first replacement finished before the second starts
                        return real_replace(source, cible)

                def write_file(path, data, real=real, meeting=meeting):
                    result = real(path, data)
                    if path.name.endswith(".tmp"):
                        meeting.wait()  # both write their temporary file before one replaces it
                    return result

                def send(envoyer=envoyer, ids=ids, errors=errors):
                    try:
                        ids.append(envoyer())
                    except Exception as error:  # noqa: BLE001
                        errors.append(error)

                with (
                    mock.patch.object(Path, "write_bytes", write_file),
                    mock.patch.object(Path, "replace", replace_file),
                ):
                    fils = [threading.Thread(target=send) for _ in range(2)]
                    for f in fils:
                        f.start()
                    for f in fils:
                        f.join(10)
                self.assertEqual(errors, [])
                self.assertEqual(len(ids), 2)
                folder = (images if nom == "image" else attachments).folder()
                self.assertEqual(
                    [f.name for f in folder.iterdir() if f.name.endswith(".tmp")],
                    [],
                    "pas de fichier temporaire laissé",
                )

    def test_a_reader_never_sees_the_text_of_an_attachment_half_written(self):
        """The text extracted from an attachment is kept beside it. A second send of the same file read that copy while the
        first was writing it, found it empty, called the file unreadable and deleted it (seen on Linux CI). The copy is
        written beside and put in place in one step: a reader gets nothing (and extracts itself) or the whole text."""
        import threading
        from lutin import attachments

        ident, _name, _ = attachments.save(b"# Titre\nun contenu lisible", "lecture.md")
        cache = attachments.folder() / (ident + ".texte")
        cache.unlink()
        started, read_done, seen = threading.Event(), threading.Event(), []
        real_write_text = Path.write_text

        def slow_write_text(path, data, *args, real=real_write_text, **kwargs):
            if ".texte" in path.name and not started.is_set():
                real(path, "", *args, **kwargs)  # the file exists, still empty, as during a real write
                started.set()
                read_done.wait(5)
            return real(path, data, *args, **kwargs)

        def reader():
            started.wait(5)
            seen.append(attachments.read_text(ident))
            read_done.set()

        with mock.patch.object(Path, "write_text", slow_write_text):
            other = threading.Thread(target=reader)
            other.start()
            first = attachments.read_text(ident)
            other.join(10)
        self.assertIn("un contenu lisible", first)
        self.assertEqual(len(seen), 1)
        self.assertIn("un contenu lisible", seen[0], "the reader never takes a copy being written for the text")
        self.assertEqual([f.name for f in attachments.folder().iterdir() if f.name.endswith(".tmp")], [])

    def test_an_attachment_is_downloaded_again_under_its_real_name(self):
        from lutin import attachments

        ident, _name, _ = attachments.save(b"# Notes\nbonjour", "mes notes.md")
        octets, _mime, real_name = produced_files.part_read(ident, "mes notes.md")
        self.assertEqual((octets, real_name), (b"# Notes\nbonjour", "mes notes.md"))
        with self.assertRaises(ValueError):
            produced_files.part_read("../../etc/passwd", "x")

    def test_the_registry_lists_cleans_and_removes_to_tidy_up(self):
        a, b = _m.ROOT / "docs" / "a.pdf", _m.ROOT / "docs" / "b.docx"
        a.parent.mkdir(exist_ok=True)
        a.write_bytes(b"%PDF" + b"x" * 2000)
        b.write_bytes(b"PK" + b"y" * 500)
        ident, (a_id, _b_id) = self.conversation(a, b)
        produced_files.save(
            [dict(produced_files.entry(a), genre="fichier"), dict(produced_files.entry(b), genre="fichier")], ident
        )
        produced_files.save([dict(produced_files.entry(a), genre="fichier")], ident)  # once each
        r = produced_files.entries()
        names = [x["nom"] for x in r["liste"] if x["conversation"] == ident]
        self.assertEqual(sorted(names), ["a.pdf", "b.docx"])
        self.assertGreaterEqual(r["total"], 2500)
        b.unlink()  # deleted by hand: it leaves the list by itself
        self.assertEqual([x["nom"] for x in produced_files.entries()["liste"] if x["conversation"] == ident], ["a.pdf"])
        res = produced_files.remove_selection([a_id, "n-importe-quoi"])
        self.assertEqual(res["supprimes"], 1)
        self.assertGreaterEqual(res["libere"], 2000)
        self.assertFalse(a.exists())
        self.assertEqual([x for x in produced_files.entries()["liste"] if x["conversation"] == ident], [])
        remaining = [c["id"] for c in _m.conv_read(ident)["messages"][0].get("fichiers_joints", [])]
        self.assertNotIn(a_id, remaining, "la carte du fichier supprimé a disparu de la conversation")

    def test_the_registry_also_removes_when_the_conversation_no_longer_exists_and_refuses_outside_the_folders(self):
        f = _m.ROOT / "docs" / "orphelin.md"
        f.parent.mkdir(exist_ok=True)
        f.write_text("# x", encoding="utf-8")
        dehors = _TEMP / "intouchable.pdf"
        dehors.write_bytes(b"x")
        produced_files.save(
            [dict(produced_files.entry(f), genre="fichier"), dict(produced_files.entry(dehors), genre="fichier")],
            "deadbeef",
        )
        ids = [produced_files.identifier(f), produced_files.identifier(dehors)]
        res = produced_files.remove_selection(ids)
        self.assertFalse(f.exists(), "conversation disparue : le fichier est supprimé quand même")
        self.assertTrue(dehors.exists(), "hors des dossiers permis : jamais touché")
        self.assertEqual(res["supprimes"], 1)
        self.assertEqual(len(res["ignores"]), 1)

    def test_open_is_offered_only_on_a_machine_with_a_desktop(self):
        import os

        real = os.environ.get("LUTIN_DOCKER")
        try:
            os.environ["LUTIN_DOCKER"] = "1"
            self.assertFalse(produced_files.opening_possible(), "dans un conteneur : jamais")
            os.environ.pop("LUTIN_DOCKER", None)
            with mock.patch.object(produced_files.sys, "platform", "win32"):
                self.assertTrue(produced_files.opening_possible())
            with mock.patch.object(produced_files.sys, "platform", "linux"):
                os.environ.pop("DISPLAY", None)
                os.environ.pop("WAYLAND_DISPLAY", None)
                self.assertFalse(produced_files.opening_possible(), "Linux sans écran (serveur Debian) : non")
        finally:
            if real is not None:
                os.environ["LUTIN_DOCKER"] = real

    def test_create_document_attaches_the_file_to_the_result(self):
        ctx = {
            "accord": lambda t, d, df, auto=False: True,
            "essai": False,
            "auto_ecriture": False,
            "stop": None,
            "tour": {"id": "t", "conversation": "abcdef01", "fichiers": {}},
            "conv": {"id": "abcdef01"},
        }
        change_review.call_tool("creer_document", {"chemin": "docs/rapport.pdf", "contenu": "# Rapport"}, ctx)
        change_review.call_tool("creer_document", {"chemin": "docs/rapport.md", "contenu": "# Rapport"}, ctx)
        self.assertEqual([Path(p).name for p in ctx["fichiers_joints"]], ["rapport.pdf", "rapport.md"])


if __name__ == "__main__":
    unittest.main()
