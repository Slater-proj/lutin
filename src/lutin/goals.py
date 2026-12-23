"""Persistent goals with a judge at every cycle (V2 RUNTIME-014, ADR 0025 point 3).

A goal is a task of the tree (kind `goal`, `task_tree`): an objective with success criteria that Lutin pursues over
cycles, by itself, until a judge says it is done, however many times the conversation changes, the context is cut or
Lutin restarts. It is neither a mission (one brief, the model says when it is done), nor a scheduled task (a request at a
time), nor a heartbeat (a check inside a session): the goal's criteria, evidence, verdicts and budget live in the task
table, not in the conversation.

A cycle is one working turn in the goal's own conversation, then one judgment:

- `DONE`        every criterion is met, with evidence;
- `CONTINUE`    not yet: what is missing is given to the next cycle;
- `BLOCKED`     something only the person can give: the goal asks and waits;
- `WAIT`        something outside has to happen first: the goal sleeps a bounded time, then cycles again;
- `NEEDS_REVIEW` the judge cannot decide, failed, or answered something unreadable: the person decides.

The rules that keep the judge honest are in code, not in the judge's prompt:
- EVIDENCE is what Lutin saw: the results of the tools run in the goal's cycles (kept, bounded, with an id each). What
  the working model says about its own work is never evidence;
- DONE needs, for EVERY criterion, a `met` entry that cites evidence ids that exist. A DONE without them is not accepted:
  the goal continues, told which criteria lack proof (`verdict_downgraded` in the history);
- a judge that fails (engine down, timeout, bad JSON, an unknown verdict) gives NEEDS_REVIEW, never success;
- a spent budget (hours worked, cycles) blocks the goal and asks the person: it is never `completed`;
- a person comes first: a cycle starts only when its conversation has no turn running and no message waiting, and it
  stops itself when a message arrives; a turn is read-only unless the person made the goal autonomous (as for missions).

The judge is the same model as the small tasks of Lutin (the scribe's), asked for a structured answer; `_ask_model` is
the only call to a model here.

RUNTIME-015, the checks: a goal may carry check commands, given when it is created and decided then by the rules of the
recipes' checks (`recipes.decide_checks`: a refused one refuses the goal, one that needs an approval needs the person's,
given with the creation and stored with the goal; a model never approves one). When the judge says DONE, Lutin runs every
check itself in the goal's folder (bounded time and output, `recipes.run_checks`): all must pass, or the verdict becomes
CONTINUE and the next cycle is told the check's name, how it ended and the end of its output. A check that is refused when
it runs (a rule added since) blocks the goal and asks. A goal without checks is judged on its evidence alone.
"""

from __future__ import annotations

import json
import threading
import time
import urllib.error
from datetime import datetime

from . import app_context as _context
from . import budgets, gate, progress_sheet, storage, task_tree, tasks, turn_runner, workspaces
from .core_proxy import lazy_core as _m  # core imports this module back: see core_proxy
from .i18n import t as _t

VERDICTS = ("DONE", "CONTINUE", "BLOCKED", "WAIT", "NEEDS_REVIEW")
HOURS_DEFAULT = 8
HOURS_MAX = 72
CYCLES_DEFAULT = 30
CYCLES_MAX = 200
MAX_GOALS = 5  # goals not finished at once
MAX_CRITERIA = 10
MAX_CRITERION = 300
MAX_CONSECUTIVE_ERRORS = 3
EVIDENCE_KEPT = 30
EVIDENCE_CHARS = 600
JUDGE_CHARS = 7000
JUDGE_TIMEOUT_S = 120
WAIT_DEFAULT_MIN = 10
WAIT_MAX_MIN = 120
JOURNAL_KEPT = 20
PERIOD = 5
ALIVE = {"fil": None, "stop": threading.Event(), "stops": {}}

SCHEMA_JUDGE = {
    "type": "object",
    "additionalProperties": False,
    "required": ["verdict", "reason", "criteria"],
    "properties": {
        "verdict": {"type": "string", "enum": list(VERDICTS)},
        "reason": {"type": "string"},
        "next": {"type": "string"},
        "wait_minutes": {"type": "integer"},
        "criteria": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["n", "met", "evidence"],
                "properties": {
                    "n": {"type": "integer"},
                    "met": {"type": "boolean"},
                    "evidence": {"type": "array", "items": {"type": "string"}},
                },
            },
        },
    },
}

JUDGE_INSTRUCTION = (
    "Tu es le JUGE d'un objectif que Lutin poursuit seul. On te donne l'objectif, ses critères de réussite numérotés et les PREUVES : "
    "les résultats des outils que Lutin a réellement vus (E1, E2…). Ce que l'assistant affirme de son travail n'est PAS une preuve. "
    "Réponds en JSON : verdict (DONE, CONTINUE, BLOCKED, WAIT ou NEEDS_REVIEW), reason (une phrase), next (ce qui manque, pour CONTINUE), "
    "wait_minutes (pour WAIT : combien de minutes attendre), criteria (pour CHAQUE critère : n, met, evidence = les identifiants des preuves qui le montrent). "
    "DONE seulement si CHAQUE critère est atteint ET prouvé par des preuves de la liste ; une preuve qui montre une erreur ou un échec ne prouve rien. "
    "CONTINUE si le travail avance mais n'est pas fini. BLOCKED si seule la personne peut débloquer (une décision, un accès). "
    "WAIT si quelque chose d'extérieur doit d'abord se produire. NEEDS_REVIEW si tu ne peux pas décider. N'invente aucune preuve."
)


class JudgeError(Exception):
    """The judge could not give a usable answer (engine down, timeout, unreadable): the verdict is NEEDS_REVIEW."""


def _now():
    return time.time()


# --- Reading
def read():
    """The goals, as stored (empty before the data migration M-3)."""
    if not tasks.available():
        return []
    return [n for n in task_tree.read() if n["kind"] == "goal"]


def find(ident):
    return next((g for g in read() if task_tree.row_id(g) == str(ident or "")), None)


def view(goal):
    """A goal as the API shows it: the task fields, and the goal's own."""
    nodes = task_tree.read()
    own = task_tree.view(nodes, goal)
    criteria = list(goal.get("criteria") or [])
    wait = float(goal.get("wait_until") or 0)
    own.update(
        criteria=criteria,
        autonomous=bool(goal.get("autonome")),
        cycles=int(goal.get("cycles") or 0),
        hours_worked=round(float(goal.get("worked_s") or 0) / 3600, 2),
        verdict=goal.get("verdict", ""),
        question=goal.get("question", ""),
        hint=goal.get("hint", ""),
        message=goal.get("note", ""),
        wait_until=datetime.fromtimestamp(wait).isoformat(timespec="seconds") if wait else "",
        journal=list(goal.get("journal") or []),
        evidence=len(goal.get("evidence") or []),
        conversation=goal.get("conversation", ""),
        checks=[
            {"name": c["name"], "command": c["command"], "timeout": c["timeout"], "approved": bool(c.get("approved"))}
            for c in goal.get("checks") or []
        ],
    )
    return own


# --- Creating and editing
def _criteria(value):
    if not isinstance(value, list) or not 1 <= len(value) <= MAX_CRITERIA:
        raise task_tree.TreeError(
            "invalid",
            _t("Donne de 1 à {} critères de réussite : sans eux, rien ne peut prouver que c'est fini.").format(
                MAX_CRITERIA
            ),
        )
    out = []
    for item in value:
        text = " ".join(str(item).split()) if isinstance(item, str) else ""
        if not text or len(text) > MAX_CRITERION:
            raise task_tree.TreeError(
                "invalid", _t("Chaque critère est un texte de {} caractères au plus.").format(MAX_CRITERION)
            )
        out.append(text)
    task_tree.refuse_secrets(*out)
    return out


def _limit(value, name, low, high, default):
    value = default if value is None else value
    if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
        raise task_tree.TreeError(
            "invalid", _t("Valeur invalide pour « {} » (attendu : {}).").format(name, _t("{} à {}").format(low, high))
        )
    return value


def _decided_checks(checks, root, approve):
    """The checks of a new goal, validated and decided in `root` (RecipeError when one cannot be kept)."""
    if checks is None or checks == []:
        return []
    from . import recipes

    return recipes.decide_checks(recipes.normalize_checks(checks), root, approve is True)


def create(
    title,
    goal,
    criteria,
    workspace,
    hours=None,
    cycles=None,
    autonomous=False,
    parent="",
    depends=(),
    conversation="",
    checks=None,
    approve_checks=False,
):
    """A new goal; returns its record. `workspace` is one of the person's working folders (the turns run there); the
    turns are read-only unless `autonomous`. It starts `pending` (or waits for its dependencies).

    `checks` ([{name, command, timeout?}]) are commands Lutin runs when the judge says DONE (RUNTIME-015). They are decided
    now, in the goal's folder: a RecipeError says one is refused (`check_refused`) or needs an approval
    (`checks_need_approval`, with the list) unless `approve_checks` is True: the person's approval is given here, once."""
    if not isinstance(goal, str) or not goal.strip():
        raise task_tree.TreeError("invalid", _t("Donne l'objectif à atteindre."))
    criteria = _criteria(criteria)
    budget = {
        "hours": _limit(hours, "hours", 1, HOURS_MAX, HOURS_DEFAULT),
        "cycles": _limit(cycles, "cycles", 1, CYCLES_MAX, CYCLES_DEFAULT),
    }
    folder = workspaces.by_id(_m.read_config(), str(workspace or ""))
    if folder is None:
        raise task_tree.TreeError("invalid", _t("Choisis un de tes dossiers de travail (écran Projets)."))
    decided = _decided_checks(checks, folder["chemin"], approve_checks)
    if sum(1 for g in read() if g["state"] not in task_tree.FINISHED) >= MAX_GOALS:
        raise task_tree.TreeError(
            "invalid", _t("{} objectifs non terminés au plus : termine ou annule-en un.").format(MAX_GOALS)
        )
    return task_tree.create(
        title,
        goal,
        "",
        parent,
        depends,
        None,
        folder["id"],
        extra={
            "kind": "goal",
            "criteria": criteria,
            "budget": budget,
            "autonome": bool(autonomous),
            "checks": decided,
            "conversation": str(conversation or ""),
            "cycles": 0,
            "worked_s": 0,
            "errors": 0,
            "evidence": [],
            "evidence_next": 1,
            "journal": [],
            "verdict": "",
            "question": "",
            "hint": "",
            "note": "",
        },
    )


def edit(ident, fields):
    """Changes `title`, `goal`, `criteria` (a list) or `budget` ({hours, cycles}) of a goal; what is not named stays."""
    allowed = ("title", "goal", "criteria", "budget")
    if not fields or set(fields) - set(allowed):
        raise task_tree.TreeError("invalid", _t("Champs acceptés : {}.").format(", ".join(allowed)))
    goal = find(ident)
    if goal is None:
        raise task_tree.TreeError("not_found", _t("Cet objectif n'existe plus."))
    changes = dict(fields)
    if "criteria" in changes:
        changes["criteria"] = _criteria(changes["criteria"])
    budget = changes.pop("budget", None)
    if budget is not None:
        if not isinstance(budget, dict) or set(budget) - {"hours", "cycles"}:
            raise task_tree.TreeError("invalid", _t("Champs acceptés : {}.").format("hours, cycles"))
        merged = dict(goal.get("budget") or {})
        for name, low, high in (("hours", 1, HOURS_MAX), ("cycles", 1, CYCLES_MAX)):
            if name in budget:
                merged[name] = _limit(budget[name], name, low, high, None)
        task_tree.patch(ident, budget=merged)
        tasks.note("goal", goal["id"], "edited", {"fields": ["budget"]})
    if changes:
        task_tree.update(ident, **changes)
    return view(find(ident))


# --- The cycle
def _conversation(goal):
    """The goal's conversation, a new one when it has none or lost it (the goal does not depend on it)."""
    ident = goal.get("conversation") or ""
    if ident and storage.conv_exists(ident):
        return _m.conv_read(ident), False
    conv = _m.conv_new()
    conv["titre"] = "🏁 " + goal["title"]
    conv["travail"] = goal["workspace"]
    progress_sheet.seed(
        conv["id"],
        {
            "objectif": [goal["title"]],
            "criteres": list(goal.get("criteria") or []),
            "budgets": [
                _t("durée maximale : {} h").format((goal.get("budget") or {}).get("hours", HOURS_DEFAULT)),
                _t("cycles au plus : {}").format((goal.get("budget") or {}).get("cycles", CYCLES_DEFAULT)),
            ],
        },
    )
    return conv, True


def cycle_prompt(goal):
    """The request of one cycle: the objective and the criteria are given again every time (the goal does not rely on what
    the conversation still remembers), with what the judge found missing and what the person wrote."""
    criteria = "\n".join(f"{n}. {text}" for n, text in enumerate(goal.get("criteria") or [], 1))
    budget = goal.get("budget") or {}
    parts = [
        _t("OBJECTIF PERSISTANT « {} » (cycle {} sur {} au plus)").format(
            goal["title"], int(goal.get("cycles") or 0) + 1, budget.get("cycles", CYCLES_DEFAULT)
        ),
        _t("Objectif :\n{}").format(goal.get("goal", "")),
        _t("Critères de réussite (chacun doit être prouvé par le résultat d'un outil, pas par ta parole) :\n{}").format(
            criteria
        ),
    ]
    if goal.get("checks"):
        parts.append(
            _t(
                "Quand tu auras terminé, Lutin lancera lui-même ces contrôles dans le dossier de travail ; ils doivent tous passer :\n{}"
            ).format("\n".join(f"- {c['name']} : {c['command']}" for c in goal["checks"]))
        )
    if goal.get("hint"):
        parts.append(_t("Ce qui manque d'après le juge au dernier cycle : {}").format(goal["hint"]))
    if goal.get("note"):
        parts.append(_t("Message de la personne (à suivre en premier) : {}").format(goal["note"]))
    parts.append(
        _t(
            "Relis la fiche de suivi, fais UNE étape avec tes outils, puis termine par un court point (1 à 3 phrases). Ne dis pas que c'est fini : un juge indépendant vérifie les critères à partir des résultats de tes outils."
        )
    )
    return "\n\n".join(parts)


def _follower(conversation, stop, state):
    """The event function of a cycle: it notes an action nobody could approve, and stops the turn when a message of the
    person is waiting for the conversation (the person comes first)."""

    def emit(event):
        if event.get("type") == "accord_impossible":
            state["refused"].append(" : ".join(x for x in (event.get("titre", ""), event.get("detail", "")) if x))
        if event.get("type") == "erreur":
            state["errors"].append(str(event.get("texte") or ""))  # a turn that could not answer: not a cycle to judge
        if not state["yielded"] and turn_runner.waiting(conversation):
            state["yielded"] = True
            stop.set()

    return emit


def _new_evidence(goal, conversation, before):
    """The tool results the cycle produced, as evidence items with ids that never repeat."""
    try:
        after = _m.conv_read(conversation)
    except (ValueError, OSError):
        return []
    results = [m for m in after.get("messages") or [] if m.get("role") == "tool"]
    fresh = results[before:] if before <= len(results) else []
    number, out = int(goal.get("evidence_next") or 1), []
    for message in fresh:
        out.append(
            {
                "id": f"E{number}",
                "cycle": int(goal.get("cycles") or 0) + 1,
                "tool": str(message.get("tool_name") or "?"),
                "text": " ".join(str(message.get("content") or "").split())[:EVIDENCE_CHARS],
            }
        )
        number += 1
    return out


def judge_request(goal, evidence, final_text):
    """The user message for the judge: the goal, the numbered criteria, the evidence (the most recent first when it does
    not all fit) and, apart and labelled, what the worker said (never evidence)."""
    lines, size = [], 0
    for item in reversed(evidence):
        line = f"{item['id']} (cycle {item['cycle']}, {item['tool']}) : {item['text']}"
        if size + len(line) > JUDGE_CHARS:
            break
        lines.insert(0, line)
        size += len(line)
    criteria = "\n".join(f"{n}. {text}" for n, text in enumerate(goal.get("criteria") or [], 1))
    return (
        f"OBJECTIF : {goal['title']}\n{goal.get('goal', '')}\n\nCRITÈRES :\n{criteria}\n\n"
        f"PREUVES (résultats d'outils vus par Lutin) :\n{chr(10).join(lines) or '(aucune)'}\n\n"
        f"CE QUE L'ASSISTANT DIT (pas une preuve) : {' '.join(str(final_text or '').split())[:500] or '(rien)'}"
    )


def _ask_model(system, user, conversation=""):
    """The one call to a model: the judge's answer as text. Raises JudgeError when there is none."""
    from . import agent, auxiliary_models, engine_capabilities
    from .agent.engine import side_model

    try:
        r = _m.settings()
        engine = agent.current_engine(r)
        schema = engine_capabilities.of(engine).grammar == engine_capabilities.YES
        body = {
            "model": side_model(r),
            "stream": False,
            "think": False,
            "format": SCHEMA_JUDGE if schema else "json",
            "options": _m.model_options(r, 0.0),
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        }
        origin = gate.of_settings(storage.apply_options({}, conversation), auxiliary_models.JUDGE)
        try:
            reply = gate.chat(engine, body, JUDGE_TIMEOUT_S, origin)
        except urllib.error.HTTPError:
            if not schema:
                raise
            reply = gate.chat(
                engine, dict(body, format="json"), JUDGE_TIMEOUT_S, origin
            )  # an engine that refuses the schema
        return str((reply.get("message") or {}).get("content") or "")
    except Exception as error:  # noqa: BLE001 (whatever happened, the judge gave nothing usable)
        raise JudgeError(str(error)[:200] or type(error).__name__) from error


def _clean(value, limit):
    return " ".join(str(value or "").split())[:limit]


def _needs_review(reason, **extra):
    return {"verdict": "NEEDS_REVIEW", "reason": reason, "next": "", "wait_minutes": 0, "cited": [], **extra}


def decide(text, criteria, known):
    """The verdict from the judge's answer, held to the rules: `known` is the set of evidence ids that exist. Returns
    `{verdict, reason, next, wait_minutes, cited, downgraded?}`. Anything unreadable is NEEDS_REVIEW; a DONE that does not
    prove every criterion with evidence that exists becomes CONTINUE, which says what is missing."""
    try:
        data = json.loads(text)
    except (TypeError, ValueError):
        return _needs_review(_t("Le juge a répondu quelque chose d'illisible."))
    if not isinstance(data, dict):
        return _needs_review(_t("Le juge a répondu quelque chose d'illisible."))
    verdict = str(data.get("verdict") or "").strip().upper().replace(" ", "_").replace("-", "_")
    if verdict not in VERDICTS:
        return _needs_review(_t("Le juge a rendu un verdict inconnu : « {} ».").format(_clean(data.get("verdict"), 40)))
    reason, hint = _clean(data.get("reason"), 500), _clean(data.get("next"), 500)
    wait = data.get("wait_minutes")
    wait = wait if isinstance(wait, int) and not isinstance(wait, bool) else WAIT_DEFAULT_MIN
    out = {
        "verdict": verdict,
        "reason": reason,
        "next": hint,
        "wait_minutes": max(1, min(WAIT_MAX_MIN, wait)),
        "cited": [],
    }
    if verdict != "DONE":
        return out
    if not criteria:
        return _needs_review(_t("Aucun critère de réussite : rien ne peut prouver que c'est fini."))
    proven, cited = set(), []
    for entry in data.get("criteria") if isinstance(data.get("criteria"), list) else []:
        if not isinstance(entry, dict) or entry.get("met") is not True or not isinstance(entry.get("n"), int):
            continue
        ids = entry.get("evidence")
        if isinstance(ids, list) and ids and all(isinstance(i, str) and i in known for i in ids):
            proven.add(entry["n"])
            cited += [i for i in ids if i not in cited]
    missing = [n for n in range(1, len(criteria) + 1) if n not in proven]
    if missing:
        return dict(
            out,
            verdict="CONTINUE",
            downgraded=True,
            next=_t("Preuve manquante pour le(s) critère(s) : {}. Produis un résultat d'outil qui le montre.").format(
                ", ".join(str(n) for n in missing)
            ),
            reason=reason or _t("Le juge a dit « fini » sans preuve de chaque critère."),
        )
    return dict(out, cited=cited)


def run_checks(ident, goal, decision):
    """RUNTIME-015: a DONE of the judge stands only if every check of the goal passes, run here by Lutin in the goal's
    folder. Returns the decision to apply, and whether the person stopped the goal while a check ran (nothing is decided
    then). A failing check gives CONTINUE (the next cycle gets the check's name and the end of its output); a check that is
    refused when it runs (a rule added since, an approval it never had) gives BLOCKED; a folder that is gone, NEEDS_REVIEW."""
    checks = goal.get("checks") or []
    if decision["verdict"] != "DONE" or not checks:
        return decision, False
    from . import recipes

    entry = workspaces.by_id(_m.read_config(), str(goal.get("workspace") or ""))
    if entry is None:
        return _needs_review(
            _t("Le dossier de travail de l'objectif n'existe plus : les contrôles n'ont pas pu tourner.")
        ), False
    stop = threading.Event()
    ALIVE["stops"][ident] = stop
    try:
        results = recipes.run_checks(checks, entry["chemin"], stop)
    finally:
        ALIVE["stops"].pop(ident, None)
    if any(r["reason"] == "stop" for r in results):
        return decision, True
    failed = next((r for r in results if not r["ok"]), None)
    detail = {
        "passed": failed is None,
        "checks": [{k: r[k] for k in ("name", "ok", "exit", "seconds", "reason")} for r in results],
    }
    if failed is not None:
        detail.update(failed=failed["name"], tail=failed["tail"])
    tasks.note("goal", goal["id"], "check", detail)
    if failed is None:
        names = ", ".join(r["name"] for r in results)
        return dict(
            decision, reason=(decision["reason"] + " " + _t("Contrôles passés : {}.").format(names)).strip()
        ), False
    if failed["reason"] == "refused":
        question = _t(
            "Le contrôle « {} » n'a pas été lancé : {}. Change la règle d'accord ou crée l'objectif de nouveau, puis dis-lui de continuer."
        ).format(failed["name"], failed["tail"])
        return {"verdict": "BLOCKED", "reason": question, "next": "", "wait_minutes": 0, "cited": []}, False
    how = recipes.how(failed)
    return (
        dict(
            decision,
            verdict="CONTINUE",
            downgraded=True,
            cited=[],
            reason=_t("Le contrôle « {} » a échoué ({}) : le travail n'est pas fini.").format(failed["name"], how),
            next=_t(
                "Le contrôle « {} », lancé par Lutin, a échoué ({}). Fin de sa sortie :\n```\n{}\n```\nCorrige la cause : Lutin relancera les contrôles quand tu auras fini."
            ).format(failed["name"], how, failed["tail"] or _t("(rien)")),
        ),
        False,
    )


def judge(goal, evidence, final_text):
    """Asks the judge and applies the rules: the decision (`decide`). A judge that fails is NEEDS_REVIEW."""
    try:
        answer = _ask_model(
            JUDGE_INSTRUCTION, judge_request(goal, evidence, final_text), goal.get("conversation") or ""
        )
    except JudgeError as error:
        return _needs_review(_t("Le juge n'a pas pu répondre : {}").format(error))
    return decide(answer, goal.get("criteria") or [], {item["id"] for item in evidence})


def _notify(goal, text):
    """The owner is told through Telegram (if the add-on is on), as for the missions."""
    try:
        from . import addons

        if addons.actif("telegram"):
            from . import addons_telegram

            addons_telegram.notify_owners("🏁 " + goal["title"] + " — " + text)
    except Exception as error:  # noqa: BLE001 (a failed notification never disturbs the goal)
        _m.log_event("Objectif « {} » : notification impossible ({!r}).".format(goal.get("title", "?"), error))


def _journal(goal, decision, cycle):
    entry = {
        "cycle": cycle,
        "verdict": decision["verdict"],
        "reason": decision["reason"],
        "time": datetime.now().isoformat(timespec="seconds"),
    }
    if decision.get("downgraded"):
        entry["claimed"] = "DONE"
    return [*list(goal.get("journal") or []), entry][-JOURNAL_KEPT:]


def apply_verdict(ident, goal, decision, fields):
    """Moves the goal as the verdict says (the table decides what is allowed) and writes the cycle's fields in the same
    change. Returns the new state."""
    verdict = decision["verdict"]
    fields = dict(fields, verdict=verdict, journal=_journal(goal, decision, fields["cycles"]), question="")
    fields["hint"] = decision["next"] if verdict == "CONTINUE" else ""
    detail = {
        "cycle": fields["cycles"],
        "verdict": verdict,
        "reason": decision["reason"],
        "evidence": decision["cited"],
    }
    if decision.get("downgraded"):
        detail["claimed"] = "DONE"
    try:
        if verdict == "DONE":
            state, reason, extra = "completed", "", {"result": decision["reason"] or _t("Objectif atteint.")}
        elif verdict == "CONTINUE":
            state, reason, extra = "pending", decision["reason"], {}
        elif verdict == "BLOCKED":
            state, reason, extra = "blocked", decision["reason"], {}
            fields["question"] = decision["reason"] or _t("J'ai besoin de toi pour continuer.")
        elif verdict == "WAIT":
            state, reason, extra = "waiting_dependency", decision["reason"], {}
            fields["wait_until"] = _now() + decision["wait_minutes"] * 60
        else:
            state, reason, extra = "waiting_approval", decision["reason"], {}
            fields["question"] = decision["reason"] or _t("Le juge ne peut pas décider : à toi de voir.")
        task_tree.transition(
            ident, state, reason, extra.get("result"), fields=dict(fields, blocked_by_dependency=False), counted=False
        )
    except task_tree.TreeError as refused:
        # a parent whose sub-goals are not finished, or a goal the person stopped meanwhile: the evidence is kept
        detail["refused"] = str(refused)[:200]
        fields["hint"] = decision["next"] or str(refused)[:200]
        try:
            task_tree.transition(ident, "pending", "", fields=fields, counted=False)
        except task_tree.TreeError:
            task_tree.patch(ident, **fields)
        state = (find(ident) or {}).get("state", "")
    tasks.note("goal", goal["id"], "verdict", detail)
    return state


def _spent(goal):
    """The budget spent before a cycle (hours worked, cycles made), or None."""
    budget = goal.get("budget") or {}
    return budgets.exceeded(
        "goal",
        {"hours": float(goal.get("worked_s") or 0) / 3600, "cycles": int(goal.get("cycles") or 0)},
        {"hours": budget.get("hours", HOURS_DEFAULT), "cycles": budget.get("cycles", CYCLES_DEFAULT)},
    )


def _block_on_budget(ident, goal, spent):
    budgets.report("goal", goal["id"], spent)
    question = _t(
        "Le budget « {} » est atteint ({} sur {}). L'objectif n'est pas atteint pour autant. Rallonge le budget et dis-lui de continuer, valide-le toi-même, ou annule-le."
    ).format(spent.budget.name, round(spent.used, 2), spent.limit)
    try:
        task_tree.transition(
            ident,
            "blocked",
            question,
            fields={"question": question, "verdict": "", "blocked_by_dependency": False},
            counted=False,
        )
    except task_tree.TreeError:
        return
    _notify(goal, _t("budget atteint : l'objectif n'est pas terminé, il attend ta décision."))


def _cycle(goal):
    """One cycle: a working turn, then the judgment. Returns False without doing anything when a seat is not free or the
    conversation is busy (the person comes first), True when a cycle took place."""
    ident = task_tree.row_id(goal)
    if turn_runner.full():
        return False
    conv, new = _conversation(goal)
    try:
        seat = turn_runner.reserve(
            conv, work=goal["workspace"], also=lambda stop: ALIVE["stops"].__setitem__(ident, stop)
        )
    except turn_runner.TurnRefused as refusal:
        if new:
            storage.conv_delete(conv["id"])
        return False if refusal.code != turn_runner.WORKSPACE_CONFLICT else _workspace_refused(ident, refusal.message)
    try:
        task_tree.transition(ident, "running", fields={"conversation": conv["id"]}, counted=False)
    except task_tree.TreeError:
        seat.release()
        ALIVE["stops"].pop(ident, None)
        return False
    stop, autonomous = seat.stop, bool(goal.get("autonome"))
    r = dict(
        _m.settings(),
        mode="technique",
        memoire_longue="fichier",
        fiche_scribe=True,
        auto_ecriture=autonomous,
        auto_commandes=autonomous,
    )
    before = sum(1 for x in conv["messages"] if x.get("role") == "tool")
    state, failure, started, given = {"refused": [], "errors": [], "yielded": False}, None, _now(), goal.get("note", "")
    try:
        seat.run(cycle_prompt(goal), _follower(conv["id"], stop, state), r, identity="goal", read_only=not autonomous)
    except Exception as error:  # noqa: BLE001
        failure = error
        _m.log_event("Objectif « {} » : cycle en erreur : {!r}".format(goal["title"], error))
    finally:
        seat.release()
        ALIVE["stops"].pop(ident, None)
    if failure is None and state["errors"]:
        failure = RuntimeError(state["errors"][-1])
    current = find(ident)
    if current is None:
        return True
    return _after_cycle(ident, current, conv["id"], before, state, failure, stop, _now() - started, given)


def _workspace_refused(ident, message):
    task_tree.patch(ident, question=str(message)[:200])
    return False


def _consume_note(ident, given):
    """The person's message was given to the cycle that just ran: it is not given again. One that arrived during the cycle (or
    during the judgment) is a different text and stays for the next one."""
    if given:
        current = find(ident)
        if current is not None and current.get("note") == given:
            task_tree.patch(ident, note="")


def _after_cycle(ident, goal, conversation, before, state, failure, stop, seconds, given):
    _consume_note(ident, given)
    evidence = [*list(goal.get("evidence") or []), *_new_evidence(goal, conversation, before)][-EVIDENCE_KEPT:]
    fresh = {
        "evidence": evidence,
        "evidence_next": 1 + max([int(i["id"][1:]) for i in evidence] + [int(goal.get("evidence_next") or 1) - 1]),
        "worked_s": float(goal.get("worked_s") or 0) + seconds,
    }
    if goal["state"] != "running":
        # the person paused, cancelled or changed it meanwhile: what the cycle saw is kept, nothing more is decided
        task_tree.patch(ident, **fresh)
        return True
    if state["yielded"] and not failure:
        # a message of the person arrived: the cycle is not counted nor judged, the goal waits its turn
        task_tree.transition(ident, "pending", _t("Cédé à ton message."), fields=fresh, counted=False)
        return True
    if failure is not None:
        errors = int(goal.get("errors") or 0) + 1
        fields = dict(fresh, errors=errors)
        spent = budgets.exceeded("goal", {"errors": errors}, {"errors": MAX_CONSECUTIVE_ERRORS})
        if spent is not None:
            budgets.report("goal", goal["id"], spent)
            task_tree.transition(
                ident,
                "paused",
                _t("En pause après {} erreurs de suite : {}").format(MAX_CONSECUTIVE_ERRORS, str(failure)[:160]),
                fields=fields,
                counted=False,
            )
            _notify(goal, _t("en pause après des erreurs : {}").format(str(failure)[:200]))
        else:
            task_tree.transition(ident, "pending", str(failure)[:200], fields=fields, counted=False)
        return True
    if stop.is_set():
        task_tree.transition(
            ident, "paused", _t("Arrêtée par toi. Dis-lui de continuer quand tu veux."), fields=fresh, counted=False
        )
        return True
    fields = dict(fresh, cycles=int(goal.get("cycles") or 0) + 1, errors=0)
    if state["refused"]:
        # SECURITY-014: nobody was there to approve; it does not go on as if nothing was asked
        actions = state["refused"][:3]
        question = _t(
            "Lutin a besoin de ton accord pour : {}. Personne n'était là pour le donner : rien n'a été fait. Si tu es d'accord, rends l'objectif autonome ou ajoute une règle d'accord, puis dis-lui de continuer."
        ).format(" ; ".join(actions))
        decision = {"verdict": "BLOCKED", "reason": question, "next": "", "wait_minutes": 0, "cited": []}
        tasks.note("goal", goal["id"], "approval_needed", {"actions": actions})
        apply_verdict(ident, goal, decision, fields)
        _notify(goal, _t("attend ton accord pour : {}").format(" ; ".join(actions)[:200]))
        return True
    final = ""
    try:
        for message in reversed(_m.conv_read(conversation).get("messages") or []):
            if message.get("role") == "assistant" and message.get("content"):
                final = str(message["content"])
                break
    except (ValueError, OSError):
        pass
    merged = dict(goal, **fields)
    decision = judge(merged, evidence, final)
    decision, stopped = run_checks(ident, merged, decision)
    if stopped:
        # the person paused or cancelled the goal while a check ran: what the cycle saw is kept, nothing is decided
        task_tree.patch(ident, **fields)
        return True
    new_state = apply_verdict(ident, merged, dict(decision), fields)
    if new_state == "completed":
        _notify(goal, _t("objectif atteint. {}").format(decision["reason"][:300]))
    elif new_state in ("blocked", "waiting_approval"):
        _notify(goal, _t("a besoin de toi : {}").format((decision["reason"] or "")[:300]))
    return True


def one_step():
    """Moves the first goal that can work by one cycle (a sleeping goal whose time has come wakes first). Returns True if a
    cycle took place."""
    if not tasks.available():
        return False
    now = _now()
    for goal in read():
        if goal["state"] == "waiting_dependency" and goal.get("wait_until") and float(goal["wait_until"]) <= now:
            try:
                task_tree.transition(task_tree.row_id(goal), "pending", fields={"wait_until": 0}, counted=False)
            except task_tree.TreeError:
                continue
    task_tree.refresh()
    for goal in task_tree.runnable():
        if goal["kind"] != "goal":
            continue
        ident = task_tree.row_id(goal)
        spent = _spent(goal)
        if spent is not None:
            _block_on_budget(ident, goal, spent)
            continue
        if _cycle(goal):
            return True
        if turn_runner.full():
            return False  # nobody has a seat: the loop waits instead of spinning
    return False


# --- The person's actions
def action(ident, name, data=None):
    """pause, resume, continue (a `note` and more `add_hours` or `add_cycles` may come with it), accept (the person says it
    is done: the way out of a review or a budget), cancel, message (a `text` for the next cycle). Returns the view."""
    data = data or {}
    goal = find(ident)
    if goal is None:
        raise task_tree.TreeError("not_found", _t("Cet objectif n'existe plus."))
    stop = ALIVE["stops"].get(ident)
    if name == "pause":
        task_tree.transition(ident, "paused", _t("En pause."), counted=False)
        if stop is not None:
            stop.set()
    elif name in ("resume", "continue"):
        fields = {"errors": 0, "question": "", "wait_until": 0, "blocked_by_dependency": False}
        if name == "continue":
            if data.get("note"):
                fields["note"] = _clean(data["note"], 2000)
            budget = dict(goal.get("budget") or {})
            for key, name_, high in (("add_hours", "hours", HOURS_MAX), ("add_cycles", "cycles", CYCLES_MAX)):
                if key in data:
                    more = _limit(data[key], key, 1, high, None)
                    budget[name_] = min(high * 4, int(budget.get(name_, 0)) + more)
            fields["budget"] = budget
        task_tree.transition(ident, "pending", "", fields=fields, counted=False)
    elif name == "accept":
        result = _clean(data.get("note"), 1000) or _t("Validé par toi.")
        task_tree.transition(
            ident, "completed", "", result, fields={"question": "", "verdict": "ACCEPTED"}, counted=False
        )
        tasks.note("goal", goal["id"], "accepted", {"by": "person", "note": result})
    elif name == "cancel":
        task_tree.cancel(ident, _t("Annulée par toi."))
        if stop is not None:
            stop.set()
    elif name == "message":
        text = _clean(data.get("text"), 2000)
        if not text:
            raise task_tree.TreeError("invalid", _t("Écris ta réponse ou ta consigne."))
        task_tree.patch(ident, note=text)
    else:
        raise task_tree.TreeError("invalid", _t("Action inconnue."))
    return view(find(ident))


def remove(ident):
    """Deletes a goal and what is below it (and their history); a cycle in progress is stopped first."""
    stop = ALIVE["stops"].get(ident)
    if stop is not None:
        stop.set()
    return task_tree.remove(ident)


# --- The thread
def loop():
    """The goal loop. A failure is logged and the loop goes on."""
    while not ALIVE["stop"].is_set():
        try:
            if not one_step():
                ALIVE["stop"].wait(PERIOD)
        except Exception as error:  # noqa: BLE001
            _m.log_event(f"Objectifs : {error!r}")
            ALIVE["stop"].wait(PERIOD)


def recover():
    """At the start of the thread, after Lutin stopped: a goal that was running did not finish its cycle. Its last turn may
    have left a tool call without its result: nobody knows whether that action happened, so it asks the person (`blocked`,
    the action named; the call is never run again). Otherwise it goes back to `pending` and cycles again: what it did is in
    its conversation, and its criteria, evidence and budget are in the table. Each is a `recovered` event."""
    if not tasks.available():
        return 0
    count = 0
    for goal in read():
        if goal["state"] != "running":
            continue
        ident = task_tree.row_id(goal)
        conv = (
            _m.conv_read(goal["conversation"])
            if goal.get("conversation") and storage.conv_exists(goal["conversation"])
            else None
        )
        uncertain = storage.unanswered_calls(conv) if conv else []
        if uncertain:
            names = [(c.get("function") or {}).get("name", "") or "?" for c in uncertain]
            question = _t(
                "Lutin s'est arrêté pendant « {} » : on ne sait pas si c'est fait. Vérifie, puis dis-lui de continuer."
            ).format(", ".join(names))
            task_tree.transition(ident, "blocked", question, fields={"question": question}, counted=False)
            tasks.note("goal", goal["id"], "recovered", {"resumed": False, "uncertain": names})
        else:
            task_tree.transition(ident, "pending", "", counted=False)
            tasks.note("goal", goal["id"], "recovered", {"resumed": True})
        count += 1
    return count


def start():
    """Starts the goal thread, unless it runs already; the goals that were running are recovered first."""
    if ALIVE["fil"] and ALIVE["fil"].is_alive():
        return
    recover()
    ALIVE["stop"].clear()
    ALIVE["fil"] = threading.Thread(target=loop, daemon=True, name="goals")
    ALIVE["fil"].start()


def stop_goals():
    """Stops the loop and every running turn."""
    ALIVE["stop"].set()
    for event in list(ALIVE["stops"].values()):
        event.set()


# The state this module keeps, declared for a new context and its conformance test (ADR 0014, stage 3).
_context.register(__name__, ALIVE, initial=True, close=lambda: _context.stopping(stop_goals, ALIVE["fil"]))
