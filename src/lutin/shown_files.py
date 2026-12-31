"""A file of a conversation, shown in the browser: the page a model wrote, a picture, a PDF, a text.

« Open » asks the system of the machine Lutin runs on. In a container, on a server, or from a phone there is nobody in front
of that machine: the file is shown in the browser that asks. `GET /open/{conversation}?path=` (a session) finds the file in the
folder of the conversation, as a link of an answer does, and leads to `/shown/{key}/…`. The key stands for that folder for a
few hours: a page without an origin sends no cookie, so the files it loads could not be asked for otherwise.

What a model wrote is never trusted. The page runs without an origin (`sandbox`): no cookie, no token, no storage of Lutin. It
loads the files beside it and the usual public libraries, and sends nothing anywhere else. Only what a page is made of is
given, never a hidden file, a key or a program.
"""

from __future__ import annotations

import mimetypes
import re
import secrets
import threading
import time
from pathlib import Path
from urllib.parse import quote, unquote

from . import app_context as _context
from . import batches, offline, page_player, produced_files
from .core_proxy import lazy_core as _m  # core imports this module back: see core_proxy
from .i18n import t as _t

KEPT_S, KEPT_MAX = 12 * 3600, 60
_LOCK = threading.Lock()
_FOLDERS: dict[str, tuple[Path, str, float]] = {}  # key -> (folder, the only file it gives or "", until)
_context.register(__name__, _FOLDERS)

PAGES = {".html", ".htm", ".xhtml", ".svg"}
TEXTS = {
    ".txt", ".md", ".csv", ".log", ".json", ".xml", ".yml", ".yaml", ".toml", ".py", ".ts", ".java", ".c", ".h", ".cpp",
    ".cs", ".go", ".rs", ".rb", ".php", ".sh", ".ps1", ".bat", ".sql", ".svelte", ".vue",
}  # fmt: skip
TYPES = {
    ".html": "text/html; charset=utf-8",
    ".htm": "text/html; charset=utf-8",
    ".xhtml": "application/xhtml+xml; charset=utf-8",
    ".svg": "image/svg+xml",
    ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".mjs": "text/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".wasm": "application/wasm",
    ".pdf": "application/pdf",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".webp": "image/webp",
    ".avif": "image/avif",
    ".ico": "image/x-icon",
    ".bmp": "image/bmp",
    ".woff": "font/woff",
    ".woff2": "font/woff2",
    ".ttf": "font/ttf",
    ".otf": "font/otf",
    ".mp3": "audio/mpeg",
    ".wav": "audio/wav",
    ".ogg": "audio/ogg",
    ".m4a": "audio/mp4",
    ".flac": "audio/flac",
    ".mp4": "video/mp4",
    ".webm": "video/webm",
    ".glb": "model/gltf-binary",
    ".gltf": "model/gltf+json",
    ".obj": "text/plain; charset=utf-8",
}
# A document without an origin has no storage: a game that keeps its best score would stop on its first line.
STORAGE = (
    "<script>(function(){function s(){var k=new Map();return{getItem:function(n){return k.has(String(n))?k.get(String(n)):null},"
    "setItem:function(n,v){k.set(String(n),String(v))},removeItem:function(n){k.delete(String(n))},clear:function(){k.clear()},"
    "key:function(i){return Array.from(k.keys())[i]||null},get length(){return k.size}}}"
    '["localStorage","sessionStorage"].forEach(function(n){try{window[n].length}catch(e){Object.defineProperty(window,n,{value:s()})}})'
    "})()</script>"
)
_DOCTYPE = re.compile(rb"^(?:\xef\xbb\xbf)?\s*(?:<!--.*?-->\s*)*<!doctype[^>]*>", re.IGNORECASE | re.DOTALL)
_HOST = re.compile(r"[A-Za-z0-9.-]+(?::\d{1,5})?")
SHUT = "default-src 'none'; style-src 'unsafe-inline'; img-src data:; sandbox"


def _key(folder, only):
    """The key of this folder, the same one while it lasts."""
    now = time.monotonic()
    with _LOCK:
        for key in [key for key, (_, _, until) in _FOLDERS.items() if until < now]:
            del _FOLDERS[key]
        key = next(
            (key for key, known in _FOLDERS.items() if known[:2] == (folder, only)), None
        ) or secrets.token_urlsafe(24)
        _FOLDERS.pop(key, None)
        _FOLDERS[key] = (folder, only, now + KEPT_S)
        while len(_FOLDERS) > KEPT_MAX:
            del _FOLDERS[next(iter(_FOLDERS))]
    return key


def follow(before, after):
    """The folder `before` is now `after`: a page already open in a browser keeps its address."""
    with _LOCK:
        for key, (folder, only, until) in _FOLDERS.items():
            if folder == before or before in folder.parents:
                _FOLDERS[key] = (after / folder.relative_to(before), only, until)


def address(conversation, path="", file_id=""):
    """Where the browser finds this file. ValueError when the conversation, or the project (`@id`), does not have it."""
    if conversation.startswith("@"):  # a file of a project's folder, from its list
        from . import folder_files

        found = folder_files.to_show(conversation[1:], path)
    elif file_id:
        found = produced_files.check(produced_files.find(conversation, file_id)[2])
    else:
        found = produced_files.named_in(conversation, path)
    if batches.holds_keys(found.name):
        raise ValueError(_t("Ce fichier contient peut-être une clé ou un mot de passe : il ne s'ouvre pas ici."))
    return f"/shown/{_key(found.parent, _only(found))}/{quote(found.name)}"


def _only(found):
    """The name of the file when it is alone to be given: it is not part of a page, or things of Lutin lie beside it. A page of
    a project gets the files of its own folder."""
    if found.suffix.lower() not in TYPES and found.suffix.lower() not in TEXTS:
        return found.name
    data, folder = _m.DATA.resolve(), found.parent
    return found.name if folder in (data, *data.parents) or data in folder.parents else ""


def policy(key, host):
    """What a page may load: the files of its own folder and, unless Lutin is offline, the public libraries."""
    own = f"{host}/shown/{key}/" if _HOST.fullmatch(host or "") else "'self'"
    away = "" if offline.is_active() else "".join(f" https://{library}" for library in page_player.LIBRARIES)
    return (
        f"default-src 'none'; script-src 'unsafe-inline' 'unsafe-eval' blob: {own}{away}; style-src 'unsafe-inline' {own}{away}; "
        f"font-src data: {own}{away}; img-src data: blob: {own}; media-src data: blob: {own}; connect-src data: blob: {own}; "
        f"worker-src blob: {own}; base-uri 'none'; form-action 'none'; frame-ancestors 'none'; "
        "sandbox allow-scripts allow-modals allow-pointer-lock allow-downloads"
    )


def read(asked, host=""):
    """(bytes, content type, headers) of `/shown/{key}/{path}`. ValueError when there is nothing to show."""
    key, _, rest = asked.partition("/")
    with _LOCK:
        folder, only, until = _FOLDERS.get(key, (None, "", 0))
    gone = _t("Ce lien n'est plus valable : ouvre de nouveau le fichier depuis la conversation.")
    if folder is None or until < time.monotonic():
        raise ValueError(gone)
    parts = [part for part in unquote(rest).replace("\\", "/").split("/") if part]
    if not parts or any(part.startswith(".") or ":" in part or "\0" in part for part in parts):
        raise ValueError(_t("Fichier introuvable."))
    found = produced_files.check({"chemin": str(folder.joinpath(*parts))})
    if folder not in found.parents or (only and parts != [only]) or batches.holds_keys(found.name):
        raise ValueError(_t("Fichier introuvable."))
    suffix = found.suffix.lower()
    if found.stat().st_size > produced_files.MAX_SIZE:
        raise ValueError(_t("Ce fichier est trop gros pour être montré ici."))
    data = found.read_bytes()
    headers = {"Access-Control-Allow-Origin": "*", "Content-Security-Policy": SHUT, "Referrer-Policy": "no-referrer"}
    kind = TYPES.get(suffix)
    if suffix in PAGES:
        headers["Content-Security-Policy"] = policy(key, host)
        if suffix in (".html", ".htm"):
            start = _DOCTYPE.match(data)
            at = start.end() if start else 0
            data = data[:at] + STORAGE.encode("ascii") + data[at:]
    elif suffix == ".pdf":
        # the reader of the browser does not open in a sandbox, and a PDF runs nothing here
        del headers["Content-Security-Policy"]
    elif kind is None and suffix in TEXTS:
        kind = "text/plain; charset=utf-8"
    elif kind is None and not only:
        raise ValueError(_t("Fichier introuvable."))
    elif kind is None:
        kind = mimetypes.guess_type(found.name)[0] or "application/octet-stream"
        headers["Content-Disposition"] = "attachment; filename*=UTF-8''" + quote(found.name)
    return data, kind, headers
