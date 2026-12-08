"""Diagnostics of what runs or waits outside the conversation: followed jobs, ephemeral workspaces, Docker workspaces
(V2 OBS-004, ADR 0026).

For each: its state, its size, and the leftovers a crash or a manual deletion leaves. Read-only: nothing is removed,
stopped or repaired here (the cleanup of Docker workspaces and the destruction of an ephemeral one are their own, asked
actions). Nothing personal is reported: no command, no folder name, no label; identifiers, states, sizes and ages.

A leftover is `{kind, id}`; the kinds are fixed (`JOB_LEFTOVERS`, `EPHEMERAL_LEFTOVERS`, `DOCKER_LEFTOVERS`):

- jobs: `lost` (Lutin stopped while the job ran: its state was never closed), `log_without_state`, `unreadable_state`;
- ephemeral: `original_gone` (the folder the copy came from is missing: nothing can be merged back), `work_missing` (the
  record without its copy), `folder_without_record` (a folder with no `meta.json`), `unreadable_record`;
- Docker: `folder_gone` (the record's folder is missing), `container_without_record` (a container with Lutin's labels
  whose workspace has no record: `docker_workspace.cleanup` does not look for it), `unreadable_record`.

`lutin doctor` prints `lines(diagnose())`; `GET /diagnostics` gives `diagnose()`.
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

from . import docker_workspace, ephemeral, followed_jobs
from .i18n import t as _t

JOB_LEFTOVERS = ("lost", "log_without_state", "unreadable_state")
EPHEMERAL_LEFTOVERS = ("original_gone", "work_missing", "folder_without_record", "unreadable_record")
DOCKER_LEFTOVERS = ("folder_gone", "container_without_record", "unreadable_record")
# A copy opened longer ago than this is worth a look (days).
OLD_DAYS = 30
# Entries counted at most when measuring a folder: a copy holds 20,000 files at most, a person's own folder can be huge.
SIZE_ENTRIES = 50_000
# Space the jobs' outputs take that is worth a warning (bytes).
JOBS_WARN_BYTES = 200_000_000


def process_alive(pid) -> bool:
    """Is there a process with this id (read-only: it never signals the process)."""
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return False
    if pid <= 0:
        return False
    if os.name == "nt":
        import ctypes

        kernel = ctypes.windll.kernel32
        kernel.OpenProcess.restype = ctypes.c_void_p
        handle = kernel.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return False
        try:
            code = ctypes.c_ulong()
            return bool(kernel.GetExitCodeProcess(ctypes.c_void_p(handle), ctypes.byref(code))) and code.value == 259
        finally:
            kernel.CloseHandle(ctypes.c_void_p(handle))
    try:
        os.kill(pid, 0)  # signal 0 only checks that the process exists
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def folder_size(path, limit=SIZE_ENTRIES):
    """`(bytes, complete)` of the files under `path`, links and junctions not followed; `complete` is False when more than
    `limit` entries were met (the size is then a lower bound)."""
    total, seen, stack = 0, 0, [Path(path)]
    while stack:
        try:
            entries = list(os.scandir(stack.pop()))
        except OSError:
            continue
        for entry in entries:
            seen += 1
            if seen > limit:
                return total, False
            try:
                if entry.is_symlink() or ephemeral._is_junction(Path(entry.path)):
                    continue
                if entry.is_dir(follow_symlinks=False):
                    stack.append(Path(entry.path))
                elif entry.is_file(follow_symlinks=False):
                    total += entry.stat(follow_symlinks=False).st_size
            except OSError:
                continue
    return total, True


# ---------------------------------------------------------------------------------------------------- followed jobs
def jobs(alive=None, now=None) -> dict:
    """`{count, running, finished, lost, log_bytes, items, leftovers}`: the followed jobs the data folder holds."""
    alive = alive or process_alive
    now = time.time() if now is None else now
    base = followed_jobs.folder()
    items, leftovers, known, log_bytes = [], [], set(), 0
    for path in sorted(base.glob("j-*.json")) if base.is_dir() else []:
        known.add(path.stem)
        try:
            state = json.loads(path.read_bytes().decode("utf-8"))
            started = float(state["started"])
        except (OSError, ValueError, KeyError, TypeError):
            leftovers.append({"kind": "unreadable_state", "id": path.stem})
            continue
        log = path.with_suffix(".log")
        size = log.stat().st_size if log.is_file() else 0
        log_bytes += size
        if state.get("ended") is not None:
            kind = "finished"
        elif alive(state.get("pid")):
            kind = "running"
        else:
            kind = "lost"
            leftovers.append({"kind": "lost", "id": path.stem})
        items.append(
            {
                "id": path.stem,
                "state": kind,
                "seconds": round(float(state.get("ended") or now) - started, 1),
                "exit": state.get("exit"),
                "reason": state.get("reason") or "",
                "log_bytes": size,
            }
        )
    for log in sorted(base.glob("j-*.log")) if base.is_dir() else []:
        if log.stem not in known:
            log_bytes += log.stat().st_size
            leftovers.append({"kind": "log_without_state", "id": log.stem})
    count = lambda kind: sum(1 for item in items if item["state"] == kind)  # noqa: E731
    return {
        "count": len(items),
        "running": count("running"),
        "finished": count("finished"),
        "lost": count("lost"),
        "log_bytes": log_bytes,
        "items": items,
        "leftovers": leftovers,
    }


# ---------------------------------------------------------------------------------------------- ephemeral workspaces
def _age_days(opened, now):
    try:
        return max(0, int((now - time.mktime(time.strptime(opened, "%Y-%m-%dT%H:%M:%S"))) // 86400))
    except (TypeError, ValueError, OverflowError):
        return None


def ephemeral_workspaces(now=None) -> dict:
    """`{count, bytes, items, leftovers}`: the ephemeral workspaces, each with its kind, size, age and whether its
    original and its copy are still there."""
    now = time.time() if now is None else now
    base = ephemeral.folder()
    items, leftovers, known, total = [], [], set(), 0
    for meta_file in sorted(base.glob("*/meta.json")) if base.is_dir() else []:
        ident = meta_file.parent.name
        known.add(ident)
        try:
            meta = json.loads(meta_file.read_bytes().decode("utf-8"))
            original, work = Path(meta["original"]), Path(meta["work"])
        except (OSError, ValueError, KeyError, TypeError):
            leftovers.append({"kind": "unreadable_record", "id": ident})
            continue
        has_work = work.is_dir()
        size, complete = folder_size(work) if has_work else (0, True)
        total += size
        if not original.is_dir():
            leftovers.append({"kind": "original_gone", "id": ident})
        if not has_work:
            leftovers.append({"kind": "work_missing", "id": ident})
        items.append(
            {
                "id": ident,
                "kind": meta.get("kind", ""),
                "bytes": size,
                "size_complete": complete,
                "age_days": _age_days(meta.get("opened"), now),
                "original_present": original.is_dir(),
                "work_present": has_work,
            }
        )
    for folder in sorted(p for p in base.iterdir() if p.is_dir()) if base.is_dir() else []:
        if folder.name not in known and not any(x["id"] == folder.name for x in leftovers):
            leftovers.append({"kind": "folder_without_record", "id": folder.name})
    return {"count": len(items), "bytes": total, "items": items, "leftovers": leftovers}


# ------------------------------------------------------------------------------------------------ Docker workspaces
def docker(status=None) -> dict:
    """`{available, reason, count, items, containers, leftovers}`: the Docker workspace records, and, when Docker
    answers, the containers that carry Lutin's labels with their state and size. Docker is not asked at all when there
    is no record and no Docker program (nothing to look for)."""
    base = docker_workspace.folder()
    records, leftovers = [], []
    for path in sorted(base.glob("*.json")) if base.is_dir() else []:
        try:
            records.append(json.loads(path.read_bytes().decode("utf-8")))
        except (OSError, ValueError):
            leftovers.append({"kind": "unreadable_record", "id": path.stem})
    status = status or (docker_workspace.detect() if records or docker_workspace.docker_exe() else None)
    found = None
    if status and status["available"]:
        try:
            found = docker_workspace.container_report()
        except docker_workspace.DockerError:
            found = None
    by_workspace = {}
    for container in found or []:
        by_workspace.setdefault(container["workspace"], []).append(container)
    items = []
    for record in records:
        ident = str(record.get("id", ""))
        present = Path(str(record.get("folder", ""))).is_dir()
        if not present:
            leftovers.append({"kind": "folder_gone", "id": ident})
        items.append(
            {
                "id": ident,
                "source": record.get("source", ""),
                "folder_present": present,
                "containers": [{k: c[k] for k in ("id", "state", "size")} for c in by_workspace.get(ident, [])]
                if found is not None
                else None,
            }
        )
    known = {item["id"] for item in items}
    leftovers.extend(
        {"kind": "container_without_record", "id": container["id"]}
        for container in found or []
        if container["workspace"] not in known
    )
    return {
        "available": bool(status and status["available"]),
        "reason": (status or {}).get("reason", "no_cli" if not docker_workspace.docker_exe() else ""),
        "count": len(items),
        "items": items,
        "containers": found,
        "leftovers": leftovers,
    }


def diagnose(alive=None, now=None, status=None) -> dict:
    """The three reports and the number of leftovers in all."""
    report = {
        "jobs": jobs(alive, now),
        "ephemeral": ephemeral_workspaces(now),
        "docker": docker(status),
    }
    report["leftovers"] = sum(len(report[name]["leftovers"]) for name in ("jobs", "ephemeral", "docker"))
    return report


# --------------------------------------------------------------------------------------------------- for `lutin doctor`
def _megabytes(size):
    return round(size / 1024**2, 1)


def lines(report) -> list[tuple[str, str]]:
    """`[(level, text)]` for `lutin doctor`: a line per group that exists and one per leftover."""
    out = []
    jobs_report = report["jobs"]
    if jobs_report["count"] or jobs_report["leftovers"]:
        out.append(
            (
                "attention" if jobs_report["log_bytes"] > JOBS_WARN_BYTES else "info",
                _t("Tâches suivies : {} ({} en cours, {} finie(s), {} perdue(s)), {} Mo de sorties.").format(
                    jobs_report["count"],
                    jobs_report["running"],
                    jobs_report["finished"],
                    jobs_report["lost"],
                    _megabytes(jobs_report["log_bytes"]),
                ),
            )
        )
    ephemeral_report = report["ephemeral"]
    if ephemeral_report["count"] or ephemeral_report["leftovers"]:
        old = sum(1 for item in ephemeral_report["items"] if (item["age_days"] or 0) > OLD_DAYS)
        out.append(
            (
                "attention" if old else "info",
                _t("Espaces éphémères : {} ({} Mo), dont {} ouvert(s) depuis plus de {} jours.").format(
                    ephemeral_report["count"], _megabytes(ephemeral_report["bytes"]), old, OLD_DAYS
                ),
            )
        )
    docker_report = report["docker"]
    if docker_report["count"] or docker_report["leftovers"]:
        out.append(
            (
                "info" if docker_report["available"] else "attention",
                _t("Espaces Docker : {} ; Docker {}.").format(
                    docker_report["count"],
                    _t("répond")
                    if docker_report["available"]
                    else _t("ne répond pas ({})").format(docker_report["reason"]),
                ),
            )
        )
    texts = {
        "lost": _t("Tâche suivie {} : Lutin s'est arrêté pendant qu'elle tournait (état jamais clos)."),
        "log_without_state": _t("Sortie {} sans état : reste d'une tâche suivie."),
        "unreadable_state": _t("État de la tâche suivie {} illisible."),
        "original_gone": _t("Espace éphémère {} : le dossier d'origine n'existe plus, rien ne peut y être reporté."),
        "work_missing": _t("Espace éphémère {} : sa copie est introuvable."),
        "folder_without_record": _t(
            "Dossier {} dans les espaces éphémères sans fiche : reste d'une ouverture interrompue."
        ),
        "folder_gone": _t("Espace Docker {} : son dossier n'existe plus."),
        "container_without_record": _t("Conteneur {} aux étiquettes de Lutin sans fiche d'espace Docker."),
        "unreadable_record": _t("Fiche {} illisible."),
    }
    for group in ("jobs", "ephemeral", "docker"):
        out.extend(("attention", texts[item["kind"]].format(item["id"])) for item in report[group]["leftovers"])
    return out
