"""The add-on check and the detection of a running or installed ComfyUI."""

from .. import addons
from ..i18n import t as _t
from . import folder
from .common import DETECTION, IDENT
from .folder import _absolute_argv, folder_diagnosis, launch_command
from .models import _scan_folder
from .process import running


def check():
    """La vérification de l'addon : trouve (ou valide) le dossier de ComfyUI et regarde si Lutin saura le lancer. ComfyUI n'a PAS besoin de tourner."""
    etapes = []
    regle = addons.settings(IDENT).get("dossier") or ""
    dossier = regle or folder.find_folder("", profond=True)  # un dossier choisi est jugé tel quel ; sinon on le cherche
    valide, raison = folder_diagnosis(dossier)
    if not valide:
        return [
            {
                "appel": "dossier",
                "ok": False,
                "message": raison
                if regle
                else _t("Je ne trouve pas ComfyUI tout seul : choisis son dossier (celui qui contient main.py)."),
            }
        ]
    if dossier != regle:
        addons.save_settings(IDENT, {"dossier": dossier})  # trouvé tout seul : retenu
    n = sum(len(v) for v in _scan_folder(dossier).values())
    etapes.append(
        {"appel": "dossier", "ok": True, "message": _t("ComfyUI trouvé dans {} ({} modèle(s))").format(dossier, n)}
    )
    tourne = running()
    lanceur = launch_command(dossier, addons.settings(IDENT).get("port") or "8188")
    if lanceur or tourne:
        etapes.append(
            {
                "appel": "lancement",
                "ok": True,
                "message": _t("il tourne en ce moment")
                if tourne
                else _t("Lutin saura le lancer quand tu demanderas une image"),
            }
        )
    else:
        etapes.append(
            {
                "appel": "lancement",
                "ok": False,
                "message": _t(
                    "je ne trouve pas son Python (python_embeded ou venv) : lance ComfyUI toi-même avant de demander une image"
                ),
            }
        )
    return etapes


def detect(profond=True):
    """Cherche ComfyUI : tourne-t-il (réponse sur son port), quelle version, sur quelle carte, et où est-il installé ? Ne modifie rien. profond=False : sonde légère (le panneau se rafraîchit toutes les 4 secondes)."""
    r = addons.call(IDENT, "etat", delai=4 if profond else 1.5)
    trouve = folder.find_folder(_absolute_argv(r), profond)
    if profond or trouve:
        DETECTION["dossier"] = trouve
    resultat = {
        "tourne": r["ok"],
        "erreur": "" if r["ok"] else r["erreur"],
        "version": (r["extrait"] or {}).get("version") or "",
        "gpu": (r["extrait"] or {}).get("gpu") or "",
        "dossier": trouve or DETECTION["dossier"],
        "dossier_regle": addons.settings(IDENT).get("dossier", ""),
    }
    return resultat
