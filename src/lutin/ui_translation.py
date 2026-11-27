"""Translation of the texts Lutin writes itself in its JSON answers and response events (never the conversation).

Re-exported by `core` under the same names.
"""

from . import i18n as _i18n
from .i18n import translate as _tr

UI_TEXT_KEYS = {
    "erreur",
    "raison",
    "message",
    "nom",
    "valeur",
    "conseil",
    "detail",
    "phrase",
    "avertissement",
    "etape",
    "ancien_nom",
}  # textes écrits par Lutin (jamais le contenu des conversations ni des fichiers)


def translate_json(objet, cle=""):
    """Traduit, dans une réponse JSON, les textes que Lutin a écrits lui-même (messages d'erreur, mesures de santé, descriptions de modèles…) quand la langue n'est pas le français."""
    if isinstance(objet, dict):
        return {k: translate_json(v, k) for k, v in objet.items()}
    if isinstance(objet, list):
        return [translate_json(v, cle) for v in objet]
    if isinstance(objet, str) and cle in UI_TEXT_KEYS:
        return _tr(objet)
    return objet


def translate_event(e):
    """Évènements du flux de réponse : seuls les messages de Lutin (info, erreur, accord, état) sont traduits, jamais le texte du modèle."""
    if (
        not isinstance(e, dict)
        or e.get("type") not in ("info", "erreur", "approbation", "etat")
        or _i18n.language() == "fr"
    ):
        return e
    return dict(e, **{k: _tr(e[k]) for k in ("texte", "titre") if isinstance(e.get(k), str)})
