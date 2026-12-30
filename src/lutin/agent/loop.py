"""The agent loop: the model answers, calls tools, gets their results, until its final answer."""

from .. import false_claims
from .. import loop_detection
from .. import observatory
from .. import news
from .. import produced_files
from .. import images
from .. import attachments
from .. import speech
from .. import forms
from .. import plan_step
from .. import progress_sheet
from .. import answer_style
from .. import tool_grammar
from .. import turn_secrets
from .. import thinking
from .. import turn_state
from .. import web
from .. import prompt_layout
from .. import creation_brief
from .. import lutin_guide
from .. import measured_speed
from .. import model_advice
from ..tools import page_check, work_check
from ..i18n import t as _t
import types
from ..core_proxy import lazy_core as _m  # core imports this module back: see core_proxy
from .. import agent  # names that tests replace on lutin.agent are read through it at call time
from .prompts import (
    CALL_REMINDER,
    engine_line,
    flatten_without_tools,
    known_templates,
    system_instructions,
    with_text_tools,
)
from .engine import answers_online, route_request, vision_model
from .tool_calls import (
    _run_calls,
    announce_connector_tools,
    extract_text_calls,
    mode_tools,
    raw_call_at,
    removed_result_line,
    without_raw_calls,
)
from .context import (
    ADDED,
    CUTS_TOLD,
    TOLD,
    adjust_context,
    with_thoughts,
    announce_reduction,
    apply_window,
    fit_window,
    reminders_room,
    start_block,
    what_the_model_sees,
)
from .summaries import rephrase_search
from .turn import timestamp
from .model_call import CUT_CALL, SLOW, THINKS_AT_MOST, UNFINISHED, _call_model, report_cut_call, stamped
from . import brief, room
from .closing_rounds import ClosingRounds


def _last_request(conv):
    """The text of the person's last message."""
    return next((m.get("content") or "" for m in reversed(conv["messages"]) if m.get("role") == "user"), "")


def _choose_model(conv, r, emit, last_request):
    """The model that answers this request: a model that sees when it carries an image and the one answering does
    not, then the router's choice (the "routage" setting). May change `r["modele"]`, and the window with it.

    It comes BEFORE `_prepare_loop`: everything that module reads is sized by the window (the system message's blocks,
    the tools kept, the progress sheet, the recalled passages, the ceiling of a tool result), and the window is the
    chosen model's own (its trained length, the engine's limit), not the one of the model the turn started with.
    """
    with_images = any(m.get("images") for m in conv["messages"][-images.RECENT :])
    changed = False
    if with_images:
        caps = agent.current_engine(r).model_capabilities(r["modele"])
        if not (caps is None or "vision" in caps):
            other = vision_model(r["modele"], r)
            if other:
                emit(
                    {
                        "type": "info",
                        "texte": _t(
                            "Ce modèle ne voit pas les images : je passe sur « {} » pour cette demande."
                        ).format(other),
                    }
                )
                r["modele"] = other
                changed = True
            else:
                emit(
                    {
                        "type": "info",
                        "texte": _t(
                            "Ce modèle ne voit pas les images et aucun modèle « Images » n'est installé : elles sont ignorées. Onglet Modèles pour en installer un."
                        ),
                    }
                )
    if route_request(r, last_request, with_images, emit, conv["id"]):
        changed = True
    if changed:
        fit_window(r, emit, conv.get("id"))


def _prepare_loop(conv, r, emit, ctx):
    """The turn's context, read ONCE: the mode's tools, the progress sheet, the thread excerpts, the recalls drawn
    from documents, the execution directive, the guided search.

    Nothing read here changes from one step of the turn to the next: the start of the request stays identical, and
    the engine keeps it in cache. The recalled passages (thread and documents) share a part of the window, the thread
    served first (prompt_layout, ADR 0013).
    """
    max_rounds = max(4, int(r.get("tours_max", _m.MAX_TURNS)))
    # Only the tools useful in this mode: fewer tokens, less confusion.
    tools = mode_tools(r)
    ctx["outils_autorises"] = {t["function"]["name"] for t in tools}
    announce_connector_tools(r, emit, conv.get("id"))
    # The system message, compiled ONCE for the turn (MEMORY-011): a note, an instruction or a skill written during the
    # turn applies from the next turn, never in the middle of this one. Its identifier goes with the turn's events.
    system = system_instructions(r) + produced_files.instruction_folder(conv)
    context = prompt_layout.context_id(system, r, tools)
    emit({"type": "contexte", "id": context, "modele": r.get("modele", ""), "num_ctx": r.get("num_ctx")})
    apply_window(ctx, r)
    # Long conversation: the results of finished requests are only one line (ADR 0019).
    mask = agent.active_sheet(conv, r)
    sheet, directive = "", ""
    # The model goes in circles: a last turn WITHOUT tools so it concludes, instead of cutting off abruptly.
    force_end = False
    try:
        # Read ONCE for the whole turn: the start of the request stays identical, Ollama keeps it in cache.
        sheet = progress_sheet.text_for_model(conv["id"], r["num_ctx"])
    except ValueError:
        sheet = ""
    excerpts = ""
    room = reminders_room(conv, r, tools, sheet)
    last_request = _last_request(conv)
    if sheet and progress_sheet.is_state_question(last_request):
        # "Where are we?": the sheet answers (ADR 0019, decision 6); a passage sharing "where" or "left" would only
        # blur it.
        room = 0
    # The start of the conversation is no longer in front of the model: we give it back what touches the request.
    if r.get("rappel_ici") and min(prompt_layout.thread_budget(r["num_ctx"]), room) >= prompt_layout.RECALL_MIN:
        try:
            stage = " ".join(progress_sheet.read(conv["id"])["etape"] + progress_sheet.read(conv["id"])["objectif"])
            seen = what_the_model_sees(conv, r, tools, sheet, mask)
            excerpts, excerpt_count = _m.thread_recall(
                conv, stage, min(prompt_layout.thread_budget(r["num_ctx"]), room), seen
            )
            # Said once, and when the number changes: not with every answer.
            if excerpt_count and TOLD["rappel"].get(conv["id"]) != excerpt_count:
                TOLD["rappel"][conv["id"]] = excerpt_count
                emit(
                    {
                        "type": "info",
                        "texte": _t("📎 {} passage(s) retrouvé(s) plus tôt dans cette conversation.").format(
                            excerpt_count
                        ),
                    }
                )
        except Exception as error:  # noqa: BLE001  (the search must never prevent answering)
            _m.log_event(f"Rappel du fil impossible : {error!r}")
    recall_text, recall_sources = "", []
    # What the thread left of the recalls' share.
    documents_room = min(prompt_layout.documents_budget(r["num_ctx"], excerpts), room - len(excerpts))
    documents_room = documents_room if documents_room >= prompt_layout.RECALL_MIN else 0
    if documents_room:
        try:
            recall_text, recall_sources = _m.automatic_recalls(conv, r, documents_room)
        except Exception as error:  # noqa: BLE001
            _m.log_event(f"Rappels automatiques impossibles : {error!r}")
    about = lutin_guide.facts(last_request)  # settings as they are, for a question about Lutin itself
    recall_text = "\n\n".join(part for part in (about, recall_text) if part)
    if recall_sources:
        emit(
            {
                "type": "info",
                "texte": _t("📎 Rappels ajoutés d'après tes documents : {}").format(" ; ".join(recall_sources[:4])),
            }
        )
    try:
        directive = progress_sheet.execution_directive(conv, last_request, conv["id"])
    except ValueError:
        directive = ""
    if ctx.get("etape_plan"):
        # ADR 0032: this turn proposes a plan and changes nothing
        directive = plan_step.PLAN_DIRECTIVE
        emit({"type": "info", "texte": _t("📝 Étape de plan : Lutin lit et propose un plan, il ne change rien.")})
    elif ctx.get("plan_execute"):
        directive = plan_step.execution_directive(ctx["plan_execute"])
        emit({"type": "info", "texte": _t("▶ Plan approuvé : Lutin l'exécute.")})
    elif directive:
        emit({"type": "info", "texte": _t("▶ Validation reçue : j'exécute l'étape en cours sans replanifier.")})
    elif conv.get("boucle"):
        # The last answer repeated the previous one: this time we order it to act.
        directive = loop_detection.instruction()
    guard = loop_detection.Guard(loop_detection.thresholds(r.get("garde_boucles")))
    guided = ""
    if (
        not directive
        and not r.get("_mission")
        and "web_chercher" in ctx["outils_autorises"]
        and conv["messages"]
        and conv["messages"][-1].get("role") == "user"
    ):
        guided = news.guided_mode(last_request, r["modele"])
    if guided:
        # News, a requested search, a pasted address: Lutin searches and reads by itself, the model only answers from
        # what it is shown.
        try:
            directive = (
                news.prepare(conv, last_request, ctx, emit, reformuler=lambda t: rephrase_search(t, r), mode=guided)
                or ""
            )
            force_end = bool(directive)
        except (_m.ToolError, OSError) as error:
            _m.log_event(f"Actualités guidées impossibles : {error!r}")
            emit(
                {
                    "type": "info",
                    "texte": _t("La recherche d'actualités n'a pas pu se faire ({}) : je continue normalement.").format(
                        error
                    ),
                }
            )
    asked = "" if _nothing_to_make(r, ctx) else creation_brief.kind(last_request)
    ctx[page_check.CREATION] = asked
    if asked and model_advice.weak_at_code(r["modele"]):
        emit(
            {
                "type": "info",
                "texte": _t(
                    "Ce modèle est grand mais faible en code, même sans compression : pour ce genre de demande, Qwen 4 (35 milliards) réussit bien mieux, et plus vite. J'essaie quand même."
                ),
            }
        )
    return types.SimpleNamespace(
        creation=creation_brief.instruction(asked),
        max_rounds=max_rounds,
        tools=tools,
        system=system,
        # The line of `system` that names the model, kept to find it again if the model changes (see `_step_messages`).
        engine_line=engine_line(r),
        context=context,
        recall_text=recall_text,
        sheet=sheet,
        excerpts=excerpts,
        directive=directive,
        last_request=last_request,
        guard=guard,
        force_end=force_end,
        mask=mask,
    )


def with_secret_instruction(history, since):
    """`history` with the instruction not to copy a secret added to the messages of this turn (from `since`) that hold
    one: the person's request and the tool results marked by `turn_secrets.note`. A new list; the saved conversation
    never gets the instruction."""
    told = list(history)
    for index in range(max(since, 0), len(told)):
        message = told[index]
        if message.get(turn_secrets.FIELD):
            told[index] = dict(
                message, content=(message.get("content") or "") + "\n\n[" + turn_secrets.instruction() + "]"
            )
    return told


def _nothing_to_make(r, ctx):
    """True for a turn that writes no page: no writing tool, a dry run, a mission (it has its own instructions), a plan."""
    return bool(
        "ecrire" not in ctx["outils_autorises"] or r.get("essai_a_blanc") or r.get("_mission") or ctx.get("etape_plan")
    )


def _step_messages(conv, r, emit, p, step_index, last_round, false_claim, closing=None):
    """The messages of ONE step: instructions, summary, history, then what only holds for this step.

    The directive, the sheet, the excerpts and the recalls go just before the last question. What only holds for this
    step is the order to conclude at the last round and the remark made to a model that says it acted without having
    done so; the task list comes at the very end, since it changes mid-turn.
    The system message contains nothing that follows the request: the engine keeps what it already read (prompt_layout,
    ADR 0013). `p` is what `_prepare_loop` read.
    """
    recall_text, directive, sheet, excerpts = p.recall_text, p.directive, p.sheet, p.excerpts
    system = p.system  # compiled once in _prepare_loop (MEMORY-011)
    # The router, the vision fallback or a recovery may have changed the model (and the machine) since: the line that
    # names the model says the one that really answers. It is the last line of the stable part and the only one that
    # moves; without the router the model never changes, so nothing does (ADR 0013).
    line = engine_line(r)
    if line != p.engine_line and p.engine_line and p.engine_line in system:
        system = system.replace(p.engine_line, line, 1)
    msgs = [{"role": "system", "content": system}]
    if step_index == 0:
        # A memory file longer than what the model re-reads: you know it, instead of discovering it later.
        for cut_name, (cut_size, read_size) in sorted(_m.CUTS.items()):
            # Once per conversation and per size, not with every message.
            if (conv.get("id"), cut_name, cut_size) in CUTS_TOLD:
                continue
            CUTS_TOLD.add((conv.get("id"), cut_name, cut_size))
            emit(
                {
                    "type": "info",
                    "texte": _t(
                        "⚠ {} fait {} caractères et l'assistant n'en relit que {} à chaque conversation : le reste est ignoré. Raccourcis-le (Mémoire) si des informations manquent."
                    ).format(cut_name, cut_size, read_size),
                }
            )
    msgs += start_block(conv)
    last_user = max((i for i, m in enumerate(conv["messages"]) if m.get("role") == "user"), default=-1)
    # The text of attached files is added here, never in the saved conversation.
    history = attachments.for_model(
        [thinking.cleaned(m) for m in conv["messages"]],
        attachments.character_budget(r["num_ctx"]),
        depuis=last_user if last_user >= 0 else None,
        hears=speech.heard_by(r) if any(m.get("pieces") for m in conv["messages"]) else False,
    )
    if p.mask:
        # In one batch, at the start of the request: the request changes only once.
        history = prompt_layout.mask_old_results(history, removed_result_line)
    if last_user >= 0:
        history = list(history)
        # Its images stay sent during the whole request, whatever the number of tools.
        history[last_user] = dict(history[last_user], **{images.CURRENT: True})
    if last_user >= 0:
        # A secret seen in this turn: the model is told not to copy it, in the request only (ADR 0037).
        history = with_secret_instruction(history, last_user)
    if directive and last_user >= 0:
        history = list(history)
        history[last_user] = dict(
            history[last_user], content=(history[last_user].get("content") or "") + "\n\n[" + directive + "]"
        )
    asked_of_all = "\n\n".join(text for text in (p.creation, answer_style.reminder(r)) if text)
    if asked_of_all and last_user >= 0:
        history = list(history)
        history[last_user] = dict(
            history[last_user], content=(history[last_user].get("content") or "") + "\n\n" + asked_of_all
        )
    # Just BEFORE the last question: everything before it is identical from one answer to the next (engine cache).
    msgs += prompt_layout.before_last_question(list(history), prompt_layout.turn_block(sheet, excerpts, recall_text))
    if closing is not None:
        closing.add_to(msgs)
    # No more tools: the model must answer with what it found.
    if last_round:
        msgs.append(
            {
                "role": "user",
                "content": "Tu as assez d'informations. Réponds maintenant à ma demande avec ce que tu as vu, sans appeler d'outil. Si quelque chose manque, dis-le.",
                ADDED: True,
            }
        )
    if false_claim:
        msgs += [
            {"role": "assistant", "content": false_claim[0], ADDED: True},
            {"role": "user", "content": false_claim[1], ADDED: True},
        ]
    # The task list at the end of the last message: when it changes, nothing before it changes.
    return prompt_layout.attach_tail(msgs, _m.text_tasks(conv))


THINKING_S = 5 * 60  # seconds of thoughts before a creation, for a model that writes slowly


def _writes_fast(r):
    """True when this model writes at a good pace here, by its last answers, or by the estimate before the first one."""
    engine = agent.current_engine(r)
    try:
        known = measured_speed.of_model(engine.id, r["modele"]) or {}
        speed = known.get("speed") or (measured_speed.predict(engine, r["modele"], r["num_ctx"]) or {}).get("tok_s")
    except Exception as error:  # noqa: BLE001  (an estimate must never prevent answering)
        _m.log_event(f"Vitesse du modèle : {error!r}")
        return True
    return speed is None or speed >= SLOW


def _prepare_request(conv, r, emit, ctx, msgs, tools, step_index, last_round):
    """The request of a step: options, what the model can do (thinking, images, tools), the context fitted to the
    window.

    The model is already chosen (`_choose_model`). Returns (body, caps, flat): the request, the model's capabilities,
    and whether its template refuses tools.
    """
    options = _m.model_options(r, r["temperature"])
    if r.get("num_predict", 0) > 0:
        options["num_predict"] = r["num_predict"]
    caps = agent.current_engine(r).model_capabilities(r["modele"])
    # Option: thinking only before the first answer, not with every tool return.
    thinks = bool(r["reflexion"]) and not (r.get("reflexion_tours") == "premier" and step_index > 0)
    if thinks and caps is not None and "thinking" not in caps:
        thinks = False
        if step_index == 0:
            emit(
                {
                    "type": "info",
                    "texte": _t("Ce modèle n'a pas de mode réflexion : je le désactive pour cette demande."),
                    "quiet": "",
                }
            )
    options.update(_m.sampling_options(r, thinks))
    # A model whose /api/show does not announce tools: they are described in its instruction and it calls them in
    # text (proposal 8, measured: see text_tools_block). Before, it answered in plain text, unable to read anything.
    # The request is flattened (no "tool" role for its template).
    # With the setting on and llama.cpp, the same way plus a grammar that limits what the model can write (PROVIDER-007).
    grammar = tool_grammar.build(tools) if not last_round and tool_grammar.applies(r, tools) else None
    flat = r["modele"] in known_templates()  # its template takes no tools: described in words, as for the others
    text_tools = bool(not last_round and tools and (grammar or flat or (caps is not None and "tools" not in caps)))
    ctx["outils_texte"] = text_tools
    if text_tools and msgs and msgs[0].get("role") == "system":
        # In the step's list: new attempts keep it.
        msgs[:] = with_text_tools(msgs, tools)
    if thinks:
        msgs[:] = with_thoughts(msgs, model_advice.of(r["modele"]).keeps_thoughts)
    context_report = {}
    # Something to make deserves the long reflection, where it takes minutes and not an hour: the work is tried afterwards
    # anyway, and that is worth more than the thoughts before it.
    creates = thinks and bool(ctx.get(page_check.CREATION))
    effort = r.get("_effort") or ("high" if creates and _writes_fast(r) else "")
    # On a slow machine a model writes the whole program in its thoughts, several times: after a while it is told to write.
    ctx[THINKS_AT_MOST] = THINKING_S if creates and not r.get("_effort") else 0
    body = {
        "model": r["modele"],
        "messages": adjust_context(msgs, r["num_ctx"], 1.0, tools, context_report),
        "stream": True,
        "options": options,
        "think": thinks,
        **({"effort": effort} if thinks and effort else {}),
    }
    # "Discussion" mode: no tools, so nothing to send or to report.
    if not last_round and tools:
        if grammar:
            body["grammar"] = grammar
            if step_index == 0:
                emit(
                    {
                        "type": "info",
                        "texte": _t(
                            "Appels d'outils contraints par une grammaire (expérimental, llama.cpp) : le modèle ne peut écrire que l'appel d'un des outils proposés, avec ses arguments, ou une réponse."
                        ),
                        "quiet": "",
                    }
                )
        elif text_tools:
            if step_index == 0:
                emit(
                    {
                        "type": "info",
                        "texte": _t(
                            "Ce modèle n'annonce pas d'appel d'outils : je lui décris les outils dans la consigne et il les appelle en texte. C'est moins sûr qu'un modèle prévu pour cela (Qwen 3.8 ou Gemma 4)."
                        ),
                        "quiet": "",
                    }
                )
        else:
            body["tools"] = tools
    announce_reduction(context_report, emit, ctx, r["num_ctx"])
    if flat or text_tools:
        body = flatten_without_tools(body)
    if agent.current_engine(r).in_memory(r["modele"]) is None:
        emit(
            {
                "type": "etat",
                "texte": _t(
                    "Chargement du modèle en mémoire (30 s à 2 min la première fois, ou si ComfyUI lui a pris la carte)."
                ),
            }
        )
    # "flat": every new attempt of the step is flattened too.
    return body, caps, flat or text_tools


def agent_loop(conv, r, emit, ctx, stop):
    """The agent loop: the model answers, calls tools, gets the results back, until the final answer.

    Its parts: `_prepare_loop` (the turn's context), then at each step `_step_messages`, `_prepare_request`,
    `_call_model` and `_run_calls`; what remains here is the decision: continue, retry, conclude, keep the answer.
    """
    if r.get("_brief"):
        brief.answer(conv, r, emit, ctx, stop)  # that text alone leaves: no history, no tool (ADR 0057)
        return
    if r.get("_continue"):
        from . import continuation

        continuation.answer(conv, r, emit, ctx, stop)  # the rest of the last answer, added to it
        return
    _choose_model(conv, r, emit, _last_request(conv))
    if room.give(conv, r):  # the router may have chosen a model the start of the turn did not know
        fit_window(r, emit, conv.get("id"))
    p = _prepare_loop(conv, r, emit, ctx)
    closing = ClosingRounds(conv, r, emit, ctx)
    try:
        _steps(conv, r, emit, ctx, stop, p, closing)
    except _m.TurnStopped:
        closing.interrupted()
        raise


FENCE_REMINDER = (
    "Rien n'est enregistré pour {} : on ne sait pas où ce fichier s'arrête, coupé avant sa fin ou parce qu'il contient "
    "lui-même des lignes ```. Écris-le de nouveau en entier, entre deux lignes de QUATRE accents graves (````langage fichier=chemin … ````)."
)
TOO_LONG_REMINDER = (
    "Ta réponse a atteint sa longueur maximale avant la fin de {} : rien n'en est enregistré, et l'écrire de nouveau d'un seul bloc "
    "serait coupé au même endroit. Découpe ce contenu en plusieurs fichiers plus petits qui s'appellent entre eux (par exemple la page, "
    "son style et ses scripts), et écris-en UN SEUL maintenant, en entier. Tu écriras les suivants un par un après."
)
TOO_LONG_CALL_REMINDER = (
    "Ton appel d'outil était trop long : il a été coupé à la longueur maximale, rien n'a été fait, et le refaire d'un seul bloc "
    "serait coupé au même endroit. Avance par morceaux. Pour une page ou un programme, découpe-le en plusieurs fichiers plus petits qui "
    "s'appellent entre eux (la page, son style, ses scripts) et écris-en UN SEUL maintenant, en entier ; tu écriras les suivants "
    "un par un après. Va droit au but, sans longue réflexion."
)
CUT_CALLS_AT_MOST = 2  # times the same turn is asked for smaller parts; once when every request is billed
# A turn whose number of steps was left to Lutin goes on by itself while it advances, up to this many steps.
STEPS_AT_MOST = 200
READING_BLOCKS = 3  # blocks of steps given to a turn that only reads


class _Steps:
    """How many steps this turn may take. A number the person chose is a limit; the usual one is only the moment to look
    whether the work advances: a large project is not stopped in its middle to be told « continue »."""

    def __init__(self, r, ctx, guard, limit):
        self.block, self.limit = limit, limit
        self.free = limit == _m.DEFAULT_SETTINGS["tours_max"] and not (r.get("_mission") or r.get("_sans_personne"))
        self.ctx, self.guard, self.worked, self.learnt = ctx, guard, 0, 0

    def last(self, index):
        """True when step `index` must be the last one; a turn that advances is given another block of steps."""
        if index < self.limit - 1:
            return False
        worked, learnt = work_check.progress(self.ctx), self.guard.learnt
        # Files written and commands run are work; reading alone is only a preparation, which must end.
        advances = worked - self.worked >= 2 or (
            learnt - self.learnt >= self.block // 3 and self.limit < READING_BLOCKS * self.block
        )
        if self.free and advances and not self.guard.abandon and self.limit < STEPS_AT_MOST:
            self.worked, self.learnt, self.limit = worked, learnt, self.limit + self.block
            return False
        return True


def _steps(conv, r, emit, ctx, stop, p, closing):
    """The steps of a turn, until the answer."""
    tools, last_request, guard, force_end = p.tools, p.last_request, p.guard, p.force_end
    # Text of a model that claims to have written a file without doing it (corrected only once per request).
    false_claim = None
    claim_corrected = False
    unread_calls = cut_calls = 0
    steps = _Steps(r, ctx, guard, p.max_rounds)
    for step_index in range(STEPS_AT_MOST + p.max_rounds):
        if step_index >= steps.limit:
            _stopped_at_the_limit(emit)
            break
        turn_state.phase(conv["id"], turn_state.CONTEXT, step=step_index)
        last_round = force_end or steps.last(step_index)
        msgs = _step_messages(conv, r, emit, p, step_index, last_round, false_claim, closing)
        false_claim = None
        body, caps, flat = _prepare_request(conv, r, emit, ctx, msgs, tools, step_index, last_round)
        turn_state.phase(conv["id"], turn_state.MODEL, r["modele"])
        finished, fallback_requested, content, reasoning, calls = _call_model(
            conv, r, emit, ctx, stop, body, msgs, tools, caps, flat
        )
        at_its_longest = ctx.pop("length_reached", False)
        held = ctx.pop("held_text", "")
        if fallback_requested:
            # We redo this turn with the fallback model (capabilities, sampling and context recomputed).
            continue
        if not finished:
            # The text already written is kept in the conversation.
            content = without_raw_calls(content)
            if content.strip():
                answer = {"role": "assistant", "content": content, "ts": timestamp(), UNFINISHED: "cut"}
                conv["messages"].append(stamped(answer, ctx))
            emit(
                {
                    "type": "info",
                    "texte": _t(
                        "Ta demande est gardée dans la conversation. Écris « continue » pour que je reprenne là où ça s'est arrêté."
                    ),
                }
            )
            break
        if ctx.pop(CUT_CALL, False):
            cut_calls += 1
            content = without_raw_calls(content)
            if not last_round and cut_calls <= (1 if answers_online(r) else CUT_CALLS_AT_MOST):
                false_claim = (content or _t("(action trop longue, coupée)"), TOO_LONG_CALL_REMINDER)
                observatory.record("relance", conv["id"], motif="appel trop long", modele=r["modele"])
                emit(
                    {
                        "type": "etat",
                        "texte": _t(
                            "C'était trop long d'un seul coup : je lui demande de l'écrire en plusieurs morceaux…"
                        ),
                    }
                )
                continue
            if content.strip():
                conv["messages"].append(stamped({"role": "assistant", "content": content, "ts": timestamp()}, ctx))
            report_cut_call(r, emit)
            break
        if not calls and content and ("tools" in body or ctx.get("outils_texte")):
            calls, clean_content = extract_text_calls(content, ctx["outils_autorises"], _received(conv, msgs))
            if calls:
                content = clean_content
                # A model with no announced tools calls in text: that is the rule for it, not a deviation to report.
                if not ctx.get("outils_texte"):
                    emit(
                        {
                            "type": "info",
                            "texte": _t(
                                "Le modèle a écrit son appel d'outil en texte au lieu d'utiliser le mécanisme prévu : je l'exécute quand même."
                            ),
                            "quiet": "",
                        }
                    )
        cut_files = []
        if not calls and not last_round and "ecrire" in ctx["outils_autorises"]:
            calls, content = _written_in_the_answer(conv, ctx, content, emit, msgs)
            cut_files = creation_brief.files_in(content)[2]
        if cut_files and unread_calls < 2:
            # At its longest, the same request would be cut at the same place: once, and in smaller files.
            unread_calls += 2 if at_its_longest else 1
            reminder = TOO_LONG_REMINDER if at_its_longest else FENCE_REMINDER
            said = "Voilà pour les autres fichiers." if calls else content
            false_claim = (said, reminder.format(", ".join(cut_files)))
            observatory.record("relance", conv["id"], motif="bloc ambigu", modele=r["modele"])
            emit({"type": "etat", "texte": _t("Je relance le modèle…")})
            if not calls:
                continue
        elif cut_files:
            emit(
                {
                    "type": "info",
                    "texte": _t(
                        "Pas enregistré : {}. Le modèle n'a pas réussi à l'écrire en entier. Demande-le en plusieurs fichiers plus petits, ou choisis un autre modèle."
                    ).format(", ".join(cut_files)),
                }
            )
        if not calls and raw_call_at(content) is not None:
            # A call nobody could read (or asked when there is no tool any more): never shown, never kept.
            content, held = without_raw_calls(content), ""
            if not last_round and unread_calls < 2:
                unread_calls += 1
                false_claim = (content or _t("(appel d'outil illisible)"), CALL_REMINDER)
                _m.log_event("Le modèle {} a écrit un appel d'outil illisible : je le redemande.".format(r["modele"]))
                observatory.record("relance", conv["id"], motif="appel illisible", modele=r["modele"])
                emit({"type": "etat", "texte": _t("Je relance le modèle…")})
                continue
            emit(
                {
                    "type": "info",
                    "texte": _t(
                        "Le modèle n'a pas réussi à lancer son action : rien n'a été fait. Redemande-la en une étape plus simple, ou choisis un autre modèle."
                    ),
                }
            )
        elif not calls and held:
            emit({"type": "texte", "texte": held})  # it was a text after all
        # The last turn has no tool: a call asked anyway is not executed (it would restart the loop).
        if force_end and calls:
            calls = []
            if not content.strip():
                emit(
                    {
                        "type": "info",
                        "texte": _t("Le modèle n'a pas conclu. Écris « continue », ou reformule ta demande."),
                    }
                )
        message = {"role": "assistant", "content": content}
        if reasoning.strip():
            # Kept to display the conversation (collapsible block), and given back within this turn (`with_thoughts`).
            message["reflexion"] = reasoning.strip()[:20000]
        if calls:
            message["tool_calls"] = calls
        false_reminder = (
            ""
            if calls or last_round
            else (
                false_claims.claims_without_acting(content, conv["messages"], ctx["outils_autorises"])
                or false_claims.announces_without_acting(content, calls, ctx["outils_autorises"])
                or (
                    ""
                    if r.get("_mission") or r.get("essai_a_blanc")
                    else false_claims.forgot_to_write(last_request, conv["messages"], ctx["outils_autorises"])
                )
                or (
                    ""
                    if r.get("essai_a_blanc")
                    else false_claims.wrongful_refusal(last_request, content, conv["messages"], ctx["outils_autorises"])
                )
            )
        )
        if false_reminder and claim_corrected:
            # Told once already: the person is not left to believe that something is being done.
            emit(
                {
                    "type": "info",
                    "texte": _t(
                        "Le modèle parle d'une action mais ne la lance pas : rien n'a été fait. Précise l'étape que tu veux, ou choisis un autre modèle."
                    ),
                }
            )
        elif false_reminder:
            claim_corrected, false_claim = True, (content, false_reminder)
            _m.log_event(
                "Le modèle {} affirme avoir agi sans appeler d'outil : je le lui fais remarquer.".format(r["modele"])
            )
            observatory.record("relance", conv["id"], motif="affirme sans agir", modele=r["modele"])
            emit(
                {
                    "type": "info",
                    "texte": _t(
                        "Le modèle dit avoir agi (fichier, commande, recherche…) sans appeler d'outil : je lui demande de le faire pour de vrai."
                    ),
                    "quiet": _t("Le modèle annonce une action : je lui demande de la faire…"),
                }
            )
            continue
        try:
            if not calls and _goes_on(closing, content, caps, last_round):
                continue
        except _m.TurnStopped:  # stopped while Lutin looked at the work: the answer was already written, and read
            conv["messages"].append(stamped({**message, "ts": timestamp()}, ctx))
            raise
        if not calls:
            message["content"] = web.with_sources(content, ctx, last_request)
            if at_its_longest:
                message[UNFINISHED] = "length"
        message.setdefault("ts", timestamp())
        conv["messages"].append(stamped(message, ctx))
        if not calls:
            break
        # Written before the tools run (V2 F-6, ADR 0027 item 5b): a process killed during a tool leaves the call in
        # the conversation, and the next turn gives it an « interrupted » result instead of losing it (a lost call can
        # be asked again by the model, and an action that already happened would run twice).
        _m.conv_write(conv)
        _run_calls(conv, r, emit, ctx, stop, calls, tools, guard)
        if ctx.get(forms.ASKED):
            # A form waits for the person (lutin.forms): the model does not go on guessing the answers.
            break
        if guard.abandon:
            if force_end:
                break
            force_end = True
            if guard.raison == "errors":
                emit(
                    {
                        "type": "info",
                        "texte": _t(
                            "↻ Le modèle échoue encore et encore avec le même outil ({} fois de suite) : je lui demande de conclure avec ce qu'il a déjà obtenu."
                        ).format(guard.seuils.errors_stop),
                        "quiet": _t("Je demande au modèle de conclure…"),
                    }
                )
            elif guard.raison == "searches":
                emit(
                    {
                        "type": "info",
                        "texte": _t(
                            "↻ Le modèle enchaîne les recherches sans rien lire ni faire ({} de suite) : je lui demande de conclure avec ce qu'il a trouvé."
                        ).format(guard.seuils.searches_stop),
                        "quiet": _t("Je demande au modèle de conclure…"),
                    }
                )
            else:
                emit(
                    {
                        "type": "info",
                        "texte": _t(
                            "↻ Le modèle tourne en rond (le même appel {} fois) : je lui demande de conclure avec ce qu'il a déjà obtenu."
                        ).format(guard.seuils.call_stop),
                        "quiet": _t("Je demande au modèle de conclure…"),
                    }
                )
            continue


def _goes_on(closing, content, caps, last_round):
    """`closing.goes_on`, whose failure (a file held by another program, a browser that dies) never costs the answer."""
    try:
        return closing.goes_on(content, caps, last_round)
    except _m.TurnStopped:
        raise
    except Exception as error:  # noqa: BLE001
        _m.log_event(f"Vérification du travail impossible : {error!r}")
        return False


def _received(conv, msgs):
    """What the model read, as one text: the documents joined to the messages it was sent (what they hold is a quotation, not
    its own words), and the tool results since the user's last request (files, web pages), whole even when they were sent
    shortened."""
    received = [str(m.get("content") or "") for m in msgs if m.get("role") in ("user", "tool")]
    for earlier in reversed(conv["messages"]):
        if earlier.get("role") == "user":
            break
        if earlier.get("role") == "tool":
            received.append(str(earlier.get("content") or ""))
    return " ".join(received)


def _quoted(conv, msgs, files):
    """The files whose content the model read somewhere else than in the person's own words."""
    text = _received(conv, msgs) if files else ""
    typed = {str(m.get("content") or "") for m in conv["messages"] if m.get("role") == "user"}
    typed = {one: text.count(one) for one in typed if one.strip()}
    return [
        one
        for one in files
        if text.count(one[1].strip()) > sum(times * words.count(one[1].strip()) for words, times in typed.items())
    ]


def _written_in_the_answer(conv, ctx, content, emit, msgs):
    """(calls, the rest of the answer): the files written in plain sight are saved by the same tool, with the same approval."""
    files, rest, unsafe = creation_brief.files_in(content)
    asked = ctx.get(page_check.CREATION)
    if not files and asked and not unsafe:
        page = creation_brief.page_in(content)
        if page:
            files, rest = [page[:2]], page[2]
    # A file it quotes from what it read is not one it writes: a document must not have itself saved. What the person typed is
    # theirs to have saved.
    quoted = _quoted(conv, msgs, files)
    files = [one for one in files if one not in quoted]
    if not files:
        return [], content
    # a page made for the conversation goes with what the conversation produced; the code of a project stays in the project
    paths = [
        produced_files.path_for(conv, path) if asked in ("game", "thing") and "/" not in path else path
        for path, _code in files
    ]
    emit(
        {
            "type": "info",
            "texte": _t("Le modèle a écrit {} dans sa réponse : je l'enregistre.").format(
                ", ".join(f"« {path} »" for path in paths)
            ),
            "quiet": _t("J'enregistre ce que le modèle a écrit…"),
        }
    )
    return [
        {"function": {"name": "ecrire", "arguments": {"chemin": path, "contenu": code}}}
        for path, (_path, code) in zip(paths, files, strict=True)
    ], rest


def _stopped_at_the_limit(emit):
    emit(
        {
            "type": "info",
            "texte": _t("Beaucoup d'étapes d'outils dans ce tour : écris « continue » pour que je poursuive."),
        }
    )
