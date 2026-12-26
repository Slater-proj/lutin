"""Which catalogue models are compatible with the chosen engine, and why: the page NEVER offers a model the engine
cannot run.

A catalogue model is a name from Ollama's library (a GGUF file). Depending on the engine:
- Ollama: the library is its source; the whole catalogue fits.
- llama.cpp managed by Lutin: reads the same GGUF files (Lutin downloads them from Ollama's library, without Ollama);
  the whole catalogue fits as long as the capabilities the model needs are not "unsupported" by this engine in its grid
  (see moteurs.FONCTIONS).
- An external server (LM Studio, vLLM...): it has its own models and Lutin cannot install any; only those the server
  offers (already installed) are shown.
Each answer also carries the format (GGUF), the quantisation (the one in the name if there is one, otherwise the
library's default) and the estimated memory (model_fit.py), so the list says what it offers.
Roles (general, fast, code...) are chosen on the FILTERED catalogue: `roles_for(...)`.
"""

import re

from . import engine_capabilities, model_selection
from .i18n import t as _t
from . import app_context as _context

# Catalogue capability -> function of the engines' grid.
CAPABILITIES = {
    "outils": "outils",
    "reflexion": "reflexion",
    "vision": "vision",
}
ESTIMATION_CTX = 8192
RE_QUANT = re.compile(r"(?:^|[-_:])(q\d(?:_[a-z0-9]+)*|fp16|f16|bf16|int4|int8)$", re.I)


def quantization(ident):
    """The quantisation read in a model's name ("qwen3:8b-q8_0" -> "Q8_0"), or "par défaut".

    The default is the library's own, usually Q4_K_M.
    """
    m = RE_QUANT.search(str(ident or ""))
    return m.group(1).upper() if m else _t("par défaut")


def _feature_state(engine, feature):
    try:
        return (engine.grid() or {}).get(feature, ("non_teste", ""))
    except Exception:  # noqa: BLE001  (an unreadable grid must never hide the whole catalogue)
        return ("non_teste", "")


def evaluate(model, moteur, installes=(), profil=None):  # profil: reserved (fit to the machine stays in model_fit.py)
    """{compatible, raisons, avertissements, format, quant, memoire_go} for this catalogue model on this engine."""
    ident = model["id"]
    result = {
        "compatible": True,
        "raisons": [],
        "avertissements": [],
        "format": "GGUF",
        "quant": quantization(ident),
        "memoire_go": None,
    }
    try:
        # Weights + conversation memory (8,192 tokens, compressed cache) + margin.
        result["memoire_go"] = round(model_selection.required_memory_gb(model, ESTIMATION_CTX), 1)
    except (KeyError, TypeError):
        pass
    downloadable = moteur.downloadable() if hasattr(moteur, "downloadable") else {"genre": "ollama"}
    if downloadable.get("genre") == "aucun" and ident not in set(installes):
        result["compatible"] = False
        result["raisons"].append(_t("Ce serveur gère ses modèles lui-même : Lutin ne peut pas installer celui-ci."))
    if model.get("hors_ollama") and downloadable.get("genre") != "huggingface" and ident not in set(installes):
        result["compatible"] = False
        result["raisons"].append(
            _t("Ce modèle est publié sur Hugging Face seulement : choisis le moteur llama.cpp pour le prendre.")
        )
    for capability in model.get("capacites") or []:
        feature = CAPABILITIES.get(capability)
        if not feature:
            continue
        state, note = _feature_state(moteur, feature)
        if state == "non":
            result["compatible"] = False
            result["raisons"].append(
                _t("« {} » n'est pas pris en charge par {}.").format(capability, moteur.name)
                + (" " + note if note else "")
            )
        elif state == "non_teste":
            result["avertissements"].append(_t("« {} » n'a pas été testé avec {}.").format(capability, moteur.name))
    return result


def for_list(catalogue_modeles, moteur, installes=(), profil=None):
    """{identifier: evaluation} for the whole catalogue."""
    return {m["id"]: evaluate(m, moteur, installes, profil) for m in catalogue_modeles}


def filter_models(catalogue, moteur, installes=(), profil=None):
    """The catalogue without the incompatible models (same shape as `catalogue`).

    Roles therefore never pick a model the engine cannot run.
    """
    kept = [m for m in catalogue["modeles"] if evaluate(m, moteur, installes, None)["compatible"]]
    return dict(catalogue, modeles=kept)


# Tokens per second under which an answer feels slow to someone who opens Lutin for the first time.
EASY_SPEED = 10


def roles_for(profil, catalogue, moteur, installes=(), depots=False, easy=False):
    """{role: Choice or None} on the catalogue filtered by this engine.

    Roles belong to each engine. Each model is judged by the placement planner, in the precision that suits the machine:
    where its parts go and how fast it answers. `depots`: the caller can take a model in its repository of Hugging Face;
    without it, the ones that are only there are left out. `easy`: a model that fits only just, or answers slowly, is left
    out too, as long as another one can take the role (the first launch downloads it without asking twice).
    """
    from . import fit_assistant

    kept = filter_models(catalogue, moteur, installes)
    if not depots:
        kept = dict(kept, modeles=[m for m in kept["modeles"] if not m.get("hors_ollama")])
    seen = {}

    def judge(model):
        if model["id"] not in seen:
            seen[model["id"]] = fit_assistant.judged(moteur, model, profil, depots)
        return seen[model["id"]]

    def at_ease(model):
        found = judge(model)
        return (
            found
            if found and not found["juste"] and found.get("disque", True) and found["vitesse"] >= EASY_SPEED
            else None
        )

    def choose(rule):
        experts = engine_capabilities.of(moteur).experts_in_ram
        return model_selection.choose(profil, kept, experts_en_ram=experts, juge=rule)

    chosen = choose(judge)
    if easy:
        chosen.update({role: found for role, found in choose(at_ease).items() if found})
    return chosen


# The state this module keeps, declared for a new context and its conformance test (ADR 0014, stage 3).
_context.register(__name__, CAPABILITIES, keep="a read-only table (the CAPABILITIES changed is agent.ollama's)")
