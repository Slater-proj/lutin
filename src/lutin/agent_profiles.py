"""The profiles of the agents of a team (3.0 F.1, ADR 0051): who an agent is, what it may use and how far it may go.

A profile is `{id, name, instructions, model, tools, steps, criteria, program, budget}`:

- `tools` is a list of groups, "read" always, then "files" (write in its own copy) and "commands". It never gives more
  than a worker of a team has (`team.WORKER_TOOLS`), and the commands stay decided by the rules of the project. An agent
  without "files" gives a report instead of changes: what it changed in its copy is thrown away;
- `model` is the model it would rather have, "" for the one of the team. It is a wish: `team_room` says whether this
  machine can give it;
- `steps` is the number of answers it may take, 0 for the limit of a mission;
- `criteria` is what makes its work good, one per line: it reads them, the checks of the plan decide;
- `program` names a coding program of another maker that does the work instead of a model of Lutin (`external_agents`), ""
  otherwise; `budget` is then what one run of it may spend online, in dollars. The planner is never offered such an agent:
  the person gives it its part.

The built-in profiles are here. One the person writes is a small file of the data folder, `agents/<id>.json`; with the
id of a built-in one it replaces it, and removing it gives the built-in one back."""

from __future__ import annotations

import json
import re
from pathlib import Path

from . import external_agents, secret_detector, storage
from .core_proxy import lazy_core as _m  # core imports this module back: see core_proxy
from .i18n import t as _t

NAME = re.compile(r"^[a-z0-9][a-z0-9_-]{0,19}$")
GROUPS = ("read", "files", "commands")
FIELDS = ("name", "instructions", "model", "tools", "steps", "criteria", "program", "budget")
DEFAULT = "general"
MAX_TEXT, MAX_NAME, MAX_STEPS, MAX_PROFILES = 4000, 60, 200, 50


def _built_in():
    """The profiles of Lutin, in the language of the interface."""
    everything = ["read", "files", "commands"]
    rows = (
        ("general", _t("Généraliste"), everything, _t("Fais ta part du travail, simplement et entièrement."), ""),
        (
            "code",
            _t("Développement"),
            everything,
            _t(
                "Tu écris du code dans le style du projet : lis d'abord les fichiers voisins, change le moins possible, puis lance les contrôles."
            ),
            _t("Le code suit les conventions du projet.\nLes contrôles passent."),
        ),
        (
            "debug",
            _t("Débogage"),
            everything,
            _t(
                "Tu cherches la cause avant de corriger : reproduis le défaut, lis le code concerné, corrige la cause et non le symptôme."
            ),
            _t("La cause est nommée.\nLe défaut ne se reproduit plus."),
        ),
        (
            "docs",
            _t("Documentation"),
            ["read", "files"],
            _t("Tu écris pour quelqu'un qui découvre le projet : phrases courtes, exemples vérifiés dans le code."),
            _t("Rien n'est affirmé sans l'avoir lu dans le projet."),
        ),
        (
            "data",
            _t("Analyse de données"),
            everything,
            _t("Tu analyses des données : dis d'où vient chaque chiffre et garde le calcul dans un fichier."),
            _t("Chaque chiffre se retrouve en relançant le calcul."),
        ),
        (
            "research",
            _t("Recherche"),
            ["read"],
            _t(
                "Tu cherches dans le projet et tu ne changes rien. Ton bilan donne les faits trouvés, avec le fichier et la ligne de chacun."
            ),
            _t("Chaque fait a sa source."),
        ),
        (
            "review",
            _t("Relecture"),
            ["read", "commands"],
            _t(
                "Tu relis le travail des autres agents et tu ne changes rien. Ton bilan donne les défauts trouvés, du plus grave au moins grave, avec le fichier et la ligne, ou dit qu'il n'y en a pas."
            ),
            _t("Chaque défaut est vérifié dans le code."),
        ),
    )
    return {
        ident: {
            "id": ident,
            "name": name,
            "instructions": text,
            "model": "",
            "tools": tools,
            "steps": 0,
            "criteria": criteria,
            "program": "",
            "budget": 0,
            "builtin": True,
            "changed": False,
        }
        for ident, name, tools, text, criteria in rows
    }


def _folder() -> Path:
    return Path(_m.DATA) / "agents"


def _file(ident) -> Path:
    if not isinstance(ident, str) or not NAME.match(ident):
        raise ValueError(_t("Nom invalide : lettres minuscules, chiffres, - et _ (20 au plus)."))
    return _folder() / (ident + ".json")


def _clean(data):
    """The fields of a profile checked one by one; ValueError says which one is wrong."""
    if not isinstance(data, dict) or set(data) - set(FIELDS):
        raise ValueError(_t("Champs acceptés : {}.").format(", ".join(FIELDS)))
    name = " ".join(str(data.get("name") or "").split())
    if not name or len(name) > MAX_NAME:
        raise ValueError(_t("Donne un nom au profil ({} caractères au plus).").format(MAX_NAME))
    instructions, criteria = str(data.get("instructions") or "").strip(), str(data.get("criteria") or "").strip()
    if len(instructions) > MAX_TEXT or len(criteria) > MAX_TEXT:
        raise ValueError(_t("Texte trop long ({} caractères au plus).").format(MAX_TEXT))
    tools = data.get("tools", ["read"])
    if not isinstance(tools, list) or any(tool not in GROUPS for tool in tools):
        raise ValueError(_t("Outils possibles : {}.").format(", ".join(GROUPS)))
    steps = data.get("steps") or 0
    if isinstance(steps, bool) or not isinstance(steps, int) or not 0 <= steps <= MAX_STEPS:
        raise ValueError(_t("« {} » : une valeur de {} à {} est attendue.").format("steps", 0, MAX_STEPS))
    model = str(data.get("model") or "").strip()
    if len(model) > 200:
        raise ValueError(_t("Texte trop long ({} caractères au plus).").format(200))
    secret_detector.refuse(name, instructions, criteria)
    program, budget = str(data.get("program") or "").strip(), 0
    if program:
        program, model, budget = external_agents.clean(program, model, data.get("budget"))
        tools, steps = ["read", "files"], 0  # it has its own: what Lutin keeps of it is what it changed
    return {
        "name": name,
        "instructions": instructions,
        "model": model,
        "tools": [group for group in GROUPS if group == "read" or group in tools],
        "steps": steps,
        "criteria": criteria,
        "program": program,
        "budget": budget,
    }


def _own():
    """The profiles the person wrote; a file that is not one is left out."""
    found = {}
    for file in sorted(_folder().glob("*.json")) if _folder().is_dir() else []:
        try:
            ident = file.stem if NAME.match(file.stem) else ""
            if ident:
                found[ident] = _clean(json.loads(file.read_text(encoding="utf-8")))
                if ident == DEFAULT and found[ident]["program"]:
                    del found[ident]  # `save` refuses it: a model could then start it, and spend, without the person
        except (OSError, ValueError):
            continue
    return found


def listing():
    """Every profile, the built-in ones first."""
    profiles = _built_in()
    for ident, own in _own().items():
        builtin = ident in profiles
        profiles[ident] = {"id": ident, **own, "builtin": builtin, "changed": builtin}
    return list(profiles.values())


def get(ident):
    """The profile `ident`, the general one when there is none of this name (a plan may outlive a profile)."""
    profiles = {profile["id"]: profile for profile in listing()}
    return profiles.get(str(ident or "")) or profiles[DEFAULT]


def known(ident):
    return any(profile["id"] == ident for profile in listing())


def of_a_model(ident):
    """The profile a model may give an agent: a known one that is not a program of another maker, else the general one."""
    return ident if known(ident) and not get(ident)["program"] else DEFAULT


def writes(profile):
    return "files" in profile["tools"]


def save(ident, data):
    file, cleaned = _file(ident), _clean(data)
    if ident == DEFAULT and cleaned["program"]:
        raise ValueError(
            _t("Le profil général sert quand aucun autre n'est demandé : donne le programme à un autre profil.")
        )
    if not file.exists() and len(_own()) >= MAX_PROFILES:
        raise ValueError(_t("{} profils au plus : supprimes-en un.").format(MAX_PROFILES))
    file.parent.mkdir(parents=True, exist_ok=True)
    storage.write_atomic(file, json.dumps(cleaned, ensure_ascii=False, indent=1))
    return next(profile for profile in listing() if profile["id"] == ident)


def remove(ident):
    """Removes the person's file; False when there was none. A built-in profile comes back as it was."""
    file = _file(ident)
    if not file.is_file():
        return False
    storage.delete_file(file)
    return True
