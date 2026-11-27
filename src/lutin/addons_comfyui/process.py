"""Starting ComfyUI on demand, waiting for it, and closing the one Lutin started."""

import atexit
import os
import subprocess
import time

from .. import addons
from .. import core as _m
from ..i18n import t as _t
from .common import IDENT
from .folder import folder_comfy, launch_command

TIMEOUT_STARTUP = 240  # seconds ComfyUI is given to answer after launch (the first start loads a lot)
PROCESS = {"popen": None}  # the ComfyUI started by Lutin (the user's own is never closed by Lutin)


def running():
    return addons.call(IDENT, "etat", delai=2)["ok"]


def ensure_comfyui(stop=None):
    """Fait en sorte que ComfyUI tourne. S'il ne tourne pas, Lutin le lance : il rend d'abord la mémoire au modèle de langage (ils ne tiennent pas ensemble), démarre ComfyUI et attend qu'il réponde.
    Renvoie True si c'est Lutin qui l'a lancé (il le refermera ensuite)."""
    if running():
        return False
    dossier = folder_comfy()
    if not dossier:
        raise _m.ToolError(
            _t(
                "Je ne trouve pas ComfyUI : l'utilisateur doit choisir son dossier (Automatisation > Extensions > ComfyUI)."
            )
        )
    port = addons.settings(IDENT).get("port") or "8188"
    commande = launch_command(dossier, port)
    if not commande:
        raise _m.ToolError(
            _t(
                "ComfyUI ne tourne pas et je ne trouve pas son Python pour le lancer : l'utilisateur doit le lancer lui-même."
            )
        )
    try:
        _m.free_vram()  # le modèle de langage cède la carte graphique et la mémoire
    except Exception as erreur:  # noqa: BLE001
        _m.log_event(f"ComfyUI : libération de la mémoire impossible ({erreur!r}).")
    journal = open(_m.DATA / "comfyui.log", "ab")
    options = {"creationflags": 0x08000000} if os.name == "nt" else {}  # pas de fenêtre de console
    try:
        processus = subprocess.Popen(
            commande, cwd=dossier, stdout=journal, stderr=journal, stdin=subprocess.DEVNULL, **options
        )
    except OSError as erreur:
        raise _m.ToolError(_t("Impossible de lancer ComfyUI : {}").format(erreur))
    finally:
        journal.close()
    PROCESS["popen"] = processus
    _m.log_event("ComfyUI lancé par Lutin ({}).".format(" ".join(commande[:3])))
    fin = time.time() + TIMEOUT_STARTUP
    while time.time() < fin:
        if (
            stop is not None and stop.is_set()
        ):  # « Arrêter » pendant le démarrage de ComfyUI : on le referme et on rend la main
            stop_comfyui()
            raise _m.TurnStopped()
        if processus.poll() is not None:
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
    """Ferme le ComfyUI lancé par Lutin (jamais celui de l'utilisateur)."""
    processus, PROCESS["popen"] = PROCESS["popen"], None
    if processus is None or processus.poll() is not None:
        return
    processus.terminate()
    try:
        processus.wait(15)
    except subprocess.TimeoutExpired:
        processus.kill()
    _m.log_event("ComfyUI refermé par Lutin.")


atexit.register(stop_comfyui)
