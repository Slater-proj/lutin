"""Bounds of the numeric settings (resource guard, machine load, sampling), the functions that bring a stored value back
into them, and the model options built from the settings.

Read by `core.settings()` and re-exported by `core` under the same names.
"""

import os

from . import core as _m

REMINDER_CHOICES = ("scenario", "toujours", "jamais")
LOAD_BOUNDS = {"num_thread": (1, 256), "garde_min": (0, 240)}
RESOURCE_BOUNDS = {
    "seuil_ram_go": (0.5, 64.0),
    "seuil_disque_go": (1.0, 2000.0),
    "plafond_donnees_go": (0.2, 500.0),
    "limite_ram_commande_go": (0.0, 256.0),
    "budget_go": (0.0, 4096.0),
}


def clean_resources(r):
    """Seuils de surveillance : des nombres dans leurs bornes (valeur par défaut si absurde)."""
    r["garde_ressources"] = bool(r.get("garde_ressources", True))
    r["liberer_si_comfy"] = bool(r.get("liberer_si_comfy", True))
    if r.get("rappels_auto") not in REMINDER_CHOICES:
        r["rappels_auto"] = "scenario"
    for cle, (bas, haut) in RESOURCE_BOUNDS.items():
        try:
            r[cle] = max(bas, min(haut, float(r.get(cle, _m.DEFAULT_SETTINGS[cle]))))
        except (TypeError, ValueError):
            r[cle] = _m.DEFAULT_SETTINGS[cle]
    for cle, (bas, haut) in LOAD_BOUNDS.items():  # entiers, ou None = automatique
        v = r.get(cle)
        try:
            r[cle] = None if v in (None, "") else int(max(bas, min(haut, int(float(v)))))
        except (TypeError, ValueError):
            r[cle] = None
    return r


SAMPLING_BOUNDS = {"top_p": (0.0, 1.0), "top_k": (0, 200), "min_p": (0.0, 1.0), "repeat_penalty": (0.8, 2.0)}


def clean_sampling(r):
    """Chaque paramètre vaut None (automatique) ou un nombre dans ses bornes."""
    for cle, (bas, haut) in SAMPLING_BOUNDS.items():
        v = r.get(cle)
        if v is None or v == "":
            r[cle] = None
            continue
        try:
            v = float(v)
        except (TypeError, ValueError):
            r[cle] = None
            continue
        v = max(bas, min(haut, v))
        r[cle] = int(v) if cle == "top_k" else round(v, 3)
    return r


def sampling_profile(modele, reflechit):
    """Réglages d'échantillonnage conseillés par les éditeurs pour la famille du modèle (à vérifier sur la fiche de ton modèle exact) : moins de boucles et de dérives
    qu'avec la température seule. Qwen : réflexion → top_p 0,95 ; sans réflexion → top_p 0,8. Gemma : top_k 64, top_p 0,95."""
    m = str(modele).lower()
    if "qwen" in m:
        return {"top_p": 0.95 if reflechit else 0.8, "top_k": 20, "min_p": 0.0}
    if "gemma" in m:
        return {"top_p": 0.95, "top_k": 64, "min_p": 0.0}
    return {}


def model_options(r, temperature, **extra):
    """Les options Ollama communes à TOUTES les requêtes au modèle : un seul jeu de valeurs, sinon Ollama recharge le modèle entre deux requêtes (lent, et risque de manquer de mémoire)."""
    options = {"num_ctx": r["num_ctx"], "temperature": temperature}
    if r.get("num_thread"):
        options["num_thread"] = r["num_thread"]
    else:
        from .hardware import cpus_available

        limite = cpus_available()
        if 0 < limite < (os.cpu_count() or 0):
            options["num_thread"] = (
                limite  # conteneur limité à N processeurs : Ollama ne lance pas 18 fils sur 6 processeurs (ils se gêneraient)
            )
    options.update(extra)
    return options


def sampling_options(r, reflechit):
    """Profil du modèle, puis les valeurs que l'utilisateur a fixées à la main par-dessus."""
    options = sampling_profile(r["modele"], reflechit)
    for cle in SAMPLING_BOUNDS:
        if r.get(cle) is not None:
            options[cle] = r[cle]
    return options
