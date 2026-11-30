"""Installed models (scan, cache, usable or not) and the model families Lutin can run."""

import os
import time
from pathlib import Path

from .. import addons
from ..i18n import t as _t
from .common import ALIAS, CACHE, EXTENSIONS, FAMILIES, FOLDERS_MODELS, IDENT, NODES
from .folder import folder_comfy, valid_folder


# --------------------------------------------------------------------------- installed models
def _scan_folder(folder):
    """Return {kind: [relative model file names]} read from the models folders of an installation."""
    result = {}
    for kind in FOLDERS_MODELS:
        models_dir = Path(folder) / "models" / kind
        if models_dir.is_dir():
            names = []
            for root, _, file_names in os.walk(str(models_dir)):
                names.extend(
                    str((Path(root) / name).relative_to(models_dir)).replace("\\", "/")
                    for name in sorted(file_names)
                    if name.lower().endswith(EXTENSIONS)
                )
                if len(names) > 2000:
                    break
            if names:
                result[kind] = names
    return result


def _options(entry):
    """Return the choices of a ComfyUI list entry: the old format is [[choices...], {...}], the new one ["COMBO", {"options": [choices...], ...}]."""
    if isinstance(entry, list) and entry:
        if isinstance(entry[0], list):
            return entry[0]
        if entry[0] == "COMBO" and len(entry) > 1 and isinstance(entry[1], dict):
            return entry[1].get("options") or []
    return []


def list_models(forcer=False):
    """Return the installed models: from the ComfyUI API if it runs (what it really sees), else by reading the folder.

    The result is {source, modeles: {kind: [names]}}.
    """
    cached_at, value = CACHE["modeles"]
    if not forcer and value is not None and time.time() - cached_at < 10:
        return value
    models, source = {}, "aucune"
    for kind, call_name in NODES.items():
        reply = addons.call(IDENT, call_name, timeout=6)
        if reply["ok"]:
            source = "api"
            names = _options((reply["extrait"] or {}).get("liste"))
            if names:
                models[kind] = [str(n) for n in names][:2000]
    if source == "aucune":
        folder = folder_comfy()
        if folder and valid_folder(folder):
            models, source = _scan_folder(folder), "dossier"
    for old, new in ALIAS.items():
        if old in models:
            models[new] = sorted(set(models.get(new, []) + models.pop(old)))
    value = {"source": source, "modeles": models}
    CACHE["modeles"] = (time.time(), value)
    return value


def usable_models():
    """Return [{nom, genre, famille}]: the checkpoints ("image" workflow) and the diffusion models of a known family.

    The others are not offered: Lutin would not know how to run them.
    """
    models = list_models().get("modeles", {})
    usable = [{"nom": n, "genre": "checkpoint", "famille": _t("Checkpoint")} for n in models.get("checkpoints", [])]
    for n in models.get("diffusion_models", []):
        key = family_of(n)
        if key:
            usable.append({"nom": n, "genre": "diffusion", "famille": family_label(key)})
    return usable


def unusable_models():
    """Return the diffusion models of an unknown family (no workflow for them)."""
    return [n for n in list_models().get("modeles", {}).get("diffusion_models", []) if not family_of(n)]


def engines():
    """Return what Lutin can produce: {type: [engines]}.

    Image always has bundled engines; video and sound only have some if the user pasted a workflow (keys "video..." and
    "son...").
    """
    workflows = addons.stream(IDENT).get("workflows") or {}
    result = {"image": sorted({"Checkpoint"} | {family_label(c) for c, _ in known_families() if c in workflows})}
    for type_ in ("video", "son"):
        result[type_] = sorted(k for k in workflows if k == type_ or k.startswith(type_ + "_"))
    return result


def choices(cle):
    """Return the values of a setting with a dynamic drop-down list (`addons.decrire`).

    The model to use is "automatic" or one of the models Lutin can run.
    """
    if cle != "modele":
        return None
    return [["", _t("Automatique (le premier installé, ou celui que Lutin choisit selon ta demande)")]] + [
        [m["nom"], "{} — {}".format(m["nom"], m["famille"])] for m in usable_models()
    ]


def adapt_tool(outil):
    """Return a copy of the comfy_generer tool that offers only what works: the types that have a workflow, and the models Lutin can run."""
    import copy

    adapted = copy.deepcopy(outil)
    props = adapted["function"]["parameters"]["properties"]
    types = [t for t, m in engines().items() if m]
    props["type"] = {
        "type": "string",
        "enum": types,
        "description": _t("Ce qu'il faut générer (défaut : image). Seuls les types disponibles sont proposés."),
    }
    names = [m["nom"] for m in usable_models()]
    if names:
        setting = str(addons.settings(IDENT).get("modele") or "").strip()
        props["modele"] = {
            "type": "string",
            "description": _t("Nom exact d'un de ces modèles (les autres ne fonctionnent pas) : {}.").format(
                ", ".join(names[:30]) + (" …" if len(names) > 30 else "")
            )
            + (
                _t(
                    " L'utilisateur a choisi « {} » dans ses réglages : ne propose un autre modèle que s'il l'a demandé."
                ).format(setting)
                if setting
                else ""
            ),
        }
    return adapted


def text_models():
    """Return the installed models as text for the language model."""
    listing = list_models()
    if listing["source"] == "aucune":
        return _t(
            "ComfyUI ne répond pas et aucun dossier d'installation n'est réglé : impossible de lister les modèles."
        )
    lines = [
        _t("Modèles installés (lus {}) :").format(
            _t("dans ComfyUI") if listing["source"] == "api" else _t("dans le dossier d'installation")
        )
    ]
    for kind, names in listing["modeles"].items():
        lines.append(
            "- {} ({}) : {}".format(kind, len(names), ", ".join(names[:40]) + (" …" if len(names) > 40 else ""))
        )
        if kind == "diffusion_models":
            lines.append(
                "  "
                + _t("Famille reconnue : ")
                + ", ".join("{} → {}".format(n, family_of(n) or _t("inconnue")) for n in names[:15])
            )
    if len(lines) == 1:
        lines.append(_t("(aucun modèle trouvé)"))
    return "\n".join(lines)


FAMILY_LABELS = {"image_flux": "Flux", "image_qwen": "Qwen-Image", "image_zimage": "Z-Image"}


def known_families():
    """Return the model families Lutin can run.

    They are the bundled ones (Flux, Qwen-Image, Z-Image) and those the user adds in the stream, IF the workflow of the
    same name exists:
    {"familles": {"image_hidream": ["hidream"]}, "workflows": {"image_hidream": {...}}, "ressources": {"image_hidream": {...}}}.
    """
    stream_config = addons.stream(IDENT)
    workflows = stream_config.get("workflows") or {}
    added = []
    for key, words in (stream_config.get("familles") or {}).items():
        if isinstance(words, list) and str(key) in workflows:
            added.append((str(key), tuple(str(word).lower() for word in words if str(word).strip())))
    # The user's own first: they can replace a bundled family.
    return (*added, *FAMILIES)


def family_label(cle):
    """Return the display label of a family key."""
    return FAMILY_LABELS.get(cle) or str(cle).replace("image_", "").replace("_", " ").strip().title()


def family_of(nom):
    """Return the family of a diffusion model from its file name, or "".

    That is "image_flux", "image_qwen", "image_zimage", or a family added by the user.
    """
    lowered = str(nom).lower()
    for key, mots in known_families():
        if any(m in lowered for m in mots):
            return key
    return ""
