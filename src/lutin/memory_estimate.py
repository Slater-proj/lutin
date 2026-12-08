"""Estimate BEFORE loading: the memory a model will take (weights + conversation + margin), where (graphics card, RAM),
and whether it will saturate the machine.

The figures come from the catalogue (file size, conversation memory per thousand tokens) and from model_selection.py;
they are ESTIMATES. The engine bench (engine_bench.py) measures the memory really taken: `gap()` compares the two, and
the gap is shown with the measurement so the estimate is never taken on trust.

Four levels, from best to worst:
- `tient`:     everything fits on the graphics card (or, without a card, in RAM with margin);
- `partiel`:   part on the card, the rest in RAM (usable, slower);
- `sature`:    it barely fits, almost nothing is left for the system: risk of slowing the whole PC;
- `trop_gros`: it does not fit: not to be loaded.

"Expert" models (few active parameters per word): `experts_preset()` computes the share of experts to leave on the
processor (llama.cpp's --n-cpu-moe) so the rest fits on the card.
Cautious mode: `cautious_mode()` says whether the machine is modest and which settings spare it (small conversation,
a single model loaded).
"""

import math

from . import model_selection
from .i18n import t as _t
from . import app_context as _context

# Free RAM we want to keep for the system (the same reserve as for the experts).
SATURATION_MARGIN_GB = model_selection.RAM_RESERVE_GB
CAUTIOUS_CTX = 8192
# Usual layer count of 30-billion expert models (an estimate: the real value is in the GGUF file).
DEFAULT_EXPERT_LAYERS = 48
# Share of the conversation memory according to the KV cache type.
KV = {"f16": 1.0, "q8_0": 0.5, "q4_0": 0.25}


def _kv_gb(model, ctx, cache="q8_0"):
    return model["kv_mo_1k"] * (ctx / 1000) / 1024 * KV.get(cache, 0.5)


def estimate(model, ctx, profil, cache="q8_0", experts_cpu=0.0):
    """{poids_go, kv_go, total_go, sur_carte_go, sur_ram_go, niveau, texte, conseils} for this catalogue model with
    this conversation on this machine.

    `experts_cpu`: the share (0 to 1) of experts left on the processor.
    """
    weights = float(model["go"])
    kv = _kv_gb(model, ctx, cache)
    total = weights + kv + model_selection.MARGIN_GB
    experts_gb = 0.0
    if experts_cpu and model.get("actifs_b") and model.get("params_b") and model["params_b"] > model["actifs_b"]:
        experts_gb = weights * (1 - model["actifs_b"] / model["params_b"]) * min(1.0, max(0.0, experts_cpu))
    result = {
        "poids_go": round(weights, 1),
        "kv_go": round(kv, 1),
        "total_go": round(total, 1),
        "cache": cache,
        "ctx": ctx,
        "conseils": [],
    }
    free_ram = (profil.ram_libre_go or profil.ram_go * 0.5) if profil is not None else 0.0
    if profil is None:
        result.update(
            sur_carte_go=None,
            sur_ram_go=None,
            niveau="inconnu",
            texte=_t("Machine pas encore détectée : je ne peux pas estimer."),
        )
        return result
    budget = profil.budget_go()
    if profil.sans_gpu():
        on_card, in_ram = 0.0, total
    else:
        on_card = min(total - experts_gb, budget)
        in_ram = total - on_card
    result.update(sur_carte_go=round(on_card, 1), sur_ram_go=round(in_ram, 1))
    if in_ram > free_ram:
        level = "trop_gros"
        text = _t(
            "Ne tient pas : il demande environ {} Go ({} sur la carte, {} en mémoire vive) et la mémoire vive libre est de {} Go."
        ).format(round(total, 1), round(on_card, 1), round(in_ram, 1), round(free_ram, 1))
    elif in_ram > max(0.0, free_ram - SATURATION_MARGIN_GB):
        level = "sature"
        text = _t(
            "Tient à peine : il demande environ {} Go et ne laisse presque rien de libre en mémoire vive ({} Go). Le PC peut ralentir."
        ).format(round(total, 1), round(free_ram - in_ram, 1))
    elif in_ram > 0.5 and not profil.sans_gpu():
        level = "partiel"
        text = _t(
            "Tient en partie sur la carte ({} Go) ; {} Go passent en mémoire vive : utilisable mais plus lent."
        ).format(round(on_card, 1), round(in_ram, 1))
    else:
        level = "tient"
        text = _t("Tient : environ {} Go ({} Go de modèle + {} Go de conversation).").format(
            round(total, 1), round(weights, 1), round(kv, 1)
        )
    result.update(niveau=level, texte=text)
    if level in ("trop_gros", "sature", "partiel"):
        result["conseils"] = advice(model, ctx, profil, cache)
    return result


def advice(model, ctx, profil, cache="q8_0"):
    """What would make the model fit: a shorter conversation, a lighter cache, and for an expert model the CPU preset."""
    tips = []
    fit = model_selection.best_context(
        model, profil.budget_go(), model_selection.ram_for_experts(profil), experts_en_ram=not profil.sans_gpu()
    )
    if fit is not None and fit[0] < ctx:
        tips.append(_t("Baisse la fenêtre de conversation à {} jetons : le modèle tiendra mieux.").format(fit[0]))
    if cache != "q4_0" and _kv_gb(model, ctx, cache) > 1.0:
        tips.append(
            _t(
                "Un cache de conversation plus léger (q4_0) économise environ {} Go, au prix d'une légère perte de précision."
            ).format(round(_kv_gb(model, ctx, cache) - _kv_gb(model, ctx, "q4_0"), 1))
        )
    preset = experts_preset(model, profil, ctx, cache)
    if preset:
        tips.append(preset["texte"])
    return tips


def experts_preset(model, profil, ctx=CAUTIOUS_CTX, cache="q8_0"):
    """For an expert model too big for the card: {part, n_cpu_moe, couches, texte}.

    The share of experts to leave on the processor (llama.cpp's --n-cpu-moe) so the rest fits on the card. None if
    it is not useful.
    """
    if (
        profil is None
        or profil.sans_gpu()
        or not model.get("actifs_b")
        or not model.get("params_b")
        or model["params_b"] <= model["actifs_b"] * 1.5
    ):
        return None
    total = model["go"] + _kv_gb(model, ctx, cache) + model_selection.MARGIN_GB
    budget = profil.budget_go()
    if total <= budget:
        return None
    experts_gb = model["go"] * (1 - model["actifs_b"] / model["params_b"])
    free_ram = profil.ram_libre_go or profil.ram_go * 0.5
    to_move = total - budget
    if to_move > experts_gb or to_move > free_ram:
        return None  # even all the experts on the processor, or the free RAM, are not enough
    share = to_move / experts_gb
    layers = DEFAULT_EXPERT_LAYERS
    n = max(1, min(layers, math.ceil(share * layers)))
    return {
        "part": round(share, 2),
        "n_cpu_moe": n,
        "couches": layers,
        "texte": _t(
            "Modèle à experts : laisse les experts de {} couches sur le processeur (--n-cpu-moe {}, estimation sur {} couches), le reste tient sur la carte. Réglages > Moteurs > llama.cpp > Réglages avancés."
        ).format(n, n, layers),
    }


def cautious_mode(profil):
    """{actif, reglages, texte}: is the machine modest (little usable memory) and which settings spare it?

    Never applied without a click.
    """
    if profil is None:
        return {"actif": False, "reglages": {}, "texte": ""}
    modest = profil.budget_go() < 8 or (profil.sans_gpu() and profil.ram_go < 16)
    if not modest:
        return {"actif": False, "reglages": {}, "texte": ""}
    return {
        "actif": True,
        "reglages": {"num_ctx": CAUTIOUS_CTX, "modeles_max": 1},
        "texte": _t(
            "Machine modeste ({} Go utilisables) : conversation limitée à {} jetons et un seul modèle chargé à la fois ménagent la mémoire."
        ).format(round(profil.budget_go(), 1), CAUTIOUS_CTX),
    }


def gap(estime_go, mesure_go):
    """Relative gap between the estimate and the bench's measure, in % of the measure (positive: overestimated).

    None if either is missing.
    """
    if not estime_go or not mesure_go:
        return None
    return round(100 * (estime_go - mesure_go) / mesure_go, 1)


# The state this module keeps, declared for a new context and its conformance test (ADR 0014, stage 3).
_context.register(__name__, KV, keep="a read-only table (the KV changed is exllamav3_catalog's)")
