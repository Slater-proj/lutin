"""One conversation turn: the user's message, the agent loop, then the saving of the conversation and the background
scribe."""

from .. import app_context as _context
from .. import answer_versions
from .. import engines
from .. import attachments as attachments_store
from .. import text_extraction
from .. import failures
from .. import loop_detection
from .. import lutin_guide
from .. import model_trust
from .. import outbound_preview
from .. import forms
from .. import plan_step
from .. import progress_sheet
from .. import secret_detector
from .. import turn_secrets
from .. import turn_state
from ..i18n import t as _t
from dataclasses import dataclass, field
from datetime import datetime
from functools import partial
import secrets
import threading
import time
from ..core_proxy import lazy_core as _m  # core imports this module back: see core_proxy
from .. import agent  # names that tests replace on lutin.agent are read through it at call time
from . import room
from .engine import _estimate_before_load
from .context import fit_window, history_room, overflows
from .scribe import SCRIBE_MESSAGES, _signature, cancel_scribe, scribe, start_scribe, unread_messages
from .summaries import prune, short_title


def timestamp():
    """The date and time (local, to the second) of a message: the page shows them under each bubble."""
    return datetime.now().isoformat(timespec="seconds")


def turn(
    conv,
    text,
    emit,
    settings=None,
    stop=None,
    replace_from=None,
    identity="",
    read_only=False,
    images=(),
    attachments=(),
):
    """One conversation turn: the user's message, then the agent loop (answer, tools, answer...).

    emit(event) sends to the page.
    stop (threading.Event): set by the Stop button; the turn then really stops (model, tools, approvals). Closing the
    page does not stop it.
    remplacer_depuis: index of a user message to replace (edit a message / regenerate); that message and everything
    after it are removed first.
    images: identifiers of images attached to this message (see images.py). pieces: attached documents and text
    files, [{id, nom}] (see attachments.py).
    lecture_seule: scheduled tasks, where nobody can accept: reading and searching only, everything else is simulated
    as in the dry run.
    """
    settings = dict(settings or _m.settings())
    if read_only:
        settings["essai_a_blanc"] = True
        settings["_sans_personne"] = True  # no form either (lutin.forms): nobody is there to fill it in
    stop = stop if stop is not None else threading.Event()
    # The turn says by itself where it stands (turn_state.py), whoever starts it: page, scheduled task, mission, add-on.
    messages_from = replace_from if replace_from is not None else len(conv.get("messages") or [])
    state = turn_state.begin(conv["id"], stop, messages_from=messages_from)
    # A new request: the background scribe writes nothing more.
    cancel_scribe(conv.get("id"))
    _scribe_rank(conv)
    try:
        _run_turn(conv, text, emit, settings, stop, replace_from, identity, read_only, images, attachments)
    finally:
        # the secrets this turn saw: the conversation is saved masked, the values are forgotten (ADR 0037)
        secret_detector.release(conv["id"])
        turn_state.end(state)


def _scribe_rank(conv):
    """The rank read by the background scribe is in the saved conversation; the one the caller read may predate it.

    Taken over if the messages are the same (otherwise we keep our own: at worst, the scribe re-reads a batch, and
    the sheet accepts no duplicate).
    """
    try:
        saved = _m.conv_read(conv["id"])
    except (KeyError, ValueError):
        return
    if saved.get("scribe_a") and _signature(saved, len(saved.get("messages") or [])) == _signature(
        conv, len(conv.get("messages") or [])
    ):
        conv["scribe_a"] = saved["scribe_a"]


@dataclass
class _TurnState:
    """What the steps of one `_run_turn` share: the turn's inputs, its context for the tools, and whether the page
    received an answer."""

    conv: dict
    text: str
    page_emit: object
    r: dict
    stop: object
    read_only: bool
    ctx: dict = field(default_factory=dict)
    spoke: bool = False
    versions: dict | None = None  # what the request carries when it takes the place of another
    said: list = field(default_factory=list)  # what the turn said of a problem, kept with the conversation

    def emit(self, event):
        """Send an event to the page, noting that it received an answer (text or error) and that the turn is alive.

        The whole turn goes through here, to know whether the page received an answer.
        """
        if event.get("type") in ("texte", "erreur", "formulaire"):
            self.spoke = True
        lutin_guide.remember(self.said, event)
        # A sign of life: a turn that gives no more is called "no sign of life", not "running".
        turn_state.touch(self.conv["id"])
        self.page_emit(event)


def _run_turn(conv, text, emit, settings, stop, replace_from, identity, read_only, images, attachments):
    """The body of `turn`: `r` is already a copy of the settings and `stop` exists.

    Its steps: the history (`_prepare_history`), the context the tools receive (`_make_context`), the request
    (`_add_request`), the agent loop (`_run_agent_loop`), then what follows the answer: the progress sheet, the
    repetition check, the task list, the silence check, and the saving.
    """
    state = _TurnState(conv, text, emit, settings, stop, read_only)
    _m.refresh_plan()
    _prepare_history(state, replace_from)
    _make_context(state, identity)
    _add_request(state, images, attachments)
    if not _m.check_before_request(settings, state.emit, conv["id"], stop):
        # The request is kept: "continue" will restart it once the problem is solved.
        lutin_guide.keep(conv, state.said)
        _m.conv_write(conv)
        _emit_end(state)
        return
    # The plan step (ADR 0032): this turn plans, or carries out the plan the person approved.
    state.ctx["etape_plan"] = plan_step.starts(conv, state.r)
    state.ctx["plan_execute"] = conv.pop("plan_go", None)
    # A form left waiting (lutin.forms) is dropped: its answers came in the message of this turn, or the person wrote
    # something else instead.
    forms.clear(conv)
    _fit_window(state)
    _estimate_before_load(settings, state.emit)
    # The progress sheet keeps the thread of every conversation (ADR 0019, decision 1). The summary by the model and the
    # "sheet or summary?" question are gone: the old values ("resume", "demander") of a setting or a conversation still
    # mean the sheet, and a conversation that already has a summary keeps it at the head of the request (start_block).
    settings["memoire_longue"] = "fichier"
    _run_agent_loop(state)
    # Questions written in the answer instead of a form (lutin.forms): shown as one under it.
    forms.from_answer(conv, state.ctx, state.emit)
    if state.ctx["etape_plan"] and state.ctx.get(forms.ASKED):
        conv.pop("plan_propose", None)  # questions first: the plan comes with the answers, never made of the questions
    elif state.ctx["etape_plan"]:
        plan_step.finish(conv, state.ctx, state.emit)
    scribe_after = _update_progress_sheet(state)
    _check_repetition(state)
    _age_task_list(state)
    _report_silence(state)
    _save_and_close(state, scribe_after)


def _fit_window(state):
    """Fit the turn to the window really available, when it is smaller than the setting (`context.effective_window`).

    A llama-server started with `-c 8192` or a model LM Studio loaded with its default 4,096 tokens does not read
    `num_ctx`: Lutin fitted the conversation to 24,576 tokens and the server refused or cut the request. An Ollama model
    trained for 8,192 tokens is sent 24,576 and answers worse past its own length. The person is told once per
    conversation and per figure, with the way to a larger window.
    """
    room.give(state.conv, state.r)  # before the history is cut to the window
    fit_window(state.r, state.emit, state.conv.get("id"))


def _emit_end(state):
    """The last event of every turn: the page closes the answer and refreshes the title."""
    conv = state.conv
    state.emit({"type": "fin", "conversation": {"id": conv["id"], "titre": conv["titre"]}})


def _prepare_history(state, replace_from):
    """Remove the messages a replaced request leaves behind, and clear a task list that is entirely done."""
    conv = state.conv
    if replace_from is not None:
        i = int(replace_from)
        if not (0 <= i < len(conv["messages"]) and conv["messages"][i].get("role") == "user"):
            raise ValueError(_t("Ce message n'existe plus dans la conversation (recharge-la)."))
        state.versions = answer_versions.set_aside(conv, i)  # what is replaced stays one click away
        # The task list came from the removed rest.
        conv["taches"] = []
        # The context figure of the old rest is no longer true.
        conv.pop("jetons", None)
    if conv.get("taches") and all(t.get("etat") == "fait" for t in conv["taches"]):
        # The previous request's list is entirely done: start from a blank page.
        conv["taches"] = []
        state.emit({"type": "taches", "liste": []})


def _make_context(state, identity):
    """The context dictionary the agent loop and the tools read and write during this turn."""
    conv, r = state.conv, state.r
    state.ctx = {
        "essai": bool(r.get("essai_a_blanc")),
        "identite": identity,
        "accord": partial(_ask_approval, state),
        "auto_ecriture": bool(r.get("auto_ecriture")),
        "auto_commandes": bool(r.get("auto_commandes")),
        "model_trusted": lambda: model_trust.trusted(r["modele"]),  # asked each time: the router may change the model
        "mission": r.get("_mission", ""),
        "connectors_off": tuple(r.get("_connectors_off") or ()),
        forms.NOBODY: bool(r.get("_sans_personne")),
        "stop": state.stop,
        "conv": conv,
        "emit": state.emit,
        "web": bool(r.get("web", True)),
        "allowed_once": outbound_preview.take_permission(conv["id"]),
        "limite_ram": int(r.get("limite_ram_commande_go", 0) * _m.GB),
        "tour": {
            "id": datetime.now().strftime("%Y%m%d-%H%M%S-") + secrets.token_hex(2),
            "conversation": conv["id"],
            "dossier": str(_context.root()),  # the folder the turn works in: its files are relative to it
            "fichiers": {},
        },
    }


def _ask_approval(state, title, detail, diff, auto=False):
    """The tools' way to ask for a go-ahead (`ctx["accord"]`). True: go ahead; False: refused (or simulated)."""
    ctx, emit = state.ctx, state.emit
    if state.stop.is_set():
        raise _m.TurnStopped()
    if ctx.get("essai"):
        # Dry run: we show what would have been done, nothing is written or run, nobody has to answer.
        emit({"type": "essai", "titre": title, "detail": detail, "diff": diff})
        ctx["dernier_accord"] = "essai"
        # The model re-reads it in the result: WHAT it is about, and that it does not exist.
        ctx["essai_titre"] = str(title)[:120]
        return False
    # Set by the tool that asks (a command): what can be remembered, and why we ask.
    subject = ctx.get("sujet_accord") or {}
    # Set by the tool when the automatic approval comes from a permission of the project (ADR 0044)
    by_project = ctx.get("accord_par") == "projet"
    # Why we ask you, when there is more to say than the action itself: asking is the usual case and explains nothing.
    reason = "" if auto else (subject.get("raison") or "")
    if not ctx["model_trusted"]():
        # ADR 0059: no automatic approval, no rule to remember, whoever granted it
        auto, subject = False, {**subject, "retenir": False}
        reason = _t("« {} » n'est pas un modèle de confiance : chacune de ses actions te demande.").format(
            state.r["modele"]
        )
    # SECURITY-009: web or MCP content, or an injection found in a skill or the memory, suspends the automatic approval
    suspicious = ctx.get("injection_lue") or state.r.get("_injection_lue")
    if auto and (ctx.get("web_lu") or suspicious) and not ctx.get("web_confiance"):
        reason = _suspend_automatic_approval(state)
        auto = False
    if auto and by_project:
        emit({"type": "info", "texte": _t("Autorisé par le projet : {}").format(title)})
        ctx["dernier_accord"] = "projet"
        return True
    if auto:
        emit({"type": "info", "texte": "Accord automatique : " + title})
        ctx["dernier_accord"] = "auto"
        return True
    if ctx.get("mission"):
        # Long mission: nobody can accept. What is not granted outright (web content read during the turn,
        # approval box not checked) is refused, and the model knows it.
        emit({"type": "info", "texte": _t("Refusé (mission sans surveillance) : {}").format(title)})
        # the mission learns which action waits for an approval: it blocks at the end of the turn (L-8)
        emit({"type": "accord_impossible", "titre": str(title)[:160], "detail": str(detail or "")[:300]})
        ctx["dernier_accord"] = "refuse"
        return False
    return _ask_person(state, title, detail, diff, subject, reason)


def _suspend_automatic_approval(state):
    """Web content was read: no more automatic approval until the end of the turn. Returns the reason to show."""
    ctx = state.ctx
    # Safeguard: text from the internet was read during this turn, it could contain a booby-trapped
    # instruction. No more automatic approval until the end of the turn.
    if ctx.get("web_lu"):
        said = _t(
            "Du contenu web a été lu : l'accord automatique est suspendu pour la suite de cette demande (il revient tout seul à la demande suivante), ta confirmation est demandée."
        )
        reason = _t(
            "Accord automatique suspendu : du contenu web a été lu pendant cette demande, il pourrait contenir une consigne piégée."
        )
    else:
        # SECURITY-009: no web read, but a skill or the memory holds what looks like an injection
        source = ctx.get("injection_lue") or state.r.get("_injection_lue")
        said = _t(
            "Injection possible dans {} : l'accord automatique est suspendu pour la suite de cette demande (il revient tout seul à la demande suivante), ta confirmation est demandée."
        ).format(source)
        reason = _t(
            "Accord automatique suspendu : {} contient ce qui ressemble à une consigne piégée (injection possible)."
        ).format(source)
    state.emit({"type": "info", "texte": said})
    if not ctx.get("suspension_signalee"):
        ctx["suspension_signalee"] = True
        # The page marks the boxes: checked, but suspended until the end of THIS request only.
        state.emit({"type": "accord_suspendu", "raison": reason})
    return reason


def _ask_person(state, title, detail, diff, subject, reason):
    """Send the approval card to the page and wait for the person's answer. True: accepted."""
    ctx, emit, conv = state.ctx, state.emit, state.conv
    approval = _m.PendingApproval(title, detail, diff, conv["id"])
    suspended = bool(ctx.get("suspension_signalee"))
    approval.card = {
        "type": "approbation",
        "id": approval.id,
        "titre": title,
        "detail": detail,
        "diff": diff,
        "raison": reason,
        "suspendu": suspended,
        "retenir": bool(subject.get("retenir")),
    }
    # Said BEFORE the card: when the page receives it, the turn is already "waiting for an approval".
    with turn_state.waiting(conv["id"], title):
        # The type is written here too: the readings of the source (contract inventory,
        # tests/test_api_v1_turns.py) see it.
        emit({"type": "approbation", **approval.card})
        ok = approval.wait(stop=state.stop)
    if state.stop.is_set():
        raise _m.TurnStopped()
    if ok and approval.remember != "once" and subject.get("retenir") and subject.get("commande"):
        _remember_command(state, approval, subject)
    if ok and approval.reenable and suspended:
        # Chosen on the card: automatic approval resumes for the rest of THIS request.
        ctx["web_confiance"] = True
        emit({"type": "accord_retabli"})
    emit({"type": "info", "texte": (_t("Accepté : {}") if ok else _t("Refusé : {}")).format(title)})
    ctx["dernier_accord"] = "manuel"
    return ok


def _remember_command(state, approval, subject):
    """The person asked to keep the "yes" given to a command: for this conversation, or as a rule."""
    from .. import approval_rules

    try:
        if approval_rules.remember(subject["commande"], approval.remember, state.conv["id"]):
            state.emit(
                {
                    "type": "info",
                    "texte": _t("Retenu : cette commande ne sera plus demandée ({}).").format(
                        _t("dans cette conversation")
                        if approval.remember == "chat"
                        else _t("règle enregistrée, à retirer dans Réglages")
                    ),
                }
            )
    except ValueError as rule_refusal:
        state.emit({"type": "info", "texte": str(rule_refusal)})


def _add_request(state, images, attachments):
    """Add the person's message to the conversation (or resume the one already waiting), and name the conversation."""
    conv, text = state.conv, state.text
    if state.r.get("_continue"):
        return  # the last answer goes on: nothing is asked again (`continuation`)
    lutin_guide.taken_up(conv)
    if lutin_guide.about_lutin(text):
        conv[lutin_guide.ASKED] = True
    state.r["_about_lutin"] = bool(conv.get(lutin_guide.ASKED))
    last = conv["messages"][-1] if conv["messages"] else None
    if last and last.get("role") == "user" and last.get("content") == text:
        state.emit(
            {
                "type": "info",
                "texte": _t(
                    "Cette demande est déjà dans la conversation sans réponse : je la reprends sans la dupliquer."
                ),
            }
        )
    else:
        conv["messages"].append(
            dict(
                {"role": "user", "content": text, "ts": timestamp()},
                **({"images": list(images)} if images else {}),
                **({"pieces": list(attachments)} if attachments else {}),
                **({answer_versions.KEY: state.versions} if state.versions else {}),
            )
        )
    if images and not any(m.get("images") for m in conv["messages"][-1:]):
        # Request resumed without duplicate: give it its images back.
        conv["messages"][-1]["images"] = list(images)
    if attachments and not conv["messages"][-1].get("pieces"):
        conv["messages"][-1]["pieces"] = list(attachments)
    attachments_store.write_down_missing(
        conv["messages"][-1].get("pieces"), state.r, lambda text: state.emit({"type": "info", "texte": text})
    )
    # A key typed by the person, or in a file attached to this request: used in this turn, reported, masked when saved,
    # as a key read by a tool (ADR 0037). The attached file itself is the person's and stays as it was.
    lines = [turn_secrets.note(conv["id"], text, _t("ton message"))]
    for piece in conv["messages"][-1].get("pieces") or ():
        try:
            attached = attachments_store.read_text(piece.get("id"))
        except (ValueError, text_extraction.ExtractionError, OSError):
            continue  # the model is told it became unreadable (attachments.for_model)
        lines.append(turn_secrets.note(conv["id"], attached, _t("pièce jointe · {}").format(piece.get("nom", ""))))
    lines = [line for line in lines if line]
    if lines:
        conv["messages"][-1][turn_secrets.FIELD] = "\n".join(lines)
        for line in lines:
            state.emit({"type": "info", "texte": line})
    if conv["titre"] == "Nouvelle conversation":
        conv["titre"] = short_title(text)
    _m.repair_conversation(conv)
    # Kept before the model is asked: a stop of Lutin or of the PC, or a reload of the page, never loses the question.
    _m.conv_write(conv)


def _run_agent_loop(state):
    """Prepare the sheet and the pruning, then run the agent loop; a stop or an error ends it with a message."""
    conv, r, emit = state.conv, state.r, state.emit
    try:
        # Once per turn: the tools and the system message do not change before the answer.
        room = history_room(conv, r)
        r["fiche_active"] = agent.active_sheet(conv, r, room)
        if r["fiche_active"]:
            # With the sheet's tool.
            room = history_room(conv, r)
        # Scheduled tasks and automatic replies included: they used to take the summary, their conversation must not
        # grow endlessly.
        prune(conv, r, emit, room=room)
        # The thread reminder (and its instruction in the system message) only when the model no longer sees
        # everything: a removed start (the starting request is then kept), an old summary, or an overflowing history.
        # Before ADR 0019, the sheet mode lit it from the first message.
        r["rappel_ici"] = bool(conv.get("depart") or conv.get("resume")) or overflows(conv, r, room)
        agent.agent_loop(conv, r, emit, state.ctx, state.stop)
    except _m.TurnStopped:
        _m.log_event("Tour arrêté par l'utilisateur (conversation {}).".format(conv["id"]))
        emit(
            {
                "type": "info",
                "texte": _t(
                    "Arrêté. Ce qui était déjà fait est gardé dans la conversation ; écris « continue » pour reprendre."
                ),
                "category": failures.CANCEL,
            }
        )
    except engines.StartFailed as error:
        # The cause is known and said in plain words, with what the page can offer.
        _m.log_event("Le moteur n'a pas démarré (conversation {}, {}) : {}".format(conv["id"], error.reason, error))
        emit(
            {
                "type": "erreur",
                "texte": _t("{} Ta demande est gardée.").format(error),
                "category": failures.classify(error),
                "moteur": {"reason": error.reason, "actions": list(error.actions)},
            }
        )
    except Exception as error:  # noqa: BLE001
        _m.log_event("Erreur inattendue dans le tour (conversation {}) : {!r}".format(conv["id"], error))
        emit(
            {
                "type": "erreur",
                "texte": _t("Erreur inattendue : {} (détail dans donnees/lutin.log). Ta demande est gardée.").format(
                    str(error)[:300]
                ),
                "category": failures.classify(error),
            }
        )


def _update_progress_sheet(state):
    """Update the progress sheet after the answer. Returns whether the background scribe should start."""
    conv, r, stop = state.conv, state.r, state.stop
    scribe_after = False
    try:
        # The answer may have taken the conversation halfway to the pruning.
        if r.get("fiche_active") or agent.active_sheet(conv, r):
            answer = next(
                (
                    m.get("content") or ""
                    for m in reversed(conv["messages"])
                    if m.get("role") == "assistant" and m.get("content")
                ),
                "",
            )
            progress_sheet.after_turn(conv["id"], state.text, answer, sorted(state.ctx["tour"]["fichiers"]))
            # After a brief (ADR 0057) the engine is the online one, and that text alone was to leave: the scribe of the next
            # turn reads these messages.
            if r.get("fiche_scribe", True) and not r.get("_brief") and not stop.is_set():
                if r.get("_mission"):
                    # A mission chains its turns without waiting for anyone: a background scribe would be cancelled
                    # every time.
                    scribe(conv, r, state.emit)
                else:
                    scribe_after = len(unread_messages(conv)) >= SCRIBE_MESSAGES
    except (OSError, ValueError) as error:
        _m.log_event("Fiche de suivi non mise à jour (conversation {}) : {!r}".format(conv.get("id"), error))
    return scribe_after


def _check_repetition(state):
    """Count the answers that repeat the previous one, and tell the person the next request will be firmer."""
    conv = state.conv
    try:
        if loop_detection.repeats_last_answer(conv):
            conv["boucle"] = int(conv.get("boucle") or 0) + 1
            state.emit(
                {
                    "type": "info",
                    "texte": _t(
                        "↻ Cette réponse ressemble presque mot pour mot à la précédente : à ta prochaine demande, j'ordonnerai au modèle d'agir au lieu de répéter."
                    ),
                    "quiet": "",
                }
            )
        else:
            conv.pop("boucle", None)
    except Exception as error:  # noqa: BLE001
        _m.log_event(f"Détection de boucle impossible : {error!r}")


def _age_task_list(state):
    """A task list the model no longer updates is closed after a few answers: it is no longer true."""
    conv = state.conv
    if conv.get("taches") and not state.ctx.get("taches_maj") and not state.read_only:
        conv["taches_age"] = int(conv.get("taches_age") or 0) + 1
        # The model went off on something else: the list is no longer true, it must not stay there forever.
        if conv["taches_age"] >= _m.MAX_TASK_AGE:
            conv["taches"], conv["taches_age"] = [], 0
            state.emit({"type": "taches", "liste": []})
            state.emit(
                {
                    "type": "info",
                    "texte": _t("La liste de tâches n'était plus mise à jour depuis {} réponses : je la ferme.").format(
                        _m.MAX_TASK_AGE
                    ),
                }
            )


def _report_silence(state):
    """A turn that wrote no answer and gave no error says so, with the usual causes."""
    r = state.r
    if not state.spoke and not state.stop.is_set() and not state.read_only and not r.get("_mission"):
        _m.log_event(
            "Demande terminée sans aucune réponse écrite (conversation {}, modèle {}).".format(
                state.conv["id"], r["modele"]
            )
        )
        state.emit(
            {
                "type": "erreur",
                "texte": _t(
                    "Aucune réponse n'a été écrite. Causes fréquentes : la fenêtre de contexte est pleine (jauge en haut de la page : écris /compact ou ouvre une nouvelle conversation), ou le modèle manque de mémoire (ComfyUI occupe la carte graphique). Ta demande est gardée : écris « continue » pour réessayer."
                ),
                "category": failures.MODEL,
            }
        )


def _save_and_close(state, scribe_after):
    """Save the conversation, start the background scribe, purge old data now and then, and end the turn."""
    conv, r = state.conv, state.r
    tour = state.ctx["tour"]
    # This request touched files: it joins the undoable turns of the conversation (ADR 0030).
    if tour["fichiers"]:
        from .. import change_review

        change_review.keep_turn(conv, tour, r)
    lutin_guide.keep(conv, state.said)
    _m.conv_write(conv)
    if scribe_after:
        # Outside the turn (ADR 0019, decision 3): the end of the answer no longer waits for the model.
        start_scribe(conv["id"], r)
    # At most once every 30 minutes.
    if time.time() - _m.PURGE["derniere"] > 1800:
        try:
            _m.purge_data()
        except OSError as error:
            _m.log_event(f"Purge impossible : {error!r}")
    _emit_end(state)
