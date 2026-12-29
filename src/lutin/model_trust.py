"""Which models may act without asking (ADR 0059).

A model whose refusals were removed (« uncensored », « abliterated », « heretic »...) follows an order hidden in a page or a
file more readily. Such a model is not trusted by default: every command, file write and connector call asks the person,
whatever the automatic approvals of the conversation, the rules and the project say. Every other model is trusted, as in
2.2. The person changes it model by model.

This only takes freedoms away or gives back the usual rules: the commands that always ask still ask (ADR 0033).
Kept in Lutin's data folder (`model_trust.json`): what the person chose, and nothing for the others.
"""

from __future__ import annotations

import json
import re
import threading

from . import storage
from .core_proxy import lazy_core as _m  # core imports this module back: see core_proxy
from .i18n import t as _t

FILE = "model_trust.json"
_UNCENSORED = re.compile(
    r"abliterat|uncensor|decensor|huihui|dolphin|nsfw|unfilter|unalign|heretic", re.I
)  # as model_card.ts
_LOCK = threading.Lock()


def uncensored(model) -> bool:
    """Does the name of this model say that its refusals were removed?"""
    return bool(_UNCENSORED.search(str(model or "")))


# What their authors write in the name: a library is asked for each of these words, none of them finds them all.
SEARCH_WORDS = ("uncensored", "abliterated", "heretic")


def search_uncensored(words, ask):
    """`{modeles, suite}`: only the models without refusals that a library has for `words`.

    `ask(words)` asks the library and answers in that same shape, each model with an `id` or a `nom`. The most
    downloaded first when the library counts them. An answer that fails is left out as long as another one came."""
    words = str(words or "").strip()
    terms = [words] if uncensored(words) else [(words + " " + one).strip() for one in SEARCH_WORDS]
    found, more, failed = {}, False, None
    for term in terms:
        try:
            answer = ask(term)
        except (ValueError, OSError) as error:
            failed = failed or error
            continue
        more = more or bool(answer.get("suite"))
        for model in answer["modeles"]:
            name = model.get("id") or model.get("nom") or ""
            if uncensored(name):
                found.setdefault(name, model)
    if failed and not found:
        raise failed
    models = sorted(found.values(), key=lambda model: -(model.get("telechargements") or 0))
    return {"modeles": models, "suite": more}


def _stored():
    """The file: a dict, empty when there is none yet, or None when it cannot be read (damaged)."""
    path = _m.DATA / FILE
    stored = storage.read_json(path, None)
    if stored is None and not path.exists():
        return {}
    return stored if isinstance(stored, dict) and all(isinstance(value, bool) for value in stored.values()) else None


def choices() -> dict:
    """What the person chose: `{model: trusted}`. A model that is not there follows its name."""
    return _stored() or {}


def trusted(model) -> bool:
    """May this model act under the usual rules?"""
    model, stored = str(model or ""), _stored()
    if stored is None:
        return False  # a refusal of the person may have been in it: every action asks until a choice writes it again
    return stored.get(model, not uncensored(model))


def of_turn(ctx) -> bool:
    """Is the model that answers this turn trusted? A tool called without a turn has no model to doubt."""
    asked = ctx.get("model_trusted")
    return asked is None or asked()


def put(model, value) -> None:
    """Keep the person's choice. ValueError when it is not a model's name and true or false."""
    if not isinstance(model, str) or not 0 < len(model.strip()) <= 300 or not isinstance(value, bool):
        raise ValueError(_t("Champs attendus : model, trusted (vrai ou faux)."))
    with _LOCK:
        storage.write_atomic(_m.DATA / FILE, json.dumps({**choices(), model: value}, ensure_ascii=False, indent=1))
    _m.log_event("Modèle {} : {}.".format(model, "de confiance" if value else "chaque action demande un accord"))
