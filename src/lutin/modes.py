"""Lutin's modes: what the "Mode" setting changes, in one place.

A mode decides three things: the tools the model receives (read, search, edit, run a command...), the instruction that tells
it how to behave, and whether automatic recalls (passages of your documents and of your older conversations added to the
prompt) are offered by default. Consent stays the same in every mode: any file change or command asks for your approval,
unless you ticked automatic approval.
"""

from .i18n import t as _t

from . import tool_table

DEFAULT = "polyvalent"

# What the research mode keeps: derived from the tool table, where each tool says what it changes.
READ_TOOLS = tool_table.research_tools()
IMAGE_TOOLS = {"etat_outil", "installer_module"}  # the optional image extension

# Mode id -> what it changes: `exclus` (tools removed), `seulement` (only these tools stay), `aucun` (no tool),
# `rappels` (automatic recalls offered by default). The keys are internal, not stored.
MODES = {
    "polyvalent": {"exclus": {"symboles"} | IMAGE_TOOLS, "rappels": False},
    "technique": {"exclus": set(), "rappels": False},
    "scenario": {"exclus": {"executer", "commande_suivie", "symboles"} | IMAGE_TOOLS, "rappels": True},
    "recherche": {"seulement": READ_TOOLS, "rappels": True},
    "discussion": {"aucun": True, "rappels": False},
    # The message sent becomes the brief of a mission run in this conversation (see mission.py). The mission's turns
    # use every tool.
    "mission": {
        "exclus": set(),
        "rappels": False,
    },
}


def mode_ids():
    """The ids of all the modes, in their order."""
    return tuple(MODES)


def is_valid(mode):
    """True if `mode` is one of the modes."""
    return mode in MODES


def without_tools(mode):
    """True for a mode that gives no tool (discussion): no connector either."""
    return bool((MODES.get(mode) or MODES[DEFAULT]).get("aucun"))


def read_only(mode):
    """True for a mode that keeps only the read tools (research): connector tools that change something are removed."""
    return "seulement" in (MODES.get(mode) or MODES[DEFAULT])


def excluded_tools(mode, all_tools):
    """The tool names to remove for this mode, among `all_tools` (the names of all the tools)."""
    entry = MODES.get(mode) or MODES[DEFAULT]
    if entry.get("aucun"):
        return set(all_tools)
    if "seulement" in entry:
        return set(all_tools) - entry["seulement"]
    return set(entry["exclus"])


def default_recalls(mode):
    """True if automatic recalls are offered in this mode when the setting says "writing and research modes"."""
    return bool((MODES.get(mode) or {}).get("rappels"))


def instruction(mode):
    """The prompt paragraph that tells the model in which mode it works."""
    if mode == "technique":
        return _t(
            "Mode TRAVAIL : tu aides à comprendre, modifier et tester les fichiers du dossier de travail. Lis avant de modifier. Fais tout ce qui est demandé et rien d'autre ; pour un grand travail, avance étape par étape avec « taches » et va jusqu'au bout sans demander si tu dois continuer. Après un changement, lance les tests ou essaie-le, lis le résultat, corrige et recommence. Dis clairement ce qui est vérifié ou non."
        )
    if mode == "scenario":
        return _t(
            "Mode ÉCRITURE : tu aides à rédiger, à reformuler et à chercher dans les documents du dossier de travail. Tu ne lances pas de commandes. Sois inventif et précis, fidèle aux documents de l'utilisateur."
        )
    if mode == "recherche":
        return _t(
            "Mode RECHERCHE (lecture seule) : tu lis, cherches et recoupes les fichiers, les documents (PDF, Word…), les notes et les anciennes conversations, puis tu réponds en citant tes sources (fichier, page). Tu ne modifies aucun fichier et tu ne lances aucune commande : si une modification serait utile, propose-la sans la faire."
        )
    if mode == "mission":
        return _t(
            "Mode MISSION LONGUE : l'utilisateur te confie un grand travail que tu mènes seul, tour après tour, avec tous tes outils, jusqu'à avoir fini et vérifié."
        )
    if mode == "discussion":
        return _t(
            "Mode DISCUSSION : tu converses sans outils. Réponds directement et simplement ; si l'utilisateur veut que tu lises ou modifies des fichiers, dis-lui de passer dans un autre mode."
        )
    return _t(
        "Mode POLYVALENT : tu es un assistant généraliste. Tu réponds aux questions, tu aides à rédiger, à analyser, à programmer et à organiser. Quand une question touche aux fichiers du dossier de travail, lis-les avant de répondre ; ne modifie rien sans nécessité. Ce que tu écris, essaie-le quand c'est possible, corrige, et dis clairement ce qui est vérifié ou non."
    )
