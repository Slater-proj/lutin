"""Forms the model puts to the person (2.1): several questions answered at once, instead of one question per message.

When the model needs information it cannot find by itself (a choice between options, a few details, a yes or a no), it
calls the tool `demander` with a title and 1 to MAX_QUESTIONS questions. Each question is one of TYPES: one choice
among options, several choices, a line of text, a longer text, or yes/no. A choice always accepts an answer of the
person's own (« Autre »), the way a person would answer a colleague.

The call changes nothing: it checks the questions (`normalise`), keeps the form in the conversation (`formulaire`) and
ends the turn, so that the model does not guess the answers. The page shows the form; the person answers it (the answers
are checked against the form kept here, `answer`) and the next message carries them as plain text, the same for every
model: « Réponses au formulaire « … » : » then one line per question. A message typed instead of answering, or the
person closing the form, drops it (`clear`).

A model that writes its questions in its answer instead (many do, and the discussion mode sends no tool) gets the same
form: `from_answer` reads the questions the answer ends with (`questions_in`), at the end of the turn.

Everything written by the model is plain text for the page (shown as text, never as markup); the lengths are bounded so
that a confused model cannot fill the screen.
"""

import re
import secrets

from .i18n import t as _t

TOOL = "demander"
KEY = "formulaire"  # in the conversation: the form that waits for the person's answers
ASKED = "formulaire_demande"  # in the context of a turn: a form was shown, the turn ends after this step
NOBODY = "sans_personne"  # in the context of a turn (and `_sans_personne` in its settings): nobody can answer

SINGLE, MULTIPLE, LINE, LONG, YES_NO = "choix", "choix_multiple", "texte", "texte_long", "oui_non"
TYPES = (SINGLE, MULTIPLE, LINE, LONG, YES_NO)
# What small models write instead (seen in English and in French): read as the type they mean.
ALIASES = {
    "single": SINGLE,
    "choice": SINGLE,
    "radio": SINGLE,
    "select": SINGLE,
    "choix_unique": SINGLE,
    "multiple": MULTIPLE,
    "multi": MULTIPLE,
    "checkbox": MULTIPLE,
    "multiple_choice": MULTIPLE,
    "choix_multiples": MULTIPLE,
    "text": LINE,
    "string": LINE,
    "ligne": LINE,
    "textarea": LONG,
    "long_text": LONG,
    "paragraph": LONG,
    "yes_no": YES_NO,
    "yesno": YES_NO,
    "boolean": YES_NO,
    "bool": YES_NO,
    "confirm": YES_NO,
}

MAX_QUESTIONS = 8
MAX_OPTIONS = 8
MAX_TITLE = 120
MAX_INTRO = 500
MAX_QUESTION = 300
MAX_OPTION = 120
MAX_LINE = 500
MAX_LONG = 4000


def _text(value, limit):
    """One line of plain text: spaces folded, cut at `limit`."""
    return " ".join(str(value if value is not None else "").split())[:limit]


def _required(value):
    """`requis` as the model wrote it: a boolean, or the same as a text or a number ("false", "0", "non")."""
    if isinstance(value, str):
        return value.strip().lower() not in ("false", "0", "non", "no", "faux")
    return value is not False and value != 0


def _option(value):
    """One option: a text, or the text of an object (`label`, `value`, `text`); anything else is no option."""
    if isinstance(value, dict):
        value = next(
            (value[k] for k in ("label", "value", "text", "texte") if isinstance(value.get(k), (str, int, float))), ""
        )
    elif not isinstance(value, (str, int, float)) or isinstance(value, bool):
        return ""
    return _text(value, MAX_OPTION)


def _type(question):
    raw = _text(question.get("type"), 40).lower().replace("-", "_").replace(" ", "_")
    if raw in TYPES:
        return raw
    if raw in ALIASES:
        return ALIASES[raw]
    if not raw:
        return SINGLE if question.get("options") else LINE
    return None


def normalise(args, error):
    """The form the model asked for, checked and bounded, or `error` (the caller's ToolError) raised with what to fix:
    the model reads it and calls again."""
    if not isinstance(args, dict):
        raise error(_t("Arguments attendus : titre et questions."))
    title = _text(args.get("titre"), MAX_TITLE)
    questions = args.get("questions")
    if not isinstance(questions, list) or not questions:
        raise error(_t("Donne au moins une question dans « questions » (une liste)."))
    if len(questions) > MAX_QUESTIONS:
        raise error(_t("Au plus {} questions par formulaire : garde les plus utiles.").format(MAX_QUESTIONS))
    checked = []
    for index, question in enumerate(questions, 1):
        if isinstance(question, str):
            question = {"question": question}
        if not isinstance(question, dict):
            raise error(_t("Question {} : un objet est attendu (question, type, options).").format(index))
        text = _text(question.get("question") or question.get("texte") or question.get("label"), MAX_QUESTION)
        if not text:
            raise error(_t("Question {} : le texte de la question manque.").format(index))
        kind = _type(question)
        if kind is None:
            raise error(_t("Question {} : type inconnu. Types : {}.").format(index, ", ".join(TYPES)))
        item = {"id": f"q{index}", "question": text, "type": kind, "requis": _required(question.get("requis", True))}
        if kind in (SINGLE, MULTIPLE):
            options = question.get("options")
            if not isinstance(options, list):
                raise error(
                    _t("Question {} : « options » doit être une liste de 2 à {} textes.").format(index, MAX_OPTIONS)
                )
            seen = []
            for option in options:
                option = _option(option)
                if option and option not in seen:
                    seen.append(option)
            if not 2 <= len(seen) <= MAX_OPTIONS:
                raise error(
                    _t("Question {} : « options » doit être une liste de 2 à {} textes.").format(index, MAX_OPTIONS)
                )
            item["options"] = seen
        default = question.get("defaut")
        if kind == SINGLE and _text(default, MAX_OPTION) in item.get("options", ()):
            item["defaut"] = _text(default, MAX_OPTION)
        elif kind == MULTIPLE and isinstance(default, list):
            chosen = [o for o in item["options"] if o in {_text(d, MAX_OPTION) for d in default}]
            if chosen:
                item["defaut"] = chosen
        elif kind == YES_NO and isinstance(default, bool):
            item["defaut"] = default
        elif kind in (LINE, LONG) and isinstance(default, str) and default.strip():
            item["defaut"] = default.strip()[: MAX_LINE if kind == LINE else MAX_LONG]
        checked.append(item)
    return {
        "titre": title or _t("Quelques questions"),
        "intro": _text(args.get("intro"), MAX_INTRO),
        "questions": checked,
    }


def nobody_answers(ctx):
    """A mission, or a turn nobody watches (scheduled task, automatic reply, team seat, /learn): no form there."""
    return bool(ctx.get("mission") or ctx.get(NOBODY))


def ask(args, ctx, error):
    """The tool: the form is kept in the conversation and shown; the turn ends after this step (`ASKED`)."""
    if nobody_answers(ctx):
        raise error(
            _t(
                "Pas de formulaire pendant une mission : personne n'est là pour répondre. Note la question dans le suivi."
            )
        )
    if ctx.get(ASKED):
        return _t("Un formulaire est déjà montré pendant ce tour : attends les réponses.")
    form = normalise(args, error)
    form["id"] = secrets.token_hex(4)
    conv = ctx.get("conv")
    if conv is not None:
        conv[KEY] = form
    ctx[ASKED] = True
    emit = ctx.get("emit")
    if emit:
        emit({"type": "formulaire", "id": form["id"], "titre": form["titre"], "questions": len(form["questions"])})
    return _t(
        "Formulaire « {} » montré à l'utilisateur ({} question(s)). Le tour s'arrête ici : n'écris rien de plus, ses "
        "réponses arriveront dans son prochain message."
    ).format(form["titre"], len(form["questions"]))


def view(conv):
    return {"form": conv.get(KEY) or None}


def clear(conv):
    """Drop the waiting form (a message typed instead of answering, or the person closed it)."""
    return conv.pop(KEY, None) is not None


class AnswerError(ValueError):
    """Answers that do not fit the form: the message says which question."""


def _answer_of(question, value):
    """The answer to one question as the text of the message, "" when it is left empty."""
    kind = question["type"]
    if kind == YES_NO:
        if value is None or value == "":
            return ""
        if not isinstance(value, bool):
            raise AnswerError(_t("« {} » : oui ou non attendu.").format(question["question"]))
        return _t("oui") if value else _t("non")
    if kind == MULTIPLE:
        if value is None:
            return ""
        if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
            raise AnswerError(_t("« {} » : une liste de choix est attendue.").format(question["question"]))
        chosen = []
        for v in value:
            v = _text(v, MAX_LINE)
            if v and v not in chosen:
                chosen.append(v)
        if len(chosen) > len(question["options"]) + 1:
            raise AnswerError(_t("« {} » : trop de choix.").format(question["question"]))
        return ", ".join(chosen)
    if value is None:
        return ""
    if not isinstance(value, str):
        raise AnswerError(_t("« {} » : un texte est attendu.").format(question["question"]))
    if kind == LONG:
        if len(value) > MAX_LONG:
            raise AnswerError(_t("« {} » : au plus {} caractères.").format(question["question"], MAX_LONG))
        return value.strip()
    if len(value) > MAX_LINE:
        raise AnswerError(_t("« {} » : au plus {} caractères.").format(question["question"], MAX_LINE))
    return _text(value, MAX_LINE)


def answer(conv, form_id, answers):
    """The person's answers, checked against the waiting form: the text of the next message. The form is dropped.

    Raises LookupError when no form waits (or another one does), AnswerError when an answer does not fit."""
    form = conv.get(KEY)
    if not form or form.get("id") != form_id:
        raise LookupError(form_id)
    if not isinstance(answers, dict) or set(answers) - {q["id"] for q in form["questions"]}:
        raise AnswerError(_t("Réponses attendues : un objet {question: réponse} pour les questions du formulaire."))
    lines = []
    for question in form["questions"]:
        text = _answer_of(question, answers.get(question["id"]))
        if not text and question["requis"]:
            raise AnswerError(_t("« {} » : une réponse est demandée.").format(question["question"]))
        shown = text if "\n" not in text else "\n  " + text.replace("\n", "\n  ")
        lines.append("- " + question["question"] + " : " + (shown or _t("(sans réponse)")))
    conv.pop(KEY, None)
    return _t("Réponses au formulaire « {} » :").format(form["titre"]) + "\n" + "\n".join(lines)


# ---------------------------------------------------------------------------------------------- questions written as text
# Many models write their questions in the answer instead of calling the tool, and the discussion mode sends no tool at
# all. When the answer ENDS with a block of questions, the block is read as a form: a line ending with « ? » (numbered,
# bulleted, in bold or not, a short remark in brackets allowed after it) is a question; the lines under it that read as
# options (« a) », « B. », « 1) », « - », « [ ] ») are its choices. Only the end of the answer counts, so a text that
# asks questions and answers them (a FAQ) is not taken; it takes two questions, or one with at least two choices, so
# that « Veux-tu que je continue ? » stays a sentence. The answer stays as written: the form is one more way to answer
# it, and since it is guessed from the text, no question is required.
_PREFIX = r"^\s*(?:#{1,6}\s+)?(?:\*\*|__)?\s*(?:(?:Q(?:uestion)?\s*)?\d{1,2}\s*[.):\-]\s*|[-*•]\s+)?(?:\*\*|__)?\s*"
RE_QUESTION = re.compile(_PREFIX + r"(.{3,}?\?(?:\s*\([^()]{1,80}\))?)\s*(?:\*\*|__)?\s*$", re.I)
RE_OPTION = re.compile(
    r"^\s*(?:[-*•]\s+)?(?:\[ ?\]\s*|[☐□⬜]\s*|\(?[a-hA-H][.)]\s+|[a-hA-H]\s+-\s+|\d{1,2}[.)]\s+|[-*•]\s+)"
    r"(?:\*\*|__)?(.+?)(?:\*\*|__)?\s*$"
)
# A line that only separates the questions: a heading, a rule, « **Question 1** ».
RE_LABEL = re.compile(
    r"^\s*(?:#{1,6}\s+.*|[-*_]{3,}|(?:\*\*|__)?\s*(?:Q(?:uestion)?|Exercice)\s*\d{1,2}\s*[:.]?\s*(?:\*\*|__)?)\s*$",
    re.I,
)
RE_MULTIPLE = re.compile(
    r"plusieurs (?:réponses|choix)|une ou plusieurs|tout ce qui s'applique|coche[sz]? (?:tout|toutes|celles|ceux|les)|"
    r"several answers|more than one|all that apply|select all|choose all|check all|tick all",
    re.I,
)
TRAILING = 2  # short closing lines allowed after the block (« Réponds quand tu veux ! »)
MAX_TRAILING = 160
# A longer line is text, never a question nor an option. With this bound and the blanks of every line folded to one space
# (`_flat`), the patterns above stay fast: several optional blanks in a row made a line of 400 spaces take 12 seconds.
MAX_SCAN = 600


RE_FENCE = re.compile(r"^\s*(```|~~~)")


def _flat(line):
    """The line with its blanks folded to one space, as the patterns read it."""
    return " ".join(line.split())


def _kind_of(line):
    """« question », « option », « label » (kept in the block, ignored) or None (a line of the text: a quoted line, the
    fence of a code block, a long line). `line` is folded (`_flat`)."""
    if not line:
        return "label"
    if len(line) > MAX_SCAN:
        return None
    if line.lstrip().startswith(">") or RE_FENCE.match(line):
        return None
    if RE_QUESTION.match(line):
        return "question"
    if RE_OPTION.match(line):
        return "option"
    if RE_LABEL.match(line):
        return "label"
    return None


def _plain(text):
    return _text(str(text).replace("**", "").replace("__", ""), MAX_QUESTION)


def questions_in(answer):
    """The block of questions that ends `answer`, as the arguments of the tool (`{"titre", "questions"}`), or None."""
    lines = [_flat(line) for line in str(answer or "").splitlines()]
    if sum(1 for line in lines if RE_FENCE.match(line)) % 2:
        return None  # the answer ends inside a code block (cut short): what looks like questions is code
    while lines and not lines[-1].strip():
        lines.pop()
    for _ in range(TRAILING):
        if (
            lines
            and _kind_of(lines[-1]) is None
            and not RE_FENCE.match(lines[-1])
            and len(lines[-1].strip()) <= MAX_TRAILING
        ):
            lines.pop()
            while lines and not lines[-1].strip():
                lines.pop()
    block = []
    while lines and _kind_of(lines[-1]) is not None:
        block.append(lines.pop())
    found = []
    for line in reversed(block):
        kind = _kind_of(line)
        if kind == "question":
            found.append({"question": _plain(RE_QUESTION.match(line).group(1)), "options": []})
        elif kind == "option":
            if not found:
                continue  # a list before the first question (a summary) belongs to the text above
            found[-1]["options"].append(_text(RE_OPTION.match(line).group(1).replace("**", ""), MAX_OPTION))
    if not found or (len(found) < 2 and len(found[0]["options"]) < 2):
        return None
    questions = []
    for item in found[:MAX_QUESTIONS]:
        options = [option for option in dict.fromkeys(item["options"]) if option][:MAX_OPTIONS]
        if len(options) >= 2:
            kind = MULTIPLE if RE_MULTIPLE.search(item["question"]) else SINGLE
            questions.append({"question": item["question"], "type": kind, "options": options})
        else:
            questions.append({"question": item["question"], "type": LINE})
    return {"titre": "", "questions": questions}


def from_answer(conv, ctx, emit):
    """At the end of a turn where no form was asked: the questions the answer ends with become the waiting form."""
    if ctx.get(ASKED) or nobody_answers(ctx):
        return False
    answer = ""
    for message in reversed(conv.get("messages") or []):
        if message.get("role") == "user":
            break  # the person wrote after it: those questions were answered, or passed over
        if message.get("role") == "assistant" and message.get("content"):
            answer = message["content"]
            break
    args = questions_in(answer if isinstance(answer, str) else "")
    if args is None:
        return False
    form = normalise(args, ValueError)
    for question in form["questions"]:
        question["requis"] = False
    form["id"] = secrets.token_hex(4)
    form["origine"] = "texte"
    conv[KEY] = form
    ctx[ASKED] = True
    emit({"type": "formulaire", "id": form["id"], "titre": form["titre"], "questions": len(form["questions"])})
    return True
