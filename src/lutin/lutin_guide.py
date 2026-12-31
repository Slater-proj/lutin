"""The assistant of Lutin: which setting answers a need, what it holds now, and the change a person accepts with one press.

Two callers. When a turn meets a limit (an answer too long for its window, a model too big for the card), Lutin says so and
offers the change itself: `longer`, `lighter`, `calmer`. And when a person asks the model about Lutin, the model has the tool
`aide_lutin`: it searches the settings by words, and may offer one.

An offer changes nothing. It is what the page shows beside a message, `{setting, value, before, scope, name, why, then}`, with a
button: the person presses it, and the page writes the setting as if they had gone to its screen. What widens power or lowers a
safeguard (`api_v1.configuration.TOOL_SAFETY`) is never offered by a model: it only says where it is.

What a turn said of a problem is kept on the last message of the conversation (`SAID`), so that it is still there when the
person comes back to it.
"""

from __future__ import annotations

import json
import re
import unicodedata
from functools import lru_cache
from pathlib import Path

from . import i18n
from .core_proxy import lazy_core as _m  # core imports this module back: see core_proxy
from .i18n import t as _t

TOOL = "aide_lutin"
ASKED = "aide_lutin"  # in the conversation: it asked about Lutin once, its model keeps the tool from then on
SAID = "said_by_lutin"  # in a stored message: [{kind, text, advice?, engine?, refusal?}]
SAID_MAX, SAID_LONGEST = 6, 2000
FILE = Path(__file__).resolve().parent / "data" / "settings_guide.json"
WINDOWS = (8192, 16384, 24576, 32768, 49152, 65536, 98304, 131072)
FOUND_MAX = 6

# Where the rest of Lutin is, for a question that no setting answers.
SCREENS = (
    ("#/models", "Modèles", "Models", "télécharger choisir supprimer modèle moteur ollama llama.cpp mise à jour"),
    (
        "#/models/online",
        "Modèles › En ligne",
        "Models › Online",
        "clé api claude gemini openai mistral en ligne payant gratuit internet",
    ),
    ("#/journal/budget", "Journal › Budget", "Journal › Budget", "budget dollars dépense prix coût limite mois"),
    (
        "#/journal/permissions",
        "Journal › Autorisations",
        "Journal › Permissions",
        "autoriser projet envoyer internet confidentialité sortir",
    ),
    (
        "#/machines/health",
        "Machines › État et santé",
        "Machines › Health",
        "carte graphique mémoire vram ram décharger libérer ressources processeur",
    ),
    ("#/memory", "Mémoire", "Memory", "souvenir note retenir documents mémoire"),
    ("#/extensions", "Extensions", "Extensions", "skill connecteur module extension boutique mcp"),
    ("#/automations", "Automatisations", "Automations", "tâche planifiée horaire automatique tous les jours"),
    ("#/settings/data", "Réglages › Données", "Settings › Data", "sauvegarde restaurer exporter disque stockage"),
    (
        "#/settings/safety",
        "Réglages › Sécurité",
        "Settings › Safety",
        "accord hors ligne corbeille annuler instantané sécurité",
    ),
)
ABOUT = re.compile(
    r"\blutin\b|\br[ée]glages?\b|\bparam[èe]tres? (?:de|du|dans|à)\b|\bfen[êe]tre de contexte\b|\bcontext (?:window|size|length)\b"
    r"|\btaille du contexte\b|\bnum_ctx\b|\b(?:d[ée]charge[rz]?|unload)\b.{0,30}\b(?:mod[èe]le|model)\b|\byour settings\b"
    r"|\b(?:te |t')d[ée]charge[rzs]?\b|\bunload yourself\b"
    r"|\b(?:tu|you|mod[èe]le|model)\b[^.?!\n]{0,30}\b(?:toujours|encore|still) (?:charg[ée]e?|loaded|(?:en|in) (?:m[ée]moire|memory|vram|ram))\b",
    re.IGNORECASE,
)


# Words that say nothing of the setting wanted, and others than its own for the one that is wanted most.
EMPTY = re.compile(
    r"(?:lutin|les|des|une|est|sont|pas|que|qui|quoi|pour|dans|avec|sur|sans|mon|mes|ton|tes|son|ses|"
    r"mais|dois|doit|bout|moment|non|oui|peux|peut|via|comment|quand|plus|tout|tous|the|you|your|and|"
    r"for|with|does|how|what|when|this|that|toujours|encore|still|normalement|faire|fait)"
)
UNLOAD = re.compile(
    r"d[ée]charg|\bunload|\btimeout\b|\b(?:en|in) (?:m[ée]moire|memory|vram|ram)\b|\blib[ée]r", re.IGNORECASE
)


@lru_cache(maxsize=1)
def settings():
    """Every setting of the page, by its v1 name (`tools/settings_guide.py`)."""
    return json.loads(FILE.read_text(encoding="utf-8"))


def _words(name):
    return settings()[name]["en" if i18n.language() == "en" else "fr"]


def _now(name):
    from .api_v1.configuration import _settings

    return _settings(_m.settings()).get(name)


def about_lutin(text):
    """Does this request talk about Lutin itself?"""
    return bool(ABOUT.search(str(text or "")[:4000]))


def facts(text):
    """What a question about Lutin needs to be answered right, before the model says anything: the settings and the screens its
    words name, as they are now. Without it, a model asked whether it leaves the memory says what it believes of itself. « » when
    the request speaks of something else."""
    if not about_lutin(text):
        return ""
    found, screens = [_line(name) for name, _points in search(text)[:3]], _screens(text)
    if not found and not screens:
        return ""
    return _t(
        "[À propos de Lutin, le programme qui te fait tourner (vrai maintenant, réponds avec cela) :\n{}\nQuand la personne parle de « toi » en mémoire, il s'agit du modèle chargé dans la carte ou la mémoire vive de sa machine, pas de l'historique.]"
    ).format("\n".join([*found, *([_t("Écrans utiles : {}").format(" ; ".join(screens))] if screens else [])]))


# --------------------------------------------------------------------------- what Lutin offers by itself


def offer(name, value, why, then="", scope="everywhere", before=None):
    """One change to accept. `then`: what the page does once it is written, `continue` (the work goes on) or `again` (the same
    request is sent again). `scope`: `conversation` for an option of this one alone, `model` for the model in use alone."""
    return {
        "setting": name,
        "value": value,
        "before": _now(name) if before is None else before,
        "scope": scope,
        "name": _words(name)[0],
        "why": why,
        "then": then,
    }


def _next_window(r):
    """The next larger window this model may have here, or 0: its own length and the memory of the machine decide."""
    from . import agent, fit_assistant

    now = int(r.get("num_ctx") or 0)
    asked = int(r.get("_num_ctx_asked") or now)
    if not now or r.get("machine") or now < asked:  # the engine or the model already gives less than the setting asks
        return 0
    wanted = next((size for size in WINDOWS if size > now), 0)
    if not wanted:
        return 0
    try:
        trained = agent.context.trained_window(r)
        if trained and wanted > trained:
            return 0
        plan = fit_assistant.plan_of_installed(agent.current_engine(r), r["modele"], wanted)
        if plan and plan.get("context") and plan["context"] < wanted:
            return 0
    except Exception as error:  # noqa: BLE001  (an estimate that fails only costs the offer)
        _m.log_event(f"Fenêtre plus grande : {error!r}")
        return 0
    return wanted


def longer(r, online, then):
    """What lets the model write more at once: `[offer]`, or `[]` when nothing here would."""
    limit = int(r.get("num_predict") or 0)
    if online:
        if limit >= 32768:
            return []
        why = _t("Le modèle pourra écrire plus d'un seul coup. Une réponse plus longue peut coûter plus cher.")
        return [offer("num_predict", 32768, why, then, "conversation", limit)]
    if limit:
        why = _t("0 veut dire sans limite : le modèle s'arrête quand il a fini.")
        return [offer("num_predict", 0, why, then, "conversation", limit)]
    window = _next_window(r)
    if not window:
        return []
    why = _t(
        "Le modèle aura plus de place pour lire et pour écrire. Il prend un peu plus de mémoire, et il est rechargé une fois."
    )
    return [offer("num_ctx", window, why, then, _reach(r), int(r["num_ctx"]))]


def _reach(r):
    """What an accepted window is for: the model in use alone when the window follows the model. One that failed would
    otherwise hold every other one to its small window."""
    chosen = _m.settings()
    same = all(r.get(key) in (None, chosen.get(key)) for key in ("moteur", "modele"))
    return "model" if chosen.get("fenetre_auto") is True and same else "everywhere"


def lighter(r, then):
    """What lets a model that lacks memory start: a smaller window."""
    now = int(r.get("num_ctx") or 0)
    smaller = next((size for size in reversed(WINDOWS) if size < now), 0)
    if not smaller or r.get("machine"):
        return []
    why = _t("Le modèle a besoin de moins de mémoire, et il garde moins de la conversation en tête.")
    return [offer("num_ctx", smaller, why, then, _reach(r), now)]


def calmer(then):
    """What stops a model that repeats itself: a light penalty."""
    now = _now("repeat_penalty")
    if isinstance(now, (int, float)) and now >= 1.1:
        return []
    why = _t("Le modèle évite de reprendre les mêmes mots. Plus haut que 1,3, le texte devient étrange.")
    return [offer("repeat_penalty", 1.1, why, then)]


# --------------------------------------------------------------------------- what a turn said, kept


def remember(said, event):
    """Add to `said` what this event of a turn must still say tomorrow: an error, a refusal to send, a notice with an offer."""
    kind = event.get("type")
    if kind == "erreur":
        line = {
            "kind": "refusal" if "refus" in event else "error",
            "text": str(event.get("texte") or "")[:SAID_LONGEST],
        }
        for source, key in (("moteur", "engine"), ("refus", "refusal"), ("advice", "advice")):
            if event.get(source):
                line[key] = event[source]
    elif kind == "info" and event.get("advice"):
        line = {"kind": "notice", "text": str(event.get("texte") or "")[:SAID_LONGEST], "advice": event["advice"]}
    else:
        return
    if line not in said:
        said.append(line)


def keep(conv, said):
    """Put what the turn said on the last message of the conversation."""
    if said and conv.get("messages"):
        conv["messages"][-1][SAID] = said[-SAID_MAX:]


def taken_up(conv):
    """A new turn begins: what was said under the request it takes up again is over."""
    if conv.get("messages") and conv["messages"][-1].get("role") == "user":
        conv["messages"][-1].pop(SAID, None)


# --------------------------------------------------------------------------- the tool of the model


def _fold(text):
    """The same words without accents or capitals."""
    return "".join(c for c in unicodedata.normalize("NFD", str(text or "")) if not unicodedata.combining(c)).lower()


def _wanted(words):
    return [word[:6] for word in re.findall(r"\w{3,}", _fold(words)) if not EMPTY.fullmatch(word)]


def search(words):
    """The settings whose name or explanation holds these words, the best first: `[(name, points)]`."""
    wanted = _wanted(words)
    found = [("keep_alive_min", 100)] if UNLOAD.search(str(words)) else []
    for name, entry in settings().items():
        title, body = _fold(" ".join([name, entry["fr"][0], entry["en"][0]])), _fold(entry["fr"][1] + entry["en"][1])
        points = sum(3 * (" " + word in " " + title) + (" " + word in " " + body) for word in wanted)
        said = _fold(words).strip()
        if said and any(_fold(entry[language][0]).startswith(said) for language in ("fr", "en")):
            points += 10  # its very name
        if points and name not in [known for known, _points in found[:1]]:
            found.append((name, points))
    return sorted(found, key=lambda pair: (-pair[1], pair[0]))[:FOUND_MAX]


def _screens(words):
    wanted = _wanted(words)
    return [
        f"{english if i18n.language() == 'en' else french} ({address})"
        for address, french, english, about in SCREENS
        if any(word in _fold(" ".join([french, english, about])) for word in wanted)
    ][:3]


def _line(name):
    entry = settings()[name]
    limits = (
        ", ".join(entry["options"])
        if entry.get("options")
        else f"{entry['min']} à {entry['max']}"
        if "min" in entry and "max" in entry
        else entry["kind"]
    )
    title, body = _words(name)
    return f"- {name} « {title} » : {body} Valeur actuelle : {json.dumps(_now(name), ensure_ascii=False)}. Valeurs : {limits}. Écran : {entry['place']}"


def _checked(name, raw, error):
    """The value of an offer, as the setting takes it; `error` raised with what is expected otherwise."""
    entry = settings()[name]
    kind, value = entry["kind"], raw
    if isinstance(raw, str) and kind != "text":
        try:
            value = json.loads(raw.strip().replace(",", ".").lower())
        except ValueError:
            value = raw.strip()
    if value is None and entry.get("nullable"):
        return None
    number = isinstance(value, (int, float)) and not isinstance(value, bool)
    if kind == "integer" and number and value == int(value):
        value = int(value)
    good = {
        "boolean": isinstance(value, bool),
        "integer": isinstance(value, int) and number,
        "number": number,
        "select": value in entry.get("options", ()),
        "text": isinstance(value, str) and len(value) <= 200,
    }.get(kind, False)
    if not good or (number and not entry.get("min", value) <= value <= entry.get("max", value)):
        raise error(_t("Valeur refusée. {}").format(_line(name)))
    return value


def answer(args, ctx, error):
    """What the tool answers to the model. With `reglage` and `valeur`: the offer is shown to the person, who decides."""
    from .api_v1.configuration import TOOL_SAFETY

    name = str(args.get("reglage") or "").strip()
    if not name:
        words = str(args.get("question") or "")
        found = [_line(entry) for entry, _points in search(words)]
        screens = _screens(words)
        if not found and not screens:
            return _t("Aucun réglage trouvé pour ces mots. Essaie d'autres mots, ou dis-le simplement.")
        return "\n".join([*found, *([_t("Écrans utiles : {}").format(" ; ".join(screens))] if screens else [])])
    if name not in settings():
        raise error(_t("Réglage inconnu. Cherche-le d'abord avec « question »."))
    if name in TOOL_SAFETY or settings()[name]["kind"] == "strings" or "valeur" not in args:
        return _line(name) + "\n" + _t("Tu ne peux pas proposer ce changement : dis à la personne où le faire.")
    value = _checked(name, args["valeur"], error)
    if value == _now(name):
        return _t("Ce réglage vaut déjà cela : {}").format(_line(name))
    why = " ".join(str(args.get("pourquoi") or "").split())[:300]
    scope = _reach({}) if name == "num_ctx" else "everywhere"
    proposed = offer(name, value, why or _words(name)[1], scope=scope)
    ctx["emit"]({"type": "info", "texte": _t("Un réglage peut aider :"), "advice": [proposed]})
    return _t(
        "Proposition montrée à la personne avec un bouton. Rien n'est changé tant qu'elle n'a pas cliqué : ne dis pas que c'est fait."
    )
