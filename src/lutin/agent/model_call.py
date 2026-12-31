"""One request to the model inside the agent loop: streaming, retries, and the reading of failures (context too long,
template without tools, video memory, crash, malformed call, repetition)."""

from .. import loop_detection
from .. import lutin_guide
from .. import measured_speed
from .. import network_words
from .. import observatory
from .. import engines
from .. import ollama_client
from .. import gate
from .. import engine_capabilities
from .. import failures
from .. import attachments
from .. import images
from .. import speech
from .. import provider_retry
from .. import thinking
from .. import creation_brief
from ..tools import page_check
from . import room
from ..i18n import t as _t
import json
import re
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from ..core_proxy import lazy_core as _m  # core imports this module back: see core_proxy
from .. import agent  # names that tests replace on lutin.agent are read through it at call time
from .prompts import (
    CALL_REMINDER,
    EMPTY_REMINDER,
    REPETITION_REMINDER,
    RE_ORDER,
    RE_TEMPLATE,
    flatten_without_tools,
    needs_order,
    record_template,
    with_text_tools,
)
from .engine import (
    _warn_once,
    answers_online,
    engine_name,
    fallback_model,
    has_graphics_card,
    short_of_video_memory,
    step_up,
)
from .context import THOUGHT, adjust_context, compute_speed
from .tool_calls import CallVeil, without_raw_calls
from .turn import timestamp


# A tool call the model wrote badly (Ollama: "error parsing tool call", "XML syntax error"; llama.cpp: "Failed to parse
# tool call arguments", "Failed to parse input at pos"). Each alternative names the parser AND the call: the words
# "tool" or "parse" alone also show up in context and crash errors, which are checked first anyway.
RE_MALFORMED_CALL = re.compile(
    r"XML (syntax|parse|parsing)|(pars(e|ing)|unmarshal|invalid|malformed|unterminated).{0,40}tool[ _-]?calls?"
    r"|tool[ _-]?calls?.{0,40}(pars(e|ing)|unmarshal|invalid|malformed|syntax)"
    r"|failed to parse (input|tool)|cannot unmarshal .{0,60}tool",
    re.I,
)


# The model started babbling in a loop: Ollama cuts the generation.
RE_REPETITION = re.compile(r"token repeat limit|repeat limit reached|prediction aborted", re.I)
# Ollama crashed or is short of video memory: we retry with less context.
RE_CRASH = re.compile(
    r"llama-server|out.of.memory|cudaMalloc|exit status|\bterminated|runner|connection (reset|refused)|unexpectedly",
    re.I,
)


# An Ollama error about a conversation too long for the window: precise expressions. The word "prompt" or "context"
# alone shows up in unrelated errors (template, unknown option...).
RE_GRAMMAR = re.compile(r"grammar|gbnf", re.I)
RE_CONTEXT = re.compile(
    r"no query found|context (length|window|size|limit)|(exceeds?|exceeded) .{0,40}(context|maximum|limit)|maximum context|n_ctx|too long|truncat(ed|ing) (the )?(prompt|input)|prompt .{0,30}(too long|exceed)|input .{0,30}too (long|large)",
    re.I,
)


# On a stored answer, and in the turn's context until it is stored: where it was produced when it was not on this machine
# ({id: its line in the outbound log, place, service, model, host}).
SENT_TO = "sent_to"
# On a stored answer that has no end: « stopped » by the person, « cut » by the engine or the network, or « length »: at its longest.
UNFINISHED = "unfinished"
CUT_CALL = "cut_call"  # in the turn's context: the step ended in the middle of a tool call
# In the turn's context: the person read this request and lets it leave this time (outbound_preview.py).
ALLOWED_ONCE = "allowed_once"


def stamped(message, ctx):
    """The answer with where it was produced, when that is not this machine."""
    if ctx.get(SENT_TO):
        message[SENT_TO] = ctx[SENT_TO]
    return message


@dataclass
class _CallState:
    """What the attempts of one `_call_model` share: its arguments, the retry decisions and the result."""

    conv: dict
    r: dict
    emit: object
    ctx: dict
    stop: object
    body: dict
    base_messages: list
    tools: list
    caps: object
    flat: bool
    # The model's share on the graphics card is checked on the first event of the call only.
    checked: bool = False
    finished: bool = False
    fallback_requested: bool = False
    retry_tool: bool = False
    retry_empty: bool = False
    retry_repetition: bool = False
    retry_write: str = ""  # the end of thoughts that never came to the answer
    # The last attempt's output, which is what the call returns.
    content: str = ""
    reasoning: str = ""
    calls: list = field(default_factory=list)
    # A tool call written as text never shows: what is held back is given to the loop, which knows if it was one.
    veil: object = field(default_factory=CallVeil)


@dataclass
class _Attempt:
    """One request to the engine and how its stream is going."""

    body: dict
    # A thinking left in the text (<think>...</think>) is rendered apart, like the one the engine separates itself.
    splitter: object = field(default_factory=thinking.Splitter)
    looping: bool = False
    checked_up_to: int = 0
    finish_reason: str = ""
    # The stream ended before the answer did; the longest answer cut a tool call.
    cut: bool = False
    cut_calls: bool = False
    loops_in_a_row: int = 0
    thinking_since: float = 0.0
    thoughts: int = 0  # pieces of them received: about one word (token) each
    thought_long: bool = False
    # An event came back: from here the request may have been read, it is never sent again as it is (RUNTIME-012).
    received: bool = False


def _call_model(conv, r, emit, ctx, stop, body, base_messages, tools, caps, flat):
    """The model call for one step, with its retries (three attempts).

    It reads the stream, separates thinking, text and tool calls, recognises an empty answer or one that goes in
    circles, classifies the engine's errors and decides what to change for the next attempt. Returns (finished,
    fallback_requested, content, reasoning, calls); `fallback_requested`: redo the step with the fallback model.
    """
    call = _CallState(conv, r, emit, ctx, stop, body, base_messages, tools, caps, flat)
    for attempt in range(3):
        call.content, call.reasoning, call.calls, call.veil = "", "", [], CallVeil()
        attempt_body = _attempt_body(call, attempt)
        try:
            if _run_attempt(call, attempt, attempt_body):
                continue
            break
        except _m.TurnStopped:
            raise
        except (urllib.error.URLError, OSError, RuntimeError) as error:
            if _handle_error(call, attempt, error):
                continue
            break
    ctx["held_text"] = call.veil.held
    return call.finished, call.fallback_requested, call.content, call.reasoning, call.calls


def _run_attempt(call, attempt, attempt_body):
    """One attempt: send the request, read the stream, judge the answer. True: try again."""
    attempt_body = dict(
        attempt_body, messages=images.for_model(attempt_body["messages"], call.caps is None or "vision" in call.caps)
    )
    attempt_body["messages"] = attachments.with_recordings(attempt_body["messages"], lambda: speech.heard_by(call.r))
    current = _Attempt(attempt_body)
    _read_stream(call, current)
    # What the tag detection was still holding back.
    _take_pieces(call, current.splitter.fin())
    if current.cut:
        return _handle_cut_answer(call, attempt)
    if current.thought_long:
        call.retry_write = call.reasoning[-THOUGHTS_KEPT:]
        return True
    if current.looping and _handle_looping(call, attempt):
        return True
    if current.cut_calls:
        # Never run: it is not whole. The loop asks for it again in smaller parts (`report_cut_call` when that fails too).
        call.ctx[CUT_CALL], call.calls, call.finished = True, [], True
        return False
    # The model (maybe) thought then fell silent: without this the page stayed on "Thinking" with no answer
    # or explanation.
    if not call.content.strip() and not call.calls:
        # With no retry left there is nothing to keep: the step failed (not finished). The person has the error;
        # the loop keeps the request and tells how to resume, rather than storing an empty answer.
        return _handle_empty_answer(call, current, attempt)
    if current.finish_reason == "length" and not call.calls:
        _tell_length_reached(call)
    call.finished = True
    return False


def _handle_cut_answer(call, attempt):
    """The engine or the network stopped in the middle. True: try again, when nothing was written; False: the step failed,
    the loop keeps the text. A tool call that came with it is never run: it may not be whole."""
    label = engine_name(call.r)
    _m.log_event(f"Réponse coupée par {label} après {len(call.content)} caractères (essai {attempt + 1})")
    observatory.record("relance", call.conv["id"], motif="réponse coupée", modele=call.r["modele"])
    if not call.content.strip() and attempt < _attempts(call) - 1:
        text = _t("{} a coupé la réponse avant d'avoir rien écrit : je relance.").format(label)
        call.emit({"type": "info", "texte": text, "category": failures.TRANSPORT})
        return True
    text = _t(
        "La réponse a été coupée avant la fin : {} s'est arrêté ou la connexion est tombée. Ce qui est écrit est incomplet ; si elle préparait une action, cette action n'a pas été lancée."
    ).format(label)
    call.emit({"type": "erreur", "texte": text, "category": failures.TRANSPORT})
    return False


def report_cut_call(r, emit):
    """The longest answer was reached in the middle of a tool call, asked again in smaller parts included."""
    offers = lutin_guide.longer(r, answers_online(r), "continue")
    text = _t(
        "Le modèle prépare une action trop longue pour la place qu'il a : elle a été coupée, donc elle n'a pas été lancée. Ce qui était déjà fait est gardé."
    )
    if not offers:
        text += " " + _t("Demande-la en plusieurs parties, ou choisis un autre modèle.")
    emit({"type": "erreur", "texte": text, "category": failures.MODEL, **({"advice": offers} if offers else {})})


def _tell_length_reached(call):
    """The answer stops at a limit, not at its end: say so, and what to do."""
    call.ctx["length_reached"] = True  # said on the stored answer too: it can go on
    online = answers_online(call.r)
    if call.r.get("num_predict") or online:
        text = _t(
            "La réponse s'arrête ici parce qu'elle a atteint la longueur maximale, elle n'est pas finie. « Continuer » écrit la suite."
        )
    else:
        text = _t(
            "La réponse s'arrête ici parce que le modèle n'a plus de place pour écrire, elle n'est pas finie. « Continuer » écrit la suite."
        )
    offers = lutin_guide.longer(call.r, online, "continue")
    call.emit({"type": "info", "texte": text, "category": failures.MODEL, **({"advice": offers} if offers else {})})


def _reminder_message(call):
    """The user message that tells the model what was wrong with its last attempt, as a list (empty if nothing)."""
    if call.retry_tool:
        return [{"role": "user", "content": CALL_REMINDER}]
    if call.retry_repetition:
        return [{"role": "user", "content": REPETITION_REMINDER}]
    if call.retry_empty:
        return [{"role": "user", "content": EMPTY_REMINDER}]
    return []


RE_NO_CREDIT = re.compile(
    r"credit balance is too low|insufficient[_ ](?:quota|credits|balance)|billing_hard_limit", re.I
)
RE_FREE_LIMIT = re.compile(r"free[_ -]?tier|free-models-per", re.I)

THINKS_AT_MOST = (
    "thinks_at_most"  # in the turn's context: seconds of thoughts before being told to write, 0 for no limit
)
SLOW = 15  # words (tokens) a second under which a long reflection keeps the person waiting too long
THOUGHTS_KEPT = 6000  # characters of them given back


def _write_now(call):
    return {
        "role": "user",
        "content": "Tu as assez réfléchi. Voici la fin de ce que tu as préparé :\n<reflexion>\n"
        + call.retry_write.replace("</reflexion>", "")
        + "\n</reflexion>\nÉcris maintenant le résultat complet dans ta réponse, directement, sans recommencer à réfléchir.",
    }


def _thought_enough(call, current):
    """True when the thoughts already hold the whole page asked for (it becomes the answer: it is tried, then corrected,
    which is worth more than a third draft), or when they last too long on a slow machine."""
    if call.content.strip() or call.calls:
        return False
    if call.ctx.get(page_check.CREATION) in ("game", "thing") and "</html>" in call.reasoning[-200:].lower():
        found = creation_brief.drafted(call.reasoning)
        known = {
            str(((one.get("function") or {}).get("arguments") or {}).get("contenu") or "").strip()
            for message in call.conv["messages"][-40:]
            for one in message.get("tool_calls") or ()
            if isinstance((one.get("function") or {}).get("arguments"), dict)
        }
        if found and found[1].strip() not in known:
            name, page, before = found
            call.reasoning = before
            call.content = f"```html fichier={name}\n{page}\n```"
            text = _t("Le modèle a déjà écrit toute la page en réfléchissant : je la prends et je l'essaie.")
            call.emit({"type": "info", "texte": text, "quiet": text})
            return True
    limit = call.ctx.get(THINKS_AT_MOST)
    current.thinking_since = current.thinking_since or time.monotonic()
    spent = time.monotonic() - current.thinking_since
    # The pace is the one of these very thoughts: an estimate made before the first answer may be far from it.
    if limit and not call.retry_write and spent > limit and current.thoughts / spent < SLOW:
        current.thought_long = True
        text = _t("Le modèle réfléchit depuis longtemps : je lui demande d'écrire, avec ce qu'il a préparé.")
        call.emit({"type": "info", "texte": text, "quiet": text})
        return True
    return False


def _attempt_body(call, attempt):
    """The request of an attempt: the first one as built, later ones with less context and a reminder."""
    body = call.body
    if attempt == 0:
        attempt_body = body
    elif call.retry_write and not (call.retry_tool or call.retry_empty or call.retry_repetition):
        messages = adjust_context(call.base_messages, call.r["num_ctx"], 1.0, call.tools)
        attempt_body = dict(body, messages=[*messages, _write_now(call)], think=False)
        attempt_body.pop("effort", None)
    else:
        attempt_body = dict(
            body,
            messages=adjust_context(call.base_messages, call.r["num_ctx"], 0.7**attempt, call.tools)
            + _reminder_message(call),
            options=dict(
                body["options"],
                # A careful model calls its tools better; one that repeats itself needs the opposite: the colder it is, the
                # surer it takes the same words again.
                **(
                    {"temperature": max(0.6, body["options"].get("temperature") or 0), "repeat_penalty": 1.15}
                    if call.retry_repetition
                    else {"temperature": 0.3}
                ),
            ),
            think=False if (call.retry_empty or call.retry_repetition) else body["think"],
        )
        if not attempt_body["think"]:
            # Asked not to think: what it thought before would only call for more of it.
            attempt_body["messages"] = [
                {name: value for name, value in message.items() if name != THOUGHT}
                for message in attempt_body["messages"]
            ]
    if call.flat:
        attempt_body = flatten_without_tools(attempt_body)
    if call.retry_empty and attempt >= 2 and "tools" in attempt_body:
        # Last attempt WITHOUT tools: some small models produce nothing once the tools are declared; better a
        # text answer.
        attempt_body = {k: v for k, v in attempt_body.items() if k != "tools"}
    return attempt_body


def _read_stream(call, current):
    """Read the engine's stream, sending the request again after a failure that cannot have acted (RUNTIME-012).

    Before the first event only, and only for what `provider_retry.may_retry` allows (a refused connection, a 429, a
    503 with Retry-After), within the attempts and the time of `provider_retry.DEFAULT`; the person is told of each new
    attempt, and Stop ends a pause. Any other failure goes on to `_handle_error` as before."""
    backoff = provider_retry.Backoff()
    while True:
        try:
            _read_stream_once(call, current)
            return
        except (urllib.error.URLError, OSError) as error:
            if current.received:
                raise
            wait = backoff.next_wait(error)
            if wait is None:
                raise
            _announce_provider_retry(call, error, wait, backoff)
            if isinstance(error, urllib.error.HTTPError):
                error.close()
            if provider_retry.pause(call.stop, wait):
                raise _m.TurnStopped() from None


def _announce_provider_retry(call, error, wait, backoff):
    """Tell the person that the same request is sent again, why, and when."""
    category = failures.classify(error)
    engine_label = engine_name(call.r)
    _m.log_event(
        f"{engine_label} : {error!r}, nouvel essai {backoff.tries}/{backoff.policy.attempts} dans {wait:.1f} s"
    )
    if category == failures.RATE_LIMIT:
        text = _t("{} reçoit trop de demandes : je renvoie la même demande dans {:.1f} s.")
    elif category == failures.TRANSPORT:
        text = _t("{} refuse la connexion : je renvoie la même demande dans {:.1f} s.")
    else:
        text = _t("{} demande d'attendre : je renvoie la même demande dans {:.1f} s.")
    call.emit({"type": "info", "texte": text.format(engine_label, wait), "category": category})


# How long an engine may say nothing before it is taken for frozen: the usual time, then a minute for each gigabyte. A
# model of 100 GB read from the disk can take more than a quarter of an hour over a long conversation before its first
# word; Stop always ends the wait.
SILENCE_S, SILENCE_PER_GB_S, SILENCE_MOST_S = 900, 60, 7200


def _silence_allowed(r):
    if answers_online(r) or r.get("machine"):
        return SILENCE_S
    try:
        size = (agent.current_engine(r).models().get("tailles") or {}).get(r["modele"]) or 0
    except Exception:  # noqa: BLE001  (a size that cannot be read never prevents an answer)
        size = 0
    return round(max(SILENCE_S, min(SILENCE_MOST_S, size / 1e9 * SILENCE_PER_GB_S)))


def _read_stream_once(call, current):
    """Read the engine's stream into the call's content, reasoning and tool calls; `current.looping` if it goes round."""
    chosen_engine = agent.current_engine(call.r)
    # the stamp of the answer (M-9): set when the request leaves this machine, by this attempt and no other
    call.ctx.pop(SENT_TO, None)

    def left(send):
        call.ctx[SENT_TO] = send
        call.emit(dict(send, type="envoi"))

    origin = gate.of_conversation(call.conv, gate.CONVERSATION, left, once=bool(call.ctx.get(ALLOWED_ONCE)))
    # The chosen engine (engines.py); Stop cuts even a model that is loading or frozen. The values are bound
    # as defaults so the lambda cannot see a later attempt's.
    silence = _silence_allowed(call.r)
    with engines.InterruptibleStream(
        lambda chosen_engine=chosen_engine, attempt_body=current.body: gate.chat_stream(
            chosen_engine, attempt_body, silence, origin
        ),
        call.stop,
    ) as stream:
        for event in stream:
            current.received = True
            if call.stop.is_set():
                call.content = without_raw_calls(call.content)
                if call.content.strip():
                    call.conv["messages"].append(
                        stamped(
                            {"role": "assistant", "content": call.content, "ts": timestamp(), UNFINISHED: "stopped"},
                            call.ctx,
                        )
                    )
                raise _m.TurnStopped()
            if event.get("cut"):
                current.cut = True
                break
            if event.get("error"):
                raise RuntimeError(event["error"])
            message = event.get("message") or {}
            _record_figures(call, current, event)
            if not call.checked:
                call.checked = True
                _warn_if_short_of_card(call)
            if message.get("thinking"):
                call.reasoning += message["thinking"]
                call.emit({"type": "pensee", "texte": message["thinking"]})
                current.thoughts += max(
                    1, len(message["thinking"]) // 6
                )  # an online engine sends several words at once
                if _thought_enough(call, current):
                    break
            _take_pieces(call, current.splitter.alimenter(message.get("content")))
            call.calls += message.get("tool_calls") or []
            if _goes_in_circles(call, current):
                current.looping = True
                break


def _record_figures(call, current, event):
    """The engine's real figures at the end of the answer: room taken in the window, speed."""
    conv, r, emit = call.conv, call.r, call.emit
    # Ollama's real figures: tokens read + written = room taken in the context window.
    if event.get("done") and event.get("prompt_eval_count"):
        conv["jetons"] = {
            "utilise": int(event["prompt_eval_count"]) + int(event.get("eval_count") or 0),
            "total": r["num_ctx"],
        }
        emit(dict(conv["jetons"], type="jetons", reel=True))
    if event.get("done"):
        current.finish_reason = str(event.get("done_reason") or "")
        current.cut_calls = bool(event.get("cut_calls"))
        speed = compute_speed(event)
        observatory.record(
            "tour",
            conv["id"],
            modele=r["modele"],
            machine=r.get("machine", ""),
            jetons=int(event.get("eval_count") or 0),
            tok_s=speed["ecriture"] if speed else None,
            duree_s=speed["total"] if speed else None,
        )
        if speed:
            conv["vitesse"] = speed
            _keep_pace(r, speed)
            emit(dict(speed, type="vitesse"))


def _keep_pace(r, speed):
    """What an answer of a model of this machine really gives corrects what Lutin predicts (`measured_speed.saw`)."""
    engine = agent.current_engine(r)
    if r.get("machine") or engine.id not in (engines.OLLAMA, engines.LLAMACPP, *engines.MANAGED_SERVERS):
        return
    try:
        measured_speed.saw(engine, r["modele"], speed["ecriture"], speed["jetons"], int(r["num_ctx"]))
    except Exception as error:  # noqa: BLE001 — a figure that is not kept never costs an answer
        _m.log_event(f"Vitesse de la réponse non gardée : {error!r}")


def _larger_than_the_card(model, size):
    """True for a model that no program to close would bring back whole on the card. `size`: what it takes once loaded, which
    holds its window too; a smaller window helps, so it is not counted when the size of the file is known."""
    from .. import hardware, model_fit

    size = (_m.engine_state().get("tailles") or {}).get(model) or size

    profile = model_fit.ready_profile()
    cards = [card.vram_go or 0 for card in profile.gpus if not hardware.integrated_is(card)] if profile else []
    return bool(cards) and size > sum(cards) * 1024**3


def _warn_if_short_of_card(call):
    """Once per model and half hour: say when the model does not fit on the graphics card."""
    r = call.r
    engine = agent.current_engine(r)
    careful = getattr(engine, "careful_start", None)
    said = careful(r["modele"]) if callable(careful) else ""
    if said and _warn_once("prudence:" + r["modele"]):
        call.emit({"type": "info", "texte": said})
    loaded = engine.in_memory(r["modele"])
    if (
        loaded
        and loaded["taille"]
        and loaded["vram"] < 0.9 * loaded["taille"]
        and has_graphics_card()
        and _warn_once(r["modele"])
    ):
        call.emit(
            {
                "type": "info",
                "texte": (
                    _t(
                        "Ce modèle est plus grand que la carte graphique : {} % y tiennent, le processeur calcule le reste. C'est prévu, il répond seulement plus lentement."
                    )
                    if _larger_than_the_card(r["modele"], loaded["taille"])
                    else _t(
                        "Attention : seulement {} % du modèle tient sur la carte graphique, le reste tourne sur le processeur, donc c'est lent. Ferme les programmes qui occupent la carte (jeu, ComfyUI, navigateur), ou baisse la fenêtre de contexte dans Réglages."
                    )
                ).format(round(100 * loaded["vram"] / loaded["taille"])),
            }
        )


def _show(call, text):
    if text:
        call.emit({"type": "texte", "texte": text})


def _take_pieces(call, pieces):
    """Add the (kind, text) pieces from the splitter to the reasoning or the answer, and send them to the page."""
    for part_kind, piece in pieces:
        if part_kind == "pensee":
            call.reasoning += piece
            call.emit({"type": "pensee", "texte": piece})
        else:
            call.content += piece
            _show(call, call.veil.feed(piece))


def _goes_in_circles(call, current):
    """Every 400 letters: is the text going in circles? (leaving the stream closes the connection, Ollama stops)"""
    written = len(call.reasoning) + len(call.content)
    if written - current.checked_up_to < 400:
        return False
    current.checked_up_to = written
    if loop_detection.repeated_text(call.reasoning) or loop_detection.repeated_text(call.content):
        current.loops_in_a_row += 1
        # It IS going in circles: a single positive check does not cut an analysis that repeats for a moment.
        return current.loops_in_a_row >= loop_detection.CONSECUTIVE_CHECKS
    current.loops_in_a_row = 0
    return False


def _attempts(call):
    """How many times a step whose answer is empty or goes in circles is asked. A provider bills each: one more, no more."""
    return 2 if answers_online(call.r) else 3


def _step_up(call, reason):
    """Recovery with a bigger model (`engine.step_up`); the tools' ceilings follow its window."""
    if step_up(call.r, call.body, call.emit, call.conv["id"], reason):
        agent.apply_window(call.ctx, call.r)


def _handle_looping(call, attempt):
    """The text went in circles and was cut. True: try again, without thinking and with a repetition penalty."""
    r, emit = call.r, call.emit
    _m.log_event(
        "Texte répété par le modèle {} (pensée : {} caractères, réponse : {}, essai {})".format(
            r["modele"], len(call.reasoning), len(call.content), attempt + 1
        )
    )
    observatory.record("relance", call.conv["id"], motif="texte répété", modele=r["modele"])
    if attempt < _attempts(call) - 1:
        call.retry_repetition = True
        emit(
            {
                "type": "info",
                "texte": _t(
                    "Le modèle répète les mêmes phrases : je l'arrête et je relance sans réflexion, avec une pénalité de répétition."
                ),
                "quiet": _t("Je relance le modèle…"),
            }
        )
        if attempt >= 1:
            _step_up(call, _t("le modèle répète les mêmes phrases"))
        return True
    emit(
        {
            "type": "info",
            "texte": _t(
                "Le modèle répète encore les mêmes phrases : j'arrête là. Reformule en plus court, ou choisis un autre modèle."
            ),
        }
    )
    return False


def _handle_empty_answer(call, current, attempt):
    """The model wrote nothing. True: try again; False: no retry left, the error has been sent to the page."""
    r = call.r
    _m.log_event(
        "Réponse vide du modèle {} (pensée : {} caractères, raison de fin : {!r}, essai {}, outils : {})".format(
            r["modele"], len(call.reasoning), current.finish_reason, attempt + 1, "tools" in current.body
        )
    )
    observatory.record("relance", call.conv["id"], motif="réponse vide", modele=r["modele"])
    if attempt < _attempts(call) - 1:
        call.retry_empty = True
        if attempt >= 1:
            _step_up(call, _t("le modèle n'a rien écrit"))
        _announce_empty_retry(call, attempt)
        return True
    _report_empty_answer(call)
    return False


def _announce_empty_retry(call, attempt):
    """Tell the page why the same request is sent again."""
    if call.reasoning:
        call.emit(
            {
                "type": "info",
                "texte": _t("Le modèle a réfléchi sans rien répondre : je relance (réflexion coupée pour cet essai)."),
                "quiet": _t("Je relance le modèle…"),
            }
        )
    else:
        call.emit(
            {
                "type": "info",
                "texte": _t("Le modèle n'a rien écrit : je relance{}.").format(
                    _t(", sans outils cette fois") if attempt == 1 and "tools" in call.body else ""
                ),
                "quiet": _t("Je relance le modèle…"),
            }
        )


def _report_empty_answer(call):
    """The error for an answer still empty after the last attempt: the window is full, or the model is at fault."""
    r = call.r
    used = int((call.conv.get("jetons") or {}).get("utilise") or 0)
    if answers_online(r):
        call.emit(
            {
                "type": "erreur",
                "texte": _t("{} n'a rien écrit, même après une relance.").format(engine_name(r))
                + " "
                + _t("Ta demande est gardée : réessaie, ou redemande-la à un modèle de cette machine."),
                "category": failures.MODEL,
            }
        )
    elif used >= int(r["num_ctx"] * 0.85):
        call.emit(
            {
                "type": "erreur",
                "texte": _t(
                    "Le modèle n'a rien répondu, même après deux relances. Cause fréquente : la conversation dépasse sa fenêtre de contexte ({} jetons) ; ouvre une nouvelle conversation, ou augmente la fenêtre dans Réglages. Tu peux aussi écrire « continue »."
                ).format(r["num_ctx"]),
                "category": failures.CONTEXT_OVERFLOW,
                "advice": lutin_guide.longer(r, False, "continue"),
            }
        )
    else:
        call.emit(
            {
                "type": "erreur",
                "texte": _t(
                    "Le modèle n'a rien produit, même après trois essais (dont un sans outils), alors que la fenêtre de contexte n'est pas pleine ({} / {} jetons). Ce n'est pas ta conversation : ce modèle ne répond pas correctement ici. Essaie un autre modèle (Réglages), ou écris « continue »."
                ).format(used, r["num_ctx"]),
                "category": failures.MODEL,
            }
        )


def _error_kind(error, is_http, detail, flat):
    """What the engine's error is about: "gabarit", "repetition", "outil", "contexte", "plantage", or "" (unknown).

    An Ollama error we can retry (HTTP 500, or an error that arrived in the stream): the kind says what to change
    for the next attempt.
    """
    # A conversation too long that merely mentions the prompt template is not a template that refuses the tools.
    if (
        (not is_http or error.code in (400, 500))
        and RE_TEMPLATE.search(detail)
        and not RE_CONTEXT.search(detail)
        and not flat
    ):
        return "gabarit"
    if (is_http and error.code == 500) or isinstance(error, RuntimeError):
        return (
            "repetition"
            if RE_REPETITION.search(detail)
            else "contexte"
            if RE_CONTEXT.search(detail)
            else "plantage"
            if RE_CRASH.search(detail)
            else "outil"
            if RE_MALFORMED_CALL.search(detail)
            else ""
        )
    return ""


def _handle_error(call, attempt, error):
    """An engine or network error during an attempt. True: try again; False: the call ends (with a message)."""
    if isinstance(error, gate.Refused):
        # nothing was sent and nothing will be: no retry, no other engine, the person decides
        call.emit(
            {
                "type": "erreur",
                "texte": _t("Rien n'a été envoyé. {}").format(error),
                "category": failures.SECURITY,
                "refus": {
                    "rule": error.rule,
                    "place": error.place,
                    "host": error.host,
                    "project": error.project or "",
                    "preview": error.preview,
                    # who was asked: the card that comes back with the conversation offers it again
                    "engine": str(call.r.get("moteur") or ""),
                    "model": str(call.r.get("modele") or ""),
                },
            }
        )
        return False
    r, emit = call.r, call.emit
    is_http = isinstance(error, urllib.error.HTTPError)
    if is_http:
        try:
            # a provider's error is JSON: cut short, it could no longer be read, and the person got its brackets
            detail = error.read().decode("utf-8", "replace")[: 4000 if answers_online(r) else 300]
        finally:
            error.close()
    else:
        detail = str(error)[:300]
    _m.log_event(
        "{} ({}, essai {}) : {}".format(
            engine_name(call.r), f"HTTP {error.code}" if is_http else type(error).__name__, attempt + 1, detail
        )
    )
    if is_http and call.body.get("grammar") and RE_GRAMMAR.search(detail):
        # The grammar is the experiment: a server that does not accept it must not stop the turn.
        call.body = {k: v for k, v in call.body.items() if k != "grammar"}
        emit(
            {
                "type": "info",
                "texte": _t(
                    "llama.cpp a refusé la grammaire des appels d'outils : je continue sans elle pour cette réponse. Tu peux désactiver ce réglage expérimental."
                ),
                "quiet": _t("Je relance le modèle…"),
                "category": failures.MODEL,
            }
        )
        return True
    engine_label = engine_name(r)
    if answers_online(r):
        # The rules below read Ollama's errors: sent again by them, a request would be billed again, or carry the name of a
        # model of this machine. What may be sent again safely already was (`provider_retry`).
        if not _fall_back_to_chain(call, "", error, is_http, detail, engine_label):
            _report_online_failure(call, error, is_http, detail, engine_label)
        return False
    kind = _error_kind(error, is_http, detail, call.flat)
    # The model does not fit with its conversation memory: say so clearly, without retrying for nothing.
    if not engine_capabilities.of(agent.current_engine(r)).spills_to_cpu and short_of_video_memory(detail):
        emit(
            {
                "type": "erreur",
                "texte": _t(
                    "{} n'a pas pu charger « {} » : la mémoire de la carte graphique ne suffit pas pour le modèle ET sa mémoire de conversation. Choisis une quantification plus légère (onglet Modèles), ou une fenêtre de contexte plus petite (Réglages › Général › Réponses), puis redémarre {} (Modèles › Moteurs). Détail : {}"
                ).format(engine_label, r["modele"], engine_label, detail[:160]),
                # the card's memory is missing: no retry, the person changes the quantization or the window
                "category": failures.DEPENDENCY,
                "advice": lutin_guide.lighter(r, "continue"),
            }
        )
        return False
    if agent.current_engine(r).id == engines.OLLAMA and ollama_client.needs_newer(detail):
        emit(
            {
                "type": "erreur",
                "texte": _t("{} Ta demande est gardée.").format(ollama_client.newer_needed(r["modele"])),
                "category": failures.DEPENDENCY,
                "moteur": {"reason": "architecture", "actions": ["update_engine", "installed_models"]},
            }
        )
        return False
    restarted = _restart_stopped_engine(call, attempt, error, is_http)
    if restarted is not None:
        return restarted
    if kind in ("outil", "plantage") and not call.ctx.get("repli_fait") and attempt >= 2 and _fall_back(call, kind):
        return False
    local_ollama = agent.current_engine(r).id == engines.OLLAMA  # the others always get their messages in order
    if kind == "gabarit" and attempt < 2 and local_ollama and RE_ORDER.search(detail) and not needs_order(r["modele"]):
        record_template(r["modele"], order=True)
        emit({"type": "etat", "texte": _t("J'adapte la demande à ce modèle…")})
        return True
    if kind == "gabarit" and attempt < 2:
        # Its template takes no tools: they are described in its instruction from now on, and it calls them in text.
        record_template(r["modele"])
        call.flat = True
        if call.tools and "tools" in call.body and not call.ctx.get("outils_texte"):
            call.ctx["outils_texte"] = True
            call.base_messages = with_text_tools(call.base_messages, call.tools)
            call.body = dict(call.body, messages=with_text_tools(call.body["messages"], call.tools))
        emit(
            {
                "type": "info",
                "texte": _t(
                    "Le gabarit de conversation de « {} » n'accepte pas la demande telle quelle ({}). Je lui décris les outils dans la consigne et je renvoie la demande ; ce modèle est retenu comme tel."
                ).format(r["modele"], detail[:90]),
                "quiet": _t("J'adapte la demande à ce modèle…"),
            }
        )
        return True
    if kind and attempt < 2:
        _announce_retry(call, kind, detail)
        return True
    if _fall_back_to_chain(call, kind, error, is_http, detail, engine_label):
        return False
    _report_failure(call, kind, error, is_http, detail, engine_label)
    return False


def _fall_back_to_chain(call, kind, error, is_http, detail, engine_label):
    """The engine stays out of reach: the next engine of the person's fallback chain answers this request, if there is
    one that is configured and allowed (RUNTIME-012). True: the step is redone with it; an event says which. The
    entries skipped are told, so the chain never changes engine in silence."""
    category = failure_category(kind, error, is_http)
    if not provider_retry.falls_back(error, category):
        return False
    r, ctx = call.r, call.ctx
    tried = ctx.setdefault("repli_fournisseurs_essayes", [])
    current = "{}:{}".format(r.get("moteur") or engines.OLLAMA, r.get("modele") or "")
    if current not in tried:
        tried.append(current)
    found, skipped = provider_retry.next_in_chain(
        r, tried, project=gate.of_conversation(call.conv, gate.CONVERSATION).project
    )
    for entry, reason in skipped:
        call.emit(
            {
                "type": "info",
                "texte": _t("Repli vers « {} » écarté : {}.").format(
                    entry,
                    _t("mode hors ligne strict, ce moteur est distant")
                    if reason == provider_retry.OFFLINE
                    else _t("ce projet ne laisse rien sortir vers ce moteur")
                    if reason == provider_retry.POLICY
                    else _t("il est plus loin que le moteur choisi, ta demande sortirait : choisis-le toi-même")
                    if reason == provider_retry.FARTHER
                    else _t("ce moteur n'est pas configuré")
                    if reason == provider_retry.NOT_CONFIGURED
                    else _t("écrire « moteur:modèle »"),
                ),
                "category": failures.SECURITY
                if reason in (provider_retry.OFFLINE, provider_retry.POLICY, provider_retry.FARTHER)
                else failures.DEPENDENCY
                if reason == provider_retry.NOT_CONFIGURED
                else failures.VALIDATION,
            }
        )
    if found is None:
        return False
    engine_id, model, engine = found
    _m.log_event(f"Repli de {engine_label} vers {engine_id} ({model}) : {detail[:200]}")
    call.emit(
        {
            "type": "info",
            "texte": _t(
                "{} ne répond pas ({}) : {} répond à cette demande avec « {} », selon la chaîne de repli de tes réglages."
            ).format(engine_label, detail[:120], engine.name or engine_id, model),
            "category": category,
        }
    )
    call.emit({"type": "fournisseur", "moteur": engine_id, "modele": model, "nom": engine.name or engine_id})
    # The engine named in the chain answers here, not through a paired machine.
    r["moteur"], r["modele"], r["machine"] = engine_id, model, ""
    # The step is redone with this engine, whose window is its own.
    agent.fit_window(r, call.emit, call.conv["id"])
    agent.apply_window(ctx, r)
    call.fallback_requested = True
    return True


def _restart_stopped_engine(call, attempt, error, is_http):
    """An engine that does not answer may be started on demand, once per request.

    True: started, try again; False: it could not be started, the call ends; None: not the case here.
    """
    r, ctx = call.r, call.ctx
    if not (
        not is_http
        and not isinstance(error, RuntimeError)
        and _m.AUTO_START
        and attempt < 2
        and not ctx.get("ollama_relance")
        and engine_capabilities.of(agent.current_engine(r)).starts_on_demand
    ):
        return None
    ctx["ollama_relance"] = True
    call.emit({"type": "info", "texte": _t("Ollama ne répond pas : je le démarre (quelques secondes)...")})
    try:
        # The engine itself says it starts on demand (capabilities): the loop no longer asks "is it Ollama?".
        agent.current_engine(r).start_on_demand()
    except ValueError as start_error:
        call.emit(
            {
                "type": "erreur",
                "texte": _t("Ollama ne répond pas et je n'ai pas pu le démarrer : {}").format(start_error),
                "category": failures.DEPENDENCY,
            }
        )
        return False
    return True


def _fall_back(call, kind):
    """Switch to another installed model for this request, if there is one. True: the call ends, to be redone."""
    r = call.r
    if kind != "outil":
        room.forget(r)  # memory: not the longer window again
    fallback = fallback_model(r["modele"], kind)
    if not fallback:
        return False
    call.ctx["repli_fait"] = True
    call.emit(
        {
            "type": "info",
            "texte": _t("Le modèle {} échoue ({}). Je bascule sur {} pour cette demande.").format(
                r["modele"],
                _t("appels d'outils mal formés") if kind == "outil" else _t("plantage ou mémoire vidéo"),
                fallback,
            ),
        }
    )
    r["modele"] = fallback
    # The step is redone with the fallback model, whose window is its own.
    agent.fit_window(r, call.emit, call.conv["id"])
    agent.apply_window(call.ctx, r)
    call.fallback_requested = True
    return True


def _announce_retry(call, kind, detail):
    """Tell the page what went wrong and that the request is sent again; set what the next attempt changes."""
    emit = call.emit
    if kind == "outil":
        call.retry_tool = True
        emit(
            {
                "type": "info",
                "texte": _t(
                    "Le modèle a mal écrit un appel d'outil (erreur d'Ollama : {}). Nouvelle tentative..."
                ).format(detail[:120]),
                "quiet": _t("Je relance le modèle…"),
            }
        )
    elif kind == "repetition":
        emit(
            {
                "type": "info",
                "texte": _t("Le modèle s'est mis à se répéter en boucle et Ollama a coupé la réponse. Je relance."),
                "quiet": _t("Je relance le modèle…"),
            }
        )
    elif kind == "contexte":
        emit(
            {
                "type": "info",
                "texte": _t(
                    "Ollama a perdu le début de la conversation (contexte trop plein : {}). Je réduis les anciens résultats et je relance, ta demande est gardée."
                ).format(detail[:80]),
                "quiet": _t("Je raccourcis la conversation et je relance…"),
            }
        )
    else:
        emit(
            {
                "type": "info",
                "texte": _t(
                    "Ollama a planté ou manque de mémoire vidéo ({}). J'attends quelques secondes et je relance avec moins de contexte, ta demande est gardée."
                ).format(detail[:100]),
                "quiet": _t("Le moteur s'est arrêté : je relance…"),
            }
        )
        # The time for Ollama to restart its engine (3 s), while staying interruptible.
        for _ in range(6):
            if call.stop.wait(0.5):
                raise _m.TurnStopped() from None


def _report_failure(call, kind, error, is_http, detail, engine_label):
    """The error shown to the person when no retry is left."""
    if kind == "outil":
        text = _t(
            "Le modèle écrit mal ses appels d'outils ({}). Reformule en une demande plus simple, ou choisis un autre modèle dans Réglages (gemma4:26b)."
        ).format(detail[:200])
    elif kind == "repetition":
        text = _t(
            "Le modèle se répète en boucle (Ollama : « token repeat limit reached ») : ce n'est pas un bug de Lutin. Dans Réglages › Avancé, monte la pénalité de répétition (1,1 à 1,2) ou baisse la température, ou essaie une autre quantification ou un autre modèle. Reformule ou écris « continue » pour reprendre."
        )
    elif kind == "plantage":
        text = _t(
            "Ollama plante encore ({}). Ferme ComfyUI ou clique sur « 🧹 VRAM », baisse la fenêtre de contexte dans Réglages, puis écris « continue »."
        ).format(detail[:200])
    elif is_http or isinstance(error, RuntimeError):
        text = _t("{} a répondu une erreur : {}{}").format(
            engine_label,
            detail,
            _t(" (le modèle est-il installé ? onglet Modèles)") if is_http and error.code == 404 else "",
        )
    elif agent.current_engine(call.r).id != "ollama":
        text = _t(
            "{} ne répond pas : {}. Démarre-le (bouton « Démarrer » de la page Modèles, ou Modèles › Moteurs)."
        ).format(engine_label, _plain_detail(error, detail))
    else:
        text = _t("Ollama ne répond pas : {}. Clique sur « Démarrer Ollama ».").format(_plain_detail(error, detail))
    offers = {
        "repetition": lambda: lutin_guide.calmer("continue"),
        "plantage": lambda: lutin_guide.lighter(call.r, "continue"),
    }
    call.emit(
        {
            "type": "erreur",
            "texte": text,
            "category": failure_category(kind, error, is_http),
            "advice": offers[kind]() if kind in offers else [],
        }
    )


def _report_online_failure(call, error, is_http, detail, engine_label):
    """The error of an online provider: what it said, and that a model of this machine can answer instead."""
    category = failure_category("", error, is_http)
    code = error.code if is_http else None
    offers_free = getattr(agent.current_engine(call.r), "free_plan", False)
    if code in (401, 403):
        text = _t("{} refuse ta clé. Vérifie-la dans Modèles › En ligne.").format(engine_label)
    elif code == 402 or RE_NO_CREDIT.search(detail):
        text = _t(
            "Ton compte {} n'a plus de crédit : ajoutes-en sur son site, ou choisis un autre modèle. Ce n'est pas le budget de Lutin."
        ).format(engine_label)
    elif category == failures.RATE_LIMIT and offers_free and RE_FREE_LIMIT.search(detail):
        text = _t(
            "Tu as atteint la limite de l'offre gratuite de {} pour ce modèle. Elle revient toute seule (dans une minute, ou demain si c'est celle du jour) ; un autre de ses modèles a sa propre limite."
        ).format(engine_label)
    elif category == failures.RATE_LIMIT or code == 529 or "overloaded" in detail.lower():
        text = _t("{} a trop de demandes en ce moment, ou tu as atteint la limite de ton compte.").format(engine_label)
    elif is_http or isinstance(error, RuntimeError):
        text = _t("{} a répondu une erreur : {}").format(engine_label, _provider_words(detail)[:500])
    else:
        text = _t("{} ne répond pas : {}.").format(engine_label, _plain_detail(error, detail)[:500])
    call.emit(
        {
            "type": "erreur",
            "texte": text
            + ("" if text[-1] in ".!?" else ".")
            + " "
            + _t("Ta demande est gardée : réessaie, ou redemande-la à un modèle de cette machine."),
            "category": category,
        }
    )


def _provider_words(detail):
    """The sentence inside a provider's JSON error, else the text as it came."""
    try:
        said = json.loads(detail)
        said = said[0] if isinstance(said, list) and said else said
        said = said.get("error", said)
        return str(said["message"] if isinstance(said, dict) else said)
    except (ValueError, KeyError, AttributeError, TypeError):
        cut = re.search(r'"message"\s*:\s*"((?:[^"\\]|\\.)+)', str(detail))  # an error cut short is no longer JSON
        return cut.group(1).replace('\\"', '"').replace("\\n", " ") if cut else detail


def _plain_detail(error, detail):
    """What to tell a person about an engine that does not answer: a refused connection in plain words (the engine is stopped), not Python's
    `<urlopen error [WinError 10061] ...>`; any other detail as it is."""
    if isinstance(error, urllib.error.URLError) and isinstance(error.reason, OSError):
        return network_words.plain(error)
    return detail


def failure_category(kind, error, is_http):
    """The category of an engine failure (RUNTIME-011): the kind read from its text, else an error inside the stream is
    the provider's, else the exception's own (HTTP status, refused connection, timeout...)."""
    if kind in failures.ENGINE_KINDS:
        return failures.ENGINE_KINDS[kind]
    if isinstance(error, RuntimeError) and not is_http:
        return failures.PROVIDER
    return failures.classify(error)
