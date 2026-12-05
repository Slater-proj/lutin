"""`lutin replay` and `lutin metrics`: what happened in a conversation, from the stored events (OBS-002, OBS-003).

Both read the database file read-only (as `lutin doctor` does): they open nothing the server opens, import nothing,
change nothing, and can run while Lutin runs. No conversation text is shown unless the trace level kept it.
"""

import json
import os
import sys

from .. import replay
from ..i18n import t as _t
from .installation import context


def _events(conversation=None):
    """The stored events (of one conversation, or all), read from the database file; None when there is no database."""
    folders, _ = context()
    os.environ.setdefault("LUTIN_DONNEES", str(folders["donnees"]))
    from .. import store, traces

    database = store.database_path()
    if not database.is_file():
        print("✘ " + _t("Pas encore de base des conversations : rien à rejouer."), file=sys.stderr)
        return None
    return traces.read_database(database, conversation)


def command_replay(args):
    """`lutin replay <conversation> [--turn N] [--json]`: the steps of a conversation as the person saw them."""
    events = _events(args.conversation)
    if events is None:
        return 1
    if not events:
        print(
            "✘ "
            + _t(
                "Aucun événement enregistré pour cette conversation (traces désactivées, conversation inconnue, ou données pas encore mises à jour)."
            ),
            file=sys.stderr,
        )
        return 1
    built = replay.build(events, args.conversation)
    if args.turn is not None and not any(item["turn"] == args.turn for item in built["turns"]):
        print("✘ " + _t("Ce tour n'existe pas dans la conversation."), file=sys.stderr)
        return 1
    if args.json:
        if args.turn is not None:
            built["turns"] = [item for item in built["turns"] if item["turn"] == args.turn]
        print(json.dumps(built, ensure_ascii=False, indent=1))
    else:
        print("\n".join(replay.describe(built, args.turn)))
    return 0
