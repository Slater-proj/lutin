"""Replace the folder of an engine by its new version without Windows getting in the way: llama.cpp, Colibri and the
engines after them go through here.

On Windows, an antivirus scanning freshly written files, or a program left open in the folder, makes the rename fail
("Access denied") for a few seconds. So we retry with pauses, stop the programs left in the folder, and as a last
resort copy instead of renaming.
"""

import os
import shutil
import subprocess
import time
from pathlib import Path

from .i18n import t as _t


class ReplacementError(ValueError):
    """The folder could not be replaced; the message says why and what to do."""


def free_process(dossier):
    """Windows: stop the programs still running from this folder.

    A llama-server left alive, or a child process of the router mode, prevents replacing or deleting the files. Elsewhere
    a file in use can be deleted without trouble: nothing to do. Returns the number of processes stopped.
    """
    if os.name != "nt":
        return 0
    path = str(Path(dossier).resolve()).replace("'", "''")
    script = (
        f"$d='{path}'; $n=0; Get-CimInstance Win32_Process | Where-Object {{ $_.ExecutablePath -and $_.ExecutablePath.StartsWith($d, [StringComparison]::OrdinalIgnoreCase) -and $_.ProcessId -ne $PID }} | "
        "ForEach-Object { try { Stop-Process -Id $_.ProcessId -Force -ErrorAction Stop; $n++ } catch {} }; $n"
    )
    try:
        result = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
            capture_output=True,
            text=True,
            timeout=30,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        return int((result.stdout or "0").strip().splitlines()[-1])
    except (OSError, subprocess.SubprocessError, ValueError, IndexError):
        return 0


def remove_tree(dossier):
    """Delete a folder; a read-only file is first made writable (Windows).

    What remains (a locked file) makes the caller's existence test fail.
    """

    def _force(function, path, _info):
        try:
            os.chmod(path, 0o700)
            function(path)
        except OSError:
            pass

    shutil.rmtree(dossier, onerror=_force)


def replace_folder(neuf, cible, sleeper=None, liberer=None, pauses=(0, 1, 2, 4, 8)):
    """Put `neuf` in the place of `cible`.

    On Windows, an antivirus scanning freshly written files, or a program still open, makes the rename fail ("Access
    denied") for a few seconds: we retry with pauses, stop the processes left in the folder, and as a last resort copy
    instead of renaming. Raises ReplacementError with the cause if nothing works.
    """
    sleeper = sleeper or time.sleep
    neuf, cible = Path(neuf), Path(cible)
    last_error = None
    for attempt, pause in enumerate(pauses):
        if pause:
            sleeper(pause)
        try:
            if cible.exists():
                remove_tree(cible)
            if cible.exists():
                if liberer is not None and attempt >= 1:
                    liberer()
                raise PermissionError(_t("un fichier de l'ancienne version est encore utilisé ({})").format(cible))
            os.replace(neuf, cible)
            return
        except OSError as error:
            last_error = error
    try:
        if cible.exists():
            remove_tree(cible)
        # Last resort: copy instead of renaming.
        shutil.copytree(neuf, cible, dirs_exist_ok=True)
        shutil.rmtree(neuf, ignore_errors=True)
        return
    except OSError as error:
        last_error = error
    raise ReplacementError(
        _t(
            "Impossible de remplacer l'ancienne version ({}). Ferme tout ce qui utilise llama.cpp (un llama-server encore ouvert, un antivirus qui analyse le dossier) puis relance la mise à jour."
        ).format(last_error)
    )
