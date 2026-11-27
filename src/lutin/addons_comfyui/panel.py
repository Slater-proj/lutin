"""The state and the actions of the add-on panel in the page."""

from .. import addons
from ..i18n import t as _t
from . import folder
from .common import CACHE, DETECTION, DOWNLOAD, IDENT, KINDS_DOWNLOAD
from .detection import detect
from .download import start_download
from .folder import folder_diagnosis, launch_command, normalize_folder
from .models import engines, family_label, family_of, known_families, list_models, unusable_models


# --------------------------------------------------------------------------- panneau de la page
def state():
    r = detect(profond=False)
    regle = addons.settings(IDENT).get("dossier") or ""
    r["dossier"] = regle or r["dossier"]
    r["valide"], r["raison"] = folder_diagnosis(r["dossier"])
    r["lancement"] = bool(r["valide"] and launch_command(r["dossier"], addons.settings(IDENT).get("port") or "8188"))
    r["modeles"] = list_models()
    r["familles"] = {n: family_of(n) for n in r["modeles"].get("modeles", {}).get("diffusion_models", [])}
    r["libelles_familles"] = {c: family_label(c) for c, _ in known_families()}
    r["workflows"] = sorted((addons.stream(IDENT).get("workflows") or {}).keys())
    r["moteurs"] = engines()
    r["inutilisables"] = unusable_models()
    r["telechargement"] = {k: v for k, v in DOWNLOAD.items() if k != "arret"}
    r["genres"] = list(KINDS_DOWNLOAD)
    return r


def action(nom, donnees):
    if nom == "detecter":
        dossier = folder.find_folder("", profond=True)
        if dossier:
            addons.save_settings(IDENT, {"dossier": dossier})
            CACHE["modeles"] = (0, None)
        DETECTION["dossier"] = dossier
        return dict(state(), introuvable=not dossier)
    if nom == "modeles":
        return list_models(forcer=True)
    if nom == "telecharger":
        start_download(donnees.get("url"), str(donnees.get("genre") or ""))
        return state()
    if nom == "annuler_telechargement":
        DOWNLOAD["arret"].set()
        return state()
    if nom == "utiliser_dossier":
        dossier = normalize_folder(donnees.get("dossier"))
        valide, raison = folder_diagnosis(dossier)
        if not valide:
            raise addons.AddonError(raison)
        addons.save_settings(IDENT, {"dossier": dossier})
        CACHE["modeles"] = (0, None)
        return state()
    raise addons.AddonError(_t("Action inconnue."))
