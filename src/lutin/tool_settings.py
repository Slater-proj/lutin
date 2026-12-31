"""Settings of the basic tools (runner, reading, file search, disabled tools): one place, validated, applied without
restarting anything.

The limits of the tools used to be written in the code (4 minutes for a command, 9,000 characters of output...). They
are now set in Settings > Tools, within safe bounds.
Nothing set here widens the access: the working folder, the approvals asked and the "without approval" reads (a strict
whitelist) keep their rules.
`commandes_sans_accord`: EXACT commands (or a beginning followed by a space) that the user says are safe, with no path
outside the project and no chaining."""

import re

from .i18n import t as _t

DEFAULTS = {
    # names of tools removed from the model (see DISABLEABLE)
    "outils_desactives": [],
    # longest time of a command of the "executer" tool
    "outil_delai_commande_s": 240,
    # characters kept from the output of a command
    "outil_sortie_max": 9000,
    # characters returned by a file read
    "outil_lecture_max": 7000,
    # longest time of a file search
    "outil_chercher_delai_s": 25,
    # more safe commands, run without approval (besides git status, ls...)
    "commandes_sans_accord": [],
    # folders the tools never walk, besides .git, node_modules...
    "dossiers_ignores_en_plus": [],
}
LIMITS = {
    "outil_delai_commande_s": (10, 3600),
    "outil_sortie_max": (2000, 60000),
    "outil_lecture_max": (2000, 60000),
    "outil_chercher_delai_s": (5, 180),
}
# The tools that can be switched off without breaking Lutin (not the progress sheet, the missions or the memory,
# which have their own settings).
DISABLEABLE = (
    "executer",
    "commande_suivie",
    "ecrire",
    "modifier",
    "modifier_plusieurs",
    "creer_document",
    "creation",
    "apercu_page",
    "web_chercher",
    "web_lire",
    "calculer",
    "symboles",
    "lire_plusieurs",
    "rappeler",
    "trouver",
    "chercher",
)
# No | & ; < > ` $ ( ) { } and no quotes: no chaining, no substitution.
RE_COMMAND = re.compile(r"^[A-Za-z0-9_./:= \-]{2,120}$")
RE_FOLDER = re.compile(r"^[A-Za-z0-9_.\- ]{1,60}$")
FORBIDDEN_START = (
    "rm",
    "del",
    "erase",
    "rd",
    "rmdir",
    "format",
    "shutdown",
    "reboot",
    "sudo",
    "curl",
    "wget",
    "powershell",
    "pwsh",
    "cmd",
    "sh",
    "bash",
    "python",
    "pip",
    "npm",
    "node",
    "docker",
    "ssh",
    "scp",
    "mv",
    "move",
    "cp",
    "copy",
    "chmod",
    "chown",
    "kill",
    "taskkill",
    "reg",
    "net",
)


def _clamp(value, default, low, high):
    """`value` as an int within [low, high]; `default` when it is not a number."""
    try:
        return max(low, min(high, int(value)))
    except (TypeError, ValueError):
        return default


def valid_command(text):
    """True for a command that can be declared safe without approval.

    It is plain text with no chaining, and not a program that deletes, installs, downloads or opens a shell."""
    command = str(text or "").strip()
    if (
        not RE_COMMAND.match(command)
        or ".." in command
        or "--output" in command
        or re.search(r"[A-Za-z]:[\\/]|^[/~]|\s[/~]", command)
    ):
        return False
    return command.split()[0].lower() not in FORBIDDEN_START


def clean(r):
    """Bring the tool settings of a settings dict back within their bounds (in place).

    An unreadable value goes back to the default."""
    for key, (low, high) in LIMITS.items():
        r[key] = _clamp(r.get(key, DEFAULTS[key]), DEFAULTS[key], low, high)
    raw = r.get("outils_desactives")
    r["outils_desactives"] = sorted(
        {str(name) for name in (raw if isinstance(raw, list) else []) if str(name) in DISABLEABLE}
    )
    raw = r.get("commandes_sans_accord")
    r["commandes_sans_accord"] = sorted(
        {str(command).strip() for command in (raw if isinstance(raw, list) else []) if valid_command(command)}
    )[:40]
    raw = r.get("dossiers_ignores_en_plus")
    r["dossiers_ignores_en_plus"] = sorted(
        {str(name).strip() for name in (raw if isinstance(raw, list) else []) if RE_FOLDER.match(str(name).strip())}
    )[:40]
    return r


def check(nouveau):
    """For saving: refuse, with an explanation, what `clean` would silently ignore (a dangerous command, an unknown
    tool)."""
    for item in nouveau.get("commandes_sans_accord") or []:
        if not valid_command(item):
            raise ValueError(
                _t(
                    "« {} » ne peut pas être lancée sans accord : une commande simple seulement (pas d'enchaînement, de chemin hors du projet, ni de programme qui efface, installe ou télécharge)."
                ).format(str(item)[:60])
            )
    for item in nouveau.get("outils_desactives") or []:
        if str(item) not in DISABLEABLE:
            raise ValueError(
                _t("Cet outil ne peut pas être coupé : {}. Ceux qui peuvent l'être : {}.").format(
                    str(item)[:40], ", ".join(sorted(DISABLEABLE))
                )
            )
    for item in nouveau.get("dossiers_ignores_en_plus") or []:
        if not RE_FOLDER.match(str(item).strip()):
            raise ValueError(
                _t("Nom de dossier à ignorer invalide : un nom seul, sans chemin ({}).").format(str(item)[:40])
            )


class Applied:
    """What is in force in the engine.

    Nothing is applied again while the tool settings have not changed (so a test that sets a limit by hand is not
    overwritten)."""

    derniere = None


def apply(r, m):
    """Put the limits in the engine module (`m`), read at every tool call.

    Called at every read of the settings, but only does something when they changed."""
    key = (
        r["outil_delai_commande_s"],
        r["outil_sortie_max"],
        r["outil_lecture_max"],
        r["outil_chercher_delai_s"],
        tuple(r["commandes_sans_accord"]),
        tuple(r["dossiers_ignores_en_plus"]),
    )
    if Applied.derniere == key:
        return
    Applied.derniere = key
    m.COMMAND_TIMEOUT_S, m.OUTPUT_MAX, m.READ_MAX, m.SEARCH_TIMEOUT = key[0], key[1], key[2], key[3]
    m.IGNORED_FOLDERS = set(m.BASE_IGNORED_FOLDERS) | set(key[5])
    # command_safety builds the allow-list of reads from these (ADR 0033)
    m.COMMANDS_WITHOUT_APPROVAL = key[4]
