"""The conversations: the list, one conversation, its options, the changes of the last request, the slash commands, the
progress sheet, the title, the folders, the project's Git and the actions log, and a pinned message."""

from __future__ import annotations

import copy
import urllib.error

from ..agent import brief, long_reading, second_answer
from .. import answer_place
from .. import answer_style
from .. import answer_versions
from .. import claude_project
from .. import conversation_import
from .. import derived_files
from .. import forms as _forms
from .. import app_context as _context
from ..core_proxy import lazy_core as _m  # core imports this module back: see core_proxy
from .. import mission
from .. import operations
from .. import plan_step as _plan_step
from .. import prompt_library
from .. import rewind as _rewind
from .. import produced_files
from .. import storage
from .. import thinking
from .. import turn_runner
from ..i18n import t as _t
from .routing import ApiError, CONFIGURATOR, SESSION, route
from .configuration import KINDS, SETTING_WORDS


# -------------------------------------------------------------------------------------------------------- conversations
def _summary(entry):
    return {
        "id": entry["id"],
        "title": entry.get("titre", ""),
        "updated_at": entry.get("maj", ""),
        "message_count": int(entry.get("messages") or 0),
        "pinned": bool(entry.get("epingle")),
        "origin_machine": entry.get("origine", ""),
        "project": entry.get("project", ""),  # its id, "" when it has none yet (or before the data update M-4)
    }


def _conversation(stored):
    """A stored conversation under its v1 names. The messages keep their shape: it is already the chat format of the
    engines (role, content, tool_calls…). `context` and `speed` are the figures of its last answer, as the engine gave
    them (null before the first, or when the engine does not give them): the page keeps them under the field once the
    answer is written, as LM Studio does."""
    tokens, speed = stored.get("jetons") or {}, stored.get("vitesse") or {}
    return {
        "id": stored["id"],
        "title": stored.get("titre", ""),
        "created_at": stored.get("date", ""),
        "updated_at": stored.get("maj", stored.get("date", "")),
        "pinned": bool(stored.get("epingle")),
        "temporary": bool(stored.get("temporaire")),
        "summary": stored.get("resume", ""),
        "messages": [thinking.cleaned(message) for message in stored.get("messages", [])],
        "context": {"used": int(tokens["utilise"]), "total": int(tokens.get("total") or 0)}
        if tokens.get("utilise")
        else None,
        "speed": {
            "write_tokens_per_s": speed.get("ecriture"),
            "read_tokens_per_s": speed.get("lecture"),
            "load_s": speed.get("chargement"),
            "total_s": speed.get("total"),
            "tokens": speed.get("jetons"),
            # only when the engine says it (2.1): the shape stays the same for the others
            **({"cached_tokens": speed["repris"]} if "repris" in speed else {}),
        }
        if speed.get("ecriture")
        else None,
    }


def _read(identifier):
    try:
        return _m.conv_read(identifier)
    except ValueError:  # a malformed identifier or a missing file: the same answer, in the caller's language
        raise ApiError(404, "not_found", _t("Conversation inconnue.")) from None


def _not_running(identifier):
    if identifier in _m.ACTIVE_TURNS:
        raise ApiError(
            409, "turn_running", _t("Une réponse est en cours dans cette conversation : attends la fin ou arrête-la.")
        )


@route("GET", "/conversations", SESSION)
def conversations(request):
    """Every conversation, pinned ones first, then the most recent. `?q=words` searches their titles and texts instead
    (accents ignored, every word needed, best first), each with an `extract` around what was found (ADR 0017: the
    full-text index of the store). `project` (an id, or `none`), `since` and `until` (YYYY-MM-DD: with activity in
    those dates) narrow either list. To read the original messages themselves: `/message-search`."""
    from .. import session_search

    query = request.query.get("q", "").strip()
    filters = {key: request.query[key] for key in ("project", "since", "until") if key in request.query}
    allowed = None
    if filters:
        try:
            allowed = session_search.conversation_ids(**filters)
        except ValueError as refused:
            raise ApiError(400, "invalid_request", str(refused)) from refused
    listed = {entry["id"]: entry for entry in _m.conv_list() if allowed is None or entry["id"] in allowed}
    if not query:
        return {"conversations": [_summary(entry) for entry in listed.values()]}
    from .. import store

    if len(query) > 200:
        raise ApiError(400, "invalid_request", _t("Valeur invalide pour « {} » (attendu : {}).").format("q", "200"))
    return {
        "query": query,
        "conversations": [
            dict(_summary(listed[found["id"]]), extract=found.get("extrait", ""))
            for found in store.search(query, 50)
            if found["id"] in listed
        ],
    }


@route("GET", "/message-search", SESSION)
def message_search(request):
    """The original messages that hold the words of `q` (no model is called): `?q=words&since=YYYY-MM-DD&until=YYYY-MM-DD&
    project=<id or none>&type=user|assistant|tool_call|tool_result&limit=1-200`. Each hit is the message as it was stored
    with its date (`date_source` says whether it is the message's own), its type and its place (`source`: conversation,
    position, machine). Never a summary. There is no filter by agent yet: a conversation does not record one."""
    from .. import session_search

    query = request.query
    if set(query) - {"q", "since", "until", "project", "type", "limit"}:
        raise ApiError(
            400, "invalid_request", _t("Champs acceptés : {}.").format("q, since, until, project, type, limit")
        )
    try:
        limit = int(query.get("limit", session_search.LIMIT_DEFAULT))
    except ValueError:
        raise ApiError(
            400, "invalid_request", _t("Valeur invalide pour « {} » (attendu : {}).").format("limit", "1-200")
        ) from None
    try:
        return session_search.search(
            query.get("q", ""),
            since=query.get("since", ""),
            until=query.get("until", ""),
            project=query.get("project"),
            type=query.get("type", ""),
            limit=limit,
        )
    except ValueError as refused:
        raise ApiError(400, "invalid_request", str(refused)) from refused


@route("POST", "/conversations", SESSION)
def create_conversation(request):
    """A new conversation. `{"temporary": true}` makes a temporary chat: kept in memory only, not listed, not searched,
    not exported, gone when it is closed (DELETE) or when Lutin restarts. 400 when too many are open."""
    if set(request.body) - {"temporary"} or not isinstance(request.body.get("temporary", False), bool):
        raise ApiError(400, "invalid_request", _t("Champs acceptés : {}.").format("temporary"))
    try:
        return 201, _conversation(_m.conv_new(temporary=request.body.get("temporary", False)))
    except ValueError as refused:
        raise ApiError(400, "invalid_request", str(refused)) from refused


@route("POST", "/conversations/import", SESSION, raw=True, limit=conversation_import.MAX_FILE)
def import_conversations(request):
    """The conversations of a ChatGPT or Claude data export: the bytes of its `conversations.json` (or of the `.zip`) as the
    body. `?preview=1` only says what the file holds `{sources, conversations, messages, empty, oldest, newest}` and
    writes nothing. Otherwise the conversations that are not there yet are written (`?newest=N` keeps the N latest) and
    the answer is `{imported, already, empty, cut, sources}`. 400 `invalid_request` with why when the file is not an export."""
    from .. import store

    if not request.raw:
        raise ApiError(400, "invalid_request", _t("Le fichier est vide."))
    try:
        if request.query.get("preview"):
            return conversation_import.preview(request.raw)
        newest = int(request.query.get("newest", "0") or 0)
        if newest < 0:
            raise ValueError(_t("Valeur invalide pour « {} » (attendu : {}).").format("newest", ">= 0"))
        return 201, conversation_import.import_export(request.raw, store, newest)
    except ValueError as refused:  # ImportRefused is one; so is a bad `newest`
        raise ApiError(400, "invalid_request", str(refused)) from refused


@route("POST", "/conversations/{id}/fork", SESSION)
def fork_conversation(request):
    """A new conversation that starts as this one: `{"upto": n}` keeps the messages 0..n (all when absent), and never
    cuts between a tool call and its results. The original is not changed; the copy keeps the work folder, not the
    options (a new conversation asks for its approvals again). The summary of the start is kept only for a complete copy,
    since a summary written for a longer conversation would mislead. 409 `turn_running`."""
    identifier = request.params["id"]
    source = _read(identifier)
    _not_running(identifier)
    if set(request.body) - {"upto"}:
        raise ApiError(400, "invalid_request", _t("Champs acceptés : {}.").format("upto"))
    messages = source.get("messages") or []
    upto = request.body.get("upto", len(messages) - 1)
    if isinstance(upto, bool) or not isinstance(upto, int) or not 0 <= upto < max(len(messages), 1):
        raise ApiError(400, "invalid_request", _t("Message inconnu."))
    end = upto + 1
    while end < len(messages) and messages[end].get("role") == "tool":  # the results of a call stay with it
        end += 1
    created = _m.conv_new()
    created["titre"] = _t("{} (copie)").format(source.get("titre") or _t("Conversation sans titre"))
    created["messages"] = copy.deepcopy(messages[:end])
    for message in created["messages"]:
        message.pop(answer_versions.KEY, None)  # the copy starts with what is on screen, not with the other versions
    if end == len(messages) and source.get("resume"):
        created["resume"] = source["resume"]
    if source.get("travail"):
        created["travail"] = source["travail"]
    _m.conv_write(created)
    return 201, {"id": created["id"], "title": created["titre"], "message_count": len(created["messages"])}


@route("GET", "/conversations/{id}", SESSION)
def conversation(request):
    """One conversation with its messages. 404 when it does not exist."""
    return _conversation(_read(request.params["id"]))


@route("PATCH", "/conversations/{id}", SESSION)
def update_conversation(request):
    """Changes the title, the pin and/or the project: {"title": "...", "pinned": true, "project": "<id>"}. Refused while the
    conversation is answering (the end of the turn would write over it). In another project, its next answers work in that
    folder, and its automatic approvals are off again: they were given for the folder it leaves. 404 for an unknown project."""
    identifier, body = request.params["id"], request.body
    unknown = sorted(set(body) - {"title", "pinned", "project"})
    if unknown or not body:
        raise ApiError(400, "invalid_request", _t("Champs acceptés : {}.").format("title, pinned, project"))
    _read(identifier)
    _not_running(identifier)
    if "project" in body:
        if not isinstance(body["project"], str) or not body["project"]:
            raise ApiError(400, "invalid_request", _t("Projet inconnu."))
        try:
            storage.conv_move(identifier, body["project"])
        except LookupError as missing:
            raise ApiError(404, "not_found", str(missing)) from missing
        except ValueError as refused:
            raise ApiError(400, "invalid_request", str(refused)) from refused
    if "title" in body:
        if not isinstance(body["title"], str) or not body["title"].strip():
            raise ApiError(400, "invalid_request", _t("Le titre doit être un texte non vide."))
        _m.conv_rename(identifier, body["title"])
    if "pinned" in body:
        if not isinstance(body["pinned"], bool):
            raise ApiError(400, "invalid_request", _t("« pinned » doit être vrai ou faux."))
        _m.pin_conversation(identifier, body["pinned"])
    return _conversation(_read(identifier))


# The options of ONE conversation: what the page shows beside the field (mode, automatic approvals…). They override the
# settings of the machine for that conversation, except the two automatic approvals, which never come from the settings:
# false until the user ticks them for this conversation (storage.appliquer_options).
OPTIONS = {
    "mode": ("mode", "string"),
    "thinking": ("reflexion", "boolean"),
    "web": ("web", "boolean"),
    "dry_run": ("essai_a_blanc", "boolean"),
    "auto_approve_writes": ("auto_ecriture", "boolean"),
    "auto_approve_commands": ("auto_commandes", "boolean"),
    "num_predict": ("num_predict", "integer"),
    "mission_hours": ("mission_duree_h", "integer"),
    "plan_first": ("plan_dabord", "boolean"),
    "style": ("style", "object"),
    "answer_place": ("lieu_reponses", "string"),
    "online_model": ("modele_en_ligne", "string"),
}
OPTION_MODES = dict(
    SETTING_WORDS["mode"], mission="mission"
)  # « mission » is chosen conversation by conversation, never as a setting
OPTION_CHOICES = {
    "num_predict": storage.LENGTHS,
    "mission_hours": storage.MISSION_DURATIONS,
    "answer_place": ("", *answer_place.MODES),
}
MISSION_HOURS_DEFAULT = 8


def _options_view(identifier):
    stored = _m.options_read(identifier)
    effective = _m.apply_options(_m.settings(), identifier)
    shown = {name: effective[key] for name, (key, _) in OPTIONS.items() if key in effective}
    shown["mode"] = OPTION_MODES.get(effective["mode"], effective["mode"])
    shown["mission_hours"] = stored.get("mission_duree_h", MISSION_HOURS_DEFAULT)
    shown["style"] = stored.get("style") or {}
    shown["answer_place"] = stored.get("lieu_reponses") or ""  # "": what was chosen for every conversation
    shown["online_model"] = stored.get("modele_en_ligne") or ""
    return shown


@route("GET", "/conversations/{id}/options", SESSION)
def conversation_options(request):
    """The options of one conversation: its mode, its automatic approvals."""
    identifier = request.params["id"]
    _read(identifier)
    return _options_view(identifier)


@route("PATCH", "/conversations/{id}/options", SESSION)
def update_conversation_options(request):
    """Changes some options of the conversation: {"auto_approve_commands": true, "mode": "technical"}. All or nothing;
    answers every option as it now stands. Allowed while a turn runs, as for the French route: a box ticked during an
    answer counts from the next tool. `style` ({} for none): how this conversation answers, `{name, instruction, model,
    effort, sampling}`, each optional (`lutin.answer_style`); it replaces the one it had. `answer_place`: where this
    conversation is answered (`local_only`, `prefer_local`, `prefer_online`, `online_only`, "" for the setting of the same
    name), and `online_model` ("engine|model", "" for any) by which online model."""
    identifier, body, changed = request.params["id"], request.body, {}
    _read(identifier)
    unknown = sorted(set(body) - set(OPTIONS))
    if unknown:
        raise ApiError(400, "invalid_request", _t("Réglage inconnu : {}.").format(", ".join(unknown)))
    words = {v1: stored for stored, v1 in OPTION_MODES.items()}
    for name, value in body.items():
        key, kind = OPTIONS[name]
        if name == "style":
            try:
                changed[key] = answer_style.checked(value)
            except ValueError as refused:
                raise ApiError(400, "invalid_request", str(refused)) from refused
            continue
        if name == "mode":
            valid, expected = value in words, ", ".join(words)
        elif name in OPTION_CHOICES:
            valid, expected = (
                KINDS[kind](value) and value in OPTION_CHOICES[name],
                ", ".join(str(choice) for choice in OPTION_CHOICES[name] if choice != ""),
            )
        elif name == "online_model":
            valid, expected = (
                isinstance(value, str) and len(value) <= 300 and (not value or "|" in value),
                "engine|model",
            )
        else:
            valid, expected = KINDS[kind](value), kind
        if not valid:
            raise ApiError(
                400, "invalid_request", _t("Valeur invalide pour « {} » (attendu : {}).").format(name, expected)
            )
        changed[key] = words[value] if name == "mode" else value
    if changed:
        _m.options_write(identifier, changed)
    return _options_view(identifier)


def _remove_conversation(identifier, conversation):
    with operations.track(
        "conversation", conversation.get("titre") or identifier, "remove"
    ):  # seen by the activity bar of every screen
        mission.forget_conversation(identifier)  # its mission, if any, ends with it
        _m.conv_delete(identifier)


@route("DELETE", "/conversations/{id}", SESSION)
def delete_conversation(request):
    """Deletes the conversation and what Lutin keeps for it. The files it created in the person's folders are NOT touched:
    `GET .../derived-files` lists them and `POST .../delete` can send the ones the person ticks to the trash."""
    identifier = request.params["id"]
    conversation = _read(identifier)
    _not_running(identifier)
    _remove_conversation(identifier, conversation)
    return {"deleted": True}


@route("GET", "/conversations/{id}/derived-files", SESSION)
def conversation_derived_files(request):
    """The files the conversation created that still exist (from the checkpoints of its turns, ADR 0030), to offer them to
    the trash when it is deleted: `{files: [{path, state, offered, size}]}`. `path` is relative to the working folder of
    the turn; `state` is `unchanged` (as the conversation left it: `offered`), `changed` (changed since: listed, never
    offered) or `outside` (leaves its folder, protected, not a plain file: listed, never offered). Nothing is deleted."""
    identifier = request.params["id"]
    _read(identifier)
    return {
        "files": [
            {key: entry[key] for key in ("path", "state", "offered", "size")}
            for entry in derived_files.listing(identifier)
        ]
    }


@route("POST", "/conversations/{id}/delete", CONFIGURATOR)
def delete_conversation_with_files(request):
    """`{trash_files: [paths]}`: sends the files the person ticked (paths as `derived-files` shows them) to Lutin's trash,
    then deletes the conversation: `{deleted, trashed: [paths], skipped: [{path, reason}]}`. A path that is not offered at
    this moment (changed since, outside the folder, not created by this conversation, gone, in two folders) is skipped
    and stays where it is; nothing is trashed that the body does not name. The trash keeps them (they can be restored).
    409 `turn_running` during an answer."""
    identifier, body = request.params["id"], request.body
    wanted = body.get("trash_files") if isinstance(body, dict) else None
    if (
        not isinstance(body, dict)
        or set(body) - {"trash_files"}
        or not isinstance(wanted, list)
        or len(wanted) > 500
        or not all(isinstance(path, str) and path for path in wanted)
    ):
        raise ApiError(400, "invalid_request", _t("Champs acceptés : {}.").format("trash_files (une liste de chemins)"))
    conversation = _read(identifier)
    _not_running(identifier)
    moved = derived_files.trash_files(identifier, list(dict.fromkeys(wanted)))
    _remove_conversation(identifier, conversation)
    return dict(moved, deleted=True)


@route("POST", "/conversations/{id}/stop", SESSION)
def stop_turn(request):
    """The Stop button: the model, the tools and the pending approvals of the running turn stop. `was_running` says
    whether there was anything to stop."""
    return {"was_running": bool(_m.stop_conversation(request.params["id"]).get("actif"))}


# ------------------------------------------------------------------------------------------- the changes of a request
# What a request of a conversation did to files (the tools that write files; the commands it ran are named, not undone),
# with the differences, and the way back: every file, or one (ADR 0030). The last `undo_turns` requests stay undoable;
# the last one is shown unless `turn` names another. The backups are those the tools made before writing
# (donnees/sauvegardes/).
CHANGE_STATES = {"créé": "created", "modifié": "modified", "supprimé": "deleted"}


def _changes(identifier, turn=None):
    review = _m.turn_review(identifier, turn)
    return {
        "undoable": bool(review["fichiers"]),
        "turn": review["tour"],
        "commands": review["commandes"],
        "turns": [
            {"id": entry["id"], "at": entry["date"], "files": len(entry["fichiers"]), "commands": entry["commandes"]}
            for entry in review["tours"]
        ],
        "files": [
            {
                "path": entry["chemin"],
                "state": CHANGE_STATES.get(entry["etat"], entry["etat"]),
                "binary": bool(entry["binaire"]),
                "diff": entry["diff"],
                "added": entry["plus"],
                "removed": entry["moins"],
                "changed_since": bool(entry["modifie_depuis"]),
                "too_big": bool(entry["trop_gros"]),
            }
            for entry in review["fichiers"]
        ],
    }


@route("GET", "/conversations/{id}/changes", SESSION)
def conversation_changes(request):
    """The files a request changed (created, modified, deleted), each with its differences and whether someone changed
    it since; the commands it ran; the undoable requests, newest first. `?turn=` names one (404 when it is not undoable
    any more), else the last one."""
    _read(request.params["id"])
    try:
        return _changes(request.params["id"], request.query.get("turn") or None)
    except LookupError as missing:
        raise ApiError(404, "not_found", str(missing)) from None


@route("POST", "/conversations/{id}/changes/undo", SESSION)
def undo_conversation_changes(request):
    """Puts back the files of a request as they were before it (`{"turn": "..."}`, else the last one): every one, or
    `{"path": "..."}` only. A file changed since by someone else is left as it is and said (`skipped`), unless the
    person chooses it (`path` with `"force": true`). The commands the request ran are not undone (`not_undone`). The
    model is told in the conversation. 409 `turn_running` during an answer, `nothing_to_undo` when nothing is left."""
    identifier, body = request.params["id"], request.body
    if (
        set(body) - {"path", "turn", "force"}
        or ("path" in body and (not isinstance(body["path"], str) or not body["path"]))
        or ("turn" in body and (not isinstance(body["turn"], str) or not body["turn"]))
        or ("force" in body and (not isinstance(body["force"], bool) or "path" not in body))
    ):
        raise ApiError(400, "invalid_request", _t("Champs acceptés : {}.").format("path, turn, force (avec path)"))
    _read(identifier)
    _not_running(identifier)
    try:
        if not _changes(identifier, body.get("turn"))["undoable"]:
            raise LookupError
        done = _m.undo_turn(identifier, body.get("path"), body.get("turn"), bool(body.get("force")))
    except (LookupError, ValueError) as refused:
        raise ApiError(
            409,
            "nothing_to_undo",
            str(refused) or _t("Aucune modification de fichier à annuler dans cette conversation."),
        ) from None
    return {
        "restored": done["retablis"],
        "skipped": done["ignores"],
        "not_undone": done["non_annulees"],
        **_changes(identifier),
    }


@route("GET", "/conversations/{id}/rewind", SESSION)
def rewind_plan(request):
    """What going back to before the request `?index=` would do: `{messages, files: [{path, changed_since}], commands,
    lost}` (the messages that leave, the files put back, the commands that stay done, the requests too old to put their
    files back). Changes nothing."""
    index = request.query.get("index", "")
    try:
        return _rewind.plan(_read(request.params["id"]), int(index) if index.isdigit() else None)
    except ValueError as refused:
        raise ApiError(400, "invalid_request", str(refused)) from None


@route("POST", "/conversations/{id}/rewind", SESSION)
def rewind_conversation(request):
    """`{"index": n, "files": true}`: the conversation goes back to before the request `n`, and the files with it (`files`
    false: the messages only). The conversation as it was is kept (`copy`, its id). Answers `{copy, restored, skipped,
    not_undone}`. 409 `turn_running` during an answer."""
    identifier, body = request.params["id"], request.body
    if set(body) - {"index", "files"} or not isinstance(body.get("files", True), bool):
        raise ApiError(400, "invalid_request", _t("Champs acceptés : {}.").format("index, files"))
    _read(identifier)
    _not_running(identifier)
    try:
        return _rewind.rewind(identifier, body.get("index"), body.get("files", True))
    except ValueError as refused:
        raise ApiError(400, "invalid_request", str(refused)) from None


# ----------------------------------------------------------------------------------------------------------- the plan
# ADR 0032: with the option `plan_first`, a request starts with a plan step that proposes steps; the person approves them
# (as they are, or edited) or refuses them. Approved, they are the task list and the plan of the progress sheet, and the
# next turn carries them out.


@route("GET", "/conversations/{id}/plan", SESSION)
def conversation_plan(request):
    """`{proposal, approved, structure}`: the steps waiting for a decision, the plan approved last (null when none), and the
    plan of the progress sheet as a structure (RUNTIME-006): `goal`, `constraints`, `budgets`, `deliverables`, `criteria`
    and `steps` (each `{index, text, state}`, state `todo`, `doing`, `done` or `dropped`), `current_step`, `progress`
    (done and total of steps, criteria and deliverables) and `all_checked` (what the person or the model has ticked, not a
    verdict)."""
    from .. import progress_sheet

    identifier = request.params["id"]
    view = _plan_step.view(_read(identifier))
    return dict(view, structure=progress_sheet.structure(progress_sheet.read(identifier)))


@route("PUT", "/conversations/{id}/plan/structure", CONFIGURATOR)
def change_plan_structure(request):
    """Replaces parts of the plan: any of `goal` (a text), `constraints`, `deliverables`, `criteria`, `budgets` and
    `steps` (lists of short texts, as many as the sheet keeps). A line whose text is unchanged keeps its state. Answers the
    structure. 409 `turn_running` during an answer."""
    from .. import progress_sheet as sheet

    identifier, body = request.params["id"], request.body
    allowed = sheet.STRUCTURE_SECTIONS
    if not body or set(body) - set(allowed):
        raise ApiError(400, "invalid_request", _t("Champs acceptés : {}.").format(", ".join(allowed)))
    parts = {}
    for name, value in body.items():
        if name == "goal" and isinstance(value, str):
            value = [line for line in value.splitlines() if line.strip()]
        limit = sheet.MAX_LINES[allowed[name]]
        if not isinstance(value, list) or not all(isinstance(line, str) for line in value) or len(value) > limit:
            raise ApiError(
                400,
                "invalid_request",
                _t("Valeur invalide pour « {} » (attendu : {}).").format(
                    name, _t("{} textes courts au plus").format(limit)
                ),
            )
        parts[name] = value
    _read(identifier)
    _not_running(identifier)
    return {"structure": sheet.set_structure(identifier, parts)}


@route("POST", "/conversations/{id}/plan/check", CONFIGURATOR)
def check_plan_item(request):
    """Ticks one line: `{"section": "steps" | "criteria" | "deliverables", "item": 1.., "state": "todo" | "doing" | "done"
    | "dropped"}`. A step done joins « Fait » of the sheet. Answers the structure. 409 `turn_running` during an answer."""
    from .. import progress_sheet as sheet

    identifier, body = request.params["id"], request.body
    names = {"steps": "plan", "criteria": "criteres", "deliverables": "livrables"}
    item = body.get("item")
    if (
        set(body) != {"section", "item", "state"}
        or body["section"] not in names
        or body["state"] not in sheet.ITEM_STATES
        or not isinstance(item, int)
        or isinstance(item, bool)
        or item < 1
    ):
        raise ApiError(
            400,
            "invalid_request",
            _t("Attendu : {}.").format('{"section": "steps" | "criteria" | "deliverables", "item": 1.., "state": ...}'),
        )
    _read(identifier)
    _not_running(identifier)
    try:
        sheet.set_item(identifier, names[body["section"]], str(item), body["state"])
    except _m.ToolError as error:
        raise ApiError(400, "invalid_request", str(error)) from None
    return {"structure": sheet.structure(sheet.read(identifier))}


@route("POST", "/conversations/{id}/plan", SESSION)
def decide_plan(request):
    """`{"decision": "approve"}`, with `"steps": [...]` to approve an edited plan (1 to 12 texts), or `{"decision":
    "refuse"}`. 409 `turn_running` during an answer, `no_plan` when no proposal waits. The page then sends the next
    message: the turn that carries the plan out."""
    identifier, body = request.params["id"], request.body
    steps = body.get("steps")
    if (
        set(body) - {"decision", "steps"}
        or body.get("decision") not in ("approve", "refuse")
        or ("steps" in body and body["decision"] != "approve")
        or (
            steps is not None
            and (
                not isinstance(steps, list)
                or not 1 <= len(steps) <= _plan_step.MAX_STEPS
                or not all(isinstance(step, str) and step.strip() for step in steps)
            )
        )
    ):
        raise ApiError(
            400,
            "invalid_request",
            _t("Attendu : {}.").format('{"decision": "approve" | "refuse", "steps": [1 à 12 textes] (avec approve)}'),
        )
    conv = _read(identifier)
    _not_running(identifier)
    if not conv.get("plan_propose"):
        raise ApiError(409, "no_plan", _t("Aucun plan n'attend ta décision dans cette conversation."))
    if body["decision"] == "approve":
        _plan_step.approve(conv, [step.strip()[: _plan_step.MAX_STEP_CHARS] for step in steps] if steps else None)
    else:
        _plan_step.refuse(conv)
    _m.conv_write(conv)
    return _plan_step.view(conv)


# ---------------------------------------------------------------------------------------------------------------- forms
# 2.1 (lutin.forms): the model asks several questions at once with the tool `demander`; the form waits in the conversation
# until the person answers it, and the page sends the text of the answers as the next message.
@route("GET", "/conversations/{id}/form", SESSION)
def conversation_form(request):
    """`{form}`: the form waiting for the person's answers, null when none. A form is `{id, titre, intro, questions}`,
    each question `{id, question, type, options?, defaut?, requis}`, type `choix`, `choix_multiple`, `texte`,
    `texte_long` or `oui_non` (the names the model wrote with: they are not translated)."""
    return _forms.view(_read(request.params["id"]))


@route("POST", "/conversations/{id}/form", SESSION)
def answer_form(request):
    """`{"id": form, "answers": {question: answer}}` checks the answers against the waiting form and answers `{form:
    null, message}`, the text the page sends as the next message; `{"id": form, "dismiss": true}` closes the form.
    An answer is a text (a choice may be an answer of the person's own), a list of texts for `choix_multiple`, a
    boolean for `oui_non`. 409 `turn_running` during an answer, `no_form` when this form no longer waits."""
    identifier, body = request.params["id"], request.body
    if (
        not isinstance(body.get("id"), str)
        or set(body) not in ({"id", "answers"}, {"id", "dismiss"})
        or ("dismiss" in body and body["dismiss"] is not True)
        or ("answers" in body and not isinstance(body["answers"], dict))
    ):
        raise ApiError(
            400,
            "invalid_request",
            _t("Attendu : {}.").format('{"id": "…", "answers": {…}} | {"id": "…", "dismiss": true}'),
        )
    conv = _read(identifier)
    _not_running(identifier)
    waiting = conv.get(_forms.KEY)
    if not waiting or waiting.get("id") != body["id"]:
        raise ApiError(409, "no_form", _t("Ce formulaire n'attend plus de réponse."))
    if "dismiss" in body:
        _forms.clear(conv)
        _m.conv_write(conv)
        return {"form": None}
    try:
        message = _forms.answer(conv, body["id"], body["answers"])
    except _forms.AnswerError as error:
        raise ApiError(400, "invalid_request", str(error)) from None
    _m.conv_write(conv)
    return {"form": None, "message": message}


# ------------------------------------------------------------------------------------------------------- slash commands
# What the commands typed in the Chat need from the server (docs/modernization/PARITY.md, item 15): « /compact » now,
# and the commands of a Claude project (`.claude/commands/<name>.md` in the work folder): their list, and the message
# one makes (its « !… » lines are never run: the model is told).
@route("POST", "/conversations/{id}/compact", SESSION)
def compact_conversation(request):
    """« /compact »: moves the start of the conversation out in one block now, the progress sheet updated first (ADR
    0019). Answers {before, after, sheet}: the messages before and after, and `sheet`, always true (kept for older
    clients). 409 `turn_running`."""
    identifier = request.params["id"]
    _read(identifier)
    _not_running(identifier)
    done = _m.compact_conversation(identifier)
    return {"before": done["avant"], "after": done["apres"], "sheet": bool(done.get("fiche"))}


@route("GET", "/project-commands", SESSION)
def project_commands(request):
    """What the Chat can call with a slash besides its own commands: `{commands: [{name, description}]}`. The commands of
    the Claude project in the work folder, then the prompts of the library (a project command keeps its name)."""
    found = claude_project.detect(_context.root())
    commands = [{"name": c["nom"], "description": c.get("description", "")} for c in found.get("commandes") or []]
    taken = {c["name"] for c in commands}
    commands += [
        {"name": p["name"], "description": p["description"]} for p in prompt_library.listing() if p["name"] not in taken
    ]
    return {"commands": commands}


@route("GET", "/project-commands/{name}", SESSION)
def project_command(request):
    """`?args=`: the message the command makes, its $ARGUMENTS and $1, $2… replaced: `{text}`. The command of the project
    first, else the prompt of the library with that name. 404 for a name that neither has."""
    name, arguments = request.params["name"], request.query.get("args", "")[:2000]
    try:
        return {"text": claude_project.command(_context.root(), name, arguments)}
    except ValueError as missing:
        try:
            return {"text": prompt_library.render(name, arguments)}
        except ValueError:
            raise ApiError(404, "not_found", str(missing)) from None


# --------------------------------------------------------------------------------------------------- conversation tools
# What one conversation offers beyond its messages (docs/modernization/PARITY.md, item 12): how it keeps its thread
# (summary, progress sheet, or the general setting), its progress sheet read, edited or deleted, a handover document
# written by the model, and its folders. The project's Git (what changed, a proposed message, a commit of chosen files,
# never a push) and the log of the actions that changed something are Lutin's.
SHEET_KEYS = {
    "objectif": "objective",
    "contraintes": "constraints",
    "livrables": "deliverables",
    "criteres": "criteria",
    "budgets": "budgets",
    "decisions": "decisions",
    "plan": "plan",
    "etape": "current_step",
    "fait": "done",
    "ouvert": "open_questions",
    "fichiers": "files",
    "demandes": "requests",
}


def _sheet_view(identifier, conversation=None):
    from .. import progress_sheet

    settings = _m.settings()
    conversation = conversation or _read(identifier)
    sections = progress_sheet.read(identifier)
    measure = progress_sheet.measure(identifier, settings["num_ctx"])
    # one memory since ADR 0019: `mode` and `general_mode` are always « sheet » and `own_mode` null, kept for older
    # clients
    return {
        "mode": "sheet",
        "own_mode": None,
        "general_mode": "sheet",
        "sections": {SHEET_KEYS[k]: list(v) for k, v in sections.items() if k in SHEET_KEYS},
        "text": progress_sheet.serialize(identifier, sections),
        "measure": {
            "lines": measure.get("lignes", 0),
            "tokens": measure.get("jetons", 0),
            "share": measure.get("part", 0),
            "level": {"attention": "warning", "vide": "empty"}.get(measure.get("niveau"), measure.get("niveau", "")),
            "warning": measure.get("avertissement", ""),
        },
        "first_request": conversation.get("depart") or None,
    }


@route("GET", "/conversations/{id}/memory", SESSION)
def conversation_memory(request):
    """How this conversation keeps its thread: `mode` (always « sheet » since ADR 0019), `own_mode` (null) and
    `general_mode` (« sheet »), its progress sheet (`sections`, and the `text` the person edits), what the sheet costs
    each answer (`measure`), and the first request kept word for word."""
    return _sheet_view(request.params["id"])


@route("PATCH", "/conversations/{id}/memory", SESSION)
def change_conversation_memory(request):
    """`{"sheet": text}` (the sheet as edited, its « ## » sections). `{"mode": "summary" | "sheet" | null}` is still
    accepted and changes nothing: every conversation keeps its thread with the sheet (ADR 0019). 409 `turn_running`
    during an answer."""
    from .. import progress_sheet

    identifier, body = request.params["id"], request.body
    if not body or set(body) - {"mode", "sheet"}:
        raise ApiError(400, "invalid_request", _t("Champs acceptés : {}.").format("mode, sheet"))
    if "mode" in body and body["mode"] not in ("summary", "sheet", None):
        raise ApiError(
            400,
            "invalid_request",
            _t("Valeur invalide pour « {} » (attendu : {}).").format("mode", "summary, sheet, null"),
        )
    conversation = _read(identifier)
    _not_running(identifier)
    if "sheet" in body:
        if not isinstance(body["sheet"], str):
            raise ApiError(400, "invalid_request", _t("Champs acceptés : {}.").format("sheet"))
        progress_sheet.write(identifier, progress_sheet.parse(body["sheet"][:20000]))
    return _sheet_view(identifier, conversation)


@route("DELETE", "/conversations/{id}/memory/sheet", SESSION)
def delete_conversation_sheet(request):
    """Deletes the progress sheet (it is made again while the sheet mode is on)."""
    from .. import progress_sheet

    identifier = request.params["id"]
    _read(identifier)
    _not_running(identifier)
    progress_sheet.delete(identifier)
    return _sheet_view(identifier)


@route("POST", "/conversations/{id}/ai-title", SESSION)
def conversation_ai_title(request):
    """Names the conversation from what it says, by the model of the small tasks, and applies it: `{title, applied}`.
    The page asks it after the first answer of a new conversation, as the old page did. A mission keeps its name
    (`applied` false). 409 `turn_running` during an answer."""
    identifier = request.params["id"]
    conversation = _read(identifier)
    _not_running(identifier)
    try:
        title = _m.proposed_title(conversation, _m.settings())
    except ValueError as failed:
        raise ApiError(502, "engine_failed", str(failed)) from None
    except (OSError, urllib.error.URLError) as failed:
        raise ApiError(503, "engine_unreachable", str(failed)) from None
    if (
        not title or identifier in _m.ACTIVE_TURNS
    ):  # a mission keeps its name; an answer started meanwhile writes the conversation, it is not renamed under it
        return {"title": conversation.get("titre", ""), "applied": False}
    _m.conv_rename(identifier, title)
    return {"title": title, "applied": True}


@route("POST", "/conversations/{id}/handover", SESSION)
def conversation_handover(request):
    """A handover document written by the model in use (objective, what is done, state, next steps, constraints, key
    files, notes), to continue the work with another AI. Answers `{text, model}`; it may take a minute. 409
    `turn_running` during an answer of this conversation."""
    identifier = request.params["id"]
    conversation = _read(identifier)
    _not_running(identifier)
    settings = _m.settings()
    try:
        return {"text": _m.handover_document(conversation, settings), "model": settings["modele"]}
    except (OSError, urllib.error.URLError) as failed:
        raise ApiError(503, "engine_unreachable", str(failed)) from None


@route("POST", "/conversations/{id}/brief", SESSION)
def conversation_brief(request):
    """The last request turned into a text that stands alone, for an online model that will see nothing else: `{brief,
    model}`, written by the model of this machine (`model` "": none could, the parts hold what was said). Nothing leaves;
    a turn sends it (`brief`). It may take a minute. A file of the request too long to be read at once is read whole, part
    after part: 202 `{reading: {done, total}}`, then `GET` on this path until the brief comes, with `document: {read, total,
    passages}`. 409 `turn_running` during an answer of this conversation."""
    identifier = request.params["id"]
    conversation = _read(identifier)
    _not_running(identifier)
    settings = _m.apply_options(_m.settings(), identifier)
    long = long_reading.documents(conversation)
    if long:
        return 202, long_reading.start(identifier, conversation, settings, long)
    try:
        return brief.write(conversation, settings)
    except ValueError as empty:
        raise ApiError(400, "invalid_request", str(empty)) from None


@route("GET", "/conversations/{id}/brief", SESSION)
def conversation_brief_state(request):
    """How far the reading of a long document is (`{reading: {done, total}}`), then the brief, once. 404 when nothing is
    being read for this conversation; 502 `engine_failed` when the reading failed."""
    _read(request.params["id"])
    try:
        state = long_reading.state(request.params["id"])
    except ValueError as failed:
        raise ApiError(502, "engine_failed", str(failed)) from None
    if state is None:
        raise ApiError(404, "not_found", _t("Aucun document n'est en cours de lecture."))
    return state


@route("DELETE", "/conversations/{id}/brief", SESSION)
def conversation_brief_cancel(request):
    """Stops the reading of a long document. Nothing had left."""
    _read(request.params["id"])
    long_reading.cancel(request.params["id"])
    return {"cancelled": True}


@route("POST", "/conversations/{id}/second-answer", SESSION)
def second_answer_start(request):
    """The last request answered by another model of this machine, beside the first answer: `{"model"}`, one of the models the
    engine has. It reads what was said, without tools or memory, and nothing is saved. 202 with the same object as `GET`.
    409 `turn_running` during an answer of this conversation; 404 `not_found` for a model the engine does not have."""
    identifier = request.params["id"]
    conversation = _read(identifier)
    _not_running(identifier)
    model = str(request.body.get("model") or "").strip()
    if not model:
        raise ApiError(400, "invalid_request", _t("Choisis le modèle qui répondra."))
    settings = dict(_m.apply_options(_m.settings(), identifier), machine="")
    if model not in _m.engine_state()["installes"]:
        raise ApiError(404, "not_found", _t("Ce modèle n'est pas installé."))
    try:
        return 202, second_answer.start(identifier, conversation, settings, model)
    except ValueError as refused:
        raise ApiError(400, "invalid_request", str(refused)) from None


@route("GET", "/conversations/{id}/second-answer", SESSION)
def second_answer_state(request):
    """`{state, model, text, first, error, kept, seconds, tokens, tokens_per_s}`: `state` is `running`, `done`, `failed` (`error`)
    or `stopped`, `first` the answer of the conversation when it was asked, `kept` whether the second one took its place.
    404 when this conversation compares nothing."""
    _read(request.params["id"])
    state = second_answer.state(request.params["id"])
    if state is None:
        raise ApiError(404, "not_found", _t("Aucune réponse n'est comparée dans cette conversation."))
    return state


@route("POST", "/conversations/{id}/second-answer/keep", SESSION)
def second_answer_keep(request):
    """`{"second": true}` puts the second answer in the place of the first one in the conversation, `false` puts the first one
    back. 409 `turn_running` during an answer, 409 `conflict` when the conversation went on since."""
    identifier = request.params["id"]
    conversation = _read(identifier)
    second = request.body.get("second", True)
    if not isinstance(second, bool):
        raise ApiError(400, "invalid_request", _t("« second » vaut true ou false."))
    try:
        # the seat of the conversation: no answer begins between the reading and the writing
        with turn_runner.reserve(conversation):
            return second_answer.keep(identifier, _read(identifier), second)
    except turn_runner.TurnRefused:
        raise ApiError(
            409, "turn_running", _t("Une réponse est en cours dans cette conversation : attends la fin ou arrête-la.")
        ) from None
    except ValueError as refused:
        raise ApiError(409, "conflict", str(refused)) from None


@route("DELETE", "/conversations/{id}/second-answer", SESSION)
def second_answer_cancel(request):
    """Stops the second answer and forgets it. The conversation does not change."""
    _read(request.params["id"])
    second_answer.cancel(request.params["id"])
    return {"cancelled": True}


@route("GET", "/conversations/{id}/folders", CONFIGURATOR)
def conversation_folders(request):
    """The folders of this conversation (its own, its work folder, where it wrote files): `{folders: [{path, role}],
    can_open, place}`. A path of this machine: for this machine only, as on the old page. `place`: `{project, path, exists}`,
    its own folder in its project, for `/projects/{id}/folder` (it is made at its first file)."""
    conv = _read(request.params["id"])
    roles = {"conversation": "conversation", "travail": "work", "fichiers": "files"}
    return {
        "folders": [
            {"path": f["chemin"], "role": roles.get(f["role"], f["role"])}
            for f in produced_files.folders_conversation(request.params["id"])
        ],
        "can_open": bool(produced_files.opening_possible()),
        "place": produced_files.place_of(conv),
    }


@route("POST", "/conversations/{id}/folders/open", CONFIGURATOR)
def open_conversation_folder(request):
    """`{"path"}`, one of GET …/folders: opened in the file explorer of this machine. 409 `cannot_open` without a screen
    (Docker, a server)."""
    _read(request.params["id"])
    if not produced_files.opening_possible():
        raise ApiError(
            409,
            "cannot_open",
            _t(
                "L'ouverture d'un dossier ne marche que depuis cette machine (pas sous Docker ni sur un serveur sans écran) : copie le chemin, ou télécharge les fichiers depuis la conversation."
            ),
        )
    produced_files.open_folder_conversation(request.params["id"], str(request.body.get("path") or ""))
    return {"opened": True}


# change_review.git_view already turns git's two letters into French words (change_review.GIT_STATES): the API names them
GIT_STATES = {
    "modifié": "modified",
    "ajouté": "added",
    "supprimé": "deleted",
    "renommé": "renamed",
    "copié": "copied",
    "nouveau": "untracked",
    "conflit": "conflict",
}


@route("GET", "/git", SESSION)
def git_state(request):
    """The pending changes of the project's repository: `{available, reason, setup, branch, files: [{path, state}], total}`.
    `setup` (git missing, or a folder git does not follow): what the page needs to explain git and offer `git init`
    (health.git_setup), else null."""
    from .. import change_review, health

    seen = change_review.git_state()
    if not seen.get("dispo"):
        return {
            "available": False,
            "reason": seen.get("raison", ""),
            "setup": health.git_setup(seen),
            "branch": "",
            "files": [],
            "total": 0,
        }
    return {
        "available": True,
        "reason": "",
        "setup": None,
        "branch": seen["branche"],
        "total": seen["total"],
        "files": [
            {"path": f["chemin"], "state": GIT_STATES.get(str(f["etat"]).strip(), "modified")} for f in seen["modifies"]
        ],
    }


@route("POST", "/git/message", SESSION)
def git_message(request):
    """`{"files": [...]}`: a commit message proposed by the model from their changes. Answers `{message}`."""
    from .. import change_review

    files = request.body.get("files")
    if not isinstance(files, list) or not files:
        raise ApiError(400, "invalid_request", _t("Champs acceptés : {}.").format("files"))
    return {"message": change_review.git_message_of(files)["message"]}


@route("POST", "/git/commit", CONFIGURATOR)
def git_commit(request):
    """`{"message", "files": [...]}`: commits those files only (never a push). Answers `{output}`. Stricter than the old
    page: it changes the project's history, so from this machine."""
    from .. import change_review

    files = request.body.get("files")
    if not isinstance(files, list) or not files or not isinstance(request.body.get("message"), str):
        raise ApiError(400, "invalid_request", _t("Champs acceptés : {}.").format("message, files"))
    done = change_review.git_commit(request.body["message"], files)
    return {"output": done.get("sortie", "")}


@route("GET", "/actions-log", SESSION)
def actions_log(request):
    """The log of the actions that changed something (a file written, a command run…), the most recent last: `?n=200` (1
    to 2000). Never a file's content nor a command's output: what, where, with which approval, for which
    conversation."""
    try:
        count = int(request.query.get("n", "200"))
    except ValueError:
        raise ApiError(
            400, "invalid_request", _t("Valeur invalide pour « {} » (attendu : {}).").format("n", "1-2000")
        ) from None
    return {
        "entries": [
            {
                "at": e.get("ts", ""),
                "conversation": e.get("conversation", ""),
                "folder": e.get("dossier", ""),
                "tool": e.get("outil", ""),
                "target": e.get("cible", ""),
                "outcome": e.get("issue", ""),
                "approval": e.get("accord", ""),
                "who": e.get("qui", ""),
            }
            for e in _m.read_log(count)
            if isinstance(e, dict)
        ]
    }


# One message pinned: one of the last gaps of PARITY.md (item 18).
def _in_its_seat(identifier, change):
    """`change(conversation)` then the writing, with the seat of the conversation: no answer begins between the two."""
    conversation = _read(identifier)
    try:
        with turn_runner.reserve(conversation):
            conversation = _read(identifier)
            change(conversation)
            _m.conv_write(conversation)
    except turn_runner.TurnRefused as refusal:
        raise ApiError(409, refusal.code, _t("Une réponse est en cours dans cette conversation.")) from None
    except ValueError as refused:
        raise ApiError(400, "invalid_request", str(refused)) from None
    return _conversation(conversation)


@route("PUT", "/conversations/{id}/messages/{index}/version", SESSION)
def show_version(request):
    """`{"at": n}` (from 0): puts another version of this request, and of what followed it, on screen. A request asked again or
    rewritten says where it is with `versions: {at, count}`. Files do not change. Answers the conversation; 400 for a version
    that does not exist, 409 `turn_running` during an answer."""
    if set(request.body) != {"at"} or not request.params["index"].isdigit():
        raise ApiError(400, "invalid_request", _t("Champs acceptés : {}.").format("at"))
    index, at = int(request.params["index"]), request.body["at"]
    return _in_its_seat(request.params["id"], lambda conversation: answer_versions.show(conversation, index, at))


@route("PATCH", "/conversations/{id}/messages/{index}", SESSION)
def pin_one_message(request):
    """`{"pinned": true | false}`: a pinned message stays in front of the model (never dropped when the window is
    trimmed, kept by the summary); eight at most per conversation. `{"content": "..."}` corrects an answer of the model, which
    goes on from the corrected words (`edited` on the message); answers the conversation. 400 with why (an unknown message, too
    many, an answer running)."""
    if set(request.body) == {"content"} and request.params["index"].isdigit():
        index, text = int(request.params["index"]), request.body["content"]
        return _in_its_seat(
            request.params["id"], lambda conversation: answer_versions.rewrite(conversation, index, text)
        )
    identifier = request.params["id"]
    _read(identifier)
    try:
        index = int(request.params["index"])
    except ValueError:
        raise ApiError(400, "invalid_request", _t("Message inconnu.")) from None
    if set(request.body) != {"pinned"} or not isinstance(request.body["pinned"], bool):
        raise ApiError(400, "invalid_request", _t("Champs acceptés : {}.").format("pinned, content"))
    done = _m.pin_message(identifier, index, request.body["pinned"])
    return {"pinned": bool(request.body["pinned"]), "count": int(done.get("epingles", 0))}
