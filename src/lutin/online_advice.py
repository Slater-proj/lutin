"""Would an online model do this better? (ADR 0049, ADR 0057, roadmap D.2)

Lutin never asks a provider by itself. The model of this machine answers first, at once; then, when the request looks
beyond it, one line under the answer offers to do it again online, with the model, the reason and about what it costs. The
person chooses; the policy of the project, the card and the budget still apply after that.

`advise` is a pure function of what is known without calling any model: the kind of request (`model_router.classify`), the
size of the model that answered, and whether its answer is empty or was asked again. The size stands in for the quality of a
model on this machine, which nothing measures yet (roadmap E.5): a rule of thumb, and the reason shown says so.
"""

from __future__ import annotations

from . import model_router
from .i18n import t as _t

OFF, ECONOMY, BALANCED, QUALITY = "off", "economy", "balanced", "quality"
PRESETS = (OFF, ECONOMY, BALANCED, QUALITY)
# The size (GB in memory) from which a local model is trusted with a hard request, by preset. ECONOMY waits for a weak answer.
ENOUGH_GB = {ECONOMY: 0.0, BALANCED: 9.0, QUALITY: 40.0}
HARD = {"code", "raisonnement"}
CHARACTERS_PER_TOKEN = 3.5
ANSWER_TOKENS = 1500  # an ordinary answer: the estimate is an order of magnitude, the gate counts the real limit


def cost(price, characters):
    """About what a request of this length costs, in dollars."""
    return (characters / CHARACTERS_PER_TOKEN * price["input"] + ANSWER_TOKENS * price["output"]) / 1_000_000


def pick(offers, preset, images=False):
    """The model to offer among those the person chose: the cheapest (economy), the dearest (quality), else the middle one.
    The price is the only thing every provider says of how strong a model is. None when no price is known."""
    able = [offer for offer in offers if offer["price"] and (not images or "vision" in (offer["capabilities"] or ()))]
    if not able:
        return None
    able.sort(key=lambda offer: (offer["price"]["output"], offer["model"]))
    return able[{ECONOMY: 0, QUALITY: -1}.get(preset, len(able) // 2)]


def advise(request, *, answer, again, images, model, catalogue, preset, offers, characters):
    """`{engine, name, model, kind, reason, cost}`, or None when the answer of this machine is good enough to say nothing."""
    if preset not in ENOUGH_GB or not str(request or "").strip():
        return None
    kind, _why = model_router.classify(request, images)
    size = model_router.size_gb(model, catalogue)
    if not str(answer or "").strip():
        kind, reason = "weak", _t("ton modèle local n'a rien répondu")
    elif again:
        kind, reason = "weak", _t("tu as déjà redemandé cette réponse")
    elif kind in HARD and size is not None and size < ENOUGH_GB[preset]:
        reason = (
            _t("du code, et ton modèle local est petit ({} Go)")
            if kind == "code"
            else _t("une demande qui fait réfléchir, et ton modèle local est petit ({} Go)")
        ).format(f"{size:.0f}")
    else:
        return None
    offer = pick(offers, preset, images)
    if offer is None:
        return None
    return {
        "engine": offer["engine"],
        "name": offer["name"],
        "model": offer["model"],
        "kind": {"raisonnement": "reasoning"}.get(kind, kind),
        "reason": reason,
        "cost": round(cost(offer["price"], characters), 4),
    }
