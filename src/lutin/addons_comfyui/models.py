"""Installed models (scan, cache, usable or not) and the model families Lutin can run."""

import os
import time
from pathlib import Path

from .. import addons
from ..i18n import t as _t
from .common import ALIAS, CACHE, EXTENSIONS, FAMILIES, FOLDERS_MODELS, IDENT, NODES
from .folder import folder_comfy, valid_folder


# --------------------------------------------------------------------------- modèles installés
def _scan_folder(dossier):
    sortie = {}
    for genre in FOLDERS_MODELS:
        d = Path(dossier) / "models" / genre
        if d.is_dir():
            noms = []
            for racine, _, fichiers in os.walk(str(d)):
                for nom in sorted(fichiers):
                    if nom.lower().endswith(EXTENSIONS):
                        noms.append(str((Path(racine) / nom).relative_to(d)).replace("\\", "/"))
                if len(noms) > 2000:
                    break
            if noms:
                sortie[genre] = noms
    return sortie


def _options(entree):
    """Les choix d'une entrée de liste de ComfyUI : l'ancien format est [[choix…], {…}], le nouveau ["COMBO", {"options": [choix…], …}]."""
    if isinstance(entree, list) and entree:
        if isinstance(entree[0], list):
            return entree[0]
        if entree[0] == "COMBO" and len(entree) > 1 and isinstance(entree[1], dict):
            return entree[1].get("options") or []
    return []


def list_models(forcer=False):
    """Les modèles installés : par l'API de ComfyUI s'il tourne (ce qu'il voit vraiment), sinon en lisant le dossier d'installation. {source, modeles: {genre: [noms]}}."""
    quand, valeur = CACHE["modeles"]
    if not forcer and valeur is not None and time.time() - quand < 10:
        return valeur
    modeles, source = {}, "aucune"
    for genre, appel in NODES.items():
        r = addons.call(IDENT, appel, delai=6)
        if r["ok"]:
            source = "api"
            noms = _options((r["extrait"] or {}).get("liste"))
            if noms:
                modeles[genre] = [str(n) for n in noms][:2000]
    if source == "aucune":
        dossier = folder_comfy()
        if dossier and valid_folder(dossier):
            modeles, source = _scan_folder(dossier), "dossier"
    for ancien, nouveau in ALIAS.items():
        if ancien in modeles:
            modeles[nouveau] = sorted(set(modeles.get(nouveau, []) + modeles.pop(ancien)))
    valeur = {"source": source, "modeles": modeles}
    CACHE["modeles"] = (time.time(), valeur)
    return valeur


def usable_models():
    """[{nom, genre, famille}] : les checkpoints (workflow « image ») et les modèles de diffusion dont la famille est connue. Les autres ne sont pas proposés : Lutin ne saurait pas les faire tourner."""
    r = list_models().get("modeles", {})
    sortie = [{"nom": n, "genre": "checkpoint", "famille": _t("Checkpoint")} for n in r.get("checkpoints", [])]
    for n in r.get("diffusion_models", []):
        cle = family_of(n)
        if cle:
            sortie.append({"nom": n, "genre": "diffusion", "famille": family_label(cle)})
    return sortie


def unusable_models():
    """Les modèles de diffusion dont la famille est inconnue (aucun workflow pour eux)."""
    return [n for n in list_models().get("modeles", {}).get("diffusion_models", []) if not family_of(n)]


def engines():
    """Ce que Lutin peut produire : {type: [moteurs]}. L'image a toujours des moteurs livrés ; la vidéo et le son n'en ont que si l'utilisateur a collé un workflow (clés « video… » et « son… »)."""
    ws = addons.stream(IDENT).get("workflows") or {}
    sortie = {"image": sorted({"Checkpoint"} | {family_label(c) for c, _ in known_families() if c in ws})}
    for type_ in ("video", "son"):
        sortie[type_] = sorted(k for k in ws if k == type_ or k.startswith(type_ + "_"))
    return sortie


def choices(cle):
    """Les valeurs d'un réglage à liste déroulante dynamique (addons.decrire) : le modèle à utiliser = « automatique » ou l'un des modèles que Lutin sait faire tourner."""
    if cle != "modele":
        return None
    return [["", _t("Automatique (le premier installé, ou celui que Lutin choisit selon ta demande)")]] + [
        [m["nom"], "{} — {}".format(m["nom"], m["famille"])] for m in usable_models()
    ]


def adapt_tool(outil):
    """Une copie de l'outil comfy_generer qui ne propose que ce qui marche : les types qui ont un workflow, et les modèles que Lutin sait faire tourner."""
    import copy

    o = copy.deepcopy(outil)
    props = o["function"]["parameters"]["properties"]
    types = [t for t, m in engines().items() if m]
    props["type"] = {
        "type": "string",
        "enum": types,
        "description": _t("Ce qu'il faut générer (défaut : image). Seuls les types disponibles sont proposés."),
    }
    noms = [m["nom"] for m in usable_models()]
    if noms:
        reglage = str(addons.settings(IDENT).get("modele") or "").strip()
        props["modele"] = {
            "type": "string",
            "description": _t("Nom exact d'un de ces modèles (les autres ne fonctionnent pas) : {}.").format(
                ", ".join(noms[:30]) + (" …" if len(noms) > 30 else "")
            )
            + (
                _t(
                    " L'utilisateur a choisi « {} » dans ses réglages : ne propose un autre modèle que s'il l'a demandé."
                ).format(reglage)
                if reglage
                else ""
            ),
        }
    return o


def text_models():
    r = list_models()
    if r["source"] == "aucune":
        return _t(
            "ComfyUI ne répond pas et aucun dossier d'installation n'est réglé : impossible de lister les modèles."
        )
    lignes = [
        _t("Modèles installés (lus {}) :").format(
            _t("dans ComfyUI") if r["source"] == "api" else _t("dans le dossier d'installation")
        )
    ]
    for genre, noms in r["modeles"].items():
        lignes.append(
            "- {} ({}) : {}".format(genre, len(noms), ", ".join(noms[:40]) + (" …" if len(noms) > 40 else ""))
        )
        if genre == "diffusion_models":
            lignes.append(
                "  "
                + _t("Famille reconnue : ")
                + ", ".join("{} → {}".format(n, family_of(n) or _t("inconnue")) for n in noms[:15])
            )
    if len(lignes) == 1:
        lignes.append(_t("(aucun modèle trouvé)"))
    return "\n".join(lignes)


FAMILY_LABELS = {"image_flux": "Flux", "image_qwen": "Qwen-Image", "image_zimage": "Z-Image"}


def known_families():
    """Les familles de modèles que Lutin sait faire tourner : celles qui sont livrées (Flux, Qwen-Image, Z-Image) et celles que l'utilisateur ajoute dans le flux, SI le workflow du même nom existe :
    {"familles": {"image_hidream": ["hidream"]}, "workflows": {"image_hidream": {…}}, "ressources": {"image_hidream": {…}}}."""
    f = addons.stream(IDENT)
    workflows = f.get("workflows") or {}
    ajoutees = []
    for cle, mots in (f.get("familles") or {}).items():
        if isinstance(mots, list) and str(cle) in workflows:
            ajoutees.append((str(cle), tuple(str(m).lower() for m in mots if str(m).strip())))
    return tuple(ajoutees) + FAMILIES  # les siennes d'abord : il peut remplacer une famille livrée


def family_label(cle):
    return FAMILY_LABELS.get(cle) or str(cle).replace("image_", "").replace("_", " ").strip().title()


def family_of(nom):
    """La famille d'un modèle de diffusion d'après son nom de fichier (« image_flux », « image_qwen », « image_zimage », ou une famille ajoutée par l'utilisateur), ou ''."""
    n = str(nom).lower()
    for cle, mots in known_families():
        if any(m in n for m in mots):
            return cle
    return ""
