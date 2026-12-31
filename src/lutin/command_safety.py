"""One decision for every command Lutin may start (docs/adr/0033-one-command-safety-decision.md).

Before V2 four layers read a command each its own way: the allow-list of reads (`READ_COMMANDS`), the read-only plans
(`safe_commands`), the approval rules (`approval_rules`) and the commands the person declared safe (`tool_settings`).
This module puts the decision in one place, in one order:

    hardline > deny > ask > allow > read-only plan > ask by default

- **hardline**: a command that destroys or takes over a machine. Always asked, whatever the rules and the automatic
  approval say, and the answer cannot be remembered.
- **deny**, **ask**, **allow**: the approval rules of the person, of the project (never `allow`), and the answers given
  "for this conversation". A rule names a command exactly or by its beginning (`git push *`). A refusal or a question
  covers every command a shell would run (after `&&`, `|`, `;`, a newline, inside `$( )`), even when an escape
  character hides it; an `allow` by beginning only covers a simple command.
- **read**: a read-only command run without a question and without a shell (`safe_commands`, ADR 0006).
- **default**: asked, unless the conversation's automatic approval is on (the behaviour before the rules existed).

`evaluate` is pure (tested by a table of commands); `decide` gathers the rules in force and calls it. `configured` is
the check for a program the person configured (an MCP server): started from an argument list, never written by the
model, only the hardline list stops it. Every place that starts a process either goes through this module or is a
fixed program chosen by Lutin: `tests/test_command_call_sites.py` lists them and fails on a new one.
"""

from __future__ import annotations

import functools
import os
import re
import shutil
from dataclasses import dataclass

from . import safe_commands
from .i18n import t as _t

HARDLINE, DENY, ASK, ALLOW, READ, DEFAULT = "hardline", "deny", "ask", "allow", "read", "default"

# What lets a shell run more than the command a rule names (same set as safe_commands._NEVER).
_CHAINED = re.compile(r"[\x00-\x08\x0a-\x1f\x7f|&;<>`$]")
# Where a shell may start another command: a newline, `&&`, `||`, `&`, `|`, `;`, a sub-shell, a substitution.
_SEPARATORS = re.compile(r"[\r\n]|&&|\|\||[;&|()`]|\$\(")
# Characters a shell removes before it runs a command: cmd's caret, quotes, PowerShell's backtick; and, for sh, the
# backslash (on Windows it is the path separator).
_ESCAPES_CMD = re.compile(r"[\^\"'`]")
_ESCAPES_POSIX = re.compile(r"[\\\"'`]")
# A line continuation: the shell joins the two lines into one word.
_CONTINUATION_CMD = re.compile(r"\^\r?\n")
_CONTINUATION_POSIX = re.compile(r"\\\r?\n")
# A redirection and its target (`>nul`, `2>&1`, `< in.txt`): the command runs all the same.
_REDIRECTION = re.compile(r"\d*[<>]+&?\d*\s*[^\s<>|&;]*")
# What may stand before the command a shell runs: `@`, a group, a negation, a keyword, a wrapper program, a variable
# assignment, a nested shell. The `if` of cmd with its condition comes before the bare keyword.
_PREFIX = re.compile(
    r"^(?:"
    r"if\s+(?:/i\s+)?(?:not\s+)?(?:exist\s+\S+|errorlevel\s+\S+|defined\s+\S+|\S+==\S+)\s+"
    r"|(?:cmd(?:\.exe)?\s+/[ck]|(?:ba|da|k|z)?sh\s+-c|(?:powershell|pwsh)(?:\.exe)?(?:\s+-\w+)*?\s+-c(?:ommand)?)\s+"
    r"|(?:if|then|else|elif|do|while|until|time|exec|command|builtin|env|nohup|nice|sudo|call|start)\s+"
    r"|[A-Za-z_][A-Za-z0-9_]*=\S*\s+"
    r"|[@{!]"
    r")",
    re.I,
)
# A program started from an argument list (an MCP server) receives its arguments as data: the hardline list is read
# only when the program is a shell, or a program the list names.
_SHELLS = frozenset(("cmd", "sh", "bash", "dash", "ksh", "zsh", "powershell", "pwsh"))
_LISTED_PROGRAMS = frozenset(
    (
        "rm", "rd", "rmdir", "del", "erase", "format", "diskpart", "dd", "shutdown", "reboot", "halt", "poweroff",
        "reg", "git", "chmod", "chown", "net", "useradd", "usermod", "passwd", "curl", "wget",
    )
)  # fmt: skip

# git with the options that may stand before its verb (`git -C folder push`): possessive, so that a long line of options
# is read once.
_GIT = r"""\bgit(?:\.exe)?(?:\s+(?:-c\s+(?:"[^"]*"|'[^']*'|\S+)|--(?:git-dir|work-tree|namespace)\s+\S+|-\S+))*+\s+"""
# Where PowerShell starts a command: its short names (`ri`) are ordinary letters anywhere else.
_POWERSHELL = r"(?:^|[;&|(){}]|\s-c(?:ommand)?\s|\b(?:powershell|pwsh)(?:\.exe)?\s)\s*"
# A folder and all it holds, as each shell writes it: -r, -Rv, --recursive; -rec, -Recurse.
_RECURSIVE = r"\s(?:-[dfirv]*r[dfirv]*|--r[a-z]*|-re(?:c(?:u(?:r(?:se?)?)?)?)?)(?![\w-])"

# What no rule and no automatic approval lets through without a question.
# Each entry: (pattern, what it does, said to the person).
HARDLINE_LIST = (
    # -rf, -fr, -r -f, --recursive --force
    (
        r"\brm\s+(?=(?:-\S+\s+)*-[a-z-]*r)(?=(?:-\S+\s+)*-[a-z-]*f)",
        "deletes folders without asking",
    ),
    # git's own `rm -r` refuses to lose what is not committed
    (r"(?<![\w.-])(?<!git )rm\b[^|&;]*" + _RECURSIVE, "deletes a folder and everything in it"),
    (r"\b(?:del|erase)\b[^|&]*\s/[sq]\b", "deletes files in every sub-folder"),
    (r"\b(?:rd|rmdir)\b[^|&]*\s/s\b", "deletes a folder and everything in it"),
    # cmd needs no space before a switch: rd/s/q x, del /f/s x, rd x/s
    (
        r"(?<![\w/\\.-])(?:del|erase)\b(?:[^|&]*\s)?[^\s/|&]*(?:/[a-z](?::[^\s/]*)?)*/[sq](?![\w.-])",
        "deletes files in every sub-folder",
    ),
    (
        r"(?<![\w/\\.-])(?:rd|rmdir)\b(?:[^|&]*\s)?[^\s/|&]*(?:/[a-z])*/s(?![\w.-])",
        "deletes a folder and everything in it",
    ),
    (r"\bremove-item\b[^|;]*-recurse\b", "deletes a folder and everything in it"),
    # PowerShell takes the beginning of a parameter, and other names for the command
    (r"\bremove-item\b[^|;]*" + _RECURSIVE, "deletes a folder and everything in it"),
    (_POWERSHELL + r"(?:ri|rd|rmdir|del|erase)\b[^|;]*" + _RECURSIVE, "deletes a folder and everything in it"),
    (r"\bformat\s+[a-z]:", "formats a disk"),
    (r"(?<![\w.-])format(?:\.com)?(?:\s*/[\w:]+)+\s+[a-z]:", "formats a disk"),
    (r"\bmkfs(?:\.\w+)?\b", "formats a disk"),
    (r"\bdiskpart\b", "changes the partitions of a disk"),
    (r"\bdd\b[^|&]*\bof=", "writes straight to a disk or a file"),
    (r"\b(?:shutdown|reboot|halt|poweroff)\b", "stops or restarts the machine"),
    (r"\breg(?:\.exe)?\s+(?:delete|add|import)\b", "changes the Windows registry"),
    (
        r"\b(?:curl|wget|iwr|irm|invoke-webrequest|invoke-restmethod)\b[^|]*\|\s*(?:sh|bash|zsh|iex|invoke-expression|powershell|pwsh|python\d?)\b",
        "runs a program downloaded from the internet",
    ),
    (r"\s-(?:e|ec|enc|encodedcommand)\s+[A-Za-z0-9+/=]{20,}", "runs a hidden (encoded) PowerShell command"),
    # +branch is --force for that branch
    (
        _GIT + r"push\b[^|&]*(?:--force\b|\s-[vqnu46]*f[vqnu46]*\b|\s\+[^\s+])",
        "overwrites the history of a remote repository",
    ),
    (
        _GIT + r"(?:reset\b[^|&;]*\s--hard\b|clean\b[^|&;]*\s(?:-[a-z]*f|--force\b))",
        "throws away work that is not committed",
    ),
    (r"\b(?:chmod|chown)\s+(?:-[a-z]*r[a-z]*|--recursive)\s", "changes the rights of a whole tree"),
    (r":\(\)\s*\{", "a fork bomb"),
    (r"\b(?:net\s+user|useradd|usermod|passwd)\b", "changes the accounts of the machine"),
    (r">\s*/dev/(?:sd|nvme|disk)", "writes straight to a disk"),
)
# The reasons above stay in English as data (logs, tests); this is how the person reads them, in French first like every
# text of the interface, then through the translation table.
_REASON_FR = {
    "deletes files in every sub-folder": "efface les fichiers de tous les sous-dossiers",
    "deletes a folder and everything in it": "efface un dossier et tout ce qu'il contient",
    "formats a disk": "formate un disque",
    "changes the partitions of a disk": "change les partitions d'un disque",
    "writes straight to a disk or a file": "écrit directement sur un disque ou dans un fichier",
    "stops or restarts the machine": "arrête ou redémarre la machine",
    "changes the Windows registry": "modifie le registre de Windows",
    "runs a hidden (encoded) PowerShell command": "lance une commande PowerShell cachée (encodée)",
    "overwrites the history of a remote repository": "réécrit l'historique d'un dépôt distant",
    "throws away work that is not committed": "jette du travail qui n'est pas commité",
    "changes the rights of a whole tree": "change les droits de toute une arborescence",
    "a fork bomb": "une bombe fork",
    "changes the accounts of the machine": "modifie les comptes de la machine",
    "writes straight to a disk": "écrit directement sur un disque",
    "deletes folders without asking": "supprime des dossiers sans demander",
    "runs a program downloaded from the internet": "lance un programme téléchargé depuis internet",
}


def reason_text(reason):
    """A reason of the hardline list in the language of the interface (an unknown reason is returned as it is)."""
    french = _REASON_FR.get(reason)
    return _t(french) if french else reason


_HARDLINE = tuple((re.compile(pattern, re.I), reason) for pattern, reason in HARDLINE_LIST)


@dataclass(frozen=True)
class Decision:
    """What Lutin does with a command.

    `effect`: one of HARDLINE, DENY, ASK, ALLOW, READ, DEFAULT. `reason`: for HARDLINE, what the command does; for a
    rule, where it comes from (`yours`, `project`, `chat`). `plan`: how to run it without a shell (a
    `safe_commands.Plan`), for READ and for an ALLOW that is also a safe read; None otherwise."""

    effect: str
    reason: str = ""
    plan: safe_commands.Plan | None = None


# ---- reading a command ----
def _posix_default():
    return os.name != "nt"


def normalise(command, posix=None):
    """The command with its spaces collapsed, lower-cased for cmd (the form used to compare commands)."""
    text = " ".join(str(command or "").split())
    return text if (_posix_default() if posix is None else posix) else text.lower()


def segments(command):
    """The commands a shell could run from this line: split at every place where another command may start.

    Quotes are not honoured, on purpose: the result is used only to find more refusals and questions, never to allow
    something."""
    return [part.strip() for part in _SEPARATORS.split(str(command or "")) if part.strip()]


def _forms(command, posix):
    """The command as written and as a shell would see it once its line continuations and escape characters are
    removed."""
    text = str(command or "")
    joined = (_CONTINUATION_POSIX if posix else _CONTINUATION_CMD).sub("", text)
    unescaped = (_ESCAPES_POSIX if posix else _ESCAPES_CMD).sub("", joined)
    return tuple(dict.fromkeys((text, unescaped)))


def _bare(part):
    """A command without its redirections and without what may stand before it (`@`, `call`, `env X=1`, `cmd /c`...)."""
    part, previous = _REDIRECTION.sub(" ", part).strip(), None
    while part != previous:
        previous = part
        part = _PREFIX.sub("", part, count=1).strip()
    return part


def _candidates(command, posix):
    """Every command a shell could run from this line, in the forms a refusal or a question is compared with."""
    found = {}
    for form in _forms(command, posix):
        for part in (form, *segments(form)):
            found[part] = None
            found[_bare(part)] = None
    return [part for part in found if part]


def hardline(command, posix=None):
    """Why this command is on the hardline list, or '' when it is not.

    The whole text is searched, as written and without its escape characters: a dangerous part hidden after `&&` or
    behind a caret counts."""
    for form in _forms(command, _posix_default() if posix is None else posix):
        text = " ".join(form.split())
        for pattern, reason in _HARDLINE:
            if pattern.search(text):
                return reason
    return ""


def matches(rule_command, command, posix=None):
    """A rule names the command exactly, or its beginning followed by ` *`."""
    wanted, given = normalise(rule_command, posix), normalise(command, posix)
    if wanted.endswith(" *"):
        prefix = wanted[:-2]
        return given == prefix or given.startswith(prefix + " ")
    return wanted == given


# ---- read-only plans (ADR 0006) ----
def build_read_commands(posix, en_plus=()):
    """The plain reads run without approval: read-only git, echo, and the system read commands.

    Those are dir / type / where on Windows; ls / cat / pwd / which elsewhere. `en_plus`: safe commands added by the
    user (Settings > Tools), already validated: the exact command, or followed by arguments without chaining.
    This allow-list is only a first filter: what passes it is then re-read argument by argument and run WITHOUT a
    shell (`safe_commands.plan`).
    """
    # An argument: no chaining, no redirection, no substitution, no line break (for sh, a second command).
    argument = r"[^|&;<>`$\x00-\x08\x0a-\x1f]"
    common = r"git (status|diff|log|show|branch|ls-files)\b" + argument + r"*|python -V|echo " + argument + "*"
    system_commands = (
        (r"ls\b" + argument + r"*|cat " + argument + r"+|pwd|which " + argument + "+")
        if posix
        else (r"dir\b" + argument + r"*|type " + argument + r"+|where " + argument + "+")
    )
    custom = "".join("|" + re.escape(c) + r"(?: " + argument + "+)?" for c in en_plus)
    # \Z and not $: "$" accepts a trailing line break.
    return re.compile("^(" + common + "|" + system_commands + custom + r")\Z", re.I)


def build_outside_project(posix):
    """The pattern for what leaves the working folder: Windows drive, network path, "..", --output; and, off Windows,
    any absolute path or "~"."""
    return re.compile(r"[A-Za-z]:[\\/]|\\\\|\.\.|--output" + (r"|(?:^|[\s=:'\"])[/~]" if posix else ""), re.I)


@functools.lru_cache(maxsize=16)
def _filters(posix, extra):
    return build_read_commands(posix, extra), build_outside_project(posix)


def read_plan(command, *, posix, confine, root=".", extra=(), which=shutil.which):
    """How to run this command WITHOUT approval and WITHOUT a shell, or None when it is not a safe read.

    Three checks, all needed: the allow-list, no path outside the project, then a validator specific to each program
    that re-reads every argument (`safe_commands.plan`)."""
    command = str(command or "").strip()
    allowed, outside = _filters(bool(posix), tuple(extra))
    if not allowed.match(command) or outside.search(command):
        return None
    return safe_commands.plan(command, posix=posix, confine=confine, root=root, extra=extra, which=which)


# ---- the decision ----
def rule_effect(command, rules=(), chat=(), posix=None):
    """(effect, reason) from the hardline list and the rules alone: HARDLINE, DENY, ASK, ALLOW, or '' when none speaks.

    `rules`: (source, rule) pairs, a rule being {"effect", "command"}; `chat`: the normalised commands allowed for this
    conversation."""
    posix = _posix_default() if posix is None else posix
    reason = hardline(command, posix)
    if reason:
        return HARDLINE, reason
    found = {}
    chained = bool(_CHAINED.search(str(command or "")))
    candidates = _candidates(command, posix)
    for source, rule in rules:
        effect, wanted = rule["effect"], rule["command"]
        if effect == ALLOW:
            # `allow git *` names git, not whatever a shell would run after `&`, `;`, `|`, a redirection or a
            # substitution.
            hit = not (chained and normalise(wanted, posix).endswith(" *")) and matches(wanted, command, posix)
        else:
            # a refusal or a question covers every command a shell would run from the line
            hit = any(matches(wanted, part, posix) for part in candidates)
        if hit:
            found.setdefault(effect, source)
    for effect in (DENY, ASK):
        if effect in found:
            return effect, found[effect]
    if ALLOW in found or normalise(command, posix) in chat:
        return ALLOW, found.get(ALLOW, "chat")
    return "", ""


def evaluate(command, *, rules=(), chat=(), shell="cmd", posix, confine, root=".", extra=(), which=shutil.which):
    """The decision for `command`, from everything in force, without reading any state.

    `shell`: "cmd" (the default shell: cmd.exe on Windows, sh elsewhere) or "powershell" (never a read-only plan).
    `confine(path)`: the resolved path when it stays inside the workspace, None otherwise. `extra`: the commands the
    person declared safe."""
    effect, reason = rule_effect(command, rules, chat, posix)
    if effect in (HARDLINE, DENY, ASK):
        return Decision(effect, reason)
    plan = (
        read_plan(command, posix=posix, confine=confine, root=root, extra=extra, which=which)
        if shell == "cmd"
        else None
    )
    if effect == ALLOW:
        return Decision(ALLOW, reason, plan)
    if plan is not None:
        return Decision(READ, "", plan)
    return Decision(DEFAULT)


def decide(command, *, conversation="", root=None, shell="cmd", confine, extra=(), granted=()):
    """The decision for `command` with the rules in force: the person's, the project's (in `root`), and the answers
    given in `conversation`. `granted`: the exact commands the person granted to the project (ADR 0044), allowed with
    the reason `granted` unless the hardline list or a `deny` or `ask` rule speaks."""
    from . import approval_rules  # approval_rules imports this module

    posix = _posix_default()
    rules = [("yours", rule) for rule in approval_rules.user_rules()]
    if root:
        rules += [("project", rule) for rule in approval_rules.project_rules(root)]
    # exact commands only: a pattern (`*`) is refused when it is granted, and never read here as one
    rules += [("granted", {"effect": ALLOW, "command": c}) for c in granted if not normalise(c, posix).endswith(" *")]
    return evaluate(
        command,
        rules=rules,
        chat=approval_rules.chat_commands(conversation),
        shell=shell,
        posix=posix,
        confine=confine,
        root=root or ".",
        extra=extra,
    )


def configured(argv):
    """The decision for a program the person configured (an MCP server's command): ALLOW, or HARDLINE with its reason,
    or DENY when there is nothing to start.

    The program receives its arguments without a shell: they are data (an `-e KEY=...` of docker, a server named
    `...-shutdown-...`), except for a shell or a program the hardline list names, whose arguments are read by it."""
    argv = [str(arg) for arg in argv or []]
    if not argv:
        return Decision(DENY, "nothing to start")
    program = re.sub(r"\.(?:exe|com|bat|cmd)$", "", re.split(r"[\\/]", argv[0])[-1].lower())
    if program not in _SHELLS and program not in _LISTED_PROGRAMS and not program.startswith("mkfs"):
        return Decision(ALLOW)
    reason = hardline(" ".join(argv))
    return Decision(HARDLINE, reason) if reason else Decision(ALLOW)
