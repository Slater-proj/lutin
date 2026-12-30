"""Ephemeral workspaces (ADR 0026, V2 X-1): a task works on a copy of a folder, never on the folder itself.

Opening makes the copy in Lutin's data folder (`ephemeral/<id>/work`): a git worktree on a new branch `lutin/ephemeral-<id>`
when the folder is a git repository and git is installed, otherwise a plain copy. The original's uncommitted and
untracked files are copied into the worktree too, so the task starts from what the person sees, not from the last
commit. Each file of the original is fingerprinted at the opening.

The original is written only by `merge`, file by file, after the person (or the acceptance step of a task) asked for it:
a file the original changed since the opening is a conflict and is not written; a path that leaves the original (`..`,
an absolute path, a link) is refused. `destroy` removes only what Lutin made (the work folder, the worktree and its
branch), never a file of the original.

A merge takes a lock (one writer at a time in a folder, across processes), places each file atomically (a temporary name
beside it, then a replace) and keeps a journal until it is done: a crash in the middle leaves the journal, running the
merge again finishes it, and a file already written with the task's bytes is never a conflict (ADR 0028, gap G-2). A
workspace can be opened from another workspace's work folder (a worker from the integration workspace).

git runs through `git_safe` (minimal environment, no hook, fsmonitor program or filter driver of the repository, git's own
ownership check kept; its docstring says what is not neutralised). A folder git does not trust (`dubious ownership`, often
a folder of a NAS) is copied instead and the person is told (`note`).

A copy holds at most MAX_FILES files and MAX_BYTES bytes; the usual heavy folders (dependencies, caches, builds) are left
out of a copy (a worktree has what git tracks, plus the original's changes).
"""

import contextlib
import difflib
import hashlib
import json
import os
import secrets
import shutil
import threading
import time
from pathlib import Path

from . import fs_guard, git_safe, trash
from .config import replace_retrying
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
LOCK_WAIT_S = 60  # how long a merge waits for another one in the same folder
LOCK_STALE_S = 900  # a lock older than this is not believed (a merge is short; a process id may be reused)
TMP_SUFFIX = ".lutin-merge"
HEADROOM_BYTES = 64_000_000  # free space kept beyond the copy itself
GROWTH = 1.2
MAX_NESTING = 8  # workspaces opened on workspaces: a team needs two levels
_PROCESS_LOCK = threading.Lock()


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


def _direct_original(path):
    """The `original` recorded for the ephemeral workspace whose work folder holds `path`, or None."""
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


def original_of(path):
    """The original project of the ephemeral workspace whose work folder holds `path`, or None.

    A workspace opened on another workspace (the integration workspace of a team, a worker's copy of it) leads to the
    first original that is not ephemeral: the person's project, whose approval rules hold whatever the nesting (ADR
    0028). Read from the workspace's meta.json, which lies beside the work folder: a task's file tools, confined to the
    work folder, cannot reach it (gap G-1)."""
    current = _direct_original(path)
    for _ in range(MAX_NESTING):
        if current is None:
            return None
        parent = _direct_original(current)
        if parent is None:
            return current
        current = parent
    return None  # a chain this long is a loop or damage: no original is believed


def _write(meta):
    path = _meta_path(meta["id"])
    path.parent.mkdir(parents=True, exist_ok=True)
    _write_atomic(path, json.dumps(meta, ensure_ascii=False, indent=1).encode("utf-8"))


def _write_atomic(path, data):
    """Write `data` under a temporary name beside `path`, then replace it: a crash leaves the old file or the new one."""
    tmp = path.with_name(path.name + ".tmp")
    try:
        tmp.write_bytes(data)
        replace_retrying(tmp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            tmp.unlink()
        raise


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
    """git's answer (code, output): `git_safe.run` (ownership check kept, minimal environment, no hook, fsmonitor program or
    filter driver of the repository), with git's own answers in English (the ownership refusal is told from its words)."""
    if not shutil.which("git"):
        return 127, ""
    run = git_safe.run(args, cwd, folder() / "no-hooks", timeout, options=("core.quotepath=off",))
    return run.returncode, (run.stdout + run.stderr).decode("utf-8", "replace")


def _repository_state(path):
    """("repository" | "dubious" | "none", output): `dubious` is git refusing a repository another user owns."""
    code, out = _git(["rev-parse", "--show-toplevel"], path)
    if code == 0 and Path(out.strip()).resolve() == Path(path).resolve():
        return "repository", out
    return ("dubious" if git_safe.refused_for_ownership(out) else "none"), out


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


def files_of(root):
    """The relative paths of the regular files a workspace is made of, the skipped folders and links left out."""
    return sorted(_files(root))


def _check_free_space(original, fingerprints):
    """Refuse the opening when the disk cannot hold the copy (and its growth), with the numbers (ADR 0028, disk full)."""
    size = 0
    for relative in fingerprints:
        with contextlib.suppress(OSError):
            size += (original / relative).stat().st_size
    needed = int(size * GROWTH) + HEADROOM_BYTES
    base = folder()
    base.mkdir(parents=True, exist_ok=True)
    free = shutil.disk_usage(base).free
    if free < needed:
        raise EphemeralError(
            _t("Pas assez de place pour une copie de travail : {} Mo libres, {} Mo nécessaires.").format(
                round(free / 1e6, 1), round(needed / 1e6, 1)
            )
        )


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
    _check_free_space(original, fingerprints)
    meta = {
        "id": ident,
        "original": str(original),
        "work": str(work),
        "label": str(label)[:120],
        "opened": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "fingerprints": fingerprints,
        "kind": "copy",
        "branch": "",
        "note": "",
    }
    try:
        state, _ = _repository_state(original)
        if state == "dubious":
            # git does not trust this folder (another user owns it, a NAS): Lutin keeps git's refusal and copies instead
            meta["note"] = _t(
                "git ne fait pas confiance à ce dossier (il appartient à un autre utilisateur) : une copie simple a été faite à la place d'un worktree."
            )
        if state == "repository":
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
    shown = {k: meta[k] for k in ("id", "kind", "original", "work", "branch", "label", "opened")}
    shown["note"] = meta.get("note", "")
    return shown


def _compare(meta):
    """(changes, already): what the task changed and the paths where the original already holds exactly that (a merge
    that was cut short wrote them): those are not conflicts."""
    before = meta["fingerprints"]
    now = _files(meta["work"])
    original_now = _files(meta["original"])
    added = sorted(p for p in now if p not in before)
    changed = sorted(p for p in now if p in before and now[p] != before[p])
    deleted = sorted(p for p in before if p not in now)
    touched = added + changed + deleted
    already = {p for p in touched if original_now.get(p) == now.get(p)}
    conflicts = sorted(p for p in touched if original_now.get(p) != before.get(p) and p not in already)
    changes = {"id": meta["id"], "added": added, "changed": changed, "deleted": deleted, "conflicts": conflicts}
    return changes, already


def diff(ident):
    """What the task changed: {added, changed, deleted} (relative paths), and the original's own changes since the
    opening as `conflicts` among them. A path the original already holds with the task's bytes is no conflict."""
    return _compare(read(ident))[0]


# Kept under these names for the callers and the tests of this module (the checks moved to `fs_guard`, V2 SECURITY-004).
_inside = fs_guard.inside
_is_junction = fs_guard.is_junction


MAX_SHOWN = 400_000  # characters of a file shown line by line


def text_diff(ident, path):
    """What changed in one file of the workspace: {path, how: added | changed | deleted, text, readable}. Only a path that
    `diff` lists is read, so nothing outside the workspace and its original can be asked for."""
    changes = diff(ident)
    how = next((name for name in ("added", "changed", "deleted") if path in changes[name]), "")
    if not how:
        raise EphemeralError(_t("Ce fichier n'a pas changé dans cet espace."), "not_found")
    meta = read(ident)
    sides = []
    for root, there in ((meta["original"], how != "added"), (meta["work"], how != "deleted")):
        file = Path(root) / path
        try:
            if there and file.is_file() and file.stat().st_size > 4 * MAX_SHOWN:  # 4 bytes at most for a character
                return {"path": path, "how": how, "text": "", "readable": False}
            data = file.read_bytes() if there and file.is_file() else b""
            text = data.decode("utf-8")
        except (OSError, UnicodeDecodeError):
            text = "\0"
        if "\0" in text or len(text) > MAX_SHOWN:
            return {"path": path, "how": how, "text": "", "readable": False}
        sides.append(text.splitlines())
    lines = difflib.unified_diff(sides[0], sides[1], "a/" + path, "b/" + path, lineterm="", n=3)
    return {"path": path, "how": how, "text": "\n".join(lines), "readable": True}


def _lock_path(original):
    key = hashlib.sha256(os.path.normcase(str(Path(original).resolve())).encode("utf-8")).hexdigest()
    return folder() / "locks" / f"{key}.lock"


def _mtime(path):
    try:
        return path.stat().st_mtime
    except OSError:
        return time.time()


def _lock_is_stale(path):
    """A lock whose process is gone, or that is too old, or that nobody could read for a while, is not held."""
    from . import workspace_doctor

    try:
        holder = json.loads(path.read_bytes().decode("utf-8"))
        pid = holder["pid"]
    except (OSError, ValueError, KeyError, TypeError):
        return time.time() - _mtime(path) > 5  # being written by its holder, or damaged
    return time.time() - _mtime(path) > LOCK_STALE_S or not workspace_doctor.process_alive(pid)


@contextlib.contextmanager
def _merge_lock(original):
    """One merge at a time in a folder: a lock for the threads of this process, then a file for the others (created
    exclusively, holding the process id). Waits at most LOCK_WAIT_S, then refuses (`busy`)."""
    busy = EphemeralError(_t("Une autre fusion est en cours dans ce dossier : réessaie dans un instant."), "busy")
    if not _PROCESS_LOCK.acquire(timeout=LOCK_WAIT_S):
        raise busy
    try:
        path = _lock_path(original)
        path.parent.mkdir(parents=True, exist_ok=True)
        token = secrets.token_hex(8)
        deadline = time.monotonic() + LOCK_WAIT_S
        while True:
            try:
                fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            except FileExistsError:
                if _lock_is_stale(path):
                    with contextlib.suppress(OSError):
                        path.unlink()
                    continue
                if time.monotonic() >= deadline:
                    raise busy from None
                time.sleep(0.05)
                continue
            with os.fdopen(fd, "wb") as handle:
                handle.write(json.dumps({"pid": os.getpid(), "started": time.time(), "token": token}).encode("utf-8"))
            break

        def refresh():
            """Called between two files: the lock of a long merge never ages into a stale one."""
            with contextlib.suppress(OSError):
                os.utime(path)

        try:
            yield refresh
        finally:
            # a lock judged stale may have been taken by another merge meanwhile: remove ours only
            with contextlib.suppress(OSError, ValueError, KeyError, TypeError):
                if json.loads(path.read_bytes().decode("utf-8")).get("token") == token:
                    path.unlink()
    finally:
        _PROCESS_LOCK.release()


def _place(source, target):
    """Put `source` at `target` whole or not at all: a temporary name beside the target, then a replace."""
    tmp = target.with_name(f".{target.name}{TMP_SUFFIX}")
    shutil.copy2(source, tmp)
    replace_retrying(tmp, target)


def _journal_path(ident):
    return folder() / ident / "merge.journal"


def _journal_files(ident):
    try:
        return set(json.loads(_journal_path(ident).read_bytes().decode("utf-8"))["files"])
    except (OSError, ValueError, KeyError, TypeError):
        return set()


def merge(ident, files=None):
    """Write the task's changes into the original, file by file: {applied, conflicts, refused}. Without `files`, every
    change; a conflict or a path that leaves the folder is never written.

    One merge at a time in the original's folder. A journal lists the files being written; a crash leaves it, and the
    next merge of this workspace finishes those files too (`resumed` in the answer). A file the original already holds
    with the task's bytes counts as applied, so running a merge twice gives the same answer."""
    with _merge_lock(read(ident)["original"]) as refresh:
        return _merge_locked(ident, files, refresh)


def _merge_locked(ident, files, refresh=lambda: None):
    meta = read(ident)
    changes, already = _compare(meta)
    known = set(changes["added"] + changes["changed"] + changes["deleted"])
    wanted = set(files) if files is not None else set(known)
    journal = _journal_path(ident)
    pending = _journal_files(ident) if journal.is_file() else set()
    wanted |= pending
    applied, refused = [], sorted(str(p) for p in wanted - known)
    chosen = [relative for relative in sorted(wanted & known) if relative not in changes["conflicts"]]
    writing = [relative for relative in chosen if relative not in already]
    if writing:
        # a snapshot of what the merge is about to write, so that it can be undone (V2 EXECUTION-007); a merge whose
        # snapshot cannot be taken is not done
        from . import snapshots

        try:
            snapshots.take(meta["original"], label=meta.get("label") or meta["id"], reason="merge", only=writing)
        except snapshots.SnapshotError as error:
            raise EphemeralError(str(error)) from None
        _write_atomic(journal, json.dumps({"files": sorted(set(writing) | pending)}).encode("utf-8"))
    for relative in pending:  # the temporary name a killed merge may have left
        target = _inside(meta["original"], relative)
        if target is not None:
            with contextlib.suppress(OSError):
                target.with_name(f".{target.name}{TMP_SUFFIX}").unlink(missing_ok=True)
    for relative in chosen:
        refresh()
        source = _inside(meta["work"], relative)
        target = _inside(meta["original"], relative)
        if target is None or (relative not in changes["deleted"] and source is None):
            refused.append(relative)
            continue
        if relative in already:
            pass  # the original holds exactly this: a merge that was cut short wrote it
        elif relative in changes["deleted"]:
            if target.is_file():
                try:
                    # into Lutin's trash, never deleted for good (V2 SECURITY-004)
                    trash.put(target, meta["original"], reason="merge")
                except trash.TrashError:
                    refused.append(relative)
                    continue
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            _place(source, target)
        applied.append(relative)
        meta["fingerprints"][relative] = None if relative in changes["deleted"] else _fingerprint(target)
    meta["fingerprints"] = {k: v for k, v in meta["fingerprints"].items() if v is not None}
    _write(meta)
    with contextlib.suppress(OSError):
        journal.unlink()
    report = {"applied": applied, "conflicts": sorted(set(changes["conflicts"]) & wanted), "refused": sorted(refused)}
    if pending:
        report["resumed"] = True
    return report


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
