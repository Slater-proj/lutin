"""/api/v1/projects/{id}/folder: the files of a project's folder, for the person (lutin.folder_files).

Reading is `session`; writing, renaming, deleting and opening on the machine are `configurator`, as every change of the disk.
"""

from __future__ import annotations

import mimetypes
import urllib.parse

from .. import folder_files as _files
from .. import produced_files
from ..i18n import t as _t
from .routing import ApiError, Binary, CONFIGURATOR, READ, SESSION, route

_STATUS = {"not_found": 404, "exists": 409, "changed": 409}


def _do(function, *args):
    try:
        return function(*args)
    except _files.FolderFileError as refused:
        raise ApiError(_STATUS.get(refused.code, 400), refused.code, str(refused)) from None


def _body(request, **wanted):
    """The fields of the body, each of its type and present (a `bool` may be left out)."""
    body = request.body
    known = set(body) <= set(wanted)
    if not known or not all(
        isinstance(body.get(name, False if kind is bool else None), kind) for name, kind in wanted.items()
    ):
        raise ApiError(400, "invalid_request", _t("Champs acceptés : {}.").format(", ".join(wanted)))
    return [body.get(name, False) for name in wanted]


@route("GET", "/projects/{id}/folder", SESSION)
def folder_listing(request):
    """What `?path=` (the project's folder by default) holds: `{path, folders: [{name, path}], files: [{path, name, size_bytes,
    date, text, keys}], truncated, can_open, full_path}`, or with `?q=words` the files under it whose name holds them. `text`: it
    can be changed here; `keys`: it may hold a key, and is neither shown nor changed. The technical folders are left out."""
    project = request.params["id"]
    seen = _do(_files.listing, project, request.query.get("path", ""), request.query.get("q", ""))
    root = _do(_files.root_of, project)
    return {**seen, "full_path": str(root / seen["path"]), "can_open": produced_files.opening_possible()}


@route("GET", "/projects/{id}/folder/text", SESSION)
def folder_text(request):
    """`{path, text, stamp}` of the text file `?path=`. 400 `not_text` for another kind of file or one that is too big."""
    return _do(_files.text_of, request.params["id"], request.query.get("path", ""))


@route("PUT", "/projects/{id}/folder/text", CONFIGURATOR)
def write_folder_text(request):
    """`{path, text, stamp}`: the new content of a text file. 409 `changed` when it is no longer the version `stamp` names."""
    return _do(_files.write, request.params["id"], *_body(request, path=str, text=str, stamp=str))


@route("POST", "/projects/{id}/folder/rename", CONFIGURATOR)
def rename_folder_file(request):
    """`{path, name}`: another name in the same folder; the conversation that made the file follows. The file. 409 `exists`."""
    return _do(_files.rename, request.params["id"], *_body(request, path=str, name=str))


@route("POST", "/projects/{id}/folder/delete", CONFIGURATOR)
def delete_folder_file(request):
    """`{path}`: to the trash. Its entry there: `POST /trash/{id}/restore` puts it back."""
    return _do(_files.delete, request.params["id"], *_body(request, path=str))


@route("POST", "/projects/{id}/folder/open", CONFIGURATOR)
def open_folder_file(request):
    """`{path, reveal}`: opens the file with the application of this machine, or its folder (`reveal`, or when no application is
    known for it). `{opened: "file"|"folder"}`. 409 `cannot_open` on a machine without a screen."""
    path, reveal = _body(request, path=str, reveal=bool)
    if not produced_files.opening_possible():
        raise ApiError(
            409, "cannot_open", _t("Ce système ne peut pas ouvrir de fichier (pas d'écran) : télécharge-le plutôt.")
        )
    try:
        return {"opened": _do(_files.open_here, request.params["id"], path, reveal)}
    except ValueError as refused:
        raise ApiError(409, "cannot_open", str(refused)) from None


@route("GET", "/projects/{id}/folder/download", READ)
def download_folder_file(request):
    """The file `?path=`, always as a download."""
    found = _do(_files.to_show, request.params["id"], request.query.get("path", ""))
    if found.stat().st_size > produced_files.MAX_SIZE:
        raise ApiError(400, "too_large", _t("Ce fichier est trop gros pour être montré ici."))
    return Binary(
        found.read_bytes(),
        mimetypes.guess_type(found.name)[0] or "application/octet-stream",
        {
            "Content-Disposition": "attachment; filename*=UTF-8''" + urllib.parse.quote(found.name),
            "Content-Security-Policy": "default-src 'none'; sandbox",
            "X-Content-Type-Options": "nosniff",
        },
    )
