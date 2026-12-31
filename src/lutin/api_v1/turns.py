"""A turn of a conversation: the message sent and its streamed answer, the memory choice of older Lutins, and the
approvals waiting for an answer."""

from __future__ import annotations

from .. import answer_place, gate, locality
from ..core_proxy import lazy_core as _m  # core imports this module back: see core_proxy
from ..i18n import t as _t
from .routing import ApiError, SESSION, Streamed, route
from ..agent import brief
from .chat import _read
from .events import event


# ---------------------------------------------------------------------------------------------------------------- turns
TURN_FIELDS = {
    "message": "message",
    "model": "modele",
    "thinking": "reflexion",
    "replace_from": "remplacer_depuis",
    "images": "images",
    "attachments": "pieces",
    "workspace": "travail",
    "machine": "machine",
    "engine": "moteur",
    "brief": "brief",
    "queue": "file",
    "continue": "continuer",
}


@route("POST", "/conversations/{id}/turns", SESSION)
def create_turn(request):
    """Sends a message in a conversation and streams the answer: {"message": "..."} and, optionally, `model`,
    `thinking`, `replace_from` (the index of the user message to rewrite from), `images` and `attachments` (identifiers
    of uploaded files), `workspace`, `engine` (another engine for this message alone, with its `model`), `brief` (with `engine`: the text sent
    instead of the conversation, without tools; see `POST …/brief`). A refusal comes before the stream, as an ordinary error: 400 `invalid_request`, 409
    `turn_running`, `workspace_conflict` or `online_only` (setting `answer_place`, and no `engine`), 429 `too_many_turns`. With `"queue": true` a conversation that is answering
    does not refuse: the stream starts with `queued` events (`position`, 1 for the next) and the turn runs when the
    answer in progress ends (V2 F-9); 409 `turn_running` only when the queue is full; « Stop » empties it (a `notice`,
    then `end`). `{"continue": true}`, without a message: the last answer, stopped, cut or at its longest, goes on from its
    last word and what is written is added to it (400 when the last message is not an answer). Once the stream has begun, a failure is an `error`
    event. The turn itself is the one the French route runs (`lutin.server.Gestionnaire._chat`), mission mode
    included."""
    identifier, body = request.params["id"], request.body
    goes_on = body.get("continue", False)
    if (
        set(body) - set(TURN_FIELDS)
        or not isinstance(goes_on, bool)
        or not isinstance(body.get("message", "" if goes_on else None), str)
        or (goes_on and set(body) & {"replace_from", "images", "attachments", "brief", "queue", "machine"})
    ):
        raise ApiError(400, "invalid_request", _t("Champs acceptés : {}.").format(", ".join(TURN_FIELDS)))
    text = body.get("brief")
    if text is not None and not (body.get("engine") and isinstance(text, str) and 0 < len(text.strip()) <= brief.LIMIT):
        raise ApiError(
            400,
            "invalid_request",
            _t("« brief » : un texte de {} caractères au plus, avec « engine ».").format(brief.LIMIT),
        )
    _read(identifier)
    # the promise of the setting: no model of this machine is loaded behind the back of a page that forgot to say which
    unnamed = not body.get("engine") and not body.get("machine")
    if (
        unnamed
        and answer_place.mode(answer_place.with_own(_m.settings(), _m.options_read(identifier)))
        == answer_place.ONLINE_ONLY
        and gate.place_of(_m.current_engine()) != locality.INTERNET
    ):
        raise ApiError(
            409,
            "online_only",
            _t(
                "Tu as choisi « seulement en ligne », et aucun modèle en ligne ne peut répondre : vois Modèles › En ligne."
            ),
        )
    handler = request.handler
    handler._flux_v1 = True
    payload = {TURN_FIELDS[key]: value for key, value in body.items()}
    if isinstance(body.get("attachments"), list):  # {"id", "name"} in v1, {"id", "nom"} for the function underneath
        payload["pieces"] = [
            {"id": item.get("id"), "nom": item.get("name")} if isinstance(item, dict) else item
            for item in body["attachments"]
        ]
    return Streamed(lambda: handler._chat(dict(payload, conversation=identifier)))


@route("GET", "/conversations/{id}/events", SESSION)
def follow_events(request):
    """The events of a conversation after `since` (a `seq` the client received, 0 for all that Lutin still holds),
    under their v1 names and with their `seq`, then the events of the turn in progress as they come, until it ends
    (V2 F-6, ADR 0027): a client that lost its stream catches up, nothing missing and nothing twice. NDJSON, an empty
    line as a heartbeat. `since=turn`: from the first event of the turn in progress (or of the last one), for a page
    reloaded during an answer. 400 `invalid_request` for another `since` that is not a whole number, 404 for an unknown
    conversation. The events are held in memory while Lutin runs (the last 20,000 per conversation)."""
    since = request.query.get("since", "0")
    if not since.isdigit() and since != "turn":
        raise ApiError(400, "invalid_request", _t("« since » doit être un nombre entier positif."))
    identifier = request.params["id"]
    _read(identifier)
    handler = request.handler
    handler._flux_v1 = True
    start = _m.EVENT_LOG.turn_since(identifier) if since == "turn" else int(since)
    return Streamed(lambda: handler._follow_events(identifier, start))


@route("POST", "/conversations/{id}/memory-choice", SESSION)
def answer_memory_choice(request):
    """Answered the `memory_choice` event of a long conversation: {"choice": "summary" | "file"}, and `remember`. The
    question is no longer asked (ADR 0019: the progress sheet for every conversation): a valid answer gets 409
    `no_pending_choice`, as an answer that came too late did."""
    body = request.body
    choices = {"summary": "resume", "file": "fichier"}
    if (
        set(body) - {"choice", "remember"}
        or body.get("choice") not in choices
        or not isinstance(body.get("remember", False), bool)
    ):
        raise ApiError(
            400,
            "invalid_request",
            _t("Valeur invalide pour « {} » (attendu : {}).").format("choice", ", ".join(choices)),
        )
    if not _m.answer_memory_choice(request.params["id"], choices[body["choice"]]):
        raise ApiError(409, "no_pending_choice", _t("Plus de question en attente pour cette conversation."))
    return {"choice": body["choice"]}


# ------------------------------------------------------------------------------------------------------------ approvals
@route("GET", "/conversations/{id}/approvals", SESSION)
def pending_approvals(request):
    """The approval cards this conversation waits for, as the stream sent them (`approval_request` events): `{approvals:
    [...]}`. A page opened again while a card waits shows it and answers with POST /approvals/{id}; before, only the
    page that sent the message could, and a reloaded page could only stop."""
    _read(request.params["id"])
    return {"approvals": [event(_m.translate_event(card)) for card in _m.pending_for(request.params["id"])]}


@route("POST", "/approvals/{id}", SESSION)
def answer_approval(request):
    """Answers a pending action: {"approved": true}. `restore_auto_approval` re-enables the automatic approvals
    suspended after a web read, for this request only. `remember` (`once`, `chat`, `always`) keeps a « yes » given to a
    command whose request said `can_remember`: for the rest of the conversation, or as a rule (`always` needs the right
    to configure: a paired device cannot write a permanent rule)."""
    body = request.body
    if not isinstance(body.get("approved"), bool):
        raise ApiError(400, "invalid_request", _t("« approved » doit être vrai ou faux."))
    remember = body.get("remember", "once")
    if remember not in ("once", "chat", "always"):
        raise ApiError(
            400,
            "invalid_request",
            _t("Valeur invalide pour « {} » (attendu : {}).").format("remember", "once, chat, always"),
        )
    if remember == "always" and not request.handler._configurator():
        raise ApiError(403, "configurator", _t("Une règle permanente s'enregistre depuis cette machine."))
    try:
        _m.answer_pending(request.params["id"], body["approved"], bool(body.get("restore_auto_approval")), remember)
    except ValueError as gone:
        raise ApiError(404, "not_found", str(gone)) from None
    return {"approved": body["approved"]}
