"""Actions and observations of a turn (V2 EXECUTION-002): an id for every tool call that changes something, and a
write the model sends twice in a turn done once.

Every call of a tool that changes the person's files or the world (`tool_table`: files, command, external, and every
tool of an MCP connector; Lutin's own notes are not actions) gets an action id (`a-` and twelve hex digits). The id goes with the call into the turn's events (`outil`
and `resultat`, `action_id` in the v1 stream) and into the action log (`action`, with the idempotency key `cle` and the
outcome), so a call and what it gave are found together.

The idempotency key of a call is a digest of the tool and its arguments. A file write (`ecrire`, `modifier`,
`modifier_plusieurs`, `creer_document`) that succeeded is remembered for the turn with the digest of the file it left;
the same call again in the same turn (a model that resends its last call after a retry, a stream cut and resumed) is
not done twice while the file is still what that write left: the model gets the first result back, marked as already
done. A file changed since (by another call, by the person) makes the same call a new action. A refused or failed call
is not remembered: asking again is a new decision. Commands are never skipped this way: running the tests twice is a
real second action.
"""

import hashlib
import json
import secrets

from . import tool_table

WRITES = frozenset(tool_table.names(tool_table.FILES))
# where a write tool names its file
_TARGET = "chemin"


def changes(name):
    """True when a call of this tool can change something (it then gets an action id)."""
    if str(name).startswith("mcp__"):
        return True
    entry = tool_table.TABLE.get(name)
    return entry is not None and entry.effect in (tool_table.FILES, tool_table.COMMAND, tool_table.EXTERNAL)


def new_id():
    return "a-" + secrets.token_hex(6)


def idempotency_key(name, args):
    """A digest of the tool and its arguments (key order does not matter)."""
    try:
        text = json.dumps([name, args], sort_keys=True, ensure_ascii=False, default=str)
    except (TypeError, ValueError):
        text = repr((name, args))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:24]


def _target_digest(args):
    """The digest of the file a write names, or None (no file, a path refused: nothing to compare)."""
    from . import tools

    try:
        return tools.file_sha(tools.safe_path(args.get(_TARGET), ecriture=True))
    except Exception:  # noqa: BLE001 - a path the tool would refuse is never a repeat
        return None


def _done(ctx):
    return ctx.setdefault("actions_faites", {})


def repeat_of(ctx, name, args):
    """The earlier action of this turn that this call repeats, {id, result}, or None. Only a write, only when the file
    is still what that write left."""
    if name not in WRITES or not isinstance(args, dict):
        return None
    earlier = _done(ctx).get(idempotency_key(name, args))
    if earlier is None or earlier["after"] is None or _target_digest(args) != earlier["after"]:
        return None
    return earlier


def record(ctx, name, args, action_id, result, failed):
    """Remember a write that succeeded, for `repeat_of`."""
    if name not in WRITES or not isinstance(args, dict) or failed:
        return
    _done(ctx)[idempotency_key(name, args)] = {"id": action_id, "result": result, "after": _target_digest(args)}
