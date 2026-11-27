"""Translation of the texts Lutin writes itself in its JSON answers and response events (never the conversation).

Re-exported by `core` under the same names.
"""

from . import i18n as _i18n
from .i18n import translate as _tr

# Keys holding texts written by Lutin (never the content of conversations or files).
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
}


def translate_json(obj, key=""):
    """Translate the texts Lutin wrote itself in a JSON answer (error messages, health measures, model descriptions...).

    Only when the language is not French.
    """
    if isinstance(obj, dict):
        return {k: translate_json(v, k) for k, v in obj.items()}
    if isinstance(obj, list):
        return [translate_json(v, key) for v in obj]
    if isinstance(obj, str) and key in UI_TEXT_KEYS:
        return _tr(obj)
    return obj


def translate_event(e):
    """Events of the response stream: only Lutin's own messages (info, error, approval, state) are translated.

    Never the model's text.
    """
    if (
        not isinstance(e, dict)
        or e.get("type") not in ("info", "erreur", "approbation", "etat")
        or _i18n.language() == "fr"
    ):
        return e
    return dict(e, **{k: _tr(e[k]) for k in ("texte", "titre") if isinstance(e.get(k), str)})
