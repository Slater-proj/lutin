"""Who a recalled passage comes from (3.0, F.2): the person, a file, an exchange, or a model.

A recall puts side by side what the person decided, what a file says and what a model once answered. Without its origin, a
model takes its own old guess for a fact. Each passage and each note says its tier, and `rappeler` says which one wins.

The tier comes from what Lutin stored (the role of a message, the author of a note), never from the words of the text: a
model that writes « [moi] » at the start of a line stays a model."""

from __future__ import annotations

from .i18n import t as _t

# From the one that wins to the one that yields.
PERSON, FILE, EXCHANGE, MODEL = "person", "file", "exchange", "model"
TIERS = (PERSON, FILE, EXCHANGE, MODEL)
_ROLES = {"user": PERSON, "assistant": MODEL}


def of_roles(roles) -> str:
    """The tier of a piece of a conversation, from the roles of the messages it holds."""
    found = {_ROLES.get(role, MODEL) for role in roles if role}
    if len(found) > 1:
        return EXCHANGE
    return found.pop() if found else MODEL


def of_author(author: str) -> str:
    """The tier of a note, from the author of its first version (`memory_metadata.AUTHORS`): one that was imported is
    what the person brought here."""
    from . import memory_metadata

    return MODEL if author in memory_metadata.GENERATED else PERSON


def label(tier: str) -> str:
    """How the tier is written for the model, "" for an unknown one."""
    return {
        PERSON: _t("écrit par l'utilisateur"),
        FILE: _t("fichier"),
        EXCHANGE: _t("échange avec un modèle"),
        MODEL: _t("écrit par un modèle"),
    }.get(tier, "")


def rule() -> str:
    """What `rappeler` says of the tiers, once under its passages."""
    return _t(
        " Si deux passages se contredisent : ce que l'utilisateur a écrit l'emporte sur un fichier, un fichier sur ce qu'un modèle a écrit ; à égalité, le plus récent."
    )
