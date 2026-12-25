"""The conversation stream of the legacy /api/chat route (also used by /api/v1): refusals, events, heartbeat and the mission mode.

Part of `lutin.server.Handler`; state and business functions stay in `core` (read as `_m.NAME` at every call).
"""

import json
import threading

from .. import api_v1 as _api_v1
from ..agent import continuation as _continuation
from .. import attachments, background_jobs, failures
from .. import engines as _engines
from .. import events as _events
from ..core_proxy import lazy_core as _m  # core imports this module back: see core_proxy
from .. import images as _images
from .. import machines as _machines
from .. import mission as _mission
from .. import modes as _modes
from .. import projects as _projects
from .. import turn_runner as _turns
from ..i18n import t as _t

# Seconds: a page that no longer reads (frozen tab) must not freeze the response.
STREAM_WRITE_TIMEOUT = 20
# Seconds between two empty lines sent to keep the stream open behind a reverse proxy.
STREAM_HEARTBEAT = 15


class ChatStreamMixin:
    # Set by lutin.api_v1: this response request comes from /api/v1, its refusals and events are translated at the
    # boundary.
    _flux_v1 = False

    def _turn_refusal(self, status, message, code):
        """Refusal of a response request, before the stream starts.

        `code` is the /api/v1 error code; the legacy routes only return the message.
        """
        return self._send(status, _api_v1.error(code, message) if self._flux_v1 else {"erreur": message})

    def _stream_event(self, event):
        return _api_v1.event(event) if self._flux_v1 else event

    def _chat(self, data):
        message_text = str(data.get("message", "")).strip()
        goes_on = data.get("continuer") is True  # the rest of the last answer: nothing is asked
        if not (message_text or goes_on) or len(message_text) > 60000:
            return self._turn_refusal(400, "Écris un message (60 000 caractères au maximum).", "invalid_request")
        try:
            images = _images.check_list(data.get("images"))
            attached_documents = attachments.check_list(data.get("pieces"))
        except ValueError as error:
            return self._turn_refusal(400, str(error), "invalid_request")
        # The turn runs with THIS machine's settings: no model, mode, automatic approvals or other machine imposed from
        # outside.
        if self._via_relais:
            data = {
                k: v
                for k, v in data.items()
                if k not in ("modele", "machine", "mode", "options", "reflexion", "travail")
            }
        conversation_id = str(data.get("conversation") or "")
        # Too many responses in progress: refuse before creating anything.
        with _m.TURNS_LOCK:
            if len(_m.ACTIVE_TURNS) >= _turns.seats() and conversation_id not in _m.ACTIVE_TURNS:
                return self._turn_refusal(
                    429,
                    _t(
                        "Déjà {} réponses en cours : une seule carte graphique, attends la fin de l'une d'elles (ou clique sur Arrêter)."
                    ).format(len(_m.ACTIVE_TURNS)),
                    "too_many_turns",
                )
        # Background work gives way: its document in progress will be redone later.
        background_jobs.interrupt_for_user(8)
        conv = _m.conv_read(conversation_id) if conversation_id else _m.conv_new()

        def abandon():
            # A refused request does not leave an empty conversation in the list.
            if not conversation_id:
                try:
                    _m.conv_delete(conv["id"])
                except (OSError, ValueError):
                    pass

        from_index = data.get("remplacer_depuis")
        if from_index is not None:
            try:
                from_index = int(from_index)
            except (TypeError, ValueError):
                abandon()
                return self._turn_refusal(400, "Indice de message invalide.", "invalid_request")
            if not (0 <= from_index < len(conv["messages"]) and conv["messages"][from_index].get("role") == "user"):
                abandon()
                return self._turn_refusal(
                    400, "Ce message n'existe plus dans la conversation : recharge-la.", "invalid_request"
                )
        if goes_on and not _continuation.target(conv):
            abandon()
            return self._turn_refusal(400, _t("Il n'y a pas de réponse à continuer."), "invalid_request")
        if isinstance(data.get("options"), dict):
            # The options shown by the page become those of this conversation (created at the first message).
            _m.options_write(conv["id"], data["options"])
        wanted_mode = (
            _m.options_read(conv["id"]).get("mode")
            or (data.get("mode") if not isinstance(data.get("options"), dict) else None)
            or _m.settings()["mode"]
        )
        # "Long mission" mode: this message is the specification (or an instruction), the conversation serves as the
        # report.
        if wanted_mode == "mission" and not goes_on:
            running_mission = _mission.find_for_conversation(conv["id"])
            if not (running_mission and running_mission["etat"] != "terminee") and conv["id"] in _m.ACTIVE_TURNS:
                return self._turn_refusal(
                    409,
                    _t("Cette conversation est déjà en train de répondre. Attends la fin ou clique sur Arrêter."),
                    "turn_running",
                )
            return self._mission_in_conversation(
                conv, message_text, data, running_mission, abandon, not conversation_id
            )
        # A sender that asks for it waits in the conversation's queue instead of a refusal (V2 F-9); not a rewrite of
        # an earlier message, which only means something once the answer in progress is known.
        queue_wanted = data.get("file") is True and from_index is None and not goes_on
        ticket = seat = None
        try:
            # The turn's seat: same rules for every launcher (ADR 0015).
            seat = _turns.reserve(conv, work=str(data.get("travail") or ""))
        except _turns.TurnRefused as refusal:
            if refusal.code == _turns.TURN_RUNNING and queue_wanted:
                try:
                    ticket = _turns.enqueue(conv["id"])
                except _turns.TurnRefused:
                    return self._turn_refusal(
                        409,
                        _t(
                            "Déjà {} messages en attente dans cette conversation : attends la fin de la réponse en cours."
                        ).format(_turns.QUEUE_LIMIT),
                        "turn_running",
                    )
            elif refusal.code == _turns.TURN_RUNNING:
                return self._turn_refusal(
                    409,
                    "Cette conversation est déjà en train de répondre (autre onglet ou téléphone ?). Attends la fin ou clique sur Arrêter.",
                    "turn_running",
                )
            elif refusal.code == _turns.WORKSPACE_CONFLICT:
                abandon()
                return self._turn_refusal(409, refusal.message, "workspace_conflict")
            else:
                abandon()
                return self._turn_refusal(
                    429,
                    _t(
                        "Déjà {} réponses en cours : une seule carte graphique, attends la fin de l'une d'elles (ou clique sur Arrêter)."
                    ).format(len(_turns.active())),
                    "too_many_turns",
                )
        stream_ended = threading.Event()
        page_gone = threading.Event()
        try:
            # `seat` has just given the conversation its work folder: its project counts from this very first turn
            r = _m.apply_options(_m.settings(), conv["id"], project=_projects.of_conversation(conv) or None)
            for k in ("modele", "reflexion", "mode"):
                if k in data and (k == "modele" or not isinstance(data.get("options"), dict)):
                    r[k] = data[k]
            if data.get("modele"):
                r["_modele_choisi"] = True  # named for this turn: the automatic choice leaves it alone
            # The model chosen in the list may be that of another machine ("": this machine).
            if "machine" in data:
                # Not `conversation_id`: abandon() reads it to know whether the conversation was created for this turn.
                machine = str(data.get("machine") or "")
                r["machine"] = machine if machine and _machines.find(machine) else ""
            # Another engine for this message alone (« ask it online »): the setting does not change.
            if data.get("moteur") and _engines.valid(str(data["moteur"])):
                r["moteur"], r["machine"] = str(data["moteur"]), ""
            if goes_on:
                r["_continue"], r["plan_dabord"] = True, False
                message_text = ""
            if data.get("brief"):
                r["_brief"] = str(data["brief"])  # sent instead of the conversation (lutin.agent.brief)
            if not _modes.is_valid(r["mode"]):
                abandon()
                if ticket is not None:
                    _turns.withdraw(ticket)
                return self._turn_refusal(400, "Mode inconnu.", "invalid_request")
            self.send_response(200)
            self.send_header("Content-Type", "application/x-ndjson; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            # nginx (reverse proxy) does not wait for the end of the response to pass it on.
            self.send_header("X-Accel-Buffering", "no")
            self.end_headers()

            stream_lock = threading.Lock()
            try:
                self.connection.settimeout(STREAM_WRITE_TIMEOUT)
            except (OSError, ValueError):
                pass

            def write_stream(raw_bytes):
                # If the page is closed or frozen (background tab, locked phone, proxy that cuts), the turn goes on
                # and the conversation is saved at the end.
                # A page that no longer reads fills the network buffers: without a timeout the write would block and
                # the response would freeze with it. At the first failure we stop writing.
                if page_gone.is_set():
                    return
                with stream_lock:
                    try:
                        self.wfile.write(raw_bytes)
                        self.wfile.flush()
                    except (OSError, ValueError):
                        page_gone.set()

            def send(event):
                write_stream(
                    (json.dumps(self._stream_event(_m.translate_event(event)), ensure_ascii=False) + "\n").encode(
                        "utf-8"
                    )
                )

            # recorded with its seq (V2 F-6): the head of the stream (start, queued) as much as the turn's events
            emit = _m.EVENT_LOG.wrap(conv["id"], send)

            def heartbeat():
                # An empty line (the page ignores it): a reverse proxy cuts a stream that stayed silent (model
                # loading, long command, waiting for an approval).
                while not stream_ended.wait(STREAM_HEARTBEAT):
                    write_stream(b"\n")

            threading.Thread(target=heartbeat, daemon=True).start()
            emit({"type": "debut", "conversation": conv["id"]})
            if ticket is not None:
                seat = self._wait_in_queue(ticket, conv, data, emit, page_gone)
                if seat is None:
                    return None
                # the answer it waited for changed the conversation: the turn starts from what is stored now
                seat.conv = conv = _m.conv_read(conv["id"])
            seat.run(
                message_text,
                emit,
                r,
                from_index,
                identity=self._identity(),
                images=images,
                attachments=attached_documents,
            )
        finally:
            stream_ended.set()
            if ticket is not None and seat is None:
                _turns.withdraw(ticket)  # the stream ended before the message got its turn: it leaves the queue
            # Only if it is still its own: an abandoned turn (stop_conversation) does not remove the seat of a more
            # recent response.
            if seat is not None:
                seat.release()

    def _follow_events(self, conversation, since):
        """GET /conversations/{id}/events?since=: what the log holds after `since`, then the events of the turn in
        progress as they come, until it ends (V2 F-6). A conversation with no turn running gets the replay and the end
        of the stream."""
        log = _m.EVENT_LOG
        self.send_response(200)
        self.send_header("Content-Type", "application/x-ndjson; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Accel-Buffering", "no")
        self.end_headers()
        try:
            self.connection.settimeout(STREAM_WRITE_TIMEOUT)
        except (OSError, ValueError):
            pass

        def busy():
            with _m.TURNS_LOCK:
                return conversation in _m.ACTIVE_TURNS or bool(_m.TURN_QUEUES.get(conversation))

        last, ended = since, False
        batch = log.since(conversation, since)
        while True:
            for envelope in batch:
                line = json.dumps(self._stream_event(_m.translate_event(envelope.event())), ensure_ascii=False)
                try:
                    self.wfile.write((line + "\n").encode("utf-8"))
                    self.wfile.flush()
                except (OSError, ValueError):
                    return
                last, ended = envelope.seq, envelope.type == _events.END
            if not busy() and (ended or not batch):
                return
            # after the end of a turn, the seat is freed within moments: look again soon
            batch = log.wait(conversation, last, 1 if ended else STREAM_HEARTBEAT)
            if not batch:
                try:
                    self.wfile.write(b"\n")
                    self.wfile.flush()
                except (OSError, ValueError):
                    return

    def _wait_in_queue(self, ticket, conv, data, emit, page_gone):
        """The message waits for the answer in progress (V2 F-9). Returns the seat, or None when it left the queue."""

        def tell(place):
            emit({"type": "en_file", "position": place})
            emit(
                {
                    "type": "etat",
                    "texte": _t("En attente : une réponse est en cours dans cette conversation (position {}).").format(
                        place
                    ),
                }
            )

        tell(_turns.position(ticket) or 1)
        try:
            return _turns.take_turn(ticket, conv, work=str(data.get("travail") or ""), give_up=page_gone, on_move=tell)
        except _turns.TurnRefused as refusal:
            if refusal.code == _turns.CANCELLED:
                emit(
                    {
                        "type": "info",
                        "texte": _t("Message retiré de la file d'attente : la réponse a été arrêtée."),
                        "category": failures.CANCEL,
                    }
                )
            else:
                emit(
                    {"type": "erreur", "texte": refusal.message or refusal.code, "category": failures.classify(refusal)}
                )
            emit({"type": "fin", "conversation": {"id": conv["id"], "titre": conv.get("titre", "")}})
            return None

    def _mission_in_conversation(self, conv, message_text, data, running_mission, abandon, is_new):
        """The "long mission" mode: the message starts a mission led INSIDE this conversation.

        If a mission is already running there, it brings it an answer or an instruction instead.
        """
        conv_options = _m.options_read(conv["id"])
        excerpt = message_text if len(message_text) <= 160 else message_text[:160] + "…"
        if running_mission and running_mission["etat"] != "terminee":
            try:
                _mission.action("repondre", {"id": running_mission["id"], "texte": message_text})
            except ValueError as error:
                return self._turn_refusal(400, str(error), "invalid_request")
            info_text = _t("✉ Noté, Lutin en tient compte à son prochain tour : {}").format(excerpt)
        else:
            autonomous = bool(conv_options.get("auto_ecriture") and conv_options.get("auto_commandes"))
            name = " ".join(message_text.split()[:6])[:60] or _t("Mission")
            title_before = conv.get("titre", "")
            try:
                if title_before in ("", "Nouvelle conversation"):
                    conv["titre"] = "🎯 " + name
                    _m.conv_write(conv)
                new_mission = _mission.create(
                    name,
                    message_text,
                    str(data.get("travail") or conv.get("travail") or ""),
                    conv_options.get("mission_duree_h", 8),
                    autonomous,
                    conv["id"],
                )
            except ValueError as error:
                if is_new:
                    abandon()
                elif conv.get("titre") != title_before:
                    conv["titre"] = title_before
                    _m.conv_write(conv)
                return self._turn_refusal(400, str(error), "invalid_request")
            info_text = (
                _t(
                    "🎯 Mission lancée : Lutin travaille seul, jusqu'à {} h, et tu suis tout ici. Pause ou arrêt avec les boutons au-dessus du champ de saisie."
                )
                if autonomous
                else _t(
                    "🎯 Mission lancée « à blanc » : Lutin montre ce qu'il ferait sans rien écrire ni lancer. Coche Fichiers auto et Commandes auto pour qu'il agisse vraiment (ça compte dès le tour suivant)."
                )
            ).format(new_mission["duree_h"])
        self.send_response(200)
        self.send_header("Content-Type", "application/x-ndjson; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        for event in (
            {"type": "debut", "conversation": conv["id"]},
            {"type": "info", "texte": info_text},
            {"type": "fin", "conversation": {"id": conv["id"], "titre": conv.get("titre", "")}},
        ):
            try:
                self.wfile.write((json.dumps(self._stream_event(event), ensure_ascii=False) + "\n").encode("utf-8"))
            except OSError:
                break
        return None
