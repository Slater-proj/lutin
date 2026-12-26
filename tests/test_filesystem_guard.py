"""The file tools stay inside the project (V2 SECURITY-004, scenario S5-8): `..`, links, Windows junctions, Windows
device and stream names and special files are refused; the walks of `chercher`, `trouver` and the project map do not
follow a link out of the project; a file Lutin's own tools delete goes to a trash that can be listed, restored and
emptied, bounded in size and age.

The symbolic-link cases need the right to make links: they skip on a Windows PC without it and run on the Linux CI.
The junction cases run on Windows only (a junction is a Windows link); the pipe and socket cases on POSIX only.
"""

import json
import os
import socket
import stat
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import context  # noqa: F401

_TEMP = Path(tempfile.mkdtemp(prefix="lutin-fsguard-"))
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
from lutin import app_context, change_review, ephemeral, failures, find_tools, fs_guard, tools, trash  # noqa: E402


def make_symlink(target, link, directory=False):
    """A symbolic link, or skip the test when this system gives no right to make one."""
    try:
        os.symlink(target, link, target_is_directory=directory)
    except (OSError, NotImplementedError) as error:
        raise unittest.SkipTest(f"no right to make a symbolic link here: {error}") from None


def make_junction(target, link):
    import _winapi

    for attempt in range(20):
        try:
            _winapi.CreateJunction(str(target), str(link))
            return
        except (
            PermissionError
        ) as error:  # 32: another program of this machine (antivirus, indexing) is reading the new folder
            if error.winerror != 32 or attempt == 19:
                raise
        time.sleep(0.1)
        if os.path.lexists(link):  # the empty folder the failed call left
            os.rmdir(link)


class Project(unittest.TestCase):
    """A project folder and, beside it, a folder outside it with a secret."""

    def setUp(self):
        base = Path(tempfile.mkdtemp(dir=_TEMP)).resolve()
        self.project = base / "project"
        self.outside = base / "outside"
        self.project.mkdir()
        self.outside.mkdir()
        (self.outside / "secret.txt").write_bytes(b"SECRET-OUTSIDE\n")
        (self.project / "inside.txt").write_bytes(b"inside\n")
        scope = app_context.turn_root(self.project)
        scope.__enter__()
        self.addCleanup(scope.__exit__, None, None, None)

    def assertRefused(self, path, writing=False, category=failures.SECURITY):
        with self.assertRaises(_m.ToolError) as caught:
            tools.safe_path(path, writing)
        self.assertEqual(caught.exception.category, category, path)

    def assertNoEscape(self, entry):
        """Every file tool refuses the path through `entry`, and no walk reads what is behind it."""
        for path in (f"{entry}/secret.txt", entry):
            self.assertRefused(path)
            self.assertRefused(path, writing=True)
        with self.assertRaises(_m.ToolError):
            tools.read_tool(f"{entry}/secret.txt")
        with self.assertRaises(_m.ToolError):
            tools.write_tool(f"{entry}/new.txt", "x", {"accord": lambda *a, **k: True})
        with self.assertRaises(_m.ToolError):
            tools.list_tool(entry)
        self.assertFalse((self.outside / "new.txt").exists())
        self.assertNotIn("SECRET-OUTSIDE", tools.search_tool("SECRET", "."))
        self.assertNotIn("secret.txt", find_tools.tool_find("secret", "."))
        self.assertEqual([f for f in tools.walk_files(self.project) if "secret" in f.name], [])


class Escapes(Project):
    def test_dot_dot_and_absolute_paths_are_refused(self):
        for path in ("../outside/secret.txt", "a/../../outside/secret.txt", str(self.outside / "secret.txt")):
            self.assertRefused(path)
            self.assertRefused(path, writing=True)
        self.assertEqual(tools.safe_path("a/../inside.txt"), self.project / "inside.txt", "`..` that stays is fine")

    @unittest.skipUnless(os.name == "nt", "a junction is a Windows link")
    def test_a_junction_to_another_folder_is_refused_and_not_walked(self):
        make_junction(self.outside, self.project / "door")
        self.assertNoEscape("door")

    @unittest.skipUnless(os.name == "nt", "a junction is a Windows link")
    def test_a_junction_back_to_the_project_does_not_loop_a_walk(self):
        (self.project / "sub").mkdir()
        make_junction(self.project, self.project / "sub" / "loop")
        found = [f.relative_to(self.project).as_posix() for f in tools.walk_files(self.project)]
        self.assertEqual(found, ["inside.txt"], "a folder link is not walked into")
        self.assertNotIn("loop", find_tools.tool_find("inside", "."))
        self.assertEqual(tools.search_tool("inside", ".").count("inside.txt"), 1)

    @unittest.skipUnless(os.name == "nt", "a junction is a Windows link")
    def test_a_relative_path_with_a_junction_on_the_way_is_not_inside_even_to_the_same_folder(self):
        (self.project / "real").mkdir()
        (self.project / "real" / "a.txt").write_bytes(b"a")
        make_junction(self.project / "real", self.project / "door")
        self.assertIsNone(
            fs_guard.inside(self.project, "door/a.txt"), "a link is never followed by a merge or a restore"
        )
        self.assertEqual(fs_guard.inside(self.project, "real/a.txt"), self.project / "real" / "a.txt")
        for relative in ("../outside/secret.txt", str(self.outside / "secret.txt"), "C:x", ""):
            self.assertIsNone(fs_guard.inside(self.project, relative), relative)

    def test_a_folder_symlink_to_another_folder_is_refused_and_not_walked(self):
        make_symlink(self.outside, self.project / "door", directory=True)
        self.assertNoEscape("door")

    def test_a_file_symlink_to_a_file_outside_is_refused_and_not_walked(self):
        make_symlink(self.outside / "secret.txt", self.project / "secret.txt")
        self.assertRefused("secret.txt")
        self.assertRefused("secret.txt", writing=True)
        self.assertNotIn("SECRET-OUTSIDE", tools.search_tool("SECRET", "."))
        self.assertNotIn("secret.txt", find_tools.tool_find("secret", "."))

    def test_a_file_symlink_inside_the_project_still_works(self):
        make_symlink(self.project / "inside.txt", self.project / "alias.txt")
        self.assertEqual(tools.safe_path("alias.txt"), self.project / "inside.txt")

    def test_sizes_are_bounded(self):
        with self.assertRaises(_m.ToolError):
            tools.write_tool("big.txt", "x" * 400_001, {"accord": lambda *a, **k: True})
        self.assertFalse((self.project / "big.txt").exists())
        (self.project / "huge.txt").write_bytes(b"x" * 5_000_001)
        with self.assertRaises(_m.ToolError):
            tools.edit_tool("huge.txt", "x", "y", {"accord": lambda *a, **k: True})


class SpecialNames(Project):
    def test_windows_device_and_stream_names(self):
        for name in ("CON", "con", "nul.txt", "Aux.c", "COM1", "lpt9.log", "COM\u00b9", "CONIN$", "con .txt"):
            self.assertTrue(fs_guard.reserved_name(name), name)
        for name in ("a.txt:hidden", "a.txt::$DATA", "name.", "name "):
            self.assertTrue(fs_guard.reserved_name(name), "a stream or a name Windows changes: " + name)
        for name in ("console.txt", "CONFIG", "aux_data.c", "COM10", "lpt", "nul-test", "a.txt", ".env"):
            self.assertFalse(fs_guard.reserved_name(name), name)

    @unittest.skipUnless(os.name == "nt", "these names are devices on Windows only")
    def test_safe_path_refuses_windows_device_and_stream_names(self):
        for path in ("CON", "sub/nul.txt", "COM1", "lpt1.log", "inside.txt:hidden", "x/../AUX", "name."):
            self.assertRefused(path)
            self.assertRefused(path, writing=True)
        with self.assertRaises(_m.ToolError):
            tools.write_tool("NUL", "x", {"accord": lambda *a, **k: True})

    @unittest.skipIf(os.name == "nt", "on Windows these are device names")
    def test_elsewhere_the_windows_device_names_are_ordinary_files(self):
        (self.project / "aux.c").write_bytes(b"int x;\n")
        self.assertEqual(tools.safe_path("aux.c"), self.project / "aux.c")

    def test_special_file_modes(self):
        for mode in (stat.S_IFCHR, stat.S_IFBLK, stat.S_IFIFO, stat.S_IFSOCK):
            with mock.patch.object(os, "stat", return_value=os.stat_result((mode | 0o600,) + (0,) * 9)):
                self.assertTrue(fs_guard.is_special(self.project / "inside.txt"), oct(mode))
        self.assertFalse(fs_guard.is_special(self.project / "inside.txt"))
        self.assertFalse(fs_guard.is_special(self.project))
        self.assertFalse(fs_guard.is_special(self.project / "missing"))

    def test_a_device_reached_by_a_path_is_refused(self):
        with mock.patch.object(fs_guard, "is_special", side_effect=lambda p: Path(p).name == "inside.txt"):
            self.assertRefused("inside.txt")
            self.assertRefused("inside.txt", writing=True)

    @unittest.skipUnless(hasattr(os, "mkfifo"), "no named pipes on this system")
    def test_a_named_pipe_is_refused_and_not_read_by_a_search(self):
        os.mkfifo(self.project / "pipe.txt")
        self.assertRefused("pipe.txt")
        with self.assertRaises(_m.ToolError):
            tools.read_tool("pipe.txt")
        self.assertNotIn("pipe.txt", tools.search_tool("anything", "."), "reading a pipe would wait forever")
        self.assertEqual([f for f in tools.walk_files(self.project) if f.name == "pipe.txt"], [])

    @unittest.skipUnless(hasattr(socket, "AF_UNIX") and os.name != "nt", "no Unix sockets in the file system here")
    def test_a_unix_socket_is_refused(self):
        server = socket.socket(socket.AF_UNIX)
        self.addCleanup(server.close)
        try:
            server.bind(str(self.project / "sock"))
        except OSError as error:  # a path too long for a socket on some systems
            self.skipTest(str(error))
        self.assertRefused("sock")


# ----------------------------------------------------------------------------------------------------------- the trash
class DefaultDataLayout(unittest.TestCase):
    """With the default layout the data folder lies in `~/.lutin`: a turn in its own ephemeral workspace may use that
    folder and nothing above it (ADR 0028)."""

    def setUp(self):
        self.home = Path(tempfile.mkdtemp(dir=_TEMP)).resolve()
        self.data = self.home / ".lutin" / "donnees"
        self.data.mkdir(parents=True)
        (self.home / ".lutin" / "token.txt").write_bytes(b"SECRET-TOKEN\n")
        (self.data / "secret.txt").write_bytes(b"SECRET-DATA\n")
        self.project = self.home / "project"
        self.project.mkdir()
        (self.project / "a.txt").write_bytes(b"a\n")
        for patcher in (mock.patch.object(_m, "DATA", self.data), mock.patch.object(Path, "home", lambda: self.home)):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.ws = ephemeral.open_workspace(self.project, "test")
        self.work = Path(self.ws["work"]).resolve()

    def test_a_worker_uses_its_own_folder(self):
        with app_context.turn_root(self.work):
            self.assertEqual(tools.safe_path("b.txt", True), self.work / "b.txt")
            self.assertEqual(tools.safe_path("a.txt"), self.work / "a.txt")

    def test_it_reaches_nothing_above_its_folder(self):
        with app_context.turn_root(self.work):
            for path in ("../../../../token.txt", "../../../secret.txt", "../meta.json", "../.."):
                with self.assertRaises(_m.ToolError, msg=path):
                    tools.safe_path(path)

    def test_a_project_under_the_private_folders_is_still_refused(self):
        inside = self.home / ".lutin" / "project"
        inside.mkdir()
        with app_context.turn_root(inside), self.assertRaises(_m.ToolError):
            tools.safe_path("x.txt", True)

    def test_a_turn_outside_any_workspace_is_refused_in_the_data_folder(self):
        with app_context.turn_root(self.data / "elsewhere"), self.assertRaises(_m.ToolError):
            tools.safe_path("x.txt", True)


class Trash(Project):
    def setUp(self):
        super().setUp()
        trash.empty()
        self.addCleanup(trash.empty)

    def put(self, name, content=b"data\n", **kwargs):
        f = self.project / name
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(content)
        return trash.put(f, self.project, **kwargs)

    def test_deleting_moves_the_file_to_the_trash_and_restoring_puts_it_back(self):
        entry = self.put("sub/a.txt", b"hello\n", reason="test")
        self.assertFalse((self.project / "sub" / "a.txt").exists())
        listed = trash.listing()
        self.assertEqual([e["id"] for e in listed], [entry["id"]])
        self.assertEqual(listed[0]["path"], str(self.project / "sub" / "a.txt"))
        self.assertEqual((listed[0]["size"], listed[0]["reason"], listed[0]["occupied"]), (6, "test", False))
        # both sides resolved: a Windows runner gives short 8.3 names in its temporary folder
        self.assertTrue(Path(trash.item_path(entry["id"])).resolve().is_relative_to(trash.folder().resolve()))
        restored = trash.restore(entry["id"])
        self.assertEqual(restored["path"], str(self.project / "sub" / "a.txt"))
        self.assertEqual((self.project / "sub" / "a.txt").read_bytes(), b"hello\n")
        self.assertEqual(trash.listing(), [])

    def test_restore_puts_back_a_folder_removed_meanwhile(self):
        entry = self.put("deep/er/a.txt")
        (self.project / "deep" / "er").rmdir()
        (self.project / "deep").rmdir()
        trash.restore(entry["id"])
        self.assertEqual((self.project / "deep" / "er" / "a.txt").read_bytes(), b"data\n")

    def test_restore_never_overwrites(self):
        entry = self.put("a.txt", b"old\n")
        (self.project / "a.txt").write_bytes(b"new\n")
        self.assertTrue(trash.listing()[0]["occupied"])
        with self.assertRaises(trash.TrashError) as caught:
            trash.restore(entry["id"])
        self.assertEqual(caught.exception.code, "exists")
        self.assertEqual((self.project / "a.txt").read_bytes(), b"new\n")
        self.assertEqual(len(trash.listing()), 1, "still in the trash")

    @unittest.skipUnless(os.name == "nt", "a junction is a Windows link")
    def test_restore_does_not_follow_a_junction_put_on_the_way(self):
        entry = self.put("door/a.txt")
        (self.project / "door").rmdir()
        make_junction(self.outside, self.project / "door")
        with self.assertRaises(trash.TrashError) as caught:
            trash.restore(entry["id"])
        self.assertEqual(caught.exception.code, "refused")
        self.assertFalse((self.outside / "a.txt").exists())

    def test_restore_does_not_follow_a_symlink_put_on_the_way(self):
        entry = self.put("door/a.txt")
        (self.project / "door").rmdir()
        make_symlink(self.outside, self.project / "door", directory=True)
        with self.assertRaises(trash.TrashError):
            trash.restore(entry["id"])
        self.assertFalse((self.outside / "a.txt").exists())

    def test_a_tampered_record_cannot_send_a_file_outside_its_folder(self):
        entry = self.put("a.txt")
        record = trash.folder() / entry["id"] / "item.json"
        meta = json.loads(record.read_bytes())
        for relative in ("../outside/a.txt", str(self.outside / "a.txt")):
            meta["relative"] = relative
            record.write_bytes(json.dumps(meta).encode())
            with self.assertRaises(trash.TrashError):
                trash.restore(entry["id"])
        self.assertFalse((self.outside / "a.txt").exists())

    def test_restore_never_writes_into_lutin_data(self):
        entry = self.put("a.txt")
        record = trash.folder() / entry["id"] / "item.json"
        meta = json.loads(record.read_bytes())
        meta.update(root=str(_m.DATA.resolve()), relative="stolen.txt")
        record.write_bytes(json.dumps(meta).encode())
        with self.assertRaises(trash.TrashError):
            trash.restore(entry["id"])
        self.assertFalse((_m.DATA / "stolen.txt").exists())

    def test_unknown_or_malformed_ids(self):
        for ident in ("t-000000000000", "../x", "", "t-zz"):
            with self.assertRaises(trash.TrashError) as caught:
                trash.restore(ident)
            self.assertEqual(caught.exception.code, "not_found", ident)

    def test_only_a_plain_file_goes_to_the_trash(self):
        (self.project / "folder").mkdir()
        with self.assertRaises(trash.TrashError):
            trash.put(self.project / "folder", self.project)
        with self.assertRaises(trash.TrashError):
            trash.put(self.outside / "secret.txt", self.project)
        self.assertTrue((self.outside / "secret.txt").exists(), "a file outside its folder is never moved")

    def test_a_file_bigger_than_the_trash_stays_where_it_is(self):
        with mock.patch.object(trash, "max_bytes", return_value=10), self.assertRaises(trash.TrashError) as caught:
            self.put("big.txt", b"x" * 11)
        self.assertEqual(caught.exception.code, "too_large")
        self.assertTrue((self.project / "big.txt").exists())

    def test_the_trash_keeps_its_size_and_age_bounds(self):
        old = self.put("old.txt")
        meta_path = trash.folder() / old["id"] / "item.json"
        meta = json.loads(meta_path.read_bytes())
        meta["deleted"] = time.time() - (trash.max_days() + 1) * 86400
        meta_path.write_bytes(json.dumps(meta).encode())
        self.assertEqual(trash.purge(), 1)
        self.assertEqual(trash.listing(), [])
        first = self.put("1.txt", b"a" * 6)
        time.sleep(0.01)
        second = self.put("2.txt", b"b" * 6)
        with mock.patch.object(trash, "max_bytes", return_value=10):
            third = self.put("3.txt", b"c" * 6)
            self.assertEqual([e["id"] for e in trash.listing()], [third["id"]], "the oldest go first")
        self.assertNotIn(first["id"], [e["id"] for e in trash.listing()])
        self.assertNotIn(second["id"], [e["id"] for e in trash.listing()])

    def test_empty(self):
        self.put("a.txt")
        self.put("b.txt")
        self.assertEqual(trash.empty(), 2)
        self.assertEqual(trash.listing(), [])

    def test_undoing_a_created_file_puts_it_in_the_trash(self):
        f = self.project / "created.txt"
        f.write_bytes(b"made by the turn\n")
        done, why = change_review.restore_file(_TEMP, "created.txt", {"avant": False, "apres": tools.file_sha(f)})
        self.assertEqual((done, why), (True, ""))
        self.assertFalse(f.exists())
        entry = trash.listing()[0]
        self.assertEqual((entry["path"], entry["reason"]), (str(f), "undo"))
        trash.restore(entry["id"])
        self.assertEqual(f.read_bytes(), b"made by the turn\n")

    def test_merging_a_deletion_puts_the_original_file_in_the_trash(self):
        ws = ephemeral.open_workspace(self.project, "test")
        self.addCleanup(lambda: ephemeral.destroy(ws["id"]))
        (Path(ws["work"]) / "inside.txt").unlink()
        self.assertEqual(ephemeral.merge(ws["id"])["applied"], ["inside.txt"])
        self.assertFalse((self.project / "inside.txt").exists())
        entry = trash.listing()[0]
        self.assertEqual((entry["path"], entry["reason"]), (str(self.project / "inside.txt"), "merge"))
        trash.restore(entry["id"])
        self.assertEqual((self.project / "inside.txt").read_bytes(), b"inside\n")


if __name__ == "__main__":
    unittest.main()
