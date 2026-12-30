"""Snapshots of a working folder (V2 EXECUTION-007, ADR 0026 point 6): taken before a risky step, compared, restored.

A snapshot keeps every regular file of a folder (a project or an ephemeral workspace) in `<data>/snapshots/<id>/`:
`snapshot.json` (the folder, when, why, and for each relative path its SHA-256 and size) and `blobs/<sha256>`, one copy
per content. The folders an ephemeral copy leaves out (`ephemeral.SKIPPED`: .git, dependencies, caches, builds), links,
Windows junctions and special files are neither kept nor touched. A snapshot holds MAX_FILES files and `max_bytes()` bytes
at most (a bigger folder is refused, nothing is kept); past `max_per_folder()` snapshots of a folder or `max_total()` bytes in
all, the oldest go first. Lutin's data folder (or a folder holding it) is never a snapshot.

A partial snapshot keeps chosen files only, and notes which of them did not exist: merging an ephemeral workspace takes
one of the files it is about to write (`reason` merge), so the merge can be undone. The turn backups (ADR 0030) stay the
per-turn undo; a snapshot is the whole folder at a moment.

Restoring writes back each changed or deleted file, byte for byte, and removes the files added since (a full snapshot:
any file not in it; a partial one: the files noted absent). What a restore replaces or removes goes to Lutin's trash
first, so a restore is itself undoable. Every write goes through `fs_guard.inside`: a path that leaves the folder, or
meets a link or a junction on the way (one put there since the snapshot), is refused and listed, never followed.
"""

import json
import os
import secrets
import shutil
import time
from pathlib import Path

from . import fs_guard, trash
from .config import replace_retrying
from .core_proxy import lazy_core as _m  # core imports this module back: see core_proxy
from .ephemeral import SKIPPED
from .ephemeral import _fingerprint as fingerprint  # the same SHA-256 of a file as the ephemeral workspaces
from .i18n import t as _t

MAX_FILES = 20_000
_RECORD = "snapshot.json"
UNFINISHED_AGE = 86400  # seconds: a snapshot still being taken is never that old


class SnapshotError(ValueError):
    """A refusal said to the person (translated); `code` is `not_found`, `too_large` or `refused`."""

    def __init__(self, message, code="refused"):
        super().__init__(message)
        self.code = code


def max_bytes():
    """The most bytes one snapshot holds (setting `instantane_max_go`, in GB: 1 by default)."""
    return int(float(_m.settings().get("instantane_max_go", 1.0)) * 1_000_000_000)


def max_per_folder():
    """The most snapshots kept of one folder (setting `instantanes_par_dossier`: 20 by default)."""
    return int(_m.settings().get("instantanes_par_dossier", 20))


def max_total():
    """The most bytes all the snapshots hold (setting `instantanes_total_go`, in GB: 5 by default)."""
    return int(float(_m.settings().get("instantanes_total_go", 5.0)) * 1_000_000_000)


def folder():
    return _m.DATA / "snapshots"


def _base(ident):
    ident = str(ident or "")
    if not (ident.startswith("s-") and len(ident) == 14 and all(c in "0123456789abcdef" for c in ident[2:])):
        raise SnapshotError(_t("Instantané inconnu."), "not_found")
    if not (folder() / ident / _RECORD).is_file():
        raise SnapshotError(_t("Instantané inconnu."), "not_found")
    return folder() / ident


def read(ident):
    base = _base(ident)
    try:
        meta = json.loads((base / _RECORD).read_bytes().decode("utf-8"))
    except (OSError, ValueError):
        raise SnapshotError(_t("Instantané inconnu."), "not_found") from None
    if not isinstance(meta, dict) or not isinstance(meta.get("files"), dict):
        raise SnapshotError(_t("Instantané inconnu."), "not_found")
    return meta


def describe(meta):
    """{id, folder, label, reason, taken, partial, files, bytes}."""
    kept = [entry for entry in meta.get("files", {}).values() if isinstance(entry, dict) and not entry.get("absent")]
    return {
        "id": meta.get("id", ""),
        "folder": meta.get("folder", ""),
        "label": meta.get("label", ""),
        "reason": meta.get("reason", ""),
        "taken": float(meta.get("taken") or 0),
        "partial": bool(meta.get("partial")),
        "files": len(kept),
        "bytes": sum(int(entry.get("size") or 0) for entry in kept),
    }


def _check_folder(path):
    root = Path(path).resolve()
    if not root.is_dir() or fs_guard.is_link(path):
        raise SnapshotError(_t("Ce dossier n'existe pas."))
    from . import ephemeral

    # Lutin's data is never a snapshot, but the work folder of an ephemeral workspace, which lies in it, is
    inside_data = fs_guard.within(root, _m.DATA) and ephemeral.original_of(root) is None
    if inside_data or fs_guard.within(_m.DATA, root):
        raise SnapshotError(_t("Le dossier des données de Lutin n'est jamais pris en instantané."))
    return root


def _walk(root):
    """{relative posix path: path} of the regular files under `root`: skipped folders, links, junctions and special
    files left out. Bounded: SnapshotError `too_large` past MAX_FILES files or `max_bytes()` bytes."""
    out, total, limit = {}, 0, max_bytes()
    for current, dirs, names in os.walk(root, followlinks=False):
        dirs[:] = [d for d in dirs if d not in SKIPPED and not fs_guard.is_link(Path(current, d))]
        for name in names:
            path = Path(current, name)
            if name == ".git" or fs_guard.is_link(path) or not path.is_file() or fs_guard.is_special(path):
                continue
            total += path.stat().st_size
            if len(out) >= MAX_FILES or total > limit:
                raise SnapshotError(
                    _t("Ce dossier est trop gros pour un instantané ({} fichiers, {} Mo au plus).").format(
                        MAX_FILES, limit // 1_000_000
                    ),
                    "too_large",
                )
            out[path.relative_to(root).as_posix()] = path
    return out


def take(path, label="", reason="manual", only=None):
    """Take a snapshot of the folder `path`: its description. `only`: relative paths, for a partial snapshot (a path
    that does not exist is noted absent, so a restore removes it)."""
    root = _check_folder(path)
    if only is None:
        found = _walk(root)
    else:
        found = {}
        for relative in sorted(set(only)):
            target = fs_guard.inside(root, relative)
            if target is not None:
                found[target.relative_to(root).as_posix()] = target
        if sum(p.stat().st_size for p in found.values() if p.is_file()) > max_bytes() or len(found) > MAX_FILES:
            raise SnapshotError(_t("Ces fichiers sont trop gros pour un instantané."), "too_large")
    ident = "s-" + secrets.token_hex(6)
    base = folder() / ident
    blobs = base / "blobs"
    blobs.mkdir(parents=True)
    files = {}
    try:
        for relative, path in sorted(found.items()):
            if not path.is_file() or fs_guard.is_link(path):
                files[relative] = {"absent": True}
                continue
            # copied first, then fingerprinted: the copy is what the snapshot holds, even if the file changes meanwhile
            temporary = base / "copying"
            shutil.copyfile(path, temporary)
            digest = fingerprint(temporary)
            if (blobs / digest).exists():
                temporary.unlink()
            else:
                replace_retrying(temporary, blobs / digest)
            files[relative] = {"sha": digest, "size": (blobs / digest).stat().st_size}
        meta = {
            "id": ident,
            "folder": str(root),
            "label": str(label or "")[:200],
            "reason": str(reason or ""),
            "taken": time.time(),
            "partial": only is not None,
            "files": files,
        }
        (base / _RECORD).write_bytes(json.dumps(meta, ensure_ascii=False, indent=1).encode("utf-8"))
    except BaseException:
        shutil.rmtree(base, ignore_errors=True)
        raise
    purge(keep=ident)
    return describe(meta)


def _all():
    try:
        bases = [d for d in folder().iterdir() if d.is_dir() and not fs_guard.is_link(d)]
    except OSError:
        return []
    out = []
    for base in bases:
        try:
            out.append(read(base.name))
        except SnapshotError:
            continue
    return out


def listing(path=None):
    """The snapshots, the most recent first; of the folder `path` only when given."""
    wanted = str(Path(path).resolve()) if path is not None else None
    metas = [m for m in _all() if wanted is None or m.get("folder") == wanted]
    return [describe(m) for m in sorted(metas, key=lambda m: -float(m.get("taken") or 0))]


def changes(ident):
    """What changed in the folder since the snapshot: {id, added, changed, deleted} (relative paths)."""
    meta = read(ident)
    root = Path(meta["folder"])
    if not root.is_dir():
        raise SnapshotError(_t("Le dossier de cet instantané n'existe plus."))
    now = _walk(root)
    added, changed, deleted = [], [], []
    for relative, entry in meta["files"].items():
        present = relative in now
        if entry.get("absent"):
            if present:
                added.append(relative)
        elif not present:
            deleted.append(relative)
        elif fingerprint(now[relative]) != entry.get("sha"):
            changed.append(relative)
    if not meta.get("partial"):
        added += [relative for relative in now if relative not in meta["files"]]
    return {"id": meta["id"], "added": sorted(added), "changed": sorted(changed), "deleted": sorted(deleted)}


def restore(ident, files=None):
    """Put the folder back as the snapshot has it (or only the chosen `files`): {restored, removed, refused}. What is
    replaced or removed goes to the trash first; a path that leaves the folder is refused, never followed."""
    meta = read(ident)
    root = Path(meta["folder"])
    if not root.is_dir() or fs_guard.is_link(root):
        raise SnapshotError(_t("Le dossier de cet instantané n'existe plus."))
    root = _check_folder(root)  # never into Lutin's data, even from a snapshot record changed by hand
    diff = changes(ident)
    to_write = set(diff["changed"] + diff["deleted"])
    to_remove = set(diff["added"])
    if files is not None:
        chosen = set(files)
        to_write &= chosen
        to_remove &= chosen
    restored, removed, refused = [], [], []
    for relative in sorted(to_write | to_remove):
        target = fs_guard.inside(root, relative)
        if target is None:
            refused.append(relative)
            continue
        try:
            if os.path.lexists(target):
                if not target.is_file() or fs_guard.is_special(target):
                    refused.append(relative)
                    continue
                trash.put(target, root, reason="snapshot")
        except trash.TrashError:
            refused.append(relative)
            continue
        if relative in to_remove:
            removed.append(relative)
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        if fs_guard.inside(root, relative) != target:  # a link made on the way meanwhile
            refused.append(relative)
            continue
        shutil.copyfile(folder() / meta["id"] / "blobs" / meta["files"][relative]["sha"], target)
        restored.append(relative)
    return {"id": meta["id"], "restored": restored, "removed": removed, "refused": sorted(refused)}


def _remove_unfinished():
    try:
        for base in folder().glob("s-*"):
            old = time.time() - base.stat().st_mtime > UNFINISHED_AGE
            if old and base.is_dir() and not fs_guard.is_link(base) and not (base / _RECORD).exists():
                shutil.rmtree(base, ignore_errors=True)
    except OSError:
        pass  # the next one does it


def purge(keep=""):
    """Keep the snapshots in their bounds: per folder `max_per_folder()` at most, `max_total()` bytes in all; the oldest go
    first, never `keep`. How many went. What a stop in the middle of `take` left (no record: neither listed nor counted)
    goes after a day."""
    _remove_unfinished()
    per_folder, limit = max_per_folder(), max_total()
    metas = sorted(_all(), key=lambda m: float(m.get("taken") or 0))
    removed = set()
    by_folder = {}
    for meta in metas:
        by_folder.setdefault(meta.get("folder"), []).append(meta)
    for group in by_folder.values():
        for meta in group[: max(0, len(group) - per_folder)]:
            if meta["id"] != keep:
                removed.add(meta["id"])
    total = sum(describe(m)["bytes"] for m in metas if m["id"] not in removed)
    for meta in metas:
        if total <= limit:
            break
        if meta["id"] in removed or meta["id"] == keep:
            continue
        removed.add(meta["id"])
        total -= describe(meta)["bytes"]
    for ident in removed:
        shutil.rmtree(folder() / ident, ignore_errors=True)
    return len(removed)
