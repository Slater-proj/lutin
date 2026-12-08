"""Lutin's trash (V2 SECURITY-004): a file Lutin's own tools delete is moved here, never deleted for good.

Undoing a turn that created a file, merging a deletion from an ephemeral workspace, restoring a snapshot: each moves the
file to `<data>/trash/<id>/file`, with `item.json` beside it (the folder it was in, its path relative to that folder,
its size, when, why). The trash is listed, an item restored to its place (never over a file that is there now, never
through a link or a junction, never into Lutin's data), or the whole trash emptied. It keeps at most `max_bytes()` bytes and
`max_days()` days (settings `corbeille_go` and `corbeille_jours`): past them the oldest items go first; a file bigger than the whole trash is not deleted at all.
"""

import json
import os
import secrets
import shutil
import time
from pathlib import Path

from . import fs_guard
from .core_proxy import lazy_core as _m  # core imports this module back: see core_proxy
from .i18n import t as _t

_RECORD = "item.json"
_FILE = "file"


class TrashError(ValueError):
    """A refusal said to the person (translated); `code` is `not_found`, `exists`, `too_large` or `refused`."""

    def __init__(self, message, code="refused"):
        super().__init__(message)
        self.code = code


def max_bytes():
    """The most bytes the trash keeps (setting `corbeille_go`, in GB: 1 by default)."""
    return int(float(_m.settings().get("corbeille_go", 1.0)) * 1_000_000_000)


def max_days():
    """The most days an item stays (setting `corbeille_jours`: 30 by default)."""
    return int(_m.settings().get("corbeille_jours", 30))


def folder():
    return _m.DATA / "trash"


def _item_folder(ident):
    ident = str(ident or "")
    if not (ident.startswith("t-") and len(ident) == 14 and all(c in "0123456789abcdef" for c in ident[2:])):
        raise TrashError(_t("Élément inconnu dans la corbeille."), "not_found")
    path = folder() / ident
    if not (path / _RECORD).is_file():
        raise TrashError(_t("Élément inconnu dans la corbeille."), "not_found")
    return path


def item_path(ident):
    """Where the deleted file is kept."""
    return _item_folder(ident) / _FILE


def _read(path):
    try:
        meta = json.loads((path / _RECORD).read_bytes().decode("utf-8"))
    except (OSError, ValueError):
        return None
    return meta if isinstance(meta, dict) else None


def _in_data(path):
    """True for Lutin's data folder or a path in it (a project may hold the data folder: that is allowed)."""
    return fs_guard.within(path, _m.DATA)


def put(path, root, reason="", conversation=""):
    """Move the file `path` (inside the folder `root`) to the trash: its entry. Only a plain file inside `root` that
    fits in the trash; anything else is refused and left where it is."""
    path, root = Path(path), Path(root).resolve()
    if fs_guard.is_link(path) or not path.is_file() or fs_guard.is_special(path):
        raise TrashError(_t("Seul un fichier ordinaire va à la corbeille : « {} ».").format(path.name))
    if not fs_guard.within(path, root) or path.resolve() == root:
        raise TrashError(_t("Ce fichier n'est pas dans son dossier : il reste où il est."))
    path = path.resolve()
    size = path.stat().st_size
    limit = max_bytes()
    if size > limit:
        raise TrashError(
            _t("« {} » ({} Mo) est plus gros que la corbeille ({} Mo) : il n'est pas supprimé.").format(
                path.name, round(size / 1024**2, 1), limit // 1024**2
            ),
            "too_large",
        )
    ident = "t-" + secrets.token_hex(6)
    target = folder() / ident
    target.mkdir(parents=True)
    meta = {
        "id": ident,
        "root": str(root),
        "relative": path.relative_to(root).as_posix(),
        "size": size,
        "deleted": time.time(),
        "reason": str(reason or ""),
        "conversation": str(conversation or ""),
    }
    try:
        (target / _RECORD).write_bytes(json.dumps(meta, ensure_ascii=False, indent=1).encode("utf-8"))
        shutil.move(str(path), str(target / _FILE))  # a copy then a removal when the data is on another disk
    except OSError:
        if not (target / _FILE).exists():
            shutil.rmtree(target, ignore_errors=True)
        raise
    purge(keep=ident)
    return describe(meta)


def describe(meta):
    """An item as the API gives it: {id, path, root, relative, size, deleted, reason, conversation, occupied}."""
    path = Path(meta.get("root", "")) / str(meta.get("relative", ""))
    return {
        "id": meta.get("id", ""),
        "path": str(path),
        "root": meta.get("root", ""),
        "relative": meta.get("relative", ""),
        "size": int(meta.get("size") or 0),
        "deleted": float(meta.get("deleted") or 0),
        "reason": meta.get("reason", ""),
        "conversation": meta.get("conversation", ""),
        "occupied": os.path.lexists(path),
    }


def _entries():
    try:
        folders = [d for d in folder().iterdir() if d.is_dir() and not fs_guard.is_link(d)]
    except OSError:
        return []
    entries = []
    for d in folders:
        meta = _read(d)
        if meta is not None and meta.get("id") == d.name:
            entries.append(meta)
    return entries


def listing():
    """The items, the most recent first."""
    return [describe(meta) for meta in sorted(_entries(), key=lambda m: -float(m.get("deleted") or 0))]


def restore(ident):
    """Put an item back where it was: its entry. Refused when a file is there now, when the way to it leaves its
    folder (a link or a junction put there since), or when it would land in Lutin's data."""
    base = _item_folder(ident)
    meta = _read(base)
    if meta is None or not (base / _FILE).is_file():
        raise TrashError(_t("Élément inconnu dans la corbeille."), "not_found")
    root = Path(str(meta.get("root") or ""))
    if not root.is_absolute() or not root.is_dir() or fs_guard.is_link(root):
        raise TrashError(_t("Le dossier d'origine n'existe plus ou n'est pas permis : rien n'est remis."))
    target = fs_guard.inside(root, str(meta.get("relative") or ""))
    if target is None or _in_data(target):
        raise TrashError(_t("Le chemin d'origine sort de son dossier : rien n'est remis."))
    if os.path.lexists(target):
        raise TrashError(_t("Un fichier est déjà à cet endroit : déplace-le d'abord."), "exists")
    target.parent.mkdir(parents=True, exist_ok=True)
    if fs_guard.inside(root, target.relative_to(root.resolve()).as_posix()) != target:
        raise TrashError(_t("Le chemin d'origine sort de son dossier : rien n'est remis."))
    shutil.move(str(base / _FILE), str(target))
    shutil.rmtree(base, ignore_errors=True)
    return dict(describe(meta), occupied=True)


def empty():
    """Remove every item for good: how many."""
    removed = 0
    for meta in _entries():
        shutil.rmtree(folder() / meta["id"], ignore_errors=True)
        removed += 1
    return removed


def purge(keep=""):
    """Keep the trash in its bounds: items older than `max_days()` go, then the oldest until it holds `max_bytes()` at most
    (never `keep`, the item just put). How many went."""
    entries = sorted(_entries(), key=lambda m: float(m.get("deleted") or 0))
    cutoff = time.time() - max_days() * 86400
    limit = max_bytes()
    removed, total = 0, sum(int(m.get("size") or 0) for m in entries)
    for meta in entries:
        too_old = float(meta.get("deleted") or 0) < cutoff
        if meta["id"] == keep or not (too_old or total > limit):
            continue
        shutil.rmtree(folder() / meta["id"], ignore_errors=True)
        total -= int(meta.get("size") or 0)
        removed += 1
    return removed
