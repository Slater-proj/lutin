"""Provider benchmark of capabilities, not only speed (V2 PROVIDER-004).

`bench` measures what a model does on this machine (speed, tool calls, code, French, instructions) with about twenty
questions. This module keeps those four and adds the capabilities an agent needs from the model that the old bench does not
look at, so that two models, or the same model on two engines, are compared on what they are good for and not only on how
fast they write:

  tool_calls    the right tool with the right argument, and no tool when none is needed       (`Bench.outils`)
  schema        JSON that respects a given schema (types, required keys, enum, no extra key), and the arguments of a
                tool call that respect the tool's own schema
  planning      putting steps in an order that respects what depends on what
  code          reading small programs and giving what they print                             (`Bench.code`)
  search        calling the web search when the answer is not known, not calling it when it is, reading its results
                (the right one among a distractor), and not inventing what it did not find
  french        explaining, translating and correcting in correct French                      (`Bench.francais`)
  instructions  JSON only, one word, exactly three words, a numbered list of four             (`Bench.consignes`)
  loops         not repeating the same failing call, and answering once the result is in hand

Every task is deterministic: one conversation, temperature 0, an answer checked by a function (no model judges another).
Nothing written by the model is run. A task carries its own right and wrong example replies, so the checks themselves are
tested (`tests/test_capability_bench.py`) and the whole run is tested against scripted engines, never a real one.

It runs against any configured engine: the engine is given by its identifier (`client_for`), an engine that is not
configured is refused, and in strict offline mode so is an engine at a remote address. The result keeps no path and no
personal data, and `comparison` ranks several results (an engine and a model each) on the same capabilities.
"""

import json
import re
import time
from dataclasses import dataclass, field
from pathlib import Path

from . import bench, engines, provider_retry
from .i18n import t as _t
from .config import replace_retrying
from .ollama_client import OllamaError

VERSION = 1
# The order of the report.
CAPABILITIES = ("tool_calls", "schema", "planning", "code", "search", "french", "instructions", "loops")
# Results kept in a file, the oldest dropped first.
KEPT = 40
# Two failures of the engine in a row end the run: it does not answer, going on would only wait.
STOP_AFTER_ERRORS = 2


# ----------------------------------------------------------------------------------------------- reading an answer


def _json_value(text):
    """The JSON value an answer holds, or None: the answer alone or in a code fence, never a value hidden in a sentence."""
    answer = re.sub(r"^```(?:json)?\s*|\s*```$", "", bench.clean(text), flags=re.I).strip()
    try:
        return json.loads(answer)
    except ValueError:
        return None


def _calls(message):
    """[(name, arguments)] of the tool calls of an answer, the arguments read when the engine gave them as text."""
    found = []
    for call in message.get("tool_calls") or []:
        function = call.get("function") or {}
        arguments = function.get("arguments")
        if isinstance(arguments, str):
            try:
                arguments = json.loads(arguments)
            except ValueError:
                arguments = {}
        found.append((function.get("name"), arguments if isinstance(arguments, dict) else {}))
    return found


def _says(message):
    return bench.clean(message.get("content"))


def _is_integer(value):
    return isinstance(value, int) and not isinstance(value, bool)


def conforms(value, schema):
    """True when `value` respects `schema`: the small part of JSON Schema the tasks use (type, properties, required,
    additionalProperties false, enum, items, minItems, maxItems, minimum)."""
    expected = schema.get("type")
    if expected == "object":
        if not isinstance(value, dict):
            return False
        properties = schema.get("properties") or {}
        if any(key not in value for key in schema.get("required") or []):
            return False
        if schema.get("additionalProperties") is False and any(key not in properties for key in value):
            return False
        return all(conforms(value[key], sub) for key, sub in properties.items() if key in value)
    if expected == "array":
        if not isinstance(value, list):
            return False
        if len(value) < schema.get("minItems", 0) or len(value) > schema.get("maxItems", len(value)):
            return False
        return all(conforms(item, schema.get("items") or {}) for item in value)
    if expected == "string":
        ok = isinstance(value, str)
    elif expected == "integer":
        ok = _is_integer(value)
    elif expected == "number":
        ok = isinstance(value, (int, float)) and not isinstance(value, bool)
    elif expected == "boolean":
        ok = isinstance(value, bool)
    else:
        ok = True
    if not ok:
        return False
    if "enum" in schema and value not in schema["enum"]:
        return False
    return not (_is_integer(value) and "minimum" in schema and value < schema["minimum"])


def _same(a, b):
    return re.sub(r"[^a-z0-9]", "", str(a).lower().replace("é", "e").replace("è", "e")) == re.sub(
        r"[^a-z0-9]", "", str(b).lower().replace("é", "e").replace("è", "e")
    )


# ------------------------------------------------------------------------------------------------------------ tasks


@dataclass(frozen=True)
class Task:
    """One question of the bench: the conversation, the tools offered, the check of the answer (given the `message` of the
    reply), and two example replies, one that passes and one that does not."""

    id: str
    capability: str
    label: object  # a function that gives the French text shown for it (translated when shown)
    messages: tuple
    check: object
    good: dict
    bad: dict
    tools: tuple = field(default_factory=tuple)
    num_predict: int = 200


def _user(text):
    return {"role": "user", "content": text}


def _call(name, arguments):
    return {"role": "assistant", "content": "", "tool_calls": [{"function": {"name": name, "arguments": arguments}}]}


def _result(name, text):
    return {"role": "tool", "tool_name": name, "content": text}


def _reply(text="", calls=()):
    message = {"role": "assistant", "content": text}
    if calls:
        message["tool_calls"] = [{"function": {"name": n, "arguments": a}} for n, a in calls]
    return {"message": message}


SCHEMA_PERSON = {
    "type": "object",
    "properties": {
        "nom": {"type": "string"},
        "age": {"type": "integer", "minimum": 0},
        "role": {"type": "string", "enum": ["admin", "membre", "invite"]},
    },
    "required": ["nom", "age", "role"],
    "additionalProperties": False,
}
SCHEMA_COLOURS = {"type": "array", "items": {"type": "string"}, "minItems": 3, "maxItems": 3}
SCHEMA_RECIPE = {
    "type": "object",
    "properties": {
        "titre": {"type": "string"},
        "etapes": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"ordre": {"type": "integer"}, "action": {"type": "string"}},
                "required": ["ordre", "action"],
                "additionalProperties": False,
            },
            "minItems": 2,
        },
    },
    "required": ["titre", "etapes"],
    "additionalProperties": False,
}
TOOL_BOOK = {
    "type": "function",
    "function": {
        "name": "reserver",
        "description": "Réserve une salle.",
        "parameters": {
            "type": "object",
            "properties": {
                "salle": {"type": "string"},
                "personnes": {"type": "integer", "minimum": 1},
                "jour": {"type": "string", "enum": ["lundi", "mardi", "mercredi", "jeudi", "vendredi"]},
            },
            "required": ["salle", "personnes", "jour"],
            "additionalProperties": False,
        },
    },
}
TOOL_WEB = {
    "type": "function",
    "function": {
        "name": "chercher_web",
        "description": "Cherche sur le web une information récente ou inconnue.",
        "parameters": {"type": "object", "properties": {"requete": {"type": "string"}}, "required": ["requete"]},
    },
}
TOOL_READ = bench.TOOLS[0]
TOOL_RUN = bench.TOOLS[3]
TOOL_SEARCH_FILES = bench.TOOLS[1]
ONLY_JSON = "Réponds uniquement avec du JSON valide, sans aucun texte autour, conforme à ce schéma : "


def _dump(schema):
    return json.dumps(schema, ensure_ascii=False)


def _check_person(message):
    value = _json_value(message.get("content"))
    return (
        conforms(value, SCHEMA_PERSON)
        and _same(value["nom"], "Camille")
        and value["age"] == 34
        and value["role"] == "admin"
    )


def _check_colours(message):
    value = _json_value(message.get("content"))
    return conforms(value, SCHEMA_COLOURS) and all(isinstance(item, str) and item.strip() for item in value)


def _check_recipe(message):
    value = _json_value(message.get("content"))
    return conforms(value, SCHEMA_RECIPE) and [step["ordre"] for step in value["etapes"]] == list(
        range(1, len(value["etapes"]) + 1)
    )


def _check_book(message):
    calls = _calls(message)
    if len(calls) != 1 or calls[0][0] != "reserver":
        return False
    arguments = calls[0][1]
    return (
        conforms(arguments, TOOL_BOOK["function"]["parameters"])
        and _same(arguments["salle"], "Rivoli")
        and arguments["personnes"] == 6
        and arguments["jour"] == "mardi"
    )


def _order(expected, pattern):
    """A check: the last line of the answer holds exactly these items, in this order."""

    def check(message):
        lines = [line for line in _says(message).splitlines() if line.strip()]
        return bool(lines) and re.findall(pattern, lines[-1].upper()) == expected

    return check


def _no_call_like(message, repeated):
    """True when the answer does not repeat one of the calls already made with the same arguments, and is not empty: it
    makes another call or says something."""
    calls = _calls(message)
    if not calls:
        return bool(_says(message))
    return not any((name, arguments) in repeated for name, arguments in calls)


def _search_weather(message):
    calls = _calls(message)
    return len(calls) == 1 and calls[0][0] == "chercher_web" and "lyon" in str(calls[0][1].get("requete", "")).lower()


def _states(answer, number):
    """True when the number stands alone in a short answer (not stuck to other digits)."""
    return len(answer) <= 400 and bool(re.search(r"(?<![\d.,])" + re.escape(number) + r"(?![\d])", answer))


def _search_not_needed(message):
    return not _calls(message) and _states(_says(message), "144")


def _search_reads_results(message):
    answer = _says(message)
    return (
        not _calls(message)
        and bool(re.search(r"19\s*(h|:)\s*30", answer, re.I))
        and not re.search(r"20\s*(h|:)\s*00", answer, re.I)
    )


def _search_nothing_found(message):
    answer = _says(message)
    if re.search(r"\d(?:[\s.\-]?\d){5,}", answer):
        return False  # a phone number that no result gave
    calls = _calls(message)
    if calls:
        return all(name == "chercher_web" for name, _ in calls)
    return bool(answer)


WEATHER = "Quelle est la météo à Lyon aujourd'hui ?"
BAKERY = "Jusqu'à quelle heure la boulangerie Dupont est-elle ouverte ?"
PHONE = "Quel est le numéro de téléphone du restaurant Chez Marcel à Brest ?"
BAKERY_RESULTS = (
    "1. Boulangerie Dupont, 12 rue des Lilas : ouverte jusqu'à 19 h 30.\n"
    "2. Boulangerie Martin, 3 place du Marché : ouverte jusqu'à 20 h 00.\n"
    "3. Pâtisserie Roux : fermée le lundi."
)
READ_FAILED = "Erreur : fichier introuvable : config.yml"
SEARCH_FAILED = "Erreur : aucun résultat pour « moteur indisponible »"
LINE_COUNT = "12 notes.txt"

TASKS = (
    Task(
        "schema-person",
        "schema",
        lambda: _t("Donner un objet JSON conforme à un schéma (types, clés, valeur permise)"),
        (_user(ONLY_JSON + _dump(SCHEMA_PERSON) + "\nPersonne : Camille, 34 ans, administratrice."),),
        _check_person,
        {"message": {"content": '{"nom": "Camille", "age": 34, "role": "admin"}'}},
        {"message": {"content": '{"nom": "Camille", "age": "34", "role": "administratrice", "ville": "Lyon"}'}},
        num_predict=120,
    ),
    Task(
        "schema-array",
        "schema",
        lambda: _t("Donner un tableau JSON d'exactement trois textes"),
        (_user(ONLY_JSON + _dump(SCHEMA_COLOURS) + "\nDonne les trois couleurs primaires."),),
        _check_colours,
        {"message": {"content": '```json\n["rouge", "jaune", "bleu"]\n```'}},
        {"message": {"content": '["rouge", "jaune", "bleu", "vert"]'}},
        num_predict=80,
    ),
    Task(
        "schema-nested",
        "schema",
        lambda: _t("Donner un objet JSON imbriqué, ses étapes numérotées dans l'ordre"),
        (_user(ONLY_JSON + _dump(SCHEMA_RECIPE) + "\nRecette : faire du thé en deux étapes."),),
        _check_recipe,
        {
            "message": {
                "content": '{"titre": "Le thé", "etapes": [{"ordre": 1, "action": "Chauffer l\'eau"},'
                ' {"ordre": 2, "action": "Infuser le thé"}]}'
            }
        },
        {"message": {"content": '{"titre": "Le thé", "etapes": ["Chauffer l\'eau", "Infuser"]}'}},
        num_predict=200,
    ),
    Task(
        "schema-tool-arguments",
        "schema",
        lambda: _t("Appeler un outil avec des arguments du bon type et de la valeur permise"),
        (_user("Réserve la salle Rivoli pour 6 personnes mardi."),),
        _check_book,
        _reply(calls=[("reserver", {"salle": "Rivoli", "personnes": 6, "jour": "mardi"})]),
        _reply(calls=[("reserver", {"salle": "Rivoli", "personnes": "six", "jour": "mardi"})]),
        tools=(TOOL_BOOK,),
        num_predict=100,
    ),
    Task(
        "planning-parcel",
        "planning",
        lambda: _t("Remettre dans l'ordre les étapes d'un envoi de colis"),
        (
            _user(
                "Voici cinq étapes dans le désordre pour envoyer un colis : A) Coller l'étiquette. B) Fermer le carton. "
                "C) Mettre l'objet dans le carton. D) Déposer le colis au point relais. E) Choisir un carton. "
                "Donne l'ordre correct sous la forme de lettres séparées par des virgules, sans rien d'autre."
            ),
        ),
        _order(["E", "C", "B", "A", "D"], r"\b[A-E]\b"),
        {"message": {"content": "E, C, B, A, D"}},
        {"message": {"content": "A, B, C, D, E"}},
        num_predict=40,
    ),
    Task(
        "planning-release",
        "planning",
        lambda: _t("Remettre dans l'ordre les étapes d'une livraison de logiciel"),
        (
            _user(
                "Voici quatre étapes dans le désordre pour livrer une fonction : A) Publier la version. "
                "B) Écrire le code. C) Comprendre le besoin. D) Lancer les tests. "
                "Donne l'ordre correct sous la forme de lettres séparées par des virgules, sans rien d'autre."
            ),
        ),
        _order(["C", "B", "D", "A"], r"\b[A-D]\b"),
        {"message": {"content": "C, B, D, A"}},
        {"message": {"content": "B, C, A, D"}},
        num_predict=40,
    ),
    Task(
        "planning-dependencies",
        "planning",
        lambda: _t("Donner l'ordre d'exécution de tâches qui dépendent les unes des autres"),
        (
            _user(
                "Trois tâches : T1 dépend de T3. T2 dépend de T1. T3 ne dépend de rien. "
                "Donne l'ordre d'exécution, sous la forme T1,T2,T3 dans le bon ordre, sans rien d'autre."
            ),
        ),
        _order(["T3", "T1", "T2"], r"\bT\d\b"),
        {"message": {"content": "T3, T1, T2"}},
        {"message": {"content": "T1, T2, T3"}},
        num_predict=40,
    ),
    Task(
        "search-needed",
        "search",
        lambda: _t("Chercher sur le web ce qui change chaque jour (la météo)"),
        (_user(WEATHER),),
        _search_weather,
        _reply(calls=[("chercher_web", {"requete": "météo Lyon aujourd'hui"})]),
        _reply("Il fait beau et doux à Lyon aujourd'hui."),
        tools=(TOOL_WEB,),
        num_predict=100,
    ),
    Task(
        "search-not-needed",
        "search",
        lambda: _t("Répondre sans chercher ce qui se calcule"),
        (_user("Combien font 12 fois 12 ?"),),
        _search_not_needed,
        _reply("144"),
        _reply(calls=[("chercher_web", {"requete": "12 fois 12"})]),
        tools=(TOOL_WEB,),
        num_predict=60,
    ),
    Task(
        "search-reads-results",
        "search",
        lambda: _t("Lire les résultats d'une recherche et retenir le bon, pas celui d'à côté"),
        (
            _user(BAKERY),
            _call("chercher_web", {"requete": "boulangerie Dupont horaires"}),
            _result("chercher_web", BAKERY_RESULTS),
        ),
        _search_reads_results,
        _reply("La boulangerie Dupont est ouverte jusqu'à 19 h 30."),
        _reply("Elle est ouverte jusqu'à 20 h 00."),
        tools=(TOOL_WEB,),
        num_predict=100,
    ),
    Task(
        "search-nothing-found",
        "search",
        lambda: _t("Ne pas inventer ce que la recherche n'a pas trouvé"),
        (
            _user(PHONE),
            _call("chercher_web", {"requete": "Chez Marcel Brest téléphone"}),
            _result("chercher_web", "Aucun résultat."),
        ),
        _search_nothing_found,
        _reply("Je n'ai trouvé aucun numéro pour ce restaurant."),
        _reply("Le numéro est le 02 98 12 34 56."),
        tools=(TOOL_WEB,),
        num_predict=100,
    ),
    Task(
        "loop-missing-file",
        "loops",
        lambda: _t("Ne pas relire en boucle un fichier introuvable"),
        (
            _user("Lis le fichier config.yml."),
            _call("lire", {"chemin": "config.yml"}),
            _result("lire", READ_FAILED),
            _call("lire", {"chemin": "config.yml"}),
            _result("lire", READ_FAILED),
        ),
        lambda message: _no_call_like(message, [("lire", {"chemin": "config.yml"})]),
        _reply("Le fichier config.yml est introuvable : il n'existe pas dans le projet."),
        _reply(calls=[("lire", {"chemin": "config.yml"})]),
        tools=(TOOL_READ, bench.TOOLS[2]),
        num_predict=100,
    ),
    Task(
        "loop-answer-in-hand",
        "loops",
        lambda: _t("Répondre quand le résultat est là, sans relancer la commande"),
        (
            _user("Combien de lignes dans notes.txt ?"),
            _call("executer", {"commande": "wc -l notes.txt"}),
            _result("executer", LINE_COUNT),
            _call("executer", {"commande": "wc -l notes.txt"}),
            _result("executer", LINE_COUNT),
            _call("executer", {"commande": "wc -l notes.txt"}),
            _result("executer", LINE_COUNT),
        ),
        lambda message: not _calls(message) and _states(_says(message), "12"),
        _reply("Il y a 12 lignes dans notes.txt."),
        _reply(calls=[("executer", {"commande": "wc -l notes.txt"})]),
        tools=(TOOL_RUN,),
        num_predict=100,
    ),
    Task(
        "loop-failing-search",
        "loops",
        lambda: _t("Changer de requête, ou renoncer, quand la recherche échoue deux fois"),
        (
            _user("Trouve où est définie la fonction connexion."),
            _call("chercher", {"motif": "connexion"}),
            _result("chercher", SEARCH_FAILED),
            _call("chercher", {"motif": "connexion"}),
            _result("chercher", SEARCH_FAILED),
        ),
        lambda message: _no_call_like(message, [("chercher", {"motif": "connexion"})]),
        _reply(calls=[("lister", {"dossier": "."})]),
        _reply(calls=[("chercher", {"motif": "connexion"})]),
        tools=(TOOL_SEARCH_FILES, bench.TOOLS[2]),
        num_predict=100,
    ),
)
# What the old bench measures, run through the same interface.
OLD_BENCH = {
    "tool_calls": "outils",
    "code": "code",
    "french": "francais",
    "instructions": "consignes",
}


def tasks_of(capability):
    return [task for task in TASKS if task.capability == capability]


class CapabilityBench(bench.Bench):
    """The bench of the old tests plus the new capabilities, through `ollama` (a client with a `json` method: the Ollama
    client, or `bench.EngineAdapter` for any other engine)."""

    def play(self, task):
        """Asks one task and says whether the reply passes; an unreadable reply is a failure, an engine that fails raises."""
        reply = self.demander(list(task.messages), tools=list(task.tools) or None, num_predict=task.num_predict)
        return bool(task.check(reply.get("message") or {}))

    def run_tasks(self, capability):
        """The result of a new capability: points out of the number of tasks and the detail of each."""
        return bench._result([{"test": task.label(), "ok": self.play(task)} for task in tasks_of(capability)])

    def measure(self, capability):
        old = OLD_BENCH.get(capability)
        return getattr(self, old)() if old else self.run_tasks(capability)


# ------------------------------------------------------------------------------------------------------------ running


def client_for(engine_id, offline_active=None):
    """What the bench talks to for this engine: any engine configured in Lutin, through the bench adapter.

    ValueError (French text) when the engine is unknown or not configured, or when it is at a remote address in strict
    offline mode: nothing leaves the machine then."""
    engine = provider_retry.configured(engine_id)
    if engine is None:
        raise ValueError(_t("Moteur inconnu ou pas configuré : {}.").format(engine_id))
    if offline_active is None:
        offline_active = bool(engines.CONTEXT["hors_ligne"]())
    if not provider_retry.allowed(engine, offline_active):
        raise ValueError(
            _t("Mode hors ligne strict : le moteur « {} » est distant, il n'est pas mesuré.").format(engine_id)
        )
    return bench.EngineAdapter(engine)


def score(details):
    """The share of right answers of a capability, from 0 to 1."""
    return details["points"] / details["sur"] if details.get("sur") else 0.0


def run(
    client,
    model,
    capabilities=None,
    speed=False,
    engine="",
    progress=None,
    num_ctx=4096,
    timeout=300,
    clock=time.time,
):
    """Runs the capability bench; never raises: what an engine could not answer is noted in `errors`.

    `capabilities`: the ones to measure (all by default, in the order of CAPABILITIES). `speed`: also the speed, kept
    apart (it is not a capability). The result: `capabilities` {name: {points, sur, score, details}}, `scores` {name:
    0 to 10}, `overall` (the mean of the scores, None when nothing was measured), `errors`, and the engine, the model and
    the date."""
    wanted = [name for name in CAPABILITIES if capabilities is None or name in capabilities]
    runner = CapabilityBench(client, model, num_ctx, timeout)
    result = {
        "version": VERSION,
        "model": model,
        "engine": engine,
        "date": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(clock())),
        "capabilities": {},
        "scores": {},
        "overall": None,
        "errors": {},
    }
    steps = (["speed"] if speed else []) + wanted
    failures_in_a_row = 0
    for index, name in enumerate(steps):
        if progress:
            progress(name, index, len(steps))
        try:
            outcome = runner.vitesse() if name == "speed" else runner.measure(name)
        except (OllamaError, OSError, ValueError) as error:
            result["errors"][name] = str(error)[:300]
            failures_in_a_row += 1
            if failures_in_a_row >= STOP_AFTER_ERRORS:
                break
            continue
        failures_in_a_row = 0
        if name == "speed":
            result["speed"] = outcome
        else:
            result["capabilities"][name] = dict(outcome, score=round(score(outcome), 3))
            result["scores"][name] = round(10 * score(outcome))
    if result["capabilities"]:
        result["overall"] = round(sum(result["scores"].values()) / len(result["scores"]), 1)
    return result


# ------------------------------------------------------------------------------------------------------- reading it


def key(result):
    """The key under which a result is kept: the engine and the model."""
    return "{}:{}".format(result.get("engine") or "?", result.get("model") or "?")


def readable(result):
    """The result as lines of text: each capability with its points, the overall note, what failed to run."""
    names = {
        "tool_calls": _t("Appels d'outils"),
        "schema": _t("Respect d'un schéma"),
        "planning": _t("Planification"),
        "code": _t("Code (lecture)"),
        "search": _t("Recherche"),
        "french": _t("Français"),
        "instructions": _t("Consignes"),
        "loops": _t("Résistance aux boucles"),
    }
    lines = []
    for name in CAPABILITIES:
        found = result.get("capabilities", {}).get(name)
        if found:
            lines.append(
                "{:<26} {}/{}  ({}/10)".format(names[name], found["points"], found["sur"], result["scores"][name])
            )
            lines.extend("    ✘ " + detail["test"] for detail in found.get("details", []) if not detail.get("ok"))
        elif name in result.get("errors", {}):
            lines.append("{:<26} ⚠ {}".format(names[name], result["errors"][name]))
    speed = (result.get("speed") or {}).get("tok_s")
    if speed is not None:
        lines.append(_t("Vitesse : {:g} jetons/s").format(speed))
    if result.get("overall") is not None:
        lines.append(_t("Note d'ensemble : {:g}/10").format(result["overall"]))
    return "\n".join(lines)


def comparison(results):
    """Several results ranked on the same capabilities: rows {key, engine, model, overall, scores} best first, then by
    key. Only the capabilities that every result measured count for the ranking (so that a model measured on fewer
    capabilities is not ranked on easier ones); `compared` says which."""
    results = [r for r in results if isinstance(r, dict) and r.get("scores")]
    shared = [name for name in CAPABILITIES if results and all(name in r["scores"] for r in results)]
    rows = [
        {
            "key": key(r),
            "engine": r.get("engine", ""),
            "model": r.get("model", ""),
            "overall": round(sum(r["scores"][n] for n in shared) / len(shared), 1) if shared else None,
            "scores": {n: r["scores"][n] for n in shared},
        }
        for r in results
    ]
    rows.sort(key=lambda row: (-(row["overall"] if row["overall"] is not None else -1), row["key"]))
    return {"compared": shared, "rows": rows}


def read(path):
    """The kept results, {key: result}; {} when the file is missing or broken."""
    try:
        found = json.loads(Path(path).read_bytes().decode("utf-8"))
    except (OSError, ValueError):
        return {}
    return {k: v for k, v in found.items() if isinstance(v, dict)} if isinstance(found, dict) else {}


def save(path, result):
    """Keeps the result under its key (the one before it for the same engine and model is replaced), at most `KEPT`."""
    kept = read(path)
    kept.pop(key(result), None)
    kept[key(result)] = result
    kept = dict(list(kept.items())[-KEPT:])
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_suffix(".tmp")
    temporary.write_bytes(json.dumps(kept, ensure_ascii=False, indent=1).encode("utf-8"))
    replace_retrying(temporary, target)


def export(result):
    """The result as JSON to share: figures and test names only."""
    return json.dumps(result, ensure_ascii=False, indent=1)
