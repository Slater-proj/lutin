"""The action log: who changed what, ran which command, with which approval (`journal-actions.jsonl` in the data folder).

Re-exported by `core` under the same names. The data folder and the work folder are read from `core` at call time.
"""

import contextlib
import json
import os
from datetime import datetime

from . import app_context as _context
from . import tool_table
from . import secret_detector
from .core_proxy import lazy_core as _m  # core imports this module back: see core_proxy

# Its own name: as a second LOG_MAX it replaced the limit of lutin.log (core.LOG_MAX, 1 MB).
ACTION_LOG_MAX = 5_000_000
# Every tool that changes the person's files or the world (V2 EXECUTION-002: each call is an action, logged with its id).
LOGGED_TOOLS = frozenset(tool_table.names(tool_table.FILES, tool_table.COMMAND, tool_table.EXTERNAL))


def log_path():
    """Path of the action log file in the data folder."""
    return _m.DATA / "journal-actions.jsonl"


def record_action(ctx, outil, args, issue):
    """Append one line per action that changes something. Never raises.

    Never the content of files nor the output of commands: only what, where, with which approval, for whom.
    """
    try:
        target = ""
        if outil in ("ecrire", "modifier", "modifier_plusieurs", "creer_document"):
            target = str(args.get("chemin", ""))
        elif outil == "executer":
            target = str(args.get("commande", ""))
        elif outil == "installer_module":
            target = str(args.get("module", ""))
        elif outil.startswith("mcp__"):
            # A tool of an MCP connector: keep its name, never its arguments.
            target = outil
        entry = {
            "ts": datetime.now().isoformat(timespec="seconds"),
            "conversation": (ctx.get("conv") or {}).get("id", ""),
            "dossier": str(_context.root()),
            "outil": outil,
            # SECURITY-008: a command line can carry a key (`curl -H "Authorization: ..."`): the log keeps its kind
            "cible": secret_detector.redact(target)[:300],
            "issue": secret_detector.redact(str(issue))[:200],
            "accord": ctx.pop("dernier_accord", "aucun"),
            "qui": ctx.get("identite", ""),
        }
        if ctx.get("action_id"):
            # the action id of the call (its events carry the same) and its idempotency key (V2 EXECUTION-002)
            from . import actions

            entry["action"] = ctx["action_id"]
            entry["cle"] = actions.idempotency_key(outil, args)
        path = log_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.is_file() and path.stat().st_size > ACTION_LOG_MAX:
            with contextlib.suppress(
                OSError
            ):  # held by a reader on Windows: it turns at the next line, this one is kept
                os.replace(str(path), str(path.with_name(path.name + ".1")))
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except OSError:
        pass


def read_log(n=200):
    """The last `n` entries (1 to 2000) of the action log, most recent first; unreadable lines are skipped."""
    n = max(1, min(2000, int(n)))
    try:
        lines = log_path().read_text(encoding="utf-8").splitlines()[-n:]
    except OSError:
        return []
    output = []
    for line in lines:
        try:
            output.append(json.loads(line))
        except ValueError:
            continue
    # Most recent first.
    return output[::-1]
