"""Starting ComfyUI on demand, waiting for it, and closing the one Lutin started."""

import atexit
import os
import subprocess
import time

from .. import addons
from ..core_proxy import lazy_core as _m  # core imports this module back: see core_proxy
from ..i18n import t as _t
from .common import IDENT
from .folder import folder_comfy, launch_command
from .. import app_context as _context

TIMEOUT_STARTUP = 240  # seconds ComfyUI is given to answer after launch (the first start loads a lot)
PROCESS = {"popen": None}  # the ComfyUI started by Lutin (the user's own is never closed by Lutin)


def running():
    """Tell whether ComfyUI answers on its port."""
    return addons.call(IDENT, "etat", timeout=2)["ok"]


def ensure_comfyui(stop=None):
    """Make sure ComfyUI runs.

    If it does not, Lutin starts it: it first gives the memory back to the language model (they do not fit together),
    starts ComfyUI and waits for it to answer. Returns True if Lutin started it (it will close it afterwards).
    """
    if running():
        return False
    folder = folder_comfy()
    if not folder:
        raise _m.ToolError(
            _t(
                "Je ne trouve pas ComfyUI : l'utilisateur doit choisir son dossier (Automatisation > Extensions > ComfyUI)."
            )
        )
    port = addons.settings(IDENT).get("port") or "8188"
    command = launch_command(folder, port)
    if not command:
        raise _m.ToolError(
            _t(
                "ComfyUI ne tourne pas et je ne trouve pas son Python pour le lancer : l'utilisateur doit le lancer lui-même."
            )
        )
    try:
        # The language model gives up the graphics card and the memory.
        _m.free_vram()
    except Exception as error:  # noqa: BLE001
        _m.log_event(f"ComfyUI : libération de la mémoire impossible ({error!r}).")
    # No console window.
    options = {"creationflags": 0x08000000} if os.name == "nt" else {}
    with open(_m.DATA / "comfyui.log", "ab") as log_file:
        try:
            process = subprocess.Popen(
                command, cwd=folder, stdout=log_file, stderr=log_file, stdin=subprocess.DEVNULL, **options
            )
        except OSError as error:
            raise _m.ToolError(_t("Impossible de lancer ComfyUI : {}").format(error)) from error
    PROCESS["popen"] = process
    _m.log_event("ComfyUI lancé par Lutin ({}).".format(" ".join(command[:3])))
    deadline = time.time() + TIMEOUT_STARTUP
    while time.time() < deadline:
        # "Stop" during the start of ComfyUI: close it and give control back.
        if stop is not None and stop.is_set():
            stop_comfyui()
            raise _m.TurnStopped()
        if process.poll() is not None:
            PROCESS["popen"] = None
            raise _m.ToolError(_t("ComfyUI s'est arrêté au démarrage (voir donnees/comfyui.log)."))
        if running():
            return True
        time.sleep(2)
    stop_comfyui()
    raise _m.ToolError(
        _t("ComfyUI n'a pas répondu après {} secondes (voir donnees/comfyui.log).").format(TIMEOUT_STARTUP)
    )


def stop_comfyui():
    """Close the ComfyUI started by Lutin (never the user's own)."""
    process, PROCESS["popen"] = PROCESS["popen"], None
    if process is None or process.poll() is not None:
        return
    process.terminate()
    try:
        process.wait(15)
    except subprocess.TimeoutExpired:
        process.kill()
    _m.log_event("ComfyUI refermé par Lutin.")


atexit.register(stop_comfyui)

# The state this module keeps, declared for a new context and its conformance test (ADR 0014, stage 3).
_context.register(__name__, PROCESS, initial=True)
