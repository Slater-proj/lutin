"""Auxiliary models per function (V2 PROVIDER-003): the pure part.

A conversation has one main model. The small jobs around it (keeping the progress sheet, writing a summary or a title,
turning a request into a web query, describing an image, judging, ranking, extracting) can go to a smaller or a local
model, one per function, set in the settings page. This module holds what needs no engine: the functions, how the setting
is cleaned and which entry applies. Choosing the engine and calling it (and falling back to the main model) is
`lutin.agent.engine.side_choices` and `side_chat`.

The setting `modeles_annexes` (v1 `auxiliary_models`) is a dictionary {function: entry}. An entry is a model name of the
main engine, or "engine:model" to name another engine (a local one when the main engine is remote). An empty or absent
entry means: the general auxiliary model (`modele_annexe`), and when that one is empty too, the main model. Nothing is
chosen by default, as before: two loaded models need memory.
"""

import re

# The functions an auxiliary model can serve, with where they are used. `memory`, `curation` and `ranking` have no model
# call in Lutin yet: the entry is kept and resolved so that the code that adds one takes the person's choice from
# `side_chat` instead of the main model. `judge` and `extraction` read what the person was told does not leave: they go
# through `near_chat`, which asks no model of the Internet, and so does the request prepared for an online model
# (`summaries`, agent/brief.py).
COMPRESSION = "compression"  # the scribe that keeps the progress sheet (what lets old messages be removed)
SUMMARIES = "summaries"  # the handover document and the proposed title
SEARCH = "search"  # the request turned into a web search query
VISION = "vision"  # a model that reads images, used when the main model cannot
MEMORY = "memory"  # memory consolidation
CURATION = "curation"  # the curator's proposals
JUDGE = "judge"  # rereading an answer (agent/self_check.py)
RANKING = "ranking"  # ordering candidates (notes, files, results)
EXTRACTION = "extraction"  # the useful passages of a long document (agent/long_reading.py)
FUNCTIONS = (COMPRESSION, SUMMARIES, SEARCH, VISION, MEMORY, CURATION, JUDGE, RANKING, EXTRACTION)

SETTING = "modeles_annexes"
GENERAL = "modele_annexe"
# What a model name may be made of (the same rule as the main model and the general auxiliary model).
VALID_ENTRY = re.compile(r"^[A-Za-z0-9_./:-]{1,100}$")

# Where the model of a call came from.
FROM_FUNCTION, FROM_GENERAL, FROM_MAIN = "function", "general", "main"
# Why an entry was not used (the main model answers instead).
NOT_CONFIGURED, OFFLINE, MISSING = "not_configured", "offline", "missing"
POLICY = "policy"  # what the project lets leave does not reach that engine (lutin.outbound_policy)


def clean(value):
    """The setting as it is stored: only the known functions, each with a valid entry; anything else is dropped."""
    if not isinstance(value, dict):
        return {}
    kept = {}
    for function in FUNCTIONS:
        entry = value.get(function)
        entry = entry.strip() if isinstance(entry, str) else ""
        if entry and VALID_ENTRY.match(entry):
            kept[function] = entry
    return kept


def entry_for(settings, function):
    """(entry, source) for a function: its own entry, else the general one, else ("", FROM_MAIN)."""
    own = clean(settings.get(SETTING) if isinstance(settings, dict) else None).get(function)
    if own:
        return own, FROM_FUNCTION
    general = str((settings or {}).get(GENERAL) or "").strip()
    if general:
        return general, FROM_GENERAL
    return "", FROM_MAIN


def split_entry(entry, is_engine):
    """(engine id or "", model) for an entry; `is_engine(prefix)` says whether a prefix names a registered engine, so a
    model name that has a colon ("qwen3:1.7b") stays whole."""
    prefix, colon, rest = entry.partition(":")
    if colon and rest and is_engine(prefix):
        return prefix, rest
    return "", entry
