"""Lutin's language: French or English, for the interface, the command line and the server messages.

The language is chosen, in order of priority, by: the LUTIN_LANGUE variable, the `langue` setting of config.json
(« lutin language en »), then the system language (French when it starts with « fr », English otherwise).
**French is the source language of the code**: `t("texte français")` returns the text as it is when the language is
French, and its English translation otherwise (dictionary `langues/messages.en.json`). A text without translation
stays in French: never an error, but a test (`tests/test_language.py`) guarantees that every `t("…")` of the code is
translated.
"""

import json
import os
import re
import threading
from pathlib import Path
from . import app_context as _context

LANGUAGES = ("fr", "en")
FOLDER = Path(__file__).resolve().parent / "langues"
_lock = threading.RLock()  # reentrant: templates() calls dictionary()
_dictionaries = {}
_config = {"chemin": "", "mtime": None, "valeur": None}
# choice made during the guided installation, before config.json is written
_forced = {"valeur": None}


def system_language():
    """« fr » if the system is set to French, « en » otherwise."""
    for variable in ("LC_ALL", "LC_MESSAGES", "LANGUAGE", "LANG"):
        v = os.environ.get(variable, "").strip().lower()
        if v and v not in ("c", "posix"):
            return "fr" if v.startswith("fr") else "en"
    if os.name == "nt":
        try:
            import ctypes

            buffer = ctypes.create_unicode_buffer(85)
            ctypes.windll.kernel32.GetUserDefaultLocaleName(buffer, 85)
            return "fr" if buffer.value.lower().startswith("fr") else "en"
        except (OSError, AttributeError):
            pass
    try:
        import locale

        return "fr" if (locale.getlocale()[0] or "").lower().startswith("fr") else "en"
    except ValueError:
        return "en"


def _config_path():
    """The config.json to read: LUTIN_CONFIG when set, else the one of the configuration folder."""
    path = os.environ.get("LUTIN_CONFIG")
    if path:
        return Path(path)
    from . import config

    return Path(config.folders()["config"]) / "config.json"


def configured_language(chemin_config=None):
    """The setting of config.json (« fr » or « en »), or None when there is none (automatic language).

    The file is read again only when it has changed.
    """
    chemin = Path(chemin_config) if chemin_config else _config_path()
    try:
        mtime = chemin.stat().st_mtime_ns
    except OSError:
        return None
    with _lock:
        if _config["chemin"] == str(chemin) and _config["mtime"] == mtime:
            return _config["valeur"]
        try:
            v = json.loads(chemin.read_text(encoding="utf-8")).get("langue")
        except (OSError, ValueError, AttributeError):
            v = None
        v = v if v in LANGUAGES else None
        _config.update(chemin=str(chemin), mtime=mtime, valeur=v)
        return v


def language():
    """The current language: « fr » or « en »."""
    v = os.environ.get("LUTIN_LANGUE", "").strip().lower()
    if v in LANGUAGES:
        return v
    return _forced["valeur"] or configured_language() or system_language()


def force(value):
    """Set the language of the running process (None to go back to the setting).

    Used by the guided installation, which saves the configuration only at the end.
    """
    _forced["valeur"] = value if value in LANGUAGES else None


def save_language(value, chemin_config=None):
    """Save the language in config.json (« fr », « en », or « auto » to follow the system).

    Returns the effective language.
    """
    if value not in (*LANGUAGES, "auto"):
        raise ValueError(f"Langue inconnue : {value} (fr, en ou auto).")
    chemin = Path(chemin_config) if chemin_config else _config_path()
    from . import config

    # under the config.save lock; never the language alone, in place of the file
    config.update_file(chemin, {"langue": None if value == "auto" else value})
    with _lock:
        _config["mtime"] = None
    return language()


def dictionary(nom, code="en"):
    """A translation dictionary {French text: translated text} (`messages` for Python, `interface` for the web page).

    Empty when the file does not exist.
    """
    key = (nom, code)
    with _lock:
        if key not in _dictionaries:
            try:
                data = json.loads((FOLDER / f"{nom}.{code}.json").read_text(encoding="utf-8"))
            except (OSError, ValueError):
                data = {}
            _dictionaries[key] = data if isinstance(data, dict) else {}
        return _dictionaries[key]


def t(text):
    """The text in the current language. French is the source: it is returned as it is; otherwise its translation,
    or the French when the translation is missing."""
    if language() == "fr":
        return text
    return dictionary("messages").get(text, text)


_templates = {"liste": None}


def templates():
    """[(length of the fixed text, regular expression, translation, fixed pieces)], to recognise a message already
    formatted from its template (« Lutin est déjà à jour ({}). »). The most precise first.
    """
    with _lock:
        if _templates["liste"] is None:
            templates_list = []
            for fr, en in dictionary("messages").items():
                pieces = re.split(r"\{[^{}]*\}", fr)
                if len(pieces) < 2 or len("".join(pieces).strip()) < 6:
                    continue  # no variable, or too little fixed text: it would recognise anything
                templates_list.append(
                    (
                        len("".join(pieces)),
                        re.compile("(.*?)".join(re.escape(m) for m in pieces), re.S),
                        en,
                        tuple(pieces),
                    )
                )
            templates_list.sort(key=lambda x: -x[0])
            _templates["liste"] = templates_list
        return _templates["liste"]


# beyond this length it is no longer an application message, and the templates would become slow
TEMPLATE_MAX_LENGTH = 2000


def _possible(text, pieces):
    """Cheap check before the regular expression: same start and end, and the fixed pieces in order."""
    if not text.startswith(pieces[0]) or not text.endswith(pieces[-1]):
        return False
    position = len(pieces[0])
    end = len(text) - len(pieces[-1])
    for m in pieces[1:-1]:
        position = text.find(m, position, end)
        if position < 0:
            return False
        position += len(m)
    return position <= end


def translate(text):
    """Like `t()`, but also accepts a message ALREADY built with `.format()` (server errors, events, health measures).

    The exact text is looked up first, then the template that recognises it. Without a translation, the text
    stays as it is.
    """
    if not isinstance(text, str) or language() == "fr":
        return text
    messages = dictionary("messages")
    if text in messages:
        return messages[text]
    if len(text) > TEMPLATE_MAX_LENGTH:
        return text
    for _, regex, en, pieces in templates():
        if not _possible(text, pieces):
            continue
        match = regex.fullmatch(text)
        if match:
            try:
                # the groups are already text: the numeric formats (:g, :.1f) no longer apply
                return re.sub(r"\{[^{}]*\}", "{}", en).format(*(translate(g) for g in match.groups()))
            except (IndexError, ValueError, KeyError):
                return text
    return text


# The state this module keeps, declared for a new context and its conformance test (ADR 0014, stage 3).
_context.register(__name__, _dictionaries)
_context.register(__name__, _config, _forced, _templates, initial=True)
