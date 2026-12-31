"""Bounds of the numeric settings (resource guard, machine load, sampling), the functions that bring a stored value back
into them, and the model options built from the settings.

Read by `core.settings()` and re-exported by `core` under the same names.
"""

import os

from . import model_advice
from .core_proxy import lazy_core as _m  # core imports this module back: see core_proxy

REMINDER_CHOICES = ("scenario", "toujours", "jamais")
# What is left free for the rest of the PC (None: decided by what the person does on it).
RESERVE_BOUNDS = {
    "reserve_vram_go": (0.0, 256.0),
    "reserve_ram_go": (0.0, 1024.0),
    "reserve_disque_go": (0.0, 20000.0),
}
PC_USES = ("", "nothing", "office", "games")
LOAD_BOUNDS = {"num_thread": (1, 256), "garde_min": (0, 1440)}
RESOURCE_BOUNDS = {
    "seuil_ram_go": (0.5, 64.0),
    "seuil_disque_go": (1.0, 2000.0),
    "plafond_donnees_go": (0.2, 500.0),
    "limite_ram_commande_go": (0.0, 256.0),
    "budget_go": (0.0, 4096.0),
}


def clean_resources(r):
    """Monitoring thresholds: numbers within their bounds (default value when absurd)."""
    r["garde_ressources"] = bool(r.get("garde_ressources", True))
    r["liberer_si_comfy"] = bool(r.get("liberer_si_comfy", True))
    if r.get("rappels_auto") not in REMINDER_CHOICES:
        r["rappels_auto"] = "scenario"
    for key, (low, high) in RESOURCE_BOUNDS.items():
        try:
            r[key] = max(low, min(high, float(r.get(key, _m.DEFAULT_SETTINGS[key]))))
        except (TypeError, ValueError):
            r[key] = _m.DEFAULT_SETTINGS[key]
    if r.get("usage_pc") not in PC_USES:
        r["usage_pc"] = ""
    for key, (low, high) in RESERVE_BOUNDS.items():
        value = r.get(key)
        try:
            r[key] = None if value in (None, "") else max(low, min(high, float(value)))
        except (TypeError, ValueError):
            r[key] = None
    # Integers, or None = automatic.
    for key, (low, high) in LOAD_BOUNDS.items():
        v = r.get(key)
        try:
            r[key] = None if v in (None, "") else int(max(low, min(high, int(float(v)))))
        except (TypeError, ValueError):
            r[key] = None
    return r


SAMPLING_BOUNDS = {"top_p": (0.0, 1.0), "top_k": (0, 200), "min_p": (0.0, 1.0), "repeat_penalty": (0.8, 2.0)}


def clean_sampling(r):
    """Each parameter is None (automatic) or a number within its bounds."""
    for key, (low, high) in SAMPLING_BOUNDS.items():
        v = r.get(key)
        if v is None or v == "":
            r[key] = None
            continue
        try:
            v = float(v)
        except (TypeError, ValueError):
            r[key] = None
            continue
        v = max(low, min(high, v))
        r[key] = int(v) if key == "top_k" else round(v, 3)
    return r


def sampling_profile(model, reflechit):
    """Sampling settings the publishers recommend for the model family (`model_advice`), without the temperature.

    Fewer loops and drifts than with the temperature alone.
    """
    return model_advice.numbers(model, reflechit)


def model_options(r, temperature, **extra):
    """The Ollama options shared by ALL requests to the model.

    One single set of values, otherwise Ollama reloads the model between two requests (slow, and it may run out of
    memory).
    """
    if temperature is None:  # left to Lutin: `sampling_options` gives the one of a model that thinks
        temperature = model_advice.temperature(r["modele"], False)
    from .agent import room

    options = {"num_ctx": room.wanted(r, r["num_ctx"]), "temperature": temperature}
    if r.get("num_thread"):
        options["num_thread"] = r["num_thread"]
    else:
        from .hardware import cpus_available

        limit = cpus_available()
        if 0 < limit < (os.cpu_count() or 0):
            # Container limited to N processors: Ollama does not start 18 threads on 6 processors (they would
            # get in each other's way).
            options["num_thread"] = limit
    options.update(extra)
    return options


def sampling_options(r, reflechit):
    """The model profile, then the values the user set by hand on top of it, then those of the style of this conversation."""
    options = sampling_profile(r["modele"], reflechit)
    if r.get("temperature") is None:
        options["temperature"] = model_advice.temperature(r["modele"], reflechit)
    for key in SAMPLING_BOUNDS:
        if r.get(key) is not None:
            options[key] = r[key]
    options.update(r.get("_sampling") or {})
    return options
