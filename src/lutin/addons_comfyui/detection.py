"""The add-on check and the detection of a running or installed ComfyUI."""

from .. import addons
from ..i18n import t as _t
from . import folder
from .common import DETECTION, IDENT
from .folder import _absolute_argv, folder_diagnosis, launch_command
from .models import _scan_folder
from .process import running


def check():
    """Check the add-on: find (or validate) the ComfyUI folder and see whether Lutin can start it.

    ComfyUI does NOT need to be running.
    """
    steps = []
    configured = addons.settings(IDENT).get("dossier") or ""
    # A chosen folder is judged as it is; otherwise look for one.
    folder_path = configured or folder.find_folder("", profond=True)
    valid, reason = folder_diagnosis(folder_path)
    if not valid:
        return [
            {
                "appel": "dossier",
                "ok": False,
                "message": reason
                if configured
                else _t("Je ne trouve pas ComfyUI tout seul : choisis son dossier (celui qui contient main.py)."),
            }
        ]
    if folder_path != configured:
        # Found by itself: remembered.
        addons.save_settings(IDENT, {"dossier": folder_path})
    count = sum(len(v) for v in _scan_folder(folder_path).values())
    steps.append(
        {
            "appel": "dossier",
            "ok": True,
            "message": _t("ComfyUI trouvé dans {} ({} modèle(s))").format(folder_path, count),
        }
    )
    is_running = running()
    launcher = launch_command(folder_path, addons.settings(IDENT).get("port") or "8188")
    if launcher or is_running:
        steps.append(
            {
                "appel": "lancement",
                "ok": True,
                "message": _t("il tourne en ce moment")
                if is_running
                else _t("Lutin saura le lancer quand tu demanderas une image"),
            }
        )
    else:
        steps.append(
            {
                "appel": "lancement",
                "ok": False,
                "message": _t(
                    "je ne trouve pas son Python (python_embeded ou venv) : lance ComfyUI toi-même avant de demander une image"
                ),
            }
        )
    return steps


def detect(profond=True):
    """Look for ComfyUI: does it run (answer on its port), which version, on which card, and where is it installed?

    Changes nothing. `profond=False` is a light probe (the panel refreshes every 4 seconds).
    """
    reply = addons.call(IDENT, "etat", timeout=4 if profond else 1.5)
    found = folder.find_folder(_absolute_argv(reply), profond)
    if profond or found:
        DETECTION["dossier"] = found
    return {
        "tourne": reply["ok"],
        "erreur": "" if reply["ok"] else reply["erreur"],
        "version": (reply["extrait"] or {}).get("version") or "",
        "gpu": (reply["extrait"] or {}).get("gpu") or "",
        "dossier": found or DETECTION["dossier"],
        "dossier_regle": addons.settings(IDENT).get("dossier", ""),
    }
