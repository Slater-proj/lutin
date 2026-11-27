"""The state and the actions of the add-on panel in the page."""

from .. import addons
from ..i18n import t as _t
from . import folder
from .common import CACHE, DETECTION, DOWNLOAD, IDENT, KINDS_DOWNLOAD
from .detection import detect
from .download import start_download
from .folder import folder_diagnosis, launch_command, normalize_folder
from .models import engines, family_label, family_of, known_families, list_models, unusable_models


# --------------------------------------------------------------------------- the page panel
def state():
    """Return the state of the panel: detection, folder check, models, workflows, download progress."""
    panel = detect(profond=False)
    configured = addons.settings(IDENT).get("dossier") or ""
    panel["dossier"] = configured or panel["dossier"]
    panel["valide"], panel["raison"] = folder_diagnosis(panel["dossier"])
    panel["lancement"] = bool(
        panel["valide"] and launch_command(panel["dossier"], addons.settings(IDENT).get("port") or "8188")
    )
    panel["modeles"] = list_models()
    panel["familles"] = {n: family_of(n) for n in panel["modeles"].get("modeles", {}).get("diffusion_models", [])}
    panel["libelles_familles"] = {c: family_label(c) for c, _ in known_families()}
    panel["workflows"] = sorted((addons.stream(IDENT).get("workflows") or {}).keys())
    panel["moteurs"] = engines()
    panel["inutilisables"] = unusable_models()
    panel["telechargement"] = {k: v for k, v in DOWNLOAD.items() if k != "arret"}
    panel["genres"] = list(KINDS_DOWNLOAD)
    return panel


def action(nom, donnees):
    """Run an action of the panel (detect, list models, download, cancel, use a folder) and return the new state."""
    if nom == "detecter":
        found = folder.find_folder("", profond=True)
        if found:
            addons.save_settings(IDENT, {"dossier": found})
            CACHE["modeles"] = (0, None)
        DETECTION["dossier"] = found
        return dict(state(), introuvable=not found)
    if nom == "modeles":
        return list_models(forcer=True)
    if nom == "telecharger":
        start_download(donnees.get("url"), str(donnees.get("genre") or ""))
        return state()
    if nom == "annuler_telechargement":
        DOWNLOAD["arret"].set()
        return state()
    if nom == "utiliser_dossier":
        chosen = normalize_folder(donnees.get("dossier"))
        valid, reason = folder_diagnosis(chosen)
        if not valid:
            raise addons.AddonError(reason)
        addons.save_settings(IDENT, {"dossier": chosen})
        CACHE["modeles"] = (0, None)
        return state()
    raise addons.AddonError(_t("Action inconnue."))
