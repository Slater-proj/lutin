"""The plan step (ADR 0032, V2 task L-4): with the option « plan first », a request starts with a step where the model
reads but does not write or run commands, and proposes a plan; the person approves it (as it is or edited) or refuses it.

The plan has one home: approved, its steps become the conversation's task list (`taches`, ticked by the model as it goes)
and the « Plan » of the progress sheet (ADR 0019). Nothing else stores it. The proposal waits in the conversation
(`plan_propose`) until the person decides; the approval leaves `plan_go` for the next turn, which carries it out instead of
planning again, and `plan_approuve` so that a change of plan by the model is said, not silent.

The tools are the same in both steps (the start of the request stays identical, ADR 0013): a tool that changes something
is refused at the call, with the reason, during the plan step.
"""

import re

from . import forms
from . import progress_sheet
from . import tool_table
from .i18n import t as _t

MAX_STEPS = 12
MAX_STEP_CHARS = 240
# Lines of an answer that read as steps: « 1. », « 1) », « - », « * », « • ».
RE_STEP = re.compile(r"^\s*(?:\d{1,2}[.)]|[-*•])\s+(.+?)\s*$")

PLAN_DIRECTIVE = (
    "ÉTAPE DE PLAN : avant de faire quoi que ce soit, propose un plan. Tu peux lire et chercher pour le préparer, mais "
    "n'écris aucun fichier et ne lance aucune commande : ce sera refusé tant que la personne n'a pas approuvé le plan. "
    "Donne les étapes avec l'outil `taches`, ou en liste numérotée (une étape par ligne, courte et vérifiable), puis "
    "arrête-toi : la personne approuve, modifie ou refuse le plan."
)


def starts(conv, settings):
    """True when this turn is a plan step: the option is on, the turn is not a mission's (it plans with its own sheet),
    and no approved plan waits to be carried out."""
    return bool(settings.get("plan_dabord")) and not settings.get("_mission") and not conv.get("plan_go")


def allowed(name):
    """During the plan step: the tools that only read, the task list (where the plan is written) and the form, for the
    questions the plan depends on (lutin.forms)."""
    tool = tool_table.TABLE.get(name)
    return name in ("taches", forms.TOOL) or (tool is not None and tool.effect == tool_table.READ)


def refusal(name):
    return _t(
        "Étape de plan : « {} » n'est pas permis avant que la personne approuve le plan. Lis et cherche si besoin, puis "
        "propose les étapes (outil taches ou liste numérotée)."
    ).format(name)


def steps_from_answer(answer):
    """The steps written in the answer: its numbered or bulleted lines, at most MAX_STEPS."""
    found = []
    for line in str(answer or "").splitlines():
        match = RE_STEP.match(line)
        if match and match.group(1).strip():
            found.append(match.group(1).strip()[:MAX_STEP_CHARS])
    return found[:MAX_STEPS]


def finish(conv, ctx, emit):
    """At the end of a plan step: the proposal is the task list the model wrote during the step, else the steps of its
    answer. Kept in the conversation and sent to the page (`plan`); no steps, no proposal (the answer stays)."""
    steps = []
    if ctx.get("taches_maj"):
        steps = [t["texte"] for t in conv.get("taches") or []][:MAX_STEPS]
        # the proposal is not the plan yet: the list waits for the approval
        conv["taches"] = []
    if not steps:
        answer = next(
            (
                m.get("content") or ""
                for m in reversed(conv["messages"])
                if m.get("role") == "assistant" and m.get("content")
            ),
            "",
        )
        steps = steps_from_answer(answer)
    if not steps:
        conv.pop("plan_propose", None)
        return
    conv["plan_propose"] = steps
    emit({"type": "plan", "etapes": steps})


def view(conv):
    return {"proposal": conv.get("plan_propose") or None, "approved": conv.get("plan_approuve") or None}


def approve(conv, steps=None):
    """The person approves the proposal (or their edit of it): the task list, the sheet's plan, and the next turn acts."""
    chosen = list(steps) if steps else list(conv["plan_propose"])
    conv["taches"] = [{"texte": s, "etat": "a_faire"} for s in chosen]
    conv["taches_age"] = 0
    conv["plan_approuve"] = chosen
    conv["plan_go"] = chosen
    conv.pop("plan_propose", None)
    progress_sheet.modify(conv["id"], "plan", "\n".join(chosen), "remplacer")


def refuse(conv):
    conv.pop("plan_propose", None)


def execution_directive(steps):
    """For the turn after an approval: carry out the approved steps, ticking them."""
    return (
        "Plan approuvé par la personne : exécute-le maintenant, étape par étape, sans replanifier. Coche chaque étape "
        "avec l'outil `taches` quand elle est faite. Étapes : "
        + " ; ".join(f"{i}. {s}" for i, s in enumerate(steps, 1))
    )


def change_notice(conv, texts):
    """When the model changes an approved plan with `taches`: what it added and dropped, said to the person; '' when
    the steps are the same. The new list becomes the approved one."""
    approved = conv.get("plan_approuve")
    if not approved:
        return ""
    added = [t for t in texts if t not in approved]
    dropped = [t for t in approved if t not in texts]
    if not added and not dropped:
        return ""
    conv["plan_approuve"] = list(texts)
    parts = []
    if added:
        parts.append(_t("ajouté : {}").format(" ; ".join(added)))
    if dropped:
        parts.append(_t("retiré : {}").format(" ; ".join(dropped)))
    return _t("✎ Lutin a changé le plan ({}).").format(", ".join(parts))
