"""Is there room on the disk for what is about to be downloaded?

A model weighs up to hundreds of gigabytes: without this check, the download fills the disk, then fails at its end, and
the whole computer suffers from it in the meantime.
"""

import errno
import shutil
from pathlib import Path

from .i18n import t as _t

KEPT = 1_000_000_000  # left free: a full disk stops Windows and the database of Lutin


class NoRoom(RuntimeError):
    """The disk cannot hold the file; the message says what is missing, and where."""


def free(folder):
    """The bytes free on the disk of `folder` (which may not exist yet), or None."""
    path = Path(folder)
    while not path.exists() and path != path.parent:
        path = path.parent
    try:
        return shutil.disk_usage(str(path)).free
    except OSError:
        return None


def require(folder, size):
    """NoRoom when `size` more bytes do not fit on the disk of `folder`."""
    here = free(folder) if folder else None
    if not size or here is None or size + KEPT <= here:
        return
    raise NoRoom(
        _t(
            "Toujours pas assez de place sur le disque {} : il faut encore {:.1f} Go et il reste {:.1f} Go. Libère de la place, supprime un modèle dont tu ne te sers plus, ou change le dossier des modèles (Modèles › Moteurs)."
        ).format(Path(folder).anchor or folder, size / 1e9, here / 1e9)
    )


def is_full(error):
    """Does this error say that the disk is full?"""
    if getattr(error, "errno", None) == errno.ENOSPC or getattr(error, "winerror", None) in (39, 112):
        return True
    said = str(error).lower()
    return "no space left on device" in said or "not enough space on the disk" in said
