"""Was the work tried? What Lutin knows of the code written in a turn, whatever the project and its language.

A model that writes code and answers « it works » without having run anything is the first cause of a disappointing
result. Lutin keeps the order of what happened in the turn (a file written, a command run and how it ended), so that before
the answer it can say plainly: this file does not even parse, the last command failed, or nothing was run since the last
change. `agent/closing_rounds.py` decides what the model does of it. Nothing is run here: a command is always the model's
own call, with the person's usual approval."""

import re

from .. import app_context as _context
from ..i18n import t as _t
from . import page_check
from .backups import before_turn
from .paths import rel
from .syntax_check import check_syntax

WORK = "work_done"  # in the turn's context: {"order", "written": {path: order}, "ran": (order, command, code, end), "refused"}
CODE = re.compile(
    r"\.(?:pyw?|[mc]?js|[jt]sx?|vue|svelte|go|rs|java|kts?|scala|c|h|cc|[ch]pp|cs|fs|vb|php|rb|pl|lua|r|jl|dart|swift|m|exs?|erl|hs|"
    r"clj|sh|bash|psm?1|bat|cmd|sql|gd)",
    re.I,
)
# Commands that say « nothing found » or « different » with their exit code: not a failure.
SAYS_NO = re.compile(r"^\s*(?:findstr|find|grep|rg|where|which|fc|diff|comp|git\s+diff|test|tasklist|robocopy)\b", re.I)
END = 1500  # characters of a failed command's output given back: its end holds the error
MAX_FILES = 6


def _of(ctx):
    return ctx.setdefault(WORK, {"order": 0, "written": {}, "ran": None, "refused": False})


def wrote(ctx, path):
    """A file of this turn was written."""
    if ctx is None:
        return
    work = _of(ctx)
    work["order"] += 1
    work["written"].pop(path, None)
    work["written"][path] = work["order"]


def ran(ctx, command, code=None, output=""):
    """A command of this turn ended with this exit code; None: it goes on by itself, or was stopped by its time limit."""
    if ctx is None:
        return
    work = _of(ctx)
    work["order"] += 1
    work["ran"] = (work["order"], command, 0 if SAYS_NO.match(command) else code, str(output or "")[-END:])


def refused(ctx):
    """The person said no to a command: they are not asked again to have the work tried."""
    if ctx is not None:
        _of(ctx)["refused"] = True


def progress(ctx):
    """How many things were done in this turn: grows with each file written and each command run."""
    return (ctx.get(WORK) or {}).get("order", 0)


def _unread(files, ctx):
    """[(name, error)] for the files this turn left unreadable by their language. One that was so before is the person's
    way of writing it, or theirs to correct."""
    found = []
    for file in files:
        try:
            error = check_syntax(file, file.read_bytes().decode("utf-8").replace("\r\n", "\n"))
        except (OSError, UnicodeDecodeError):
            continue
        before = before_turn(ctx, file) if error else None
        if error and (before is None or not check_syntax(file, before)):
            found.append((rel(file), error))
    return found


def last_look(ctx, can_run):
    """What is still wrong with the work of this turn, as the text to say to the model; "" when there is nothing to say."""
    work = ctx.get(WORK)
    if not work or ctx.get("essai"):
        return ""
    files = [f for f in work["written"] if f.is_file()]
    broken = _unread(files, ctx)[:MAX_FILES]
    if broken:
        return (
            "Avant de répondre, Lutin a relu les fichiers que tu viens d'écrire : ils contiennent une erreur de syntaxe.\n"
            + "\n".join(f"{name} : {error}" for name, error in broken)
            + "\nCorrige-la maintenant avec tes outils, puis réponds."
        )
    if not can_run or work["refused"]:
        return ""
    at, command, code, end = work["ran"] or (0, "", 0, "")
    # The scripts of a page are tried with the page (`page_check`), not by a command.
    code_files = [f for f in files if CODE.fullmatch(f.suffix) and not page_check.played_with(f, ctx)]
    since = [f for f in code_files if work["written"][f] > at]
    if since:
        return _untried([rel(f) for f in since], command if code else "")
    if code and files:
        return (
            "La dernière commande que tu as lancée a échoué (code {}) : `{}`\nFin de sa sortie :\n{}\n"
            "Si cela vient de ton travail, trouve la cause, corrige-la et relance la même commande. Si cela vient d'autre chose "
            "(un outil absent, une erreur déjà là avant toi), dis-le clairement dans ta réponse : ne dis pas que tout marche."
        ).format(code, command, end.strip() or "(rien)")
    return ""


def _untried(names, failed):
    """What is said when code was written and nothing was run since."""
    from .. import project_permissions

    try:
        known = project_permissions.proposals(_context.root())
    except OSError:
        known = []
    how = (
        f"Appelle maintenant l'outil « executer » avec la commande qui avait échoué : `{failed}`."
        if failed
        else "Appelle maintenant l'outil « executer » avec celle de ces commandes qui vérifie ce que tu as changé : {}.".format(
            ", ".join(f"`{one}`" for one in known[:6])
        )
        if known
        else "Appelle maintenant l'outil « executer » pour lancer le programme, ou un petit exemple qui passe par ce que tu as écrit."
    )
    return (
        "Tu as écrit {} et rien n'a été lancé depuis : tu ne sais pas encore si cela marche.\n{} Lis ce qui s'affiche, corrige, "
        "et recommence jusqu'à ce que cela marche.\n"
        "N'essaie jamais sur les vraies données de la personne ce qui supprime, envoie, remplace ou coûte : prends des données "
        "inventées dans un dossier à part, ou un mode sans effet. Relire ton code n'est pas l'essayer : lance-le. Seulement si la "
        "commande est refusée ou impossible ici, dis dans ta réponse ce qui n'a pas été essayé."
    ).format(", ".join(names[:MAX_FILES]) + (" …" if len(names) > MAX_FILES else ""), how)


def tasks_left(conv, ctx):
    """What is said when the model stops with tasks of its own list still open; "" when it does not."""
    left = [task["texte"] for task in conv.get("taches") or () if task.get("etat") != "fait"]
    if not left or not ctx.get("taches_maj") or not progress(ctx):
        return ""
    return (
        "Ta liste de tâches n'est pas finie. Il reste :\n{}\nContinue maintenant avec tes outils, sans demander si tu dois "
        "continuer. Si une tâche est déjà faite, coche-la avec « taches ». Si l'une dépend d'une réponse de la personne, pose-lui "
        "cette question dans ta réponse et arrête-toi là."
    ).format("\n".join("- " + text for text in left))


def said_to_the_person(kind):
    """The line shown while the model goes on."""
    return {
        "work": _t("Le code n'est pas encore vérifié : je demande au modèle de l'essayer et de corriger."),
        "tasks": _t("Il reste des tâches dans la liste : le modèle continue."),
    }[kind]
