"""Ephemeral workspaces (ADR 0026, V2 X-1): a task works on a copy of a folder, never on the folder itself.

Opening makes the copy in Lutin's data folder (`ephemeral/<id>/work`): a git worktree on a new branch `lutin/ephemeral-<id>`
when the folder is a git repository and git is installed, otherwise a plain copy. The original's uncommitted and
untracked files are copied into the worktree too, so the task starts from what the person sees, not from the last
commit. Each file of the original is fingerprinted at the opening.

The original is written only by `merge`, file by file, after the person (or the acceptance step of a task) asked for it:
a file the original changed since the opening is a conflict and is not written; a path that leaves the original (`..`,
an absolute path, a link) is refused. `destroy` removes only what Lutin made (the work folder, the worktree and its
branch), never a file of the original.

A copy holds at most MAX_FILES files and MAX_BYTES bytes; the usual heavy folders (dependencies, caches, builds) are left
out of a copy (a worktree has what git tracks, plus the original's changes).
"""

import hashlib
import json
import os
import secrets
import shutil
import subprocess
import time
from pathlib import Path

from . import fs_guard, trash
from .core_proxy import lazy_core as _m  # core imports this module back: see core_proxy
from .i18n import t as _t

MAX_FILES = 20_000
MAX_BYTES = 2_000_000_000
SKIPPED = {
    ".git",
    "node_modules",
    "__pycache__",
    ".venv",
    "venv",
    ".mypy_cache",
    ".pytest_cache",
    ".ruff_cache",
    "dist",
    "build",
    ".tox",
    ".next",
    "target",
}
BRANCH = "lutin/ephemeral-"
GIT_TIMEOUT = 120


class EphemeralError(ValueError):
    """A refusal said to the person (the message is translated); `code` is `not_found` or `refused`."""

    def __init__(self, message, code="refused"):
        super().__init__(message)
        self.code = code


def folder():
    return _m.DATA / "ephemeral"


def _meta_path(ident):
    return folder() / ident / "meta.json"


def _check_ident(ident):
    ident = str(ident or "")
    if not ident.isalnum() or len(ident) > 32:
        raise EphemeralError(_t("Espace éphémère inconnu."), "not_found")
    return ident


def read(ident):
    try:
        return json.loads(_meta_path(_check_ident(ident)).read_bytes().decode("utf-8"))
    except (OSError, ValueError):
        raise EphemeralError(_t("Espace éphémère inconnu."), "not_found") from None


def original_of(path):
    """The original project of the ephemeral workspace whose work folder holds `path`, or None.

    Read from the workspace's meta.json, which lies beside the work folder: a task's file tools, confined to the work
    folder, cannot reach it (ADR 0028, gap G-1)."""
    try:
        target, base = Path(path).resolve(), folder().resolve()
        parts = target.relative_to(base).parts
    except (OSError, ValueError):
        return None
    if len(parts) < 2 or parts[1] != "work":
        return None
    try:
        meta = read(parts[0])
        if Path(meta["work"]).resolve() != base / parts[0] / "work":
            return None
        return str(meta["original"])
    except (EphemeralError, KeyError, OSError, TypeError):
        return None


def _write(meta):
    path = _meta_path(meta["id"])
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(json.dumps(meta, ensure_ascii=False, indent=1).encode("utf-8"))


def listing():
    out = []
    if folder().is_dir():
        for meta_file in sorted(folder().glob("*/meta.json")):
            try:
                out.append(json.loads(meta_file.read_bytes().decode("utf-8")))
            except (OSError, ValueError):
                continue
    return out


def _git(args, cwd, timeout=GIT_TIMEOUT):
    """git's answer (code, output). The command is git itself with fixed arguments: no shell, no user text as option."""
    exe = shutil.which("git")
    if not exe:
        return 127, ""
    # for this call only: safe.directory (a folder on a NAS), no hook and no fsmonitor program of the repository (a
    # worktree's checkout would run post-checkout), never a prompt for credentials
    no_hooks = folder() / "no-hooks"
    no_hooks.mkdir(parents=True, exist_ok=True)
    run = subprocess.run(
        [
            exe,
            "-c",
            "core.quotepath=off",
            "-c",
            "safe.directory=*",
            "-c",
            "core.fsmonitor=false",
            "-c",
            f"core.hooksPath={no_hooks}",
            *args,
        ],
        cwd=str(cwd),
        capture_output=True,
        timeout=timeout,
        stdin=subprocess.DEVNULL,
        env=dict(os.environ, GIT_TERMINAL_PROMPT="0"),
    )
    return run.returncode, (run.stdout + run.stderr).decode("utf-8", "replace")


def _is_repository(path):
    code, out = _git(["rev-parse", "--show-toplevel"], path)
    return code == 0 and Path(out.strip()).resolve() == Path(path).resolve()


def _fingerprint(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def _files(root):
    """{relative posix path: fingerprint} of the regular files under `root`, the skipped folders and links left out."""
    root = Path(root)
    out, total = {}, 0
    for current, dirs, names in os.walk(root, followlinks=False):
        # a link or a Windows junction leads out of the folder: never walked (os.walk follows junctions)
        dirs[:] = [
            d
            for d in dirs
            if d not in SKIPPED and not Path(current, d).is_symlink() and not _is_junction(Path(current, d))
        ]
        for name in names:
            path = Path(current, name)
            if name == ".git" or path.is_symlink() or not path.is_file():  # a worktree's .git is a file
                continue
            total += path.stat().st_size
            if len(out) >= MAX_FILES or total > MAX_BYTES:
                raise EphemeralError(
                    _t("Ce dossier est trop gros pour un espace éphémère ({} fichiers, {} Go au plus).").format(
                        MAX_FILES, MAX_BYTES // 1_000_000_000
                    )
                )
            out[path.relative_to(root).as_posix()] = _fingerprint(path)
    return out


def open_workspace(original, label=""):
    """Make the ephemeral copy of `original`: its description {id, kind, original, work, branch, opened, label}."""
    original = Path(original).resolve()
    if not original.is_dir():
        raise EphemeralError(_t("Ce dossier n'existe pas."))
    ident = secrets.token_hex(6)
    base = folder() / ident
    work = base / "work"
    base.mkdir(parents=True, exist_ok=False)
    fingerprints = _files(original)
    meta = {
        "id": ident,
        "original": str(original),
        "work": str(work),
        "label": str(label)[:120],
        "opened": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "fingerprints": fingerprints,
        "kind": "copy",
        "branch": "",
    }
    try:
        if _is_repository(original):
            branch = BRANCH + ident
            code, out = _git(["worktree", "add", "-b", branch, str(work), "HEAD"], original)
            if code != 0:
                raise EphemeralError(_t("git n'a pas pu créer l'espace : {}").format(out.strip()[:300]))
            meta.update(kind="worktree", branch=branch)
            # what the person sees: the uncommitted and untracked files of the original, in the worktree too
            for relative, digest in fingerprints.items():
                target = work / relative
                if not target.is_file() or _fingerprint(target) != digest:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(original / relative, target)
            for relative in list(_files(work)):
                if relative not in fingerprints:
                    (work / relative).unlink()  # deleted in the original, not yet committed
        else:
            work.mkdir()
            for relative in fingerprints:
                target = work / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(original / relative, target)
    except Exception:
        _remove_lutin_parts(meta)
        raise
    _write(meta)
    return describe(meta)


def describe(meta):
    return {k: meta[k] for k in ("id", "kind", "original", "work", "branch", "label", "opened")}


def diff(ident):
    """What the task changed: {added, changed, deleted} (relative paths), and the original's own changes since the
    opening as `conflicts` among them."""
    meta = read(ident)
    before = meta["fingerprints"]
    now = _files(meta["work"])
    original_now = _files(meta["original"])
    added = sorted(p for p in now if p not in before)
    changed = sorted(p for p in now if p in before and now[p] != before[p])
    deleted = sorted(p for p in before if p not in now)
    conflicts = sorted(p for p in added + changed + deleted if original_now.get(p) != before.get(p))
    return {"id": meta["id"], "added": added, "changed": changed, "deleted": deleted, "conflicts": conflicts}


# Kept under these names for the callers and the tests of this module (the checks moved to `fs_guard`, V2 SECURITY-004).
_inside = fs_guard.inside
_is_junction = fs_guard.is_junction


def merge(ident, files=None):
    """Write the task's changes into the original, file by file: {applied, conflicts, refused}. Without `files`, every
    change; a conflict or a path that leaves the folder is never written."""
    meta = read(ident)
    changes = diff(ident)
    wanted = set(files) if files is not None else set(changes["added"] + changes["changed"] + changes["deleted"])
    known = set(changes["added"] + changes["changed"] + changes["deleted"])
    applied, refused = [], sorted(str(p) for p in wanted - known)
    writing = [relative for relative in sorted(wanted & known) if relative not in changes["conflicts"]]
    if writing:
        # a snapshot of what the merge is about to write, so that it can be undone (V2 EXECUTION-007); a merge whose
        # snapshot cannot be taken is not done
        from . import snapshots

        try:
            snapshots.take(meta["original"], label=meta.get("label") or meta["id"], reason="merge", only=writing)
        except snapshots.SnapshotError as error:
            raise EphemeralError(str(error)) from None
    for relative in sorted(wanted & known):
        if relative in changes["conflicts"]:
            continue
        source = _inside(meta["work"], relative)
        target = _inside(meta["original"], relative)
        if target is None or (relative not in changes["deleted"] and source is None):
            refused.append(relative)
            continue
        if relative in changes["deleted"]:
            if target.is_file():
                try:
                    # into Lutin's trash, never deleted for good (V2 SECURITY-004)
                    trash.put(target, meta["original"], reason="merge")
                except trash.TrashError:
                    refused.append(relative)
                    continue
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)
        applied.append(relative)
        meta["fingerprints"][relative] = None if relative in changes["deleted"] else _fingerprint(target)
    meta["fingerprints"] = {k: v for k, v in meta["fingerprints"].items() if v is not None}
    _write(meta)
    return {"applied": applied, "conflicts": sorted(set(changes["conflicts"]) & wanted), "refused": sorted(refused)}


def _remove_lutin_parts(meta):
    """The work folder, the worktree and its branch: what Lutin made, nothing else."""
    base = folder() / meta["id"]
    if meta.get("kind") == "worktree":
        _git(["worktree", "remove", "--force", meta["work"]], meta["original"])
        if str(meta.get("branch", "")).startswith(BRANCH):
            _git(["branch", "-D", meta["branch"]], meta["original"])
        _git(["worktree", "prune"], meta["original"])
    if base.resolve().parent == folder().resolve():
        shutil.rmtree(base, ignore_errors=True)


def destroy(ident):
    """Remove the ephemeral workspace. The original is checked before and after: not a file of it is touched."""
    meta = read(ident)
    before = _files(meta["original"])
    try:
        # its Docker workspace and container go first (V2 X-2): none when nobody chose Docker for it, and then Docker
        # is not asked at all
        from . import docker_workspace

        docker_workspace.remove_for_folder(meta["work"])
    except Exception as error:  # noqa: BLE001 - a container that cannot be removed must not keep a copy alive
        _m.log_event(f"Espace éphémère {meta['id']} : le conteneur Docker n'a pas pu être retiré ({error}).")
    _remove_lutin_parts(meta)
    if _files(meta["original"]) != before:
        _m.log_event(f"Espace éphémère {meta['id']} : le dossier d'origine a changé pendant la suppression.")
        raise EphemeralError(_t("Le dossier d'origine a changé pendant la suppression : vérifie-le."))
    return {"id": meta["id"], "destroyed": True}
