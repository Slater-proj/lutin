"""Windows, Lutin without a console (tray icon, `pythonw`): no program started by Lutin may open a black window.

When a program without a console starts a console program (nvidia-smi for the graphics card, git, taskkill, a command
run by the assistant...), Windows opens a console for it: a window that flashes at each launch. Instead of adding
`creationflags` to every call (and forgetting one), this is done in one place: `subprocess.Popen` receives
CREATE_NO_WINDOW. In a real terminal (`lutin`, `lutin chat`, the guided installation) nothing changes: the console
exists and the programs stay visible there."""

import os
import subprocess
from . import app_context as _context

CREATE_NO_WINDOW = 0x08000000
DETACHED_PROCESS = 0x00000008
CREATE_NEW_CONSOLE = 0x00000010
_enabled = False


def console_is_visible():
    """True when this process has a console window (a terminal)."""
    try:
        import ctypes

        return bool(ctypes.windll.kernel32.GetConsoleWindow())
    except (AttributeError, OSError):
        return True


def flags(creationflags):
    """Creation flags with « no window », unless the caller asked for something else.

    Its own console or a detached process is kept as it is.
    """
    if creationflags & (DETACHED_PROCESS | CREATE_NEW_CONSOLE | CREATE_NO_WINDOW):
        return creationflags
    return creationflags | CREATE_NO_WINDOW


def wrap(init):
    """Wrap a `Popen.__init__` so that every call goes through `flags`."""

    def popen_init(self, *args, **kw):
        kw["creationflags"] = flags(kw.get("creationflags", 0))
        init(self, *args, **kw)

    popen_init.__wrapped__ = init
    return popen_init


def enable(force=False):
    """Turn the rule on (once), on Windows without a console. Returns True when it is active."""
    global _enabled
    if os.name != "nt":
        return False
    if _enabled:
        return True
    if not force and console_is_visible():
        return False
    subprocess.Popen.__init__ = wrap(subprocess.Popen.__init__)
    _enabled = True
    return True


# ---- Investigation: "which program opens this flashing window?"
_trace = {"fichier": None, "origine": None}


def start_trace(fichier):
    """Log every program Lutin starts into `fichier` (time, command, whether the window is hidden).

    If a window flashes and nothing is logged here, it is not Lutin. Enabled by the LUTIN_TRACE_PROCESSUS variable
    ("1" = the file lutin-processus.log in the temporary folder, or a file path). Returns the file used.
    """
    import tempfile
    import time

    if _trace["fichier"]:
        return _trace["fichier"]
    # The log file is opened in append mode for each call, so no handle is kept open.
    path = (
        fichier if fichier not in ("1", "oui", "true") else os.path.join(tempfile.gettempdir(), "lutin-processus.log")
    )
    _trace["fichier"], _trace["origine"] = path, subprocess.Popen.__init__
    init = subprocess.Popen.__init__

    def popen_trace(self, *a, **kw):
        try:
            args = a[0] if a else kw.get("args", "")
            hidden = bool(int(kw.get("creationflags", 0) or 0) & CREATE_NO_WINDOW) or _enabled
            command = args if isinstance(args, str) else " ".join(str(x) for x in args)
            with open(path, "a", encoding="utf-8") as f:
                f.write(
                    "{} pid={} fenetre_masquee={} shell={} : {}\n".format(
                        time.strftime("%H:%M:%S"), os.getpid(), hidden, bool(kw.get("shell")), command[:400]
                    )
                )
        except (OSError, ValueError, TypeError):
            pass
        init(self, *a, **kw)

    popen_trace.__wrapped__ = init
    subprocess.Popen.__init__ = popen_trace
    return path


def stop_trace():
    """Put back the original `Popen.__init__` and forget the log file."""
    if _trace["origine"] is not None:
        subprocess.Popen.__init__ = _trace["origine"]
    _trace["fichier"] = _trace["origine"] = None


# The state this module keeps, declared for a new context and its conformance test (ADR 0014, stage 3).
_context.register(__name__, _trace, initial=True)
