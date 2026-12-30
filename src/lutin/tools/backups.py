"""Backups of the files the assistant changes (one folder per request, so a whole request can be undone) and the
clean-up that keeps the data folder under its cap."""

import hashlib
import json
import os
import shutil
import time
from datetime import datetime
from pathlib import Path

from ..core_proxy import lazy_core as _m  # core imports this module back: see core_proxy
from ..i18n import counted
from ..i18n import t as _t
from .paths import rel
from .. import app_context as _context


def file_sha(f):
    """The SHA-1 of a file's bytes, or None when it is not a file."""
    return hashlib.sha1(Path(f).read_bytes()).hexdigest() if Path(f).is_file() else None


def undo_max_bytes():
    """The size of a file over which a turn does not keep its « before » (setting `annulation_fichier_max_mo`)."""
    return int(_m.settings().get("annulation_fichier_max_mo", 50)) * 1024**2


def undo_note(f):
    """Said in the approval before a write (ADR 0030): a file over the size kept for undoing cannot be undone. '' when
    it can (or does not exist yet: undoing removes it)."""
    try:
        size = f.stat().st_size if f.is_file() else 0
    except OSError:
        return ""
    limit = undo_max_bytes()
    if size <= limit:
        return ""
    return " " + _t(
        "Ce fichier ({} Mo) dépasse la taille gardée pour l'annulation ({} Mo) : ce changement ne pourra pas être annulé."
    ).format(round(size / 1024**2, 1), limit // 1024**2)


def back_up(f, ctx=None):
    """Copy the file before it changes: donnees/sauvegardes/<request>/<relative path>. Return the location.

    During a request (ctx["tour"]) every backup goes to the same folder and only the version from BEFORE the request
    is kept; the list of touched files is written to _tour.json, so the whole request can be undone in one click.
    """
    turn = (ctx or {}).get("tour")
    folder = _m.DATA / "sauvegardes" / (turn["id"] if turn else datetime.now().strftime("%Y%m%d-%H%M%S"))
    target = folder / rel(f)
    if turn is not None:
        # already backed up during this request: that one is the original version
        if rel(f) in turn["fichiers"]:
            return str(target) if target.is_file() else ""
        turn["fichiers"][rel(f)] = {"avant": f.is_file(), "apres": None}
        if f.is_file() and f.stat().st_size > undo_max_bytes():
            # over the size kept for undoing (said in the approval): no copy, the change cannot be undone
            turn["fichiers"][rel(f)]["trop_gros"] = True
            return ""
    if not f.is_file():
        return ""
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(f, target)
    return str(target)


def record_after(ctx, f):
    """After the write: remember the file's hash (so a later hand edit is not overwritten) and update _tour.json."""
    turn = (ctx or {}).get("tour")
    if turn is None or rel(f) not in turn["fichiers"]:
        return
    turn["fichiers"][rel(f)]["apres"] = file_sha(f)
    _m.write_atomic(
        _m.DATA / "sauvegardes" / turn["id"] / "_tour.json",
        json.dumps(
            {
                "id": turn["id"],
                "conversation": turn["conversation"],
                "dossier": turn.get("dossier", ""),
                "fichiers": turn["fichiers"],
                "annule": False,
            },
            ensure_ascii=False,
            indent=1,
        ),
    )


def before_turn(ctx, f):
    """The text of this file before the turn touched it; None when it was not there, or is not known."""
    turn = (ctx or {}).get("tour")
    kept = turn and turn["fichiers"].get(rel(f))
    if not kept or not kept.get("avant"):
        return None
    try:
        return (_m.DATA / "sauvegardes" / turn["id"] / rel(f)).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None


def ours(ctx, f):
    """True when the file is still as the turn last wrote it: the person has not changed it meanwhile. False for a file the
    turn never wrote: whatever changed it, it was not the model."""
    turn = (ctx or {}).get("tour")
    if turn is None:  # nothing is followed: no turn, so nobody to protect it from
        return True
    kept = turn["fichiers"].get(rel(f)) or {}
    return bool(kept.get("apres")) and kept["apres"] == file_sha(f)


BACKUP_DAYS = 60


def purge_backups():
    """At start-up: delete file backups older than 60 days (donnees/sauvegardes/<date>/...)."""
    folder = _m.DATA / "sauvegardes"
    cutoff = time.time() - BACKUP_DAYS * 86400
    try:
        old_folders = [d for d in folder.iterdir() if d.is_dir() and d.stat().st_mtime < cutoff]
    except OSError:
        return 0
    for d in old_folders:
        shutil.rmtree(d, ignore_errors=True)
    if old_folders:
        _m.log_event(
            counted("{} ancienne(s) sauvegarde(s) supprimée(s) (plus de {} jours).").format(
                len(old_folders), BACKUP_DAYS
            )
        )
    return len(old_folders)


PURGE = {"derniere": 0.0}


def folder_bytes(d):
    """The total size in bytes of the files under a folder (unreadable files count for 0)."""
    total = 0
    for root, _, names in os.walk(str(d)):
        for name in names:
            try:
                total += os.path.getsize(os.path.join(root, name))
            except OSError:
                pass
    return total


def clean_orphans():
    """Remove the progress sheets, archives, semantic indexes and options of conversations that no longer exist.

    Conversations live in the database (ADR 0017), plus the 0.x files not imported yet: listing only the
    conversations/ folder used to erase everything that goes with the database conversations. When the database cannot
    be read nothing is removed (a leftover is better than a loss) and False is returned.
    """
    import sqlite3
    from .. import archive, embeddings, progress_sheet, store

    # files first: an import between the two reads puts the conversation in the database
    ids = {c.stem for c in (_m.DATA / "conversations").glob("*.json")}
    try:
        ids |= set(store.ids())
    except (sqlite3.Error, OSError) as error:
        _m.log_event(f"Nettoyage des restes de conversations sauté : la base ne se lit pas ({error!r})")
        return False
    progress_sheet.clean_orphans(ids)
    archive.clean_orphans(ids)
    embeddings.clean_orphans(ids)
    _m.options_clean_orphans(ids)
    return True


def purge_data():
    """Keep donnees/ under the cap set in Settings: delete the temporary leftovers first, then the oldest file backups.

    Never touches the conversations, the 5 most recent backups, or the last undoable turn of a conversation. The
    older undoable turns of a conversation (ADR 0030) go last, oldest first, when the cap still asks.
    """
    PURGE["derniere"] = time.time()
    cap = int(_m.settings()["plafond_donnees_go"] * _m.GB)
    for pattern in ("verif-*.js", "commit-*.txt", "autotest-*.tmp"):
        for f in _m.DATA.glob(pattern):
            try:
                if time.time() - f.stat().st_mtime > 3600:
                    f.unlink()
            except OSError:
                pass
    try:
        from .. import images, attachments

        images.clean()
        attachments.clean()
        clean_orphans()
    except OSError:
        pass
    _m.SIZE_CACHE.pop(str(_m.DATA), None)
    size = _m.folder_size(_m.DATA, timeout=10)
    if size <= cap:
        return 0
    folder = _m.DATA / "sauvegardes"
    try:
        backups = sorted((d for d in folder.iterdir() if d.is_dir()), key=lambda d: d.stat().st_mtime)
    except OSError:
        return 0
    protected, later = {d.name for d in backups[-5:]}, set()
    from .. import store

    for conversation in store.every():
        listed = [str(entry.get("id")) for entry in conversation.get("annulables") or [] if isinstance(entry, dict)]
        last = (conversation.get("annulable") or {}).get("id")
        protected.update([last, *listed[-1:]])
        later.update(listed)
    later -= protected
    deleted = 0
    for d in [d for d in backups if d.name not in protected | later] + [d for d in backups if d.name in later]:
        size -= folder_bytes(d)
        shutil.rmtree(d, ignore_errors=True)
        deleted += 1
        if size <= cap * 0.8:
            break
    _m.SIZE_CACHE.pop(str(_m.DATA), None)
    _m.log_event(
        counted("Dossier de données au-dessus du plafond ({} Go) : {} ancienne(s) sauvegarde(s) supprimée(s).").format(
            round(cap / _m.GB, 1), deleted
        )
    )
    return deleted


# The state this module keeps, declared for a new context and its conformance test (ADR 0014, stage 3).
_context.register(__name__, PURGE, initial=True)
