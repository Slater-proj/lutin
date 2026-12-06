"""The files a conversation created, offered to the trash when the conversation is deleted (V2 RUNTIME, maintainer's decision).

Deleting a conversation never touches the person's files by itself. This module only answers « which files did this
conversation create, that are still there and still as it left them? », so the page can offer to send them to the trash,
each one ticked by the person. Nothing here deletes a file unless `trash_files` is called with the paths the person chose.

What records a creation is the checkpoint of each turn (ADR 0030: `sauvegardes/<turn>/_tour.json`): for every file a write
tool touched, whether it existed before and the SHA-1 it had after. The action log (`journal-actions.jsonl`) is not used: it
names the target of a write but not whether it was a creation, and holds no hash to tell « unchanged since ».

A file is a candidate when a turn of this conversation created it and a turn of this conversation that was undone counts for nothing. Then:
- `unchanged`: it exists inside the turn's folder and holds exactly what the last turn of this conversation wrote: offered;
- `changed`: someone or something changed it since (another conversation, a command, the person): listed, never offered;
- `outside`: its path leaves the folder of the turn or a protected place, or it is not a plain file: listed, never offered.
A candidate that no longer exists is not listed. Files go to Lutin's trash (`trash`), where the person can restore them.
"""

from __future__ import annotations

import os

from . import app_context as _context
from . import fs_guard, trash
from .core_proxy import lazy_core as _m  # core imports this module back: see core_proxy
from .i18n import t as _t

UNCHANGED, CHANGED, OUTSIDE = "unchanged", "changed", "outside"
# The checkpoint folders read at most (the newest ones): a data folder keeps backups for 60 days, so this is a bound, not a limit
# anyone meets.
MAX_TURNS_READ = 3000


def _manifests(ident):
    """The checkpoints of the conversation, oldest first (by the time each was last written: two turns can share a second)."""
    base = _m.DATA / "sauvegardes"
    try:
        folders = sorted((d for d in base.iterdir() if d.is_dir()), key=lambda d: d.name)[-MAX_TURNS_READ:]
    except OSError:
        return []
    found = []
    for folder in folders:
        path = folder / "_tour.json"
        manifest = _m.read_json(path, None)
        if (
            isinstance(manifest, dict)
            and manifest.get("conversation") == ident
            and isinstance(manifest.get("fichiers"), dict)
        ):
            try:
                written = path.stat().st_mtime_ns
            except OSError:
                continue
            found.append((written, folder.name, manifest))
    return [(name, manifest) for _written, name, manifest in sorted(found, key=lambda item: item[:2])]


def _candidates(ident):
    """`{(folder, path): sha}` for each file a turn of the conversation created and none undid: the folder of the turn, the
    path relative to it, and the SHA-1 the last turn of the conversation left in it."""
    created: dict = {}
    for _turn, manifest in _manifests(ident):
        root = str(manifest.get("dossier") or _context.root())
        for path, entry in manifest["fichiers"].items():
            if not isinstance(entry, dict) or not isinstance(path, str):
                continue
            key = (root, path)
            if entry.get("annule"):
                continue  # undone: the file went back to what it was before this turn, which this turn did not change
            if key in created or not entry.get("avant"):
                created[key] = entry.get("apres")  # a creation, or a later write of a file this conversation created
    return created


def _resolve(root, path):
    """The file `path` of a turn run in `root`, or None when it leaves the folder or touches something protected."""
    try:
        with _context.turn_root(root):
            return _m.safe_path(path, ecriture=True)
    except (_m.ToolError, OSError, ValueError):
        return None


def listing(ident):
    """The files the conversation created that still exist: `[{path, folder, state, offered, size}]`, sorted by path.

    `path` is relative to `folder` (the working folder of the turn). Only the `unchanged` ones are `offered`."""
    out = []
    for (root, path), sha in sorted(_candidates(ident).items()):
        entry = {"path": path, "folder": root, "state": OUTSIDE, "offered": False, "size": 0}
        target = _resolve(root, path)
        if target is None:
            # a path that leaves its folder or touches a protected place: shown, never touched
            if _exists_plain(root, path):
                out.append(entry)
            continue
        if not target.exists():
            continue
        if fs_guard.is_link(target) or not target.is_file() or fs_guard.is_special(target):
            out.append(entry)
            continue
        entry["size"] = target.stat().st_size
        if sha and _m.file_sha(target) == sha:
            entry.update(state=UNCHANGED, offered=True)
        else:
            entry["state"] = CHANGED
        out.append(entry)
    return out


def _exists_plain(root, path):
    """Whether `root` joined with `path` exists, looked at without following anything else (a null byte or a drive cannot)."""
    try:
        return "\x00" not in path and os.path.lexists(os.path.join(root, path))
    except (OSError, ValueError):
        return False


def trash_files(ident, wanted):
    """Sends to the trash the files of `wanted` (paths as `listing` shows them) that are still offered; returns
    `({trashed: [path], skipped: [{path, reason}]})`. A path that is not offered now (not created by this conversation,
    changed since, outside the folder, already gone) is skipped and left where it is, whatever the caller said."""
    offered = {(e["folder"], e["path"]): e for e in listing(ident) if e["offered"]}
    by_path: dict = {}
    for (_root, path), entry in offered.items():
        by_path.setdefault(path, []).append(entry)
    trashed, skipped = [], []
    for path in wanted:
        entries = by_path.get(path)
        if not entries:
            skipped.append({"path": path, "reason": "not_offered"})
            continue
        if len(entries) > 1:
            skipped.append({"path": path, "reason": "ambiguous"})  # the same name in two folders: not guessed
            continue
        for entry in entries:
            target = _resolve(entry["folder"], path)
            try:
                if target is None:
                    raise trash.TrashError(_t("Ce fichier n'est pas dans son dossier : il reste où il est."))
                trash.put(target, entry["folder"], reason="conversation", conversation=ident)
                trashed.append(path)
            except (trash.TrashError, OSError) as error:
                skipped.append({"path": path, "reason": str(error)[:200]})
    return {"trashed": trashed, "skipped": skipped}
