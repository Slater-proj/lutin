"""The files of a project's folder, for the person: browsed, searched, read, changed, renamed, deleted, opened.

One list serves the whole application: a project's page and the panel of a conversation, which starts in the folder of that
conversation. It goes through the guard of the file tools (`safe_path`): nothing outside the folder, nothing of Lutin's own data,
code or rules. A file whose name says that it holds a key is listed, never read, opened nor changed here. What is deleted goes to
the trash, and a file changed elsewhere since it was read is never written over.
"""

from __future__ import annotations

import hashlib
import os
import secrets
import shutil
import time
from pathlib import Path

from . import app_context as _context
from . import batches, derived_files, fs_guard, produced_files, storage, trash, workspaces
from .core_proxy import lazy_core as _m  # core imports this module back: see core_proxy
from .i18n import t as _t
from .tools import paths
from .tools.search import BINARY_EXTENSIONS

SHOWN_MAX, FOUND_MAX = 1000, 200  # entries of one folder; files found by their name
SEARCH_S = 5.0
TEXT_MAX = 1024 * 1024  # what is changed in the page
_NOT_TEXT = {*BINARY_EXTENSIONS, ".docx", ".xlsx", ".pptx", ".odt", ".ods", ".odp", ".doc", ".xls", ".ppt"}
_FORBIDDEN = set('<>:"/\\|?*')


class FolderFileError(ValueError):
    """What was asked cannot be done. `code`: `path_refused`, `not_found`, `exists`, `changed` or `not_text`."""

    def __init__(self, message, code="path_refused"):
        super().__init__(message)
        self.code = code


def root_of(project):
    """The folder of this project. `not_found` when Lutin does not know it."""
    entry = workspaces.by_id(_m.read_config(), project)
    if entry is None:
        raise FolderFileError(_t("Projet inconnu."), "not_found")
    if problem := workspaces.diagnostic(Path(entry["chemin"])):
        raise FolderFileError(problem)
    return Path(entry["chemin"]).resolve()


def _path(root, relative, writing=False):
    """The path of `relative` in the project, once the guard let it through."""
    try:
        with _context.turn_root(root):
            found = paths.safe_path(relative)
            if writing:
                paths.refuse_runtime_and_policy(found, found.relative_to(root).parts)
    except _m.ToolError as refused:
        raise FolderFileError(str(refused)) from None
    if any(part.lower() == ".git" for part in found.relative_to(root).parts):  # of a repository inside the project too
        raise FolderFileError(_t("Le dossier .git est protégé."))
    return found


def _file(root, relative, writing=False):
    found = _path(root, relative, writing)
    if not found.is_file():
        raise FolderFileError(_t("Ce fichier n'existe plus (déplacé ou supprimé)."), "not_found")
    if batches.holds_keys(found.name):
        raise FolderFileError(_t("Ce fichier contient peut-être une clé ou un mot de passe : il ne s'ouvre pas ici."))
    return found


def _not_answering(path):
    if produced_files.made_by(path) in _m.ACTIVE_TURNS:
        raise FolderFileError(_t("Une réponse est en cours dans cette conversation : attends la fin ou arrête-la."))


def _described(path, root):
    try:
        seen = path.stat()
    except OSError:
        return None
    return {
        "path": path.relative_to(root).as_posix(),
        "name": path.name,
        "size_bytes": seen.st_size,
        "date": seen.st_mtime,
        "text": path.suffix.lower() not in _NOT_TEXT and seen.st_size <= TEXT_MAX,
        "keys": batches.holds_keys(path.name),
    }


def _left_out(path, root):
    return fs_guard.skipped_in_walk(path, root) or fs_guard.within(path, _m.DATA)


def listing(project, relative="", query=""):
    """The folder `relative` of the project: `{path, folders: [{name, path}], files, truncated}`, by name. `query`: the files under
    it whose name holds these words instead."""
    root = root_of(project)
    folder = _path(root, relative or ".")
    if not folder.is_dir():
        raise FolderFileError(_t("Ce dossier n'existe plus."), "not_found")
    words = str(query or "").casefold().split()
    with _context.turn_root(root):
        folders, files, truncated = _found(folder, root, words) if words else _content(folder, root)
    return {
        "path": "" if folder == root else folder.relative_to(root).as_posix(),
        "folders": folders,
        "files": files,
        "truncated": truncated,
    }


def written_by(project, conversation):
    """What `listing` gives, for the files of the project a conversation wrote outside its own folder: a page at the root, a
    script beside the others."""
    root = root_of(project)
    conv = _m.conv_read(conversation)
    own = produced_files.folder_of_conversation(conv["id"], conv.get("titre", ""), root=root)
    found = [Path(entry["folder"]) / entry["path"] for entry in derived_files.listing(conversation)]
    found += [
        Path(entry["chemin"]) for entry in produced_files.entries()["liste"] if entry["conversation"] == conversation
    ]
    seen = {}
    for path in found:
        path = path.resolve()
        if (
            fs_guard.within(path, root)
            and not fs_guard.within(path, own)
            and path.is_file()
            and not _left_out(path, root)
        ):
            seen[path] = _described(path, root)
    files = sorted(filter(None, seen.values()), key=lambda entry: -entry["date"])
    return {"path": "", "folders": [], "files": files[:FOUND_MAX], "truncated": len(files) > FOUND_MAX}


def _content(folder, root):
    folders, files, truncated = [], [], False
    try:
        inside = sorted(os.scandir(folder), key=lambda entry: entry.name.casefold())
    except OSError as error:
        raise FolderFileError(_t("Ce dossier ne se lit pas : {}").format(error.strerror or error)) from None
    for entry in inside:
        path = Path(entry.path)
        if _left_out(path, root):
            continue
        if len(folders) + len(files) >= SHOWN_MAX:
            truncated = True
            break
        if entry.is_dir():
            if not _m.path_ignored(path):
                folders.append({"name": entry.name, "path": path.relative_to(root).as_posix()})
        elif described := _described(path, root):
            files.append(described)
    return folders, files, truncated


def _found(folder, root, words):
    files, until = [], time.monotonic() + SEARCH_S
    for here, folders, names in os.walk(folder):
        folders[:] = sorted(
            name
            for name in folders
            if not _m.path_ignored(Path(here) / name) and not _left_out(Path(here) / name, root)
        )
        for name in sorted(names):
            path = Path(here) / name
            if not all(word in name.casefold() for word in words) or _left_out(path, root):
                continue
            if described := _described(path, root):
                files.append(described)
        if len(files) >= FOUND_MAX or time.monotonic() > until:
            return [], files[:FOUND_MAX], True
    return [], files, False


def _stamp(data):
    return hashlib.sha256(data).hexdigest()[:32]


def text_of(project, relative):
    """`{path, text, stamp}` of a text file. `stamp` says which version was read: `write` wants it back."""
    root = root_of(project)
    found = _file(root, relative)
    if found.stat().st_size > TEXT_MAX:
        raise FolderFileError(
            _t("Ce fichier est trop gros pour être modifié ici : ouvre-le avec son application."), "not_text"
        )
    data = found.read_bytes()
    try:
        if b"\0" in data:
            raise ValueError
        text = data.decode("utf-8")
    except ValueError:
        raise FolderFileError(_t("Ce n'est pas un fichier texte : il ne se modifie pas ici."), "not_text") from None
    return {"path": found.relative_to(root).as_posix(), "text": text, "stamp": _stamp(data)}


def write(project, relative, text, stamp):
    """The new content of a text file, as `text_of` gives it. `changed` when the file is no longer the one that was read."""
    root = root_of(project)
    before = text_of(project, relative)
    if before["stamp"] != stamp:
        raise FolderFileError(_t("Ce fichier a changé depuis que tu l'as ouvert : rien n'a été écrit."), "changed")
    found = _file(root, relative, writing=True)
    # the field of a page gives « \n » only: a file of Windows keeps its own line ends
    text = text.replace("\r\n", "\n")
    if "\r\n" in before["text"]:
        text = text.replace("\n", "\r\n")
    data = text.encode("utf-8", "replace")  # half of a character, as a page can send one
    if len(data) > TEXT_MAX:
        raise FolderFileError(_t("Ce fichier est trop gros pour être modifié ici : ouvre-le avec son application."))
    beside = found.with_name(found.name + "." + secrets.token_hex(3) + ".tmp")
    try:
        beside.write_bytes(data)
        shutil.copymode(found, beside)
        storage.replace_file(beside, found)
    except OSError as error:
        beside.unlink(missing_ok=True)
        raise FolderFileError(
            _t("Le fichier n'a pas pu être enregistré : {}").format(error.strerror or error)
        ) from None
    return {"path": before["path"], "text": text, "stamp": _stamp(data)}


def rename(project, relative, name):
    """Another name in the same folder. What the conversations say of the file follows. `exists` when the name is taken."""
    root = root_of(project)
    found = _file(root, relative, writing=True)
    name = str(name or "").strip()
    if (
        not name
        or name in (".", "..")
        or len(name) > 200
        or name[-1] in ". "
        or any(letter in _FORBIDDEN or ord(letter) < 32 for letter in name)
        or fs_guard.reserved_name(name)
    ):
        raise FolderFileError(_t("Ce nom de fichier n'est pas possible : évite les caractères < > : \" / \\ | ? *."))
    if name == found.name:
        return _described(found, root)
    target = _path(root, (found.parent / name).relative_to(root).as_posix(), writing=True)
    same = target.exists() and target.samefile(found)  # another case, on a disk that makes no difference
    if target.exists() and not same:
        raise FolderFileError(_t("« {} » existe déjà dans ce dossier.").format(name), "exists")
    _not_answering(found)
    try:
        found.rename(found.parent / name)
    except OSError as error:
        raise FolderFileError(_t("Le fichier n'a pas pu être renommé : {}").format(error.strerror or error)) from None
    produced_files.follow_file(found, found.parent / name)
    return _described(found.parent / name, root)


def delete(project, relative):
    """To the trash: its entry (`trash.describe`), to put it back."""
    root = root_of(project)
    found = _file(root, relative, writing=True)
    _not_answering(found)
    try:
        return trash.put(found, root, reason=_t("supprimé par toi dans la liste des fichiers"))
    except trash.TrashError as refused:
        raise FolderFileError(str(refused)) from None
    except OSError as error:
        raise FolderFileError(_t("Le fichier n'a pas pu être supprimé : {}").format(error.strerror or error)) from None


def restore(project, ident):
    """Puts back a file of this project from the trash, never one of another folder."""
    root = root_of(project)
    if not any(kept["id"] == ident and Path(kept["root"]) == root for kept in trash.listing()):
        raise FolderFileError(_t("Élément inconnu dans la corbeille."), "not_found")
    try:
        return trash.restore(ident)
    except trash.TrashError as refused:
        raise FolderFileError(str(refused), "exists" if refused.code == "exists" else "path_refused") from None


def open_here(project, relative, reveal=False):
    """Opens the file with the application of this machine, or its folder (`reveal`, or a folder). « file » or « folder »."""
    root = root_of(project)
    found = _path(root, relative or ".")
    if not found.is_dir():
        found = _file(root, relative)
        if reveal or found.suffix.lower() not in produced_files.OPENABLE:
            found = found.parent
    produced_files.launch(found)
    return "folder" if found.is_dir() else "file"


def to_show(project, relative):
    """The file itself, for the browser."""
    return _file(root_of(project), relative)
