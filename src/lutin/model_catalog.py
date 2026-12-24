"""The model catalogue: a data file (never code), validated before use.

Reading order: the copy fetched online (cache) if it is valid and newer, otherwise the copy shipped with the
application. A damaged or inconsistent catalogue is ignored, never applied by halves.

A model has its Ollama name as `id`. Since version 8 an entry can also give `depot`, the repository of Hugging Face that
publishes it, with its `precisions` (the file of each, its size, what is read for every token and the table that can
stay on the disk: `tools/catalogue_facts.py` reads them in the files), and `licence_note`, one sentence for a licence
that is not a standard free one. The models published on Hugging Face only are listed apart, in `depots`: the versions
before 3.0 read the same file online and would offer them to Ollama, which does not have them.
"""

import json
from pathlib import Path
from . import app_context as _context

ROLES = ("polyvalent", "rapide", "creatif", "code", "vision")
LABELS = {
    "polyvalent": ("Polyvalent", "Pour tout faire au quotidien : le choix par défaut."),
    "rapide": ("Rapide", "Réponses presque immédiates, pour les questions simples."),
    "creatif": ("Créatif", "Écriture, histoires, idées et reformulations."),
    "code": ("Code", "Programmation, scripts, correction d'erreurs."),
    "vision": ("Images", "Comprend les images, captures d'écran et documents."),
}
CAPABILITIES = {"outils", "vision", "reflexion"}
REQUIRED = ("id", "nom", "phrase", "go", "params_b", "actifs_b", "ctx_max", "kv_mo_1k", "capacites", "licence", "notes")
FREE_LICENCES = ("Apache-2.0", "MIT")
PRECISION = ("nom", "fichier", "go")
SHIPPED_FILE = Path(__file__).resolve().parent / "data" / "modeles.json"


class CatalogError(ValueError):
    """The catalogue is empty, malformed or inconsistent."""


def validate(catalogue):
    """Raise CatalogError at the first defect; return the catalogue otherwise."""
    if not isinstance(catalogue, dict) or not isinstance(catalogue.get("modeles"), list) or not catalogue["modeles"]:
        raise CatalogError("catalogue vide ou mal formé")
    if not isinstance(catalogue.get("version"), int):
        raise CatalogError("numéro de version manquant")
    seen = set()
    apart = catalogue.get("depots", [])
    if not isinstance(apart, list):
        raise CatalogError("liste des dépôts mal formée")
    for m in [*catalogue["modeles"], *apart]:
        if not isinstance(m, dict):
            raise CatalogError("entrée de modèle invalide")
        for key in REQUIRED:
            if key not in m:
                raise CatalogError("{} : champ « {} » manquant".format(m.get("id", "?"), key))
        ident = m["id"]
        if not isinstance(ident, str) or not ident.strip() or ident in seen:
            raise CatalogError(f"identifiant vide ou en double : {ident!r}")
        seen.add(ident)
        if not (isinstance(m["go"], (int, float)) and 0 < m["go"] < 2000):
            raise CatalogError(f"{ident} : taille incohérente")
        if not isinstance(m["capacites"], list) or not set(m["capacites"]) <= CAPABILITIES:
            raise CatalogError(f"{ident} : capacités inconnues")
        if len(m["phrase"]) > 140:
            raise CatalogError(f"{ident} : la description doit tenir en une phrase courte (140 caractères)")
        if (
            not isinstance(m["notes"], dict)
            or not m["notes"]
            or any(
                (k not in ROLES or not isinstance(v, (int, float)) or not 0 <= v <= 10) for k, v in m["notes"].items()
            )
        ):
            raise CatalogError(f"{ident} : notes invalides")
        if "vision" in m["notes"] and "vision" not in m["capacites"]:
            raise CatalogError(f"{ident} : noté en vision sans la capacité")
        if m.get("avance") and not m.get("avertissement"):
            raise CatalogError(f"{ident} : un modèle avancé doit porter un avertissement")
        precisions = m.get("precisions", [])
        if not isinstance(precisions, list) or any(
            not isinstance(one, dict)
            or any(key not in one for key in PRECISION)
            or not all(isinstance(one.get(key, 0), (int, float)) for key in ("go", "coeur_go", "table_go"))
            or one.get("coeur_go", 0) + one.get("table_go", 0) > one["go"] + 0.2
            for one in precisions
        ):
            raise CatalogError(f"{ident} : précisions invalides")
        if (precisions or any(m is one for one in apart)) and not isinstance(m.get("depot"), str):
            raise CatalogError(f"{ident} : il manque le dépôt qui publie ses fichiers")
    return catalogue


def load(cache=None, fichier=SHIPPED_FILE):
    """The catalogue to use. `cache`: path of a copy fetched online (optional)."""
    shipped = validate(json.loads(Path(fichier).read_text(encoding="utf-8")))
    if cache and Path(cache).is_file():
        try:
            remote = validate(json.loads(Path(cache).read_text(encoding="utf-8")))
            if (remote["version"], remote.get("date", "")) > (shipped["version"], shipped.get("date", "")):
                return whole(remote)
        except (OSError, ValueError):
            pass  # damaged cache: keep the shipped copy
    return whole(shipped)


def whole(catalogue):
    """The catalogue with the models of `depots` among the others, each marked `hors_ollama`."""
    apart = [dict(model, hors_ollama=True) for model in catalogue.get("depots", [])]
    return dict(catalogue, modeles=[*catalogue["modeles"], *apart], depots=[])


def is_free(model):
    """True for a licence that lets anyone do what they want with the model."""
    return model["licence"].startswith(FREE_LICENCES)


def by_id(catalogue):
    """The catalogue's models indexed by their id."""
    return {m["id"]: m for m in catalogue["modeles"]}


# The state this module keeps, declared for a new context and its conformance test (ADR 0014, stage 3).
_context.register(__name__, CAPABILITIES, keep="a read-only table (the CAPABILITIES changed is agent.ollama's)")
