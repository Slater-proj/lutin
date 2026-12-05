"""The progress sheet: the memory of a very long conversation, kept in a file rather than summarised by the model.

The problem with a local model on a long conversation: the context window is small, the beginning is forgotten (or
summarised, with losses), and when the user says "yes, let's act" the model no longer knows where it is and plans again.
Here the essentials fit in a short sheet, kept up to date and read again at every answer: objective, decisions, plan,
current step, what is done, open questions, files touched, latest requests.

Rules that keep it solid:
- one sheet per conversation, in donnees/suivis/<identifier>.md. It disappears with the conversation, and orphan sheets
  are cleaned up;
- it is BOUNDED (number of lines per section, length of lines, share of the context window): it cannot grow without end
  nor slow down every answer. The share it takes is measured and shown;
- the model can update it (the "suivi" tool), but it also fills itself (latest requests, files touched): a small model
  that forgets the tool does not leave it empty;
- it is added BEFORE the last question and not in the system message: the beginning of the conversation stays identical
  from one answer to the next, so Ollama keeps it in cache and reads it faster.
"""

import re
import unicodedata

from .core_proxy import lazy_core as _m  # core imports this module back: see core_proxy
from .i18n import t as _t
from . import app_context as _context

SECTIONS = (
    ("objectif", "Objectif"),
    ("decisions", "Décisions"),
    ("plan", "Plan"),
    ("etape", "Étape en cours"),
    ("fait", "Fait"),
    ("ouvert", "Questions ouvertes"),
    ("fichiers", "Fichiers touchés"),
    ("demandes", "Dernières demandes"),
)
KEYS = tuple(c for c, _ in SECTIONS)
TITLES = dict(SECTIONS)
MAX_LINES = {
    "objectif": 3,
    "decisions": 25,
    "plan": 20,
    "etape": 3,
    "fait": 15,
    "ouvert": 10,
    "fichiers": 30,
    "demandes": 6,
}
MAX_LINE = 240
# past the ceiling, the first 5 decisions are kept, with the most recent ones
KEPT_FIRST_DECISIONS = 5
# order in which the sections are given to the model: the essentials first, so that a cut only removes the end
RENDER_ORDER = (
    "objectif",
    "etape",
    "ouvert",
    "decisions",
    "plan",
    "fait",
    "fichiers",
    "demandes",
)
MAX_SHARE = 0.10  # share of the context window the sheet may take (beyond it, the sheet is shortened)
SHARE_WARNING = 0.07  # beyond this share, the page warns
CHARS_PER_TOKEN = 3
RE_ID = re.compile(r"^[A-Za-z0-9_-]{4,64}$")
CONFIRMATION_WORDS = {
    "oui",
    "ok",
    "okay",
    "yes",
    "go",
    "daccord",
    "dac",
    "ouais",
    "parfait",
    "valide",
    "valider",
    "lance",
    "lancez",
    "continue",
    "continuez",
    "allez",
    "vasy",
    "fais",
    "faisle",
    "fonce",
    "cestbon",
    "onyva",
    "action",
    "proceed",
    "confirm",
    "confirme",
    "execute",
    "executez",
    "vas",
    "y",
    "on",
    "passe",
    "a",
    "laction",
    "le",
    "c",
    "est",
    "bon",
    "d",
    "accord",
    "do",
    "it",
    "cest",
    "ahead",
    "please",
    "svp",
    "stp",
    "merci",
    "super",
    "nickel",
    "bien",
    "sur",
    "carrement",
}
# read cache: sheet file path -> (modification time, sections), so that an unchanged sheet is not parsed again
_cache = {}


def folder():
    """The folder holding the sheets, one <identifier>.md file per conversation."""
    return _m.DATA / "suivis"


def path(ident):
    """The sheet file of a conversation. Raises ValueError for an identifier that is not well formed."""
    if not RE_ID.match(str(ident or "")):
        raise ValueError(_t("Conversation inconnue."))
    return folder() / (str(ident) + ".md")


def clean_line(text):
    """Return one line of the sheet: no "#", single spaces, at most MAX_LINE characters."""
    return " ".join(str(text or "").replace("#", "").split())[:MAX_LINE]


def normalize_section(name):
    """Return the key of a section from the name the user or the model gave (accents, case and common synonyms
    accepted).

    Raises ToolError for an unknown section.
    """
    base = unicodedata.normalize("NFKD", str(name or "").lower()).encode("ascii", "ignore").decode()
    base = re.sub(r"[^a-z]", "", base)
    # the aliases are matched without accents, spaces or punctuation
    alias = {
        "objectif": "objectif",
        "but": "objectif",
        "decision": "decisions",
        "decisions": "decisions",
        "plan": "plan",
        "etape": "etape",
        "etapeencours": "etape",
        "encours": "etape",
        "fait": "fait",
        "faits": "fait",
        "fini": "fait",
        "termine": "fait",
        "ouvert": "ouvert",
        "ouverts": "ouvert",
        "questions": "ouvert",
        "questionsouvertes": "ouvert",
        "question": "ouvert",
        "fichier": "fichiers",
        "fichiers": "fichiers",
        "fichierstouches": "fichiers",
        "demande": "demandes",
        "demandes": "demandes",
        "dernieresdemandes": "demandes",
    }
    key = alias.get(base)
    if not key:
        raise _m.ToolError(_t("Section inconnue : « {} ». Sections : {}.").format(name, ", ".join(KEYS)))
    return key


def empty():
    """Return a sheet with every section empty."""
    return {c: [] for c in KEYS}


def clamp(sections):
    """Put the sheet within its limits: short lines, no duplicate, a maximum number of lines per section (the most
    recent are kept).
    """
    out = empty()
    for key in KEYS:
        seen, lines = set(), []
        for raw in sections.get(key, []):
            line = clean_line(raw)
            if line and line.lower() not in seen:
                seen.add(line.lower())
                lines.append(line)
        if key == "decisions" and len(lines) > MAX_LINES[key]:
            # the first decisions found the project: they are kept
            lines = lines[:KEPT_FIRST_DECISIONS] + lines[len(lines) - (MAX_LINES[key] - KEPT_FIRST_DECISIONS) :]
        out[key] = lines[-MAX_LINES[key] :]
    return out


def serialize(ident, sections):
    """Return the Markdown text of a sheet, with a comment that names the conversation."""
    parts = ["# " + _t("Fiche de suivi"), f"<!-- lutin-suivi conversation={ident} -->", ""]
    for key, title in SECTIONS:
        if sections.get(key):
            parts.append("## " + title)
            parts += ["- " + line for line in sections[key]]
            parts.append("")
    return "\n".join(parts)


def parse(text):
    """Read the Markdown text of a sheet back into sections (unknown headings are ignored)."""
    sections, current = empty(), None
    by_title = {t.lower(): c for c, t in SECTIONS}
    for raw in (text or "").splitlines():
        if raw.startswith("## "):
            current = by_title.get(raw[3:].strip().lower())
        elif current and raw.startswith("- "):
            sections[current].append(raw[2:])
    return clamp(sections)


def read(ident):
    """Return the sections of a conversation's sheet, read from the file, or empty ones when there is no file."""
    f = path(ident)
    try:
        mtime = f.stat().st_mtime_ns
    except OSError:
        return empty()
    cached = _cache.get(str(f))
    if cached and cached[0] == mtime:
        return cached[1]
    try:
        sections = parse(f.read_text(encoding="utf-8"))
    except OSError:
        return empty()
    _cache[str(f)] = (mtime, sections)
    return sections


def write(ident, sections):
    """Store a conversation's sheet. An empty sheet deletes the file. Return the sections as stored."""
    f = path(ident)
    sections = clamp(sections)
    if not any(sections.values()):
        delete(ident)
        return sections
    f.parent.mkdir(parents=True, exist_ok=True)
    _m.write_atomic(f, serialize(ident, sections))
    _cache.pop(str(f), None)
    return sections


def delete(ident):
    """Delete the sheet (called when the conversation is deleted). Return True if it existed."""
    try:
        f = path(ident)
    except ValueError:
        return False
    _cache.pop(str(f), None)
    existed = f.is_file()
    f.unlink(missing_ok=True)
    return existed


def clean_orphans(existing_ids):
    """Delete the sheets whose conversation no longer exists. Return the number deleted."""
    count = 0
    try:
        for f in folder().glob("*.md"):
            if f.stem not in existing_ids:
                f.unlink(missing_ok=True)
                _cache.pop(str(f), None)
                count += 1
    except OSError:
        pass
    return count


def modify(ident, section, text, mode=""):
    """Update the sheet. Return a short report.

    mode: "remplacer" (replace: the default for objective, plan and current step), "ajouter" (add: the default for the
    others), "retirer" (remove the lines that contain the text).
    """
    key = normalize_section(section)
    sections = read(ident)
    new = [clean_line(x) for x in re.split(r"\n+", str(text or "")) if clean_line(x)]
    mode = (mode or ("remplacer" if key in ("objectif", "plan", "etape") else "ajouter")).lower()
    if mode not in ("remplacer", "ajouter", "retirer"):
        raise _m.ToolError(_t("Mode inconnu : « {} » (remplacer, ajouter ou retirer).").format(mode))
    if mode == "retirer":
        search = clean_line(text).lower()
        if not search:
            raise _m.ToolError(_t("Dis quelle ligne retirer."))
        before = len(sections[key])
        sections[key] = [line for line in sections[key] if search not in line.lower()]
        removed = before - len(sections[key])
        write(ident, sections)
        return _t("{} ligne(s) retirée(s) de « {} ».").format(removed, TITLES[key])
    if not new:
        raise _m.ToolError(_t("Texte vide."))
    sections[key] = new if mode == "remplacer" else sections[key] + new
    write(ident, sections)
    return _t("Fiche de suivi mise à jour : « {} ».").format(TITLES[key])


def after_turn(ident, request, answer, files=()):
    """Update the sheet automatically at the end of an answer, without calling the model.

    The request (and the start of the answer) joins "Dernières demandes", the files touched join "Fichiers touchés".
    """
    sections = read(ident)
    demand, reply = clean_line(request)[:110], clean_line(answer)[:110]
    if demand:
        sections["demandes"].append(demand + (" → " + reply if reply else ""))
    sections["fichiers"] += [str(f) for f in files]
    write(ident, sections)


def render(sections, budget):
    """Return the sheet text for the model, within the budget given.

    The objective and the current step come first. When it is too long, the oldest requests go first, then the files,
    the oldest "fait" lines, the end of the plan (the distant steps), the middle decisions (the first and the most
    recent stay), the rest of "fait", and finally the open questions. A plain cut, as a last resort, removes only the
    end.
    """
    sections = {c: list(v) for c, v in sections.items()}

    def text():
        parts = [
            f"{TITLES[key]} :\n" + "\n".join("- " + line for line in sections[key])
            for key in RENDER_ORDER
            if sections.get(key)
        ]
        return "\n".join(parts)

    for key, keep in (
        ("demandes", 0),
        ("fichiers", 0),
        ("fait", 2),
        ("plan", 1),
        ("decisions", 2),
        ("fait", 0),
        ("ouvert", 1),
    ):
        while len(text()) > budget and len(sections.get(key) or []) > keep:
            if key == "plan":
                sections[key].pop()  # the end of the plan: the most distant steps
            elif key == "decisions":
                sections[key].pop(1)  # a middle decision: the first and the most recent stay
            else:
                sections[key].pop(0)
    return text()[:budget]


def max_share():
    """Return the share of the context window the sheet may take.

    It is the "fiche_part" setting: 5 to 25 %, 10 by default.
    """
    try:
        return max(5, min(25, int(_m.settings().get("fiche_part", 10)))) / 100
    except (TypeError, ValueError):
        return MAX_SHARE


def character_budget(num_ctx):
    """How many characters of sheet fit in a request, from the context window size."""
    return int(num_ctx * max_share() * CHARS_PER_TOKEN)


def text_for_model(ident, num_ctx):
    """Return the block to give the model ('' when the sheet is empty)."""
    text = render(read(ident), character_budget(num_ctx))
    if not text:
        return ""
    return (
        "[Fiche de suivi] "
        + _t(
            "Tenue à jour pour cette conversation : fie-toi à elle pour savoir où on en est. Elle fait foi sur l'objectif, les décisions et l'étape en cours."
        )
        + "\n"
        + text
    )


def measure(ident, num_ctx):
    """Return {lignes, jetons, part, niveau, avertissement}: what the sheet costs at each answer.

    niveau is "ok", "attention" (the sheet takes much room) or "vide" (empty).
    """
    sections = read(ident)
    count = sum(len(v) for v in sections.values())
    if not count:
        return {"lignes": 0, "jetons": 0, "part": 0.0, "niveau": "vide", "avertissement": ""}
    tokens = len(render(sections, 10**9)) // CHARS_PER_TOKEN
    part = round(tokens / max(1, num_ctx), 3)
    ceiling = max_share()
    # the warning comes at seven tenths of the ceiling
    level = "attention" if part >= ceiling * SHARE_WARNING / MAX_SHARE else "ok"
    warning = (
        _t(
            "La fiche prend {} % de la fenêtre de contexte : elle ralentit chaque réponse et laisse moins de place à la conversation. Elle est raccourcie automatiquement au-delà de {} %."
        ).format(round(part * 100), round(ceiling * 100))
        if level == "attention"
        else ""
    )
    return {"lignes": count, "jetons": tokens, "part": part, "niveau": level, "avertissement": warning}


def is_confirmation(text):
    """True when the message is a plain confirmation ("oui", "ok vas-y", "on passe à l'action"...).

    That means at most 8 words, all of them confirmation words.
    """
    base = unicodedata.normalize("NFKD", str(text or "").lower()).encode("ascii", "ignore").decode()
    words = re.findall(r"[a-z]+", base.replace("'", "").replace("’", ""))
    return 0 < len(words) <= 8 and all(m in CONFIRMATION_WORDS for m in words)


# A question about the state of the work (ADR 0019, decision 6): the sheet answers it. The keyword recall would only
# bring back
# passages that share a word with « où » or « reste ». Short messages only: « corrige l'état du bouton » is a request,
# not a question
# about the work.
RE_STATE_QUESTION = re.compile(
    r"\bou en (est|sont|sommes|etait|etions)\b|\bon en est ou\b|\bou on en est\b|\bfai(s|re|t) (le|un) point\b|\bpoint (sur|d etape)\b"
    r"|\b(etat|point) (d avancement|du travail|du projet|des travaux)\b|\brecap\w*|\bresume (moi )?(ce qu|ou)\b|\b(que|qu est ce qui) reste\b"
    r"|\breste (t il )?a faire\b|\bwhere (are|do) we( stand| at)?\b|\bwhat (is|s) left\b|\bwhat remains\b|\bstatus update\b|\bprogress so far\b"
)
STATE_QUESTION_MAX_WORDS = 14


def is_state_question(text):
    """True for a short question about where the work stands ("où en est-on ?", "fais le point", "qu'est-ce qui reste
    ?")."""
    base = unicodedata.normalize("NFKD", str(text or "").lower()).encode("ascii", "ignore").decode()
    base = " ".join(re.findall(r"[a-z]+", base.replace("'", " ").replace("’", " ")))
    return 0 < len(base.split()) <= STATE_QUESTION_MAX_WORDS and bool(RE_STATE_QUESTION.search(base))


def execution_directive(conv, text, ident):
    """Return the instruction to EXECUTE when the user confirms ("oui") and there is a step or a task to do, or ''
    otherwise.

    The instruction orders the model to act: it must neither plan again nor ask again.
    """
    if not is_confirmation(text):
        return ""
    todo = [t for t in (conv.get("taches") or []) if t.get("etat") != "fait"]
    target = ""
    if todo:
        target = next((t["texte"] for t in todo if t.get("etat") == "en_cours"), todo[0]["texte"])
    else:
        try:
            step = read(ident)["etape"]
        except ValueError:
            step = []
        target = step[0] if step else ""
    last = next(
        (
            str(m.get("content") or "")
            for m in reversed(conv.get("messages") or [])
            if m.get("role") == "assistant" and m.get("content")
        ),
        "",
    )
    # the last message ended with a proposal or a question: that is what "oui" confirms
    proposal = "?" in last[-300:]
    if not target and not proposal:
        return ""
    if not target:
        return _t(
            "L'utilisateur vient de VALIDER. Exécute maintenant, avec tes outils, ce que tu viens de lui proposer dans ton dernier message. Ne refais pas le plan, ne redemande pas de confirmation ; fais l'action, dis ce qui est fait."
        )
    return _t(
        "L'utilisateur vient de VALIDER. Exécute maintenant, avec tes outils, ce que tu viens de lui proposer dans ton dernier message. Étape en cours de la fiche, pour mémoire (elle peut être déjà faite : dans ce cas ne le répète pas, vérifie en une action puis passe à la suite) : « {} ». Ne refais pas le plan, ne redemande pas de confirmation ; fais l'action, dis ce qui est fait."
    ).format(target)


# The state this module keeps, declared for a new context and its conformance test (ADR 0014, stage 3).
_context.register(__name__, _cache)
