"""Recipes: saved task templates with typed parameters and checks (V2 E-3, ADR 0025 points 5 and 5b, LEARNING-011).

A recipe is a JSON file in the data folder (`recipes/<name>.json`; the standard library has no YAML parser). It holds a
goal and instructions with typed parameters (`{{name}}`), the skills the task reads first, the tools it may use, its
success criteria, and its checks: commands Lutin runs itself when the model says the work is done. Creating a task from
a recipe fills the parameters and starts a mission (`mission.create`), which keeps the recipe's name and version.

Checks are commands like any other (ADR 0025 point 5b):
- when the task is created, each check is decided by `command_safety` in the task's folder: a refused one (hardline,
  a deny rule) refuses the task; one the rules let run (an `allow` rule, a safe read) runs without asking; any other is
  shown to the person and approved once, there (`approve`), and that exact text then runs without asking again. The
  approval is given for the filled command, so it is given when the task is created, not when the recipe is saved;
- before it runs, a check is decided again: a rule added since wins (refused, or asked again when it was not
  approved);
- each check has a timeout;
- the checks run in order and stop at the first failure; the next attempt is given the name of the failed check and a
  bounded tail of its output, and every attempt, with its results, is a `check` event of the task (`task_events`).

A recipe file never holds an approval: it can be shared with another installation, where its checks are approved
again. A text holding a hidden character (`invisible_text`, E-4) is refused, so is a check the hardline list names. A
parameter placed in a check takes a value without spaces or shell characters, so that a value cannot add a command to
the one the person reads (the decision sees the filled text anyway).

Each save of a recipe raises its `version`; the text it replaced is kept in `recipes/history/<name>.v<version>.json`.

Sub-recipes (LEARNING-011): `steps` names recipes to run inside this one, each with the values of the sub-recipe's
parameters (a value can be a placeholder of the outer recipe: `"{{module}}"` keeps its type, a longer text is
interpolated). The task is still ONE mission: the sub-recipe's goal, instructions and criteria become a numbered step of
the brief, its skills join the list, and its checks come first, in front of the outer recipe's own, so every check is
decided and approved at the creation of the task like any other. The outer recipe's `tools` govern: a sub-recipe's own
list is not added, so a sub-recipe never widens what the outer one allowed. A recipe may not name itself nor close a loop
(refused at save, through the recipes saved so far, and again when a task is created, for files edited by hand); the
nesting is at most MAX_DEPTH levels, an expansion has at most MAX_EXPANDED sub-recipes and MAX_TOTAL_CHECKS checks.
A step may name a recipe that is not saved yet; it is looked for when the task is created.

A scheduled task can name a recipe (`prepare`): the checks are decided when the task is created, the commands that
needed an approval are approved there and kept in the TASK (never in the recipe), and each run starts the recipe's
mission with only those exact commands approved.
"""

from __future__ import annotations

import json
import os
import re
import time

from . import app_context as _context
from . import command_safety, invisible_text, storage, tool_table, workspaces
from .core_proxy import lazy_core as _m  # core imports this module back: see core_proxy
from .i18n import t as _t

FORMAT = 1
TYPES = ("string", "integer", "number", "boolean", "choice")
NAME = re.compile(r"^[a-z0-9][a-z0-9-]{0,39}$")
PARAMETER = re.compile(r"^[a-z_][a-z0-9_]{0,31}$")
PLACEHOLDER = re.compile(r"\{\{\s*([^{}]*?)\s*\}\}")
SKILL = re.compile(r"^[\w .-]{1,80}$")
# A value placed in a check: a word, a path or a number, never a space or a character a shell reads.
CHECK_VALUE = re.compile(r"^[\w.,/\\:@+=-]{0,200}$")
FIELDS = (
    "format",
    "name",
    "title",
    "version",
    "goal",
    "instructions",
    "criteria",
    "skills",
    "tools",
    "parameters",
    "checks",
    "attempts",
    "hours",
    "steps",
)
STEP_FIELDS = ("recipe", "values")
PARAMETER_FIELDS = ("name", "type", "description", "required", "default", "choices")
CHECK_FIELDS = ("name", "command", "timeout")
MAX_GOAL, MAX_INSTRUCTIONS, MAX_CRITERIA = 4000, 6000, 2000
MAX_PARAMETERS, MAX_CHOICES, MAX_VALUE = 12, 30, 500
MAX_CHECKS, MAX_COMMAND = 5, 1500
TIMEOUT_DEFAULT, TIMEOUT_MAX = 300, 3600
ATTEMPTS_DEFAULT, ATTEMPTS_MAX = 3, 10
MAX_RECIPES = 200
MAX_STEPS, MAX_DEPTH, MAX_EXPANDED, MAX_TOTAL_CHECKS = 5, 3, 20, 10
# The end of a failed check's output given to the next attempt: at most these characters and lines.
TAIL_CHARS, TAIL_LINES = 2000, 40
# Tools a recipe's list never takes away: a mission must be able to end, ask, and keep its sheet. Asking for other agents
# is not one of them: the run of the team says who may.
ALWAYS_TOOLS = (frozenset(tool_table.names(tool_table.CONTROL)) - {"confier"}) | {"suivi", "taches"}
# What a check decided when the task is created.
RUN, APPROVE, REFUSED = "run", "approve", "refused"


class RecipeError(ValueError):
    """A recipe, or the values given to it, that cannot be used: `code` for programs, the message for people."""

    def __init__(self, code: str, message: str, checks: list | None = None):
        super().__init__(message)
        self.code, self.message, self.checks = code, message, checks or []


def folder():
    return _m.DATA / "recipes"


def _text(data: dict, key: str, limit: int, required: bool = False) -> str:
    value = data.get(key, "")
    if not isinstance(value, str):
        raise RecipeError("invalid_recipe", _t("« {} » doit être un texte.").format(key))
    value = value.strip()
    if required and not value:
        raise RecipeError("invalid_recipe", _t("« {} » est obligatoire.").format(key))
    if len(value) > limit:
        raise RecipeError("invalid_recipe", _t("« {} » : {} caractères au plus.").format(key, limit))
    if invisible_text.count(value):
        raise RecipeError(
            "hidden_characters",
            _t("« {} » contient {} caractère(s) invisible(s) : retire-les (ils peuvent cacher des consignes).").format(
                key, invisible_text.count(value)
            ),
        )
    return value


def _integer(data: dict, key: str, default: int, low: int, high: int) -> int:
    value = data.get(key, default)
    if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
        raise RecipeError("invalid_recipe", _t("« {} » : un nombre entier de {} à {}.").format(key, low, high))
    return value


def _typed(kind: str, value, choices=()):
    """`value` read as a parameter of type `kind`, or RecipeError. A page sends text: « 3 » is an integer there."""
    if kind == "boolean":
        if isinstance(value, bool):
            return value
        if isinstance(value, str) and value.strip().lower() in ("true", "false"):
            return value.strip().lower() == "true"
    elif kind == "integer":
        if isinstance(value, int) and not isinstance(value, bool):
            return value
        if isinstance(value, str) and re.fullmatch(r"-?\d{1,15}", value.strip()):
            return int(value.strip())
    elif kind == "number":
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return value
        if isinstance(value, str) and re.fullmatch(r"-?\d{1,15}(?:\.\d{1,15})?", value.strip()):
            return float(value.strip())
    elif kind == "choice":
        if isinstance(value, str) and value in choices:
            return value
    elif kind == "string" and isinstance(value, str) and len(value) <= MAX_VALUE and not invisible_text.count(value):
        return value
    raise RecipeError("invalid_value", _t("Valeur refusée pour un paramètre de type « {} ».").format(kind))


def _parameter(item) -> dict:
    if not isinstance(item, dict) or set(item) - set(PARAMETER_FIELDS):
        raise RecipeError("invalid_recipe", _t("Un paramètre a ces champs : {}.").format(", ".join(PARAMETER_FIELDS)))
    name = item.get("name")
    if not isinstance(name, str) or not PARAMETER.match(name):
        raise RecipeError("invalid_recipe", _t("Nom de paramètre refusé : lettres minuscules, chiffres et « _ »."))
    kind = item.get("type", "string")
    if kind not in TYPES:
        raise RecipeError("invalid_recipe", _t("Types de paramètre : {}.").format(", ".join(TYPES)))
    out = {
        "name": name,
        "type": kind,
        "description": _text(item, "description", 200),
        "required": item.get("required", True),
    }
    if not isinstance(out["required"], bool):
        raise RecipeError("invalid_recipe", _t("« required » vaut true ou false."))
    if kind == "choice":
        choices = item.get("choices")
        if (
            not isinstance(choices, list)
            or not 1 <= len(choices) <= MAX_CHOICES
            or not all(isinstance(c, str) and 0 < len(c) <= 80 and not invisible_text.count(c) for c in choices)
        ):
            raise RecipeError("invalid_recipe", _t("Un choix a de 1 à {} valeurs (textes courts).").format(MAX_CHOICES))
        out["choices"] = list(dict.fromkeys(choices))
    elif "choices" in item:
        raise RecipeError("invalid_recipe", _t("« choices » ne sert qu'au type « choice »."))
    if "default" in item:
        out["default"] = _typed(kind, item["default"], out.get("choices", ()))
    return out


def _check(item, names: set) -> dict:
    if not isinstance(item, dict) or set(item) - set(CHECK_FIELDS):
        raise RecipeError("invalid_recipe", _t("Un contrôle a ces champs : {}.").format(", ".join(CHECK_FIELDS)))
    name = _text(item, "name", 60, required=True)
    if name in names:
        raise RecipeError("invalid_recipe", _t("Deux contrôles s'appellent « {} ».").format(name))
    command = _text(item, "command", MAX_COMMAND, required=True)
    reason = command_safety.hardline(command)
    if reason:
        raise RecipeError(
            "check_refused",
            _t("Le contrôle « {} » est une commande toujours refusée sans ton accord ({}).").format(
                name, command_safety.reason_text(reason)
            ),
        )
    return {"name": name, "command": command, "timeout": _integer(item, "timeout", TIMEOUT_DEFAULT, 1, TIMEOUT_MAX)}


def _step(item, owner: str) -> dict:
    if not isinstance(item, dict) or set(item) - set(STEP_FIELDS):
        raise RecipeError("invalid_recipe", _t("Une étape a ces champs : {}.").format(", ".join(STEP_FIELDS)))
    name = item.get("recipe")
    if not isinstance(name, str) or not NAME.match(name):
        raise RecipeError("invalid_recipe", _t("Une étape nomme la recette à lancer (« ajouter-tests »)."))
    if name == owner:
        raise RecipeError("recipe_cycle", _t("Une recette ne peut pas se lancer elle-même."))
    values = item.get("values", {})
    if not isinstance(values, dict):
        raise RecipeError("invalid_recipe", _t("Les valeurs d'une étape sont un objet JSON."))
    out = {}
    for key, value in values.items():
        if not isinstance(key, str) or not PARAMETER.match(key):
            raise RecipeError("invalid_recipe", _t("Nom de paramètre refusé : lettres minuscules, chiffres et « _ »."))
        if isinstance(value, str):
            value = _text({"value": value}, "value", MAX_VALUE)
        elif not isinstance(value, (bool, int, float)):
            raise RecipeError("invalid_recipe", _t("La valeur d'un paramètre est un texte, un nombre ou true/false."))
        out[key] = value
    return {"recipe": name, "values": out}


def _steps(items, owner: str) -> list:
    if not isinstance(items, list) or len(items) > MAX_STEPS:
        raise RecipeError("invalid_recipe", _t("« steps » : une liste de {} étapes au plus.").format(MAX_STEPS))
    return [_step(item, owner) for item in items]


def normalise(data) -> dict:
    """The recipe `data` checked and completed with its defaults, or RecipeError. Pure: it reads no file."""
    if not isinstance(data, dict):
        raise RecipeError("invalid_recipe", _t("Une recette est un objet JSON."))
    unknown = sorted(set(data) - set(FIELDS))
    if unknown:
        raise RecipeError(
            "invalid_recipe",
            _t("Champs inconnus : {}. Champs acceptés : {}.").format(", ".join(unknown), ", ".join(FIELDS)),
        )
    if data.get("format", FORMAT) != FORMAT:
        raise RecipeError("invalid_recipe", _t("Format de recette inconnu (attendu : {}).").format(FORMAT))
    name = data.get("name")
    if not isinstance(name, str) or not NAME.match(name):
        raise RecipeError(
            "invalid_recipe", _t("Nom de recette : 1 à 40 lettres minuscules, chiffres ou tirets (« ajouter-tests »).")
        )
    recipe = {
        "format": FORMAT,
        "name": name,
        "title": _text(data, "title", 80) or name,
        "version": _integer(data, "version", 1, 1, 1_000_000),
        "goal": _text(data, "goal", MAX_GOAL, required=True),
        "instructions": _text(data, "instructions", MAX_INSTRUCTIONS),
        "criteria": _text(data, "criteria", MAX_CRITERIA),
        "attempts": _integer(data, "attempts", ATTEMPTS_DEFAULT, 1, ATTEMPTS_MAX),
        "hours": _integer(data, "hours", 8, 1, 72),
    }
    skills = data.get("skills", [])
    if (
        not isinstance(skills, list)
        or len(skills) > 20
        or not all(isinstance(s, str) and SKILL.match(s) for s in skills)
    ):
        raise RecipeError("invalid_recipe", _t("« skills » : une liste de 20 noms de skills au plus."))
    recipe["skills"] = list(dict.fromkeys(skills))
    tools = data.get("tools", [])
    if not isinstance(tools, list) or not all(isinstance(t, str) for t in tools):
        raise RecipeError("invalid_recipe", _t("« tools » : une liste de noms d'outils (vide : tous)."))
    unknown_tools = sorted(set(tools) - set(tool_table.TABLE))
    if unknown_tools:
        raise RecipeError("invalid_recipe", _t("Outils inconnus : {}.").format(", ".join(unknown_tools)))
    recipe["tools"] = list(dict.fromkeys(tools))
    parameters = data.get("parameters", [])
    if not isinstance(parameters, list) or len(parameters) > MAX_PARAMETERS:
        raise RecipeError(
            "invalid_recipe", _t("« parameters » : une liste de {} paramètres au plus.").format(MAX_PARAMETERS)
        )
    recipe["parameters"] = []
    for item in parameters:
        parameter = _parameter(item)
        if any(p["name"] == parameter["name"] for p in recipe["parameters"]):
            raise RecipeError("invalid_recipe", _t("Deux paramètres s'appellent « {} ».").format(parameter["name"]))
        recipe["parameters"].append(parameter)
    checks = data.get("checks", [])
    if not isinstance(checks, list) or len(checks) > MAX_CHECKS:
        raise RecipeError("invalid_recipe", _t("« checks » : une liste de {} contrôles au plus.").format(MAX_CHECKS))
    recipe["checks"] = []
    for item in checks:
        recipe["checks"].append(_check(item, {c["name"] for c in recipe["checks"]}))
    recipe["steps"] = _steps(data.get("steps", []), name)
    declared = {p["name"] for p in recipe["parameters"]}
    texts = [
        recipe["goal"],
        recipe["instructions"],
        recipe["criteria"],
        *(c["command"] for c in recipe["checks"]),
        *(v for st in recipe["steps"] for v in st["values"].values() if isinstance(v, str)),
    ]
    used = {match for text in texts for match in PLACEHOLDER.findall(text)}
    if used - declared:
        raise RecipeError(
            "invalid_recipe",
            _t("Paramètres utilisés mais non déclarés : {}.").format(", ".join(sorted(used - declared))),
        )
    return recipe


# ---- the files ----
def _path(name: str):
    if not isinstance(name, str) or not NAME.match(name):
        raise RecipeError("not_found", _t("Cette recette n'existe pas."))
    return folder() / f"{name}.json"


def load(name: str) -> dict:
    """The saved recipe `name`, checked again (a file edited by hand is read like an import), or RecipeError."""
    path = _path(name)
    try:
        data = json.loads(path.read_bytes().decode("utf-8"))
    except FileNotFoundError:
        raise RecipeError("not_found", _t("Cette recette n'existe pas.")) from None
    except (OSError, ValueError):
        raise RecipeError("invalid_recipe", _t("Le fichier de la recette « {} » est illisible.").format(name)) from None
    recipe = normalise(data)
    if recipe["name"] != name:
        raise RecipeError("invalid_recipe", _t("Le fichier « {} » porte un autre nom de recette.").format(name))
    return recipe


def listing() -> list[dict]:
    """Every recipe that reads, by name; a file that does not read is listed with its error."""
    out = []
    base = folder()
    if not base.is_dir():
        return out
    for path in sorted(base.glob("*.json")):
        try:
            out.append(load(path.stem))
        except RecipeError as error:
            out.append({"name": path.stem, "error": error.message})
    return out


def _refuse_secrets(value) -> None:
    """A recipe never holds a secret (SECURITY-008): it names one, the value stays in the settings."""
    from . import secret_detector

    if isinstance(value, dict):
        value = list(value.values())
    if isinstance(value, (list, tuple)):
        for item in value:
            _refuse_secrets(item)
    elif isinstance(value, str) and secret_detector.contains(value):
        raise RecipeError(
            "secret",
            _t(
                "Cette recette contient ce qui ressemble à une clé ou à un mot de passe : elle n'est pas gardée. Garde le secret là où il sert (la clé d'un connecteur, d'un add-on ou de la recherche web) et nomme-le seulement."
            ),
        )


def put_back(data) -> int:
    """A recipe of a backup (`work_backup`): as it was when it is no longer here, as a new version when it changed since
    (today's goes to its history), nothing when it is the same. Returns 1 when it came back. It is checked like an import."""
    recipe = normalise(data)
    if not _path(recipe["name"]).is_file():
        _refuse_secrets(recipe)
        if len(list(folder().glob("*.json"))) >= MAX_RECIPES:
            raise RecipeError("too_many", _t("{} recettes au plus : supprime-en une.").format(MAX_RECIPES))
        folder().mkdir(parents=True, exist_ok=True)
        storage.write_atomic(_path(recipe["name"]), json.dumps(recipe, ensure_ascii=False, indent=1))
        return 1
    try:
        if dict(load(recipe["name"]), version=0) == dict(recipe, version=0):
            return 0
    except RecipeError:
        pass  # today's does not read: the one of the backup takes its place
    save(recipe)
    return 1


def save(data) -> dict:
    """Creates or replaces a recipe. Its version follows the saved one (the given `version` is ignored) and the text
    it replaces goes to `history/`. Returns the saved recipe."""
    recipe = normalise(data)
    _check_graph(recipe["name"], recipe["steps"])
    _refuse_secrets(recipe)
    base = folder()
    path = _path(recipe["name"])
    previous = None
    if path.is_file():
        try:
            previous = load(recipe["name"])
        except RecipeError:
            previous = None
    elif base.is_dir() and len(list(base.glob("*.json"))) >= MAX_RECIPES:
        raise RecipeError("too_many", _t("{} recettes au plus : supprime-en une.").format(MAX_RECIPES))
    history = base / "history"
    kept = [
        int(match.group(1))
        for item in (history.glob(f"{recipe['name']}.v*.json") if history.is_dir() else [])
        if (match := re.fullmatch(re.escape(recipe["name"]) + r"\.v(\d{1,7})\.json", item.name))
    ]
    recipe["version"] = max([previous["version"] if previous else 0, *kept]) + 1
    if previous is not None:
        history.mkdir(parents=True, exist_ok=True)
        (history / f"{recipe['name']}.v{previous['version']}.json").write_bytes(path.read_bytes())
    storage.write_atomic(path, json.dumps(recipe, ensure_ascii=False, indent=1))
    return recipe


def _check_graph(name: str, steps: list) -> None:
    """RecipeError when `name` with these steps would close a loop through the recipes saved so far, or nest deeper than
    MAX_DEPTH. A step on a recipe that is not saved (or does not read) is left for the time it is used."""

    def levels(names: list, chain: tuple) -> int:
        deepest = 0
        for sub in names:
            if sub in chain:
                raise RecipeError(
                    "recipe_cycle", _t("La recette « {} » reviendrait sur elle-même par « {} ».").format(name, sub)
                )
            try:
                inner = load(sub)["steps"]
            except RecipeError:
                inner = []
            deepest = max(deepest, 1 + levels([st["recipe"] for st in inner], (*chain, sub)))
        return deepest

    if levels([st["recipe"] for st in steps], (name,)) > MAX_DEPTH:
        raise RecipeError("too_deep", _t("Des recettes dans des recettes : {} niveaux au plus.").format(MAX_DEPTH))


def delete(name: str) -> None:
    """Removes a recipe: its text joins its history, which stays (a recipe saved again under that name goes on from
    it)."""
    path = _path(name)
    if not path.is_file():
        raise RecipeError("not_found", _t("Cette recette n'existe pas."))
    try:
        version = load(name)["version"]
    except RecipeError:
        storage.delete_file(path)
        return
    history = folder() / "history"
    history.mkdir(parents=True, exist_ok=True)
    storage.replace_file(path, history / f"{name}.v{version}.json")


# ---- a task from a recipe ----
def _values(recipe: dict, values) -> dict:
    if values is None:
        values = {}
    if not isinstance(values, dict):
        raise RecipeError("invalid_value", _t("Les valeurs des paramètres sont un objet JSON."))
    declared = {p["name"]: p for p in recipe["parameters"]}
    unknown = sorted(set(values) - set(declared))
    if unknown:
        raise RecipeError("invalid_value", _t("Paramètres inconnus : {}.").format(", ".join(unknown)))
    out = {}
    for name, parameter in declared.items():
        if name in values:
            try:
                out[name] = _typed(parameter["type"], values[name], parameter.get("choices", ()))
            except RecipeError:
                raise RecipeError(
                    "invalid_value",
                    _t("« {} » attend une valeur de type « {} »{}.").format(
                        name,
                        parameter["type"],
                        (" (" + ", ".join(parameter["choices"]) + ")") if parameter["type"] == "choice" else "",
                    ),
                ) from None
        elif "default" in parameter:
            out[name] = parameter["default"]
        elif parameter["required"]:
            raise RecipeError("invalid_value", _t("Il manque la valeur de « {} ».").format(name))
        else:
            out[name] = ""
    return out


def _shown(value) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def _replace(text: str, values: dict) -> str:
    return PLACEHOLDER.sub(lambda match: _shown(values[match.group(1)]), text)


def _fill_one(recipe: dict, values) -> dict:
    """One recipe's texts and checks with the values of its parameters (typed, defaults applied), or RecipeError."""
    values = _values(recipe, values)
    for check in recipe["checks"]:
        for name in PLACEHOLDER.findall(check["command"]):
            if not CHECK_VALUE.match(_shown(values[name])):
                raise RecipeError(
                    "invalid_value",
                    _t(
                        "La valeur de « {} » va dans le contrôle « {} » : pas d'espace ni de caractère de commande (lettres, chiffres, . , / \\ : @ + = -)."
                    ).format(name, check["name"]),
                )
    return {
        "values": values,
        "goal": _replace(recipe["goal"], values),
        "instructions": _replace(recipe["instructions"], values),
        "criteria": _replace(recipe["criteria"], values),
        "checks": [dict(check, command=_replace(check["command"], values)) for check in recipe["checks"]],
    }


def _step_values(step: dict, outer: dict) -> dict:
    """The values a step gives its sub-recipe: a whole placeholder is the outer value as it is (typed), a longer text is
    interpolated."""
    out = {}
    for key, value in step["values"].items():
        if isinstance(value, str):
            whole = PLACEHOLDER.fullmatch(value.strip())
            value = outer[whole.group(1)] if whole else _replace(value, outer)
        out[key] = value
    return out


def _expand(recipe: dict, filled: dict, chain: tuple, label: str, found: list, depth: int) -> None:
    """Appends to `found` the filled sub-recipes of `recipe`, in order, each followed by its own (depth first)."""
    for number, step in enumerate(recipe["steps"], 1):
        name = step["recipe"]
        here = f"{label}{number}"
        if name in chain:
            raise RecipeError(
                "recipe_cycle", _t("La recette « {} » reviendrait sur elle-même par « {} ».").format(chain[0], name)
            )
        if depth + 1 > MAX_DEPTH:
            raise RecipeError("too_deep", _t("Des recettes dans des recettes : {} niveaux au plus.").format(MAX_DEPTH))
        if len(found) >= MAX_EXPANDED:
            raise RecipeError(
                "too_many", _t("Trop de recettes à lancer dans celle-ci ({} au plus).").format(MAX_EXPANDED)
            )
        try:
            inner = load(name)
        except RecipeError as error:
            if error.code == "not_found":
                raise RecipeError(
                    "not_found", _t("La recette « {} », que celle-ci lance, n'existe pas.").format(name)
                ) from None
            raise
        part = _fill_one(inner, _step_values(step, filled["values"]))
        found.append(
            dict(part, recipe=name, version=inner["version"], title=inner["title"], label=here, skills=inner["skills"])
        )
        _expand(inner, part, (*chain, name), here + ".", found, depth + 1)


def fill(recipe: dict, values) -> dict:
    """The recipe's texts and checks with the values of its parameters (typed, defaults applied), or RecipeError.

    With sub-recipes (`steps`): `steps` lists each filled sub-recipe (label, recipe, version, title, goal, instructions,
    criteria, values, skills), the checks are theirs first (named after them) then the recipe's own, `skills` joins
    all the lists, and `tools` is the outer recipe's."""
    filled = _fill_one(recipe, values)
    found: list = []
    _expand(recipe, filled, (recipe["name"],), "", found, 0)
    own = filled["checks"]
    checks = [
        dict(check, name=f"{part['label']}. {part['recipe']} / {check['name']}")
        for part in found
        for check in part["checks"]
    ]
    if len(checks) + len(own) > MAX_TOTAL_CHECKS:
        raise RecipeError(
            "too_many", _t("Trop de contrôles en tout ({} au plus), sous-recettes comprises.").format(MAX_TOTAL_CHECKS)
        )
    skills = list(dict.fromkeys([*recipe["skills"], *(skill for part in found for skill in part["skills"])]))
    return dict(filled, checks=[*checks, *own], steps=found, skills=skills, tools=recipe["tools"])


def brief(recipe: dict, filled: dict, checks: list) -> str:
    """The mission's brief: the goal, then what the recipe adds (and its steps), then the checks Lutin will run."""
    parts = [filled["goal"]]
    if filled["instructions"]:
        parts.append(_t("Consignes :") + "\n" + filled["instructions"])
    if filled["criteria"]:
        parts.append(_t("Critères de réussite :") + "\n" + filled["criteria"])
    for step in filled.get("steps", []):
        lines = [_t("Étape {} : {}").format(step["label"], step["title"]), step["goal"]]
        if step["instructions"]:
            lines.append(step["instructions"])
        if step["criteria"]:
            lines.append(_t("Critères de réussite :") + " " + step["criteria"])
        parts.append("\n".join(lines))
    skills = filled.get("skills", recipe["skills"])
    if skills:
        parts.append(_t("Skills à lire d'abord : {}.").format(", ".join(skills)))
    if checks:
        parts.append(
            _t(
                "Quand tu appelles mission_terminer, Lutin lance ces contrôles dans le dossier ; la mission n'est finie que s'ils passent :"
            )
            + "\n"
            + "\n".join(f"- {check['name']} : {check['command']}" for check in checks)
        )
    return "\n\n".join(parts)


def _decision(command: str, root) -> command_safety.Decision:
    from .tools.commands import _confined_path

    with _context.turn_root(root):
        return command_safety.decide(
            command, root=root, shell="cmd", confine=_confined_path, extra=_m.COMMANDS_WITHOUT_APPROVAL
        )


def status(command: str, root) -> tuple[str, str]:
    """(RUN, APPROVE or REFUSED, reason) for a check in the folder `root`, by the rules in force."""
    decision = _decision(command, root)
    if decision.effect == command_safety.HARDLINE:
        return REFUSED, _t("commande toujours refusée sans ton accord ({})").format(
            command_safety.reason_text(decision.reason)
        )
    if decision.effect == command_safety.DENY:
        return REFUSED, _t("refusée par une règle d'accord")
    if decision.effect in (command_safety.ALLOW, command_safety.READ):
        return RUN, ""
    return APPROVE, _t("une règle d'accord la demande") if decision.effect == command_safety.ASK else ""


def normalize_checks(items) -> list[dict]:
    """Checks given as a list of {name, command, timeout}, validated like a recipe's own (RecipeError). Pure."""
    if not isinstance(items, list) or len(items) > MAX_CHECKS:
        raise RecipeError("invalid_recipe", _t("« checks » : une liste de {} contrôles au plus.").format(MAX_CHECKS))
    out: list[dict] = []
    for item in items:
        out.append(_check(item, {c["name"] for c in out}))
    return out


def decide_checks(checks: list, root, approve: bool = False, approved=()) -> list[dict]:
    """Decides each check in the folder `root` by the rules in force, when something is created (a task, a goal).

    A refused check refuses the creation (RecipeError `check_refused`); one that needs an approval refuses it
    (`checks_need_approval`, with the list to read) unless `approve` is True or its exact command is in `approved`.
    Returns the checks, each with `approved`: the approval is stored by the creator and read again when it runs."""
    out, waiting = [], []
    for check in checks:
        verdict, reason = status(check["command"], root)
        if verdict == REFUSED:
            raise RecipeError(
                "check_refused", _t("Le contrôle « {} » ne peut pas tourner : {}.").format(check["name"], reason)
            )
        granted = verdict == APPROVE and (approve or check["command"] in approved)
        if verdict == APPROVE and not granted:
            waiting.append({"name": check["name"], "command": check["command"], "reason": reason})
        out.append(dict(check, approved=granted))
    if waiting:
        raise RecipeError(
            "checks_need_approval",
            _t("Ces contrôles lancent des commandes : lis-les, puis approuve-les pour démarrer la tâche."),
            waiting,
        )
    return out


def _plan(name: str, values, project: str, autonomous: bool, approve: bool, approved):
    """(recipe, filled, workspace entry, checks) for a task from the recipe `name`, or RecipeError.

    In a dry run (`autonomous` False) the checks are not run: `checks` is empty. Otherwise a refused check refuses the
    task (`check_refused`), and a check that needs an approval refuses it (`checks_need_approval`, with the list) unless
    `approve` is True or its exact filled command is in `approved` (given when a scheduled task was created)."""
    recipe = load(name)
    filled = fill(recipe, values)
    entry = workspaces.by_id(_m.read_config(), str(project or ""))
    if entry is None:
        raise RecipeError("invalid_value", _t("Choisis un de tes dossiers de travail (écran Projets)."))
    checks = decide_checks(filled["checks"], entry["chemin"], approve, approved) if autonomous else []
    return recipe, filled, entry, checks


def _recipe_mark(recipe: dict, filled: dict) -> dict:
    mark = {"name": recipe["name"], "version": recipe["version"]}
    if filled["steps"]:
        mark["steps"] = [{"name": step["recipe"], "version": step["version"]} for step in filled["steps"]]
    return mark


def start(
    name: str,
    values=None,
    project: str = "",
    *,
    approve: bool = False,
    approved=(),
    hours=None,
    autonomous: bool = True,
):
    """Creates the mission of a recipe in the project `project` and returns it.

    In a dry run (`autonomous` False) nothing runs, the checks neither: they are only named in the brief. Otherwise a
    refused check refuses the task (RecipeError `check_refused`), and the checks that need an approval refuse it
    (`checks_need_approval`, with the list) until `approve` is True (or each one is in `approved`)."""
    from . import mission, tasks

    recipe, filled, entry, checks = _plan(name, values, project, autonomous, approve, frozenset(approved))
    m = mission.create(
        recipe["title"],
        brief(recipe, filled, filled["checks"]),
        entry["id"],
        recipe["hours"] if hours is None else hours,
        autonomous,
        extra={
            "recette": _recipe_mark(recipe, filled),
            "controles": checks,
            "criteres": filled["criteria"],
            "outils": recipe["tools"],
            "tentatives": 0,
            "tentatives_max": recipe["attempts"],
        },
    )
    detail = {
        "name": recipe["name"],
        "version": recipe["version"],
        "values": filled["values"],
        "checks": [{"name": c["name"], "command": c["command"], "approved": c["approved"]} for c in checks],
    }
    if filled["steps"]:
        detail["steps"] = _recipe_mark(recipe, filled)["steps"]
    tasks.note("mission", m["id"], "recipe", detail)
    return m


def prepare(name: str, values, project: str, *, autonomous: bool = False, approve: bool = False) -> dict:
    """What a scheduled task keeps of a recipe, decided NOW (at the task's creation), or RecipeError.

    Returns {name, version, values (typed, defaults applied), autonomous, approved (the exact commands the person
    approved here), checks [{name, command, approved}]}. Nothing is started. A refused check refuses the task; a check
    that needs an approval refuses it with the list until `approve` is True. The approval belongs to the task, never to
    the recipe file."""
    recipe, filled, _entry, checks = _plan(name, values, project, autonomous, approve, frozenset())
    return {
        "name": recipe["name"],
        "version": recipe["version"],
        "values": filled["values"],
        "autonomous": bool(autonomous),
        "approved": [c["command"] for c in checks if c["approved"]],
        "checks": [{"name": c["name"], "command": c["command"], "approved": c["approved"]} for c in checks],
    }


# ---- running the checks ----
def tail(text: str) -> str:
    """The end of an output, at most TAIL_LINES lines and TAIL_CHARS characters."""
    lines = text.rstrip().splitlines()[-TAIL_LINES:]
    out = "\n".join(lines)
    return out[-TAIL_CHARS:]


def _decoded(output: bytes) -> str:
    try:
        return output.decode("utf-8")
    except UnicodeDecodeError:
        return output.decode("cp850", "replace")


def run_check(check: dict, root, stop=None) -> dict:
    """Runs one check in `root` after deciding it again; returns {name, ok, exit, seconds, reason, tail}.

    `reason`: "" when it ran to its end, "refused" (not run: a rule refuses it, or it needs an approval it was not
    given), "timeout", or "stop" (stopped by the person)."""
    from .tools import process

    command, name = check["command"], check["name"]
    with _context.turn_root(root):
        from .tools.commands import _confined_path

        decision = command_safety.decide(
            command, root=root, shell="cmd", confine=_confined_path, extra=_m.COMMANDS_WITHOUT_APPROVAL
        )
    result = {
        "name": name,
        "ok": False,
        "exit": None,
        "seconds": 0.0,
        "timeout": check["timeout"],
        "reason": "",
        "tail": "",
    }
    if decision.effect in (command_safety.HARDLINE, command_safety.DENY) or (
        decision.effect in (command_safety.ASK, command_safety.DEFAULT) and not check.get("approved")
    ):
        result["reason"] = "refused"
        result["tail"] = (
            _t("refusée par une règle d'accord")
            if decision.effect == command_safety.DENY
            else _t("commande toujours refusée sans ton accord ({})").format(decision.reason)
            if decision.effect == command_safety.HARDLINE
            else _t("elle demande ton accord, qui n'a pas été donné à la création de la tâche")
        )
        return result
    root = str(root)
    began = time.monotonic()
    if os.name == "nt" and root.startswith("\\\\"):
        # cmd.exe cannot start in a network path: pushd gives it a drive letter (as the command tool does)
        code, output, reason = process.start_process(
            f'pushd "{root}" && {command}', True, None, stop, timeout=check["timeout"]
        )
    else:
        code, output, reason = process.start_process(command, True, root, stop, timeout=check["timeout"])
    result.update(seconds=round(time.monotonic() - began, 2), exit=code, tail=tail(_decoded(output)))
    if reason == "stop":
        result["reason"] = "stop"
    elif reason == "delai":
        result["reason"] = "timeout"
    else:
        result["ok"] = code == 0
    return result


def run_checks(checks: list, root, stop=None) -> list[dict]:
    """Runs the checks in order and stops at the first that does not pass; returns their results."""
    results = []
    for check in checks:
        result = run_check(check, root, stop)
        results.append(result)
        if not result["ok"]:
            break
    return results


def how(result: dict) -> str:
    """How a failed check ended, in words."""
    if result["reason"] == "timeout":
        return _t("délai de {} s dépassé").format(result.get("timeout", "?"))
    return _t("code de sortie {}").format(result["exit"])


def feedback(result: dict, attempt: int, of: int) -> str:
    """What the next attempt reads about a failed check: its name, how it ended, the end of its output."""
    return _t(
        "Le contrôle « {} » a échoué ({}), tentative {} sur {}. Fin de sa sortie :\n```\n{}\n```\nCorrige la cause, vérifie, puis rappelle mission_terminer."
    ).format(result["name"], how(result), attempt, of, result["tail"] or _t("(rien)"))
