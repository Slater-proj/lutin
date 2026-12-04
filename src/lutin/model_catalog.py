"""The model catalogue: a data file (never code), validated before use.

Reading order: the copy fetched online (cache) if it is valid and newer, otherwise the copy shipped with the
application. A damaged or inconsistent catalogue is ignored, never applied by halves.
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
    for m in catalogue["modeles"]:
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
    return catalogue


def load(cache=None, fichier=SHIPPED_FILE):
    """The catalogue to use. `cache`: path of a copy fetched online (optional)."""
    shipped = validate(json.loads(Path(fichier).read_text(encoding="utf-8")))
    if cache and Path(cache).is_file():
        try:
            remote = validate(json.loads(Path(cache).read_text(encoding="utf-8")))
            if (remote["version"], remote.get("date", "")) > (shipped["version"], shipped.get("date", "")):
                return remote
        except (OSError, ValueError):
            pass  # damaged cache: keep the shipped copy
    return shipped


def by_id(catalogue):
    """The catalogue's models indexed by their id."""
    return {m["id"]: m for m in catalogue["modeles"]}


# The state this module keeps, declared for a new context and its conformance test (ADR 0014, stage 3).
_context.register(__name__, CAPABILITIES, keep="a read-only table (the CAPABILITIES changed is agent.ollama's)")
