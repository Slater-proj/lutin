"""Choice of models according to the machine. Pure functions: same inputs, same outputs, testable without hardware.

Principle: for each role, the best-rated model that FITS in the available memory (weights + context memory). An
"expert" model (few active parameters) can keep part of its experts in RAM, if the engine can do that: what works on
every word (attention, shared weights) and the conversation stay on the card, the experts that do not fit wait in RAM.
This is flagged ("partiel").
"""

from dataclasses import dataclass

from .model_catalog import ROLES, is_free

CTX_PLAFOND, CTX_PLANCHER = 32768, 8192
# Below this, a conversation is "juste" (model_fit): an expert model then prefers to keep experts in RAM.
COMFORT_CTX = 16384
# Ollama's compute buffer.
MARGIN_GB = 0.5
# Below this, a model is not offered for the role.
SCORE_THRESHOLD = 5
# "Rapide" is ticked by default only if it is light.
SMALL_GB = 5.0
# What a predicted speed (tokens per second) under each limit costs a model: a better answer is no use if it is not read.
SLOW = ((4, 60), (8, 30), (15, 15), (25, 5))
# Free RAM left to the system and to Lutin when experts wait there.
RAM_RESERVE_GB = 2.0


@dataclass
class Choice:
    """A model picked for a role, with the context it can hold and where it fits (gpu, partiel or cpu)."""

    modele: dict
    num_ctx: int
    memoire_go: float
    tient: str  # gpu | partiel | cpu
    role: str

    @property
    def id(self):
        return self.modele["id"]


def required_memory_gb(model, num_ctx, cache_compresse=True):
    """Weights + context memory + margin.

    The context memory is halved if the cache is compressed to q8, Lutin's default setting.
    """
    context = model["kv_mo_1k"] * (num_ctx / 1000) / 1024 * (0.5 if cache_compresse else 1.0)
    return model["go"] - table_gb(model) + context + MARGIN_GB


def table_gb(model):
    """The table of a model that is read on the disk (Qwen 4): it asks no memory. As much as in its lightest precision."""
    return min((one.get("table_go", 0) for one in model.get("precisions") or []), default=0)


def expert_share(model):
    """The share of an "expert" model's weights that are experts (0 for a dense model, or one whose active experts
    are more than a third).

    Estimated as 1 - active / total: the real share, read in the GGUF files of seven models of Ollama's registry, is a
    little larger (0.92 to 0.97, docs/modernization/LARGE_MODELS.md): the estimate leaves a little more on the card than
    needed, never less.
    """
    params, active = model.get("params_b") or 0, model.get("actifs_b") or 0
    if params <= 0 or active <= 0 or active * 3 > params:
        return 0.0
    return 1 - active / params


def ram_for_experts(profil):
    """The free RAM where experts can wait on this machine.

    The measured one (half of the memory if the measure is missing), and none when the person fixed the models' memory
    themselves: that figure is then a ceiling for the whole model (machine shared with other services).
    """
    imposed = getattr(profil, "budget_impose", None)
    if callable(imposed) and imposed():
        return 0.0
    return profil.ram_libre_go or profil.ram_go * 0.5


def ram_when_quiet(profil):
    """The RAM where experts can wait once the other programs are closed: a model to choose is judged on the machine, not
    on what is open at this moment. A quarter stays for the system and what the person keeps running."""
    now = ram_for_experts(profil)
    return max(now, profil.ram_go * 0.75) if now else now


def experts_split(model, num_ctx, budget_go, ram_libre_go):
    """For an expert model that does not fit on the card: (memory needed, GB on the card, GB in RAM) if it fits, else None.

    The card keeps what is not an expert, the conversation and the margin, then fills with experts up to its budget; the
    rest of the experts go to RAM, which must keep RAM_RESERVE_GB free. `ram_libre_go`: the free RAM measured on the
    machine.
    """
    share = expert_share(model)
    if not share:
        return None
    needed = required_memory_gb(model, num_ctx)
    base = needed - (model["go"] - table_gb(model)) * share  # everything except the experts: it must be on the card
    in_ram = max(0.0, needed - budget_go)
    if base > budget_go or in_ram > max(0.0, ram_libre_go - RAM_RESERVE_GB):
        return None
    return needed, needed - in_ram, in_ram


def best_context(model, budget_go, ram_libre_go=0.0, experts_en_ram=True):
    """(num_ctx, memory needed, 'gpu'|'partiel') of the largest context that fits, or None.

    `experts_en_ram`: the engine can keep the experts of an expert model in RAM (`experts_in_ram` ability); otherwise a
    model that does not fit on the card does not fit.
    """
    ceiling = min(CTX_PLAFOND, model["ctx_max"])
    on_card = None
    ctx = ceiling
    while ctx >= min(CTX_PLANCHER, ceiling):
        needed = required_memory_gb(model, ctx)
        if needed <= budget_go:
            on_card = ctx, needed, "gpu"
            break
        ctx //= 2
    if on_card is not None and (on_card[0] >= COMFORT_CTX or not experts_en_ram or not expert_share(model)):
        return on_card
    if not experts_en_ram:
        return None
    # The conversation takes room on the card, which pushes experts into RAM: the longest one that still fits. An expert
    # model that would fit on the card only with a short conversation gains here: a few experts in RAM cost little, a
    # conversation of 8,192 tokens costs a lot.
    floor = COMFORT_CTX if on_card is not None else min(CTX_PLANCHER, ceiling)
    ctx = ceiling
    while ctx >= floor:
        split = experts_split(model, ctx, budget_go, ram_libre_go)
        if split is not None:
            return ctx, split[0], "partiel"
        ctx //= 2
    return on_card


def _planned_score(model, role, planned):
    """The score of a model whose place and speed on this machine are known (`fit_assistant.judged`)."""
    speed = planned["vitesse"]
    score = model["notes"].get(role, 0) * 10
    # Fast: the speed; the others: the biggest, up to a point.
    score += min(speed, 100) * 0.2 if role == "rapide" else min(planned["go"], 40) * 0.1
    score -= next((cost for limit, cost in SLOW if speed < limit), 0)
    if planned["juste"]:
        score -= 10
    return score if is_free(model) else score - 3


def _score(model, role, fits, budget_go):
    rating = model["notes"].get(role, 0)
    score = rating * 10
    size = model["go"]
    # Fast: the lightest at equal rating; the others: the biggest that fits.
    score += -size * 0.2 if role == "rapide" else size * 0.1
    if fits == "partiel":
        score -= 15
    if role == "rapide" and model["actifs_b"] < model["params_b"] / 3:
        score += 3  # an expert model answers fast
    return score


def choose(profil, catalogue, experts_en_ram=True, juge=None):
    """{role: Choice or None}.

    Models marked "advanced" (unfiltered) are NEVER chosen automatically: they are picked by hand (see `list_models`).
    `experts_en_ram`: the engine can keep experts in RAM (see best_context). `juge(model)`: the placement planner, when
    the engine is known: {num_ctx, memoire_go, tient, vitesse, go, juste}, or None for a model that cannot run here.
    """
    budget = profil.budget_go()
    cpu = profil.sans_gpu()
    free_ram = ram_when_quiet(profil)
    result, judged = {}, {}
    for role in ROLES:
        best, best_score = None, None
        for m in catalogue["modeles"]:
            if m.get("avance"):
                continue
            if "outils" not in m["capacites"] or m["notes"].get(role, 0) < SCORE_THRESHOLD:
                continue
            if role == "vision" and "vision" not in m["capacites"]:
                continue
            if juge is not None:
                if m["id"] not in judged:
                    judged[m["id"]] = juge(m)
                planned = judged[m["id"]]
                if planned is None:
                    continue
                score = _planned_score(m, role, planned)
                if best_score is None or score > best_score:
                    where = "cpu" if cpu else planned["tient"]
                    best, best_score = Choice(m, planned["num_ctx"], planned["memoire_go"], where, role), score
                continue
            fit = best_context(m, budget, free_ram, experts_en_ram=experts_en_ram and not cpu)
            if fit is None:
                continue
            ctx, needed, fits = fit
            if cpu:
                fits = "cpu"
            score = _score(m, role, fits, budget)
            if best_score is None or score > best_score:
                best, best_score = Choice(m, ctx, round(needed, 1), fits, role), score
        result[role] = best
    return result


def default_choice(choix):
    """The roles ticked at the start: Polyvalent, plus Rapide if it is different and light.

    The others are picked by hand (a model is several GB).
    """
    ticked = []
    if choix.get("polyvalent"):
        ticked.append("polyvalent")
    fast = choix.get("rapide")
    if fast and (not choix.get("polyvalent") or fast.id != choix["polyvalent"].id) and fast.modele["go"] <= SMALL_GB:
        ticked.append("rapide")
    return ticked


def to_download(choix, roles, deja_installes=()):
    """(list of distinct models, total in GB) for the requested roles, without counting again what is already there."""
    seen, models, total = set(), [], 0.0
    for role in roles:
        choice = choix.get(role)
        if choice and choice.id not in seen and choice.id not in deja_installes:
            seen.add(choice.id)
            models.append(choice)
            total += choice.modele["go"]
    return models, round(total, 1)


def list_models(profil, catalogue, avance=False, experts_en_ram=True):
    """Every catalogue model with how it stands on this machine (the "Other models" list).

    Advanced ones appear only if the user opened the option.
    """
    budget, cpu = profil.budget_go(), profil.sans_gpu()
    free_ram = ram_when_quiet(profil)
    result = []
    for m in catalogue["modeles"]:
        if m.get("avance") and not avance:
            continue
        fit = best_context(m, budget, free_ram, experts_en_ram=experts_en_ram and not cpu)
        result.append(
            {
                "modele": m,
                "tient": None if fit is None else ("cpu" if cpu else fit[2]),
                "memoire_go": None if fit is None else round(fit[1], 1),
            }
        )
    return sorted(result, key=lambda entry: (entry["tient"] is None, -entry["modele"]["go"]))
