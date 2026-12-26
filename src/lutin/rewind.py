"""Going back to before a request: the conversation and the files together (roadmap F.4).

The messages from that request on leave the conversation, and the files the removed requests changed are put back, the newest
request first (`change_review`, ADR 0030). Nothing is lost: the conversation as it was is kept as a copy, a file the
request had created goes to Lutin's trash, and a file changed since by someone else is left alone and named. What a
command did is not undone, and is said.

`plan` says what would happen, `rewind` does it.
"""

from __future__ import annotations

import copy
from datetime import datetime

from . import change_review
from .core_proxy import lazy_core as _m  # core imports this module back: see core_proxy
from .i18n import counted
from .i18n import t as _t

TURN = "tour"  # on a request whose turn changed files: the id of that turn


def mark(conv, turn_id):
    """The request that just ended changed files: it keeps the id of its turn."""
    request = next((m for m in reversed(conv.get("messages") or []) if m.get("role") == "user"), None)
    if request is not None:
        request[TURN] = turn_id


def _time_of(message):
    try:
        return datetime.fromisoformat(str(message.get("ts"))).timestamp()
    except ValueError:
        return None


def _turns_from(conv, index):
    """(the undoable turns of the requests from `index` on, newest first; how many can no longer be undone)."""
    removed = conv["messages"][index:]
    ids = {m[TURN] for m in removed if m.get(TURN)}
    known = {m[TURN] for m in conv["messages"] if m.get(TURN)}
    since = _time_of(conv["messages"][index])
    turns = [
        entry
        for entry in change_review.undoable_turns(conv)
        # a turn of before this module has no mark: its time says which side it is on
        if entry["id"] in ids or (entry["id"] not in known and since is not None and entry["date"] >= since)
    ]
    kept = {entry["id"] for entry in turns}
    lost = sum(1 for ident in ids - kept if not (change_review.manifest_of(ident) or {}).get("annule"))
    return turns[::-1], lost


def _request_at(conv, index):
    messages = conv.get("messages") or []
    if isinstance(index, bool) or not isinstance(index, int) or not 0 <= index < len(messages):
        raise ValueError(_t("Message inconnu."))
    if messages[index].get("role") != "user":
        raise ValueError(_t("On ne revient qu'avant une de tes demandes."))


def plan(conv, index):
    """`{messages, files: [{path, changed_since}], commands, lost}`: what going back before the request `index` would do.
    `lost`: the requests whose files can no longer be put back (too old, or their backups purged)."""
    _request_at(conv, index)
    turns, lost = _turns_from(conv, index)
    files, commands = {}, []
    for entry in turns:
        commands += [command for command in entry["commandes"] if command not in commands]
        manifest = change_review.manifest_of(entry["id"])
        if manifest is None:
            lost += 1
            continue
        for path, state in manifest["fichiers"].items():
            if state.get("annule") or path in files:
                continue  # the newest request that touched it says whether someone changed it since
            files[path] = {"path": path, "changed_since": change_review.changed_since(path, state)}
    return {
        "messages": len(conv["messages"]) - index,
        "files": [files[path] for path in sorted(files)],
        "commands": commands,
        "lost": lost,
    }


def rewind(ident, index, files=True):
    """Go back before the request `index` of the conversation; `files`: put the files back too. `{copy, restored, skipped,
    not_undone}`: the conversation kept as it was, the files put back and left alone, the commands not undone."""
    conv = _m.conv_read(ident)
    _request_at(conv, index)
    turns, _lost = _turns_from(conv, index)
    before = _m.conv_new()
    for key in ("messages", "resume", "depart", "travail", "taches"):
        if conv.get(key):
            before[key] = copy.deepcopy(conv[key])
    before["titre"] = _t("{} (avant le retour)").format(conv.get("titre") or _t("Conversation sans titre"))
    _m.conv_write(before)
    restored, skipped, commands = [], [], []
    for entry in turns:
        commands += [command for command in entry["commandes"] if command not in commands]
        if not files:
            continue
        try:
            done = change_review.undo_turn(ident, turn=entry["id"])
        except ValueError as gone:  # its backups were purged
            skipped.append(str(gone))
            continue
        restored += [path for path in done["retablis"] if path not in restored]
        skipped += [path for path in done["ignores"] if path not in skipped]
    conv = _m.conv_read(ident)  # undo_turn wrote it: its list of turns is up to date, and its notes leave with the rest
    del conv["messages"][index:]
    conv["taches"] = []
    conv.pop("jetons", None)
    gone = {entry["id"] for entry in turns}
    change_review.set_turns(conv, [entry for entry in change_review.undoable_turns(conv) if entry["id"] not in gone])
    left = skipped if files else [path for entry in turns for path in entry["fichiers"]]
    if left or commands:
        # The model reads files that do not match the conversation any more: it is told, or it would work on a false idea.
        said = "[Note automatique : l'utilisateur est revenu avant une demande."
        if left:
            said += " Ces fichiers gardent ce que la suite y avait changé : {}.".format(", ".join(sorted(set(left))))
        if commands:
            said += " Ces commandes, lancées ensuite, ne sont pas annulées : {}.".format(" ; ".join(commands))
        conv["messages"].append({"role": "user", "content": said + " Relis un fichier avant de t'y fier.]"})
    _m.conv_write(conv)
    _m.log_event(
        counted("Retour en arrière (conversation {}) : {} fichier(s) rétabli(s).").format(ident, len(restored))
    )
    return {"copy": before["id"], "restored": restored, "skipped": skipped, "not_undone": commands}
