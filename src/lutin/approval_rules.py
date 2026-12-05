"""Approval rules for commands (plan step 5, item 5): decide, before a command runs, whether Lutin refuses it,
asks, or runs it without asking.

Precedence: **deny > ask > allow**. Four sources, from the strongest:

1. the hardline list (`command_safety.HARDLINE_LIST`): commands that destroy or take over a machine. They never run without a question,
   whatever the rules and the automatic approvals say, and the answer to that question cannot be remembered;
2. the rules of the person (`approval_rules.json` in the data folder): `deny`, `ask` or `allow`, written from the
   Settings screen or by answering "always";
3. the rules of the project (`.lutin/approvals.json` in the working folder): they can only `ask` or `deny`. A file of
   the working folder can be written by the model or come with a cloned repository: it must never be able to grant
   itself anything;
4. the answers "for this conversation": kept in memory, gone when Lutin stops.

The decision itself, with the read-only plans, is `command_safety` (ADR 0033); this module keeps the rules.

A rule names a command exactly, or a beginning followed by ` *` (`git push *`). Commands are compared after their
spaces are normalised, without case on Windows. The automatic approval of a conversation and the read-only commands
recognised by `safe_commands` stay what they are: a rule only adds to them (`allow`) or overrides them (`ask`, `deny`).
"""

import json
import secrets
import threading
import time
from pathlib import Path

from .core_proxy import lazy_core as _m  # core imports this module back: see core_proxy
from . import command_safety, storage
from .command_safety import HARDLINE_LIST as HARDLINE, hardline, matches, normalise  # noqa: F401
from .i18n import t as _t
from . import app_context as _context

FILE = "approval_rules.json"
PROJECT_FILE = Path(".lutin") / "approvals.json"
EFFECTS = ("deny", "ask", "allow")
MAX_RULES = 200
MAX_COMMAND = 300

_LOCK = threading.Lock()
# conversation id -> set of normalised commands allowed for this conversation
_CHAT = {}


def _path():
    """The file that holds the rules of the person."""
    return _m.DATA / FILE


def _valid(rule, effects=EFFECTS):
    """True if `rule` is a well-formed rule whose effect is one of `effects`."""
    return (
        isinstance(rule, dict)
        and rule.get("effect") in effects
        and isinstance(rule.get("command"), str)
        and 0 < len(rule["command"]) <= MAX_COMMAND
    )


def user_rules():
    """The stored rules of the person (invalid entries are dropped)."""
    stored = storage.read_json(_path(), [])
    return [rule for rule in stored if _valid(rule) and rule.get("id")] if isinstance(stored, list) else []


def project_rules(root):
    """The rules of the working folder, and of its original project when it is an ephemeral workspace.

    An `allow` there is ignored: the folder cannot grant itself anything. A file that cannot be read gives no rule. In an
    ephemeral workspace the task can delete or edit its copy of the file; the original's rules still hold (ADR 0028,
    gap G-1)."""
    from . import ephemeral  # ephemeral reads core, which imports this module

    rules = _rules_in(root)
    original = ephemeral.original_of(root)
    if original:
        rules += [rule for rule in _rules_in(original) if rule not in rules]
    return rules[:MAX_RULES]


def _rules_in(root):
    """The valid deny and ask rules of `root`'s rule file."""
    try:
        file = Path(root) / PROJECT_FILE
        if not file.is_file() or file.stat().st_size > 200_000:
            return []
        stored = json.loads(file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    rules = stored.get("rules") if isinstance(stored, dict) else stored
    return [rule for rule in rules if _valid(rule, ("deny", "ask"))][:MAX_RULES] if isinstance(rules, list) else []


def chat_commands(conversation):
    """The normalised commands allowed "for this conversation"."""
    with _LOCK:
        return frozenset(_CHAT.get(conversation, ()))


def decide(command, conversation="", root=None):
    """Return (effect, reason) from the hardline list and the rules: `hardline`, `deny`, `ask`, `allow`, or `none`
    when no rule speaks (the read-only plans are not looked at: see command_safety.decide)."""
    rules = [("yours", rule) for rule in user_rules()]
    if root:
        rules += [("project", rule) for rule in project_rules(root)]
    effect, reason = command_safety.rule_effect(command, rules, chat_commands(conversation))
    return (effect, reason) if effect else ("none", "")


def add(effect, command):
    """Add a rule of the person and return it.

    An `allow` for a command of the hardline list is refused: it would promise what the list forbids."""
    command = " ".join(str(command or "").split())
    if effect not in EFFECTS or not command or len(command) > MAX_COMMAND:
        raise ValueError(
            _t("Règle invalide : un effet (deny, ask, allow) et une commande de {} caractères au plus.").format(
                MAX_COMMAND
            )
        )
    if effect == "allow" and (hardline(command) or command.strip() in ("*", "")):
        raise ValueError(
            _t(
                "Cette commande fait partie de celles qui demandent toujours ton accord : aucune règle ne peut l'autoriser d'avance."
            )
        )
    with _LOCK:
        rules = user_rules()
        for rule in rules:
            if rule["effect"] == effect and normalise(rule["command"]) == normalise(command):
                return rule
        if len(rules) >= MAX_RULES:
            raise ValueError(_t("Déjà {} règles : supprime-en d'abord.").format(MAX_RULES))
        rule = {"id": secrets.token_hex(4), "effect": effect, "command": command, "created": int(time.time())}
        storage.write_atomic(_path(), json.dumps([*rules, rule], ensure_ascii=False, indent=1))
        return rule


def remove(identifier):
    """Delete the rule of the person with this id; False when there is none."""
    with _LOCK:
        rules = user_rules()
        kept = [rule for rule in rules if rule["id"] != identifier]
        if len(kept) == len(rules):
            return False
        storage.write_atomic(_path(), json.dumps(kept, ensure_ascii=False, indent=1))
        return True


def remember(command, scope, conversation=""):
    """Keep the "yes" given to a command.

    `chat` keeps it for the rest of this conversation, `always` as a rule of the person. Nothing is kept for a
    hardline command."""
    if hardline(command):
        return False
    if scope == "always":
        add("allow", command)
        return True
    if scope == "chat" and conversation:
        with _LOCK:
            _CHAT.setdefault(conversation, set()).add(normalise(command))
        return True
    return False


def forget_conversation(conversation):
    """Drop the answers kept "for this conversation"."""
    with _LOCK:
        _CHAT.pop(conversation, None)


# The state this module keeps, declared for a new context and its conformance test (ADR 0014, stage 3).
_context.register(__name__, _CHAT)
