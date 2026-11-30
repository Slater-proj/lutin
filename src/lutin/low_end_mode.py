"""The "small machine" mode: settings suited to a machine without a graphics card or with little memory, offered in one
click (never imposed).

On a processor, rereading a large context window for every answer takes minutes, and a model's reasoning adds hundreds
of words before each answer: the two default settings, designed for a graphics card, make a small machine slow without
anything saying why. This module compares the current settings with what suits the machine and proposes to change them.
"""

from .i18n import t as _t

# Tokens: enough for a working conversation, without each answer rereading tens of thousands of tokens.
SMALL_MACHINE_CTX = 12288
# Below this, even with a card, the room for context is counted.
SMALL_BUDGET_GB = 10


def is_small(profil):
    """True for a machine without a usable graphics card, or whose usable memory is small."""
    if profil is None:
        return False
    return bool(profil.sans_gpu() or profil.budget_go() <= SMALL_BUDGET_GB)


def advice(profil, settings):
    """The list of advised changes: [{cle, actuel, conseille, texte}].

    Empty if the machine is not "small" or the settings already suit it.
    """
    if not is_small(profil):
        return []
    changes = []
    if int(settings.get("num_ctx") or 0) > SMALL_MACHINE_CTX:
        changes.append(
            {
                "cle": "num_ctx",
                "actuel": int(settings["num_ctx"]),
                "conseille": SMALL_MACHINE_CTX,
                "texte": _t(
                    "Fenêtre de contexte : {} → {} jetons. Sur cette machine, chaque réponse relit toute la conversation ; une fenêtre plus petite répond bien plus vite."
                ).format(int(settings["num_ctx"]), SMALL_MACHINE_CTX),
            }
        )
    if settings.get("reflexion"):
        changes.append(
            {
                "cle": "reflexion",
                "actuel": True,
                "conseille": False,
                "texte": _t(
                    "Réflexion : activée → coupée par défaut. La réflexion ajoute de longs paragraphes avant chaque réponse ; tu peux la rallumer conversation par conversation."
                ),
            }
        )
    return changes


def apply(profil, settings):
    """The settings to save to follow the advice (an empty dict when there is nothing to change)."""
    return {c["cle"]: c["conseille"] for c in advice(profil, settings)}
